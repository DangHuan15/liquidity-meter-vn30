"""Compact SSI quote history and safely retire completed raw archives.

The dashboard and risk score do not need every duplicate WebSocket message.
For completed sessions we keep the latest valid quote for each
``symbol + minute``.  The current day's raw stream is never modified here.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Iterable

import settings
from backend import data


SCHEMA_VERSION = 1


def _event_date(event: dict[str, Any]) -> str:
    return str(event.get("event_time") or event.get("received_at") or "")[:10]


def _sample_key(event: dict[str, Any]) -> tuple[str, str, str] | None:
    event_time = str(event.get("event_time") or "")
    symbol = str(event.get("symbol") or "").strip().upper()
    if len(event_time) < 16 or not symbol:
        return None
    return symbol, event_time[:10], event_time[:16]


def _compact_event(event: dict[str, Any]) -> dict[str, Any]:
    """Return only fields used by historical charts and scoring."""
    payload = event.get("payload") if isinstance(event.get("payload"), dict) else {}
    return {
        "schema_version": SCHEMA_VERSION,
        "dataset_id": "ssi_live",
        "source": "ssi",
        "kind": "quote",
        "symbol": str(event.get("symbol") or "").strip().upper(),
        "sequence": event.get("sequence"),
        "event_time": event.get("event_time"),
        "received_at": event.get("received_at"),
        "payload": {
            "bids": payload.get("bids", []),
            "asks": payload.get("asks", []),
            "session": payload.get("session", "continuous"),
            "quote_price_multiplier": payload.get("quote_price_multiplier", 1.0),
        },
    }


def _iter_jsonl(path: Path) -> Iterable[dict[str, Any]]:
    try:
        with path.open("r", encoding="utf-8") as handle:
            for line in handle:
                try:
                    item = json.loads(line)
                except (ValueError, TypeError):
                    continue
                if isinstance(item, dict):
                    yield item
    except OSError:
        return


def _atomic_write_jsonl(path: Path, events: list[dict[str, Any]]) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    digest = hashlib.sha256()
    with temporary.open("wb") as handle:
        for event in events:
            raw = (json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
            handle.write(raw)
            digest.update(raw)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)
    return digest.hexdigest()


def _write_manifest(path: Path, events: list[dict[str, Any]], sha256: str) -> None:
    per_day: dict[str, dict[str, Any]] = defaultdict(lambda: {"samples": 0, "symbols": set()})
    for event in events:
        day = _event_date(event)
        per_day[day]["samples"] += 1
        per_day[day]["symbols"].add(event["symbol"])
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": datetime.now(settings.APP_TZ).isoformat(),
        "sampling": "latest quote per symbol per minute",
        "sha256": sha256,
        "samples": len(events),
        "sessions": {
            day: {"samples": values["samples"], "symbols": len(values["symbols"])}
            for day, values in sorted(per_day.items()) if day
        },
    }
    manifest_path = path.with_suffix(".manifest.json")
    temporary = manifest_path.with_suffix(manifest_path.suffix + ".tmp")
    temporary.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temporary, manifest_path)


def _source_paths(include_sample: bool = True) -> list[Path]:
    paths: list[Path] = []
    if include_sample and settings.SAMPLE_HISTORY_PATH.exists():
        paths.append(settings.SAMPLE_HISTORY_PATH)
    if settings.COMPACT_HISTORY_PATH.exists():
        paths.append(settings.COMPACT_HISTORY_PATH)
    if settings.STREAM_ARCHIVE_DIR.exists():
        paths.extend(sorted(settings.STREAM_ARCHIVE_DIR.glob("stream-*.jsonl")))
    if settings.STREAM_PATH.exists():
        paths.append(settings.STREAM_PATH)
    # Older deployments stored archives next to stream.jsonl.
    paths.extend(sorted(settings.BACKEND_DATA_DIR.glob("stream-*.jsonl")))
    unique: list[Path] = []
    seen: set[str] = set()
    for path in paths:
        key = str(path.resolve()).lower()
        if key not in seen:
            seen.add(key)
            unique.append(path)
    return unique


def compact_completed_sessions(
    before_date: date | None = None,
    *,
    output_path: Path | None = None,
    prune_archives: bool = False,
    raw_retention_sessions: int | None = None,
) -> dict[str, Any]:
    """Build compact history for dates before ``before_date``.

    Raw archives are removed only after an atomic write and a second validation
    pass proves that every sampled key from that archive exists in the compact
    output. ``stream.jsonl`` is never removed or truncated by this function.
    """
    cutoff = before_date or datetime.now(settings.APP_TZ).date()
    target = Path(output_path or settings.COMPACT_HISTORY_PATH)
    allowed_symbols = set(data.get_active_universe_symbols(settings.COLLECTION_UNIVERSE))
    selected: dict[tuple[str, str, str], dict[str, Any]] = {}
    archive_keys: dict[Path, set[tuple[str, str, str]]] = defaultdict(set)
    archive_dates: dict[Path, set[str]] = defaultdict(set)

    for path in _source_paths(include_sample=True):
        is_raw_archive = path != settings.STREAM_PATH and (
            path.parent == settings.STREAM_ARCHIVE_DIR or
            (path.parent == settings.BACKEND_DATA_DIR and path.name.startswith("stream-"))
        )
        for event in _iter_jsonl(path):
            if event.get("dataset_id") != "ssi_live" or event.get("source") != "ssi" or event.get("kind") != "quote":
                continue
            day_text = _event_date(event)
            try:
                event_day = date.fromisoformat(day_text)
            except ValueError:
                continue
            if event_day >= cutoff:
                continue
            key = _sample_key(event)
            if key is None:
                continue
            if allowed_symbols and key[0] not in allowed_symbols:
                continue
            compact = _compact_event(event)
            previous = selected.get(key)
            if previous is None or (
                str(compact.get("event_time") or ""), str(compact.get("received_at") or "")
            ) >= (
                str(previous.get("event_time") or ""), str(previous.get("received_at") or "")
            ):
                selected[key] = compact
            if is_raw_archive:
                archive_keys[path].add(key)
                archive_dates[path].add(day_text)

    events = sorted(
        selected.values(),
        key=lambda item: (str(item.get("event_time") or ""), item.get("symbol", "")),
    )
    sha256 = _atomic_write_jsonl(target, events)

    # Validate the actual file written, not only the in-memory representation.
    written_keys = {_sample_key(event) for event in _iter_jsonl(target)}
    written_keys.discard(None)
    if len(written_keys) != len(events):
        raise RuntimeError("Lịch sử rút gọn không vượt qua kiểm tra số mẫu; giữ nguyên raw.")
    _write_manifest(target, events, sha256)

    removed: list[str] = []
    if prune_archives:
        retention = settings.RAW_ARCHIVE_RETENTION_SESSIONS if raw_retention_sessions is None else max(0, raw_retention_sessions)
        all_archive_days = sorted({day for days in archive_dates.values() for day in days}, reverse=True)
        retained_days = set(all_archive_days[:retention])
        for path, keys in archive_keys.items():
            days = archive_dates[path]
            fully_completed = bool(days) and all(date.fromisoformat(day) < cutoff for day in days)
            fully_covered = bool(keys) and keys.issubset(written_keys)
            if fully_completed and fully_covered and not (days & retained_days):
                path.unlink()
                removed.append(str(path))

    return {
        "output": str(target),
        "samples": len(events),
        "sessions": sorted({key[1] for key in selected}),
        "sha256": sha256,
        "removed_archives": removed,
    }


def prepare_for_trading_day(today: date | None = None) -> dict[str, Any]:
    """Idempotent pre-session maintenance called by the collector."""
    trading_day = today or datetime.now(settings.APP_TZ).date()
    marker = settings.BACKEND_DATA_DIR / "history_compacted.date"
    try:
        if marker.read_text(encoding="utf-8").strip() == trading_day.isoformat():
            return {"status": "already_done", "date": trading_day.isoformat()}
    except OSError:
        pass

    # A manual pre-session build (for example while preparing data_sample) is
    # already sufficient. Avoid rescanning gigabytes when the collector starts
    # later on the same day; normal pruning resumes on the following day.
    manifest_path = settings.COMPACT_HISTORY_PATH.with_suffix(".manifest.json")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if (
            settings.COMPACT_HISTORY_PATH.exists()
            and str(manifest.get("generated_at", ""))[:10] == trading_day.isoformat()
            and all(day < trading_day.isoformat() for day in manifest.get("sessions", {}))
        ):
            marker.write_text(trading_day.isoformat(), encoding="utf-8")
            return {
                "status": "already_compacted",
                "date": trading_day.isoformat(),
                "samples": int(manifest.get("samples", 0)),
            }
    except (OSError, ValueError, TypeError, AttributeError):
        pass

    result = compact_completed_sessions(
        trading_day,
        prune_archives=settings.AUTO_PRUNE_RAW_ARCHIVES,
    )
    if settings.AUTO_UPDATE_REPOSITORY_SAMPLE:
        try:
            sample_result = publish_repository_sample(trading_day)
            result["sample_output"] = sample_result["output"]
            result["sample_updated"] = True
        except Exception as sample_error:
            # Runtime compact history is authoritative. A GitHub export failure
            # must not prevent the live collector from opening its stream.
            result["sample_updated"] = False
            result["sample_error"] = str(sample_error)
    marker.write_text(trading_day.isoformat(), encoding="utf-8")
    return {"status": "completed", **result}


def publish_repository_sample(before_date: date | None = None) -> dict[str, Any]:
    """Create the Git-tracked compact dataset used on a clean clone."""
    cutoff = before_date or datetime.now(settings.APP_TZ).date()
    if not settings.COMPACT_HISTORY_PATH.exists():
        compact_completed_sessions(cutoff, prune_archives=False)
    allowed_symbols = set(data.get_active_universe_symbols(settings.COLLECTION_UNIVERSE))
    events = []
    for event in _iter_jsonl(settings.COMPACT_HISTORY_PATH):
        try:
            symbol = str(event.get("symbol") or "").strip().upper()
            if date.fromisoformat(_event_date(event)) < cutoff and (not allowed_symbols or symbol in allowed_symbols):
                events.append(_compact_event(event))
        except ValueError:
            continue
    events.sort(key=lambda item: (str(item.get("event_time") or ""), item.get("symbol", "")))
    sha256 = _atomic_write_jsonl(settings.SAMPLE_HISTORY_PATH, events)
    _write_manifest(settings.SAMPLE_HISTORY_PATH, events, sha256)
    securities = {
        item["symbol"]: item
        for item in data.get_all_securities(limit=0)
        if item.get("symbol") in allowed_symbols
    }
    universe_payload = {
        "schema_version": SCHEMA_VERSION,
        "universe_code": settings.COLLECTION_UNIVERSE,
        "generated_at": datetime.now(settings.APP_TZ).isoformat(),
        "source": "SSI universe cache",
        "symbols": [
            {
                "symbol": symbol,
                "name_vi": securities.get(symbol, {}).get("symbol_name_vi") or symbol,
                "name_en": securities.get(symbol, {}).get("symbol_name_en") or symbol,
                "board": securities.get(symbol, {}).get("board") or "HOSE",
            }
            for symbol in sorted(allowed_symbols or {event["symbol"] for event in events})
        ],
    }
    settings.SAMPLE_UNIVERSE_PATH.parent.mkdir(parents=True, exist_ok=True)
    universe_tmp = settings.SAMPLE_UNIVERSE_PATH.with_suffix(".json.tmp")
    universe_tmp.write_text(json.dumps(universe_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(universe_tmp, settings.SAMPLE_UNIVERSE_PATH)
    return {
        "output": str(settings.SAMPLE_HISTORY_PATH),
        "samples": len(events),
        "sessions": sorted({_event_date(event) for event in events}),
        "sha256": sha256,
        "removed_archives": [],
        "universe_symbols": len(universe_payload["symbols"]),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Rút gọn lịch sử quote SSI theo phút.")
    parser.add_argument("--publish-sample", action="store_true", help="Tạo data_sample/historical_quotes.jsonl cho GitHub.")
    parser.add_argument("--prune-archives", action="store_true", help="Xóa archive raw chỉ sau khi xác minh đầy đủ.")
    parser.add_argument("--before", help="Chỉ lấy dữ liệu trước ngày YYYY-MM-DD; mặc định hôm nay.")
    args = parser.parse_args()
    cutoff = date.fromisoformat(args.before) if args.before else datetime.now(settings.APP_TZ).date()
    if args.publish_sample:
        result = publish_repository_sample(cutoff)
    else:
        result = compact_completed_sessions(cutoff, prune_archives=args.prune_archives)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
