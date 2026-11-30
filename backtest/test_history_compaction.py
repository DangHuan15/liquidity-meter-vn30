import json
from datetime import date
from pathlib import Path

import settings
from backend import history


def _quote(day: str, minute: str, symbol: str = "FPT", bid: float = 100.0):
    timestamp = f"{day}T{minute}:10+07:00"
    return {
        "dataset_id": "ssi_live",
        "source": "ssi",
        "kind": "quote",
        "symbol": symbol,
        "sequence": 1,
        "event_time": timestamp,
        "received_at": timestamp,
        "payload": {
            "bids": [[bid, 1000]],
            "asks": [[bid + 1, 1200]],
            "session": "continuous",
        },
        "raw": {"must_not_be_published": True},
    }


def _write(path: Path, events):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(event) + "\n" for event in events), encoding="utf-8")


def _paths(monkeypatch, root: Path):
    runtime = root / "runtime"
    sample = root / "data_sample" / "historical_quotes.jsonl"
    monkeypatch.setattr(settings, "BACKEND_DATA_DIR", runtime)
    monkeypatch.setattr(settings, "STREAM_PATH", runtime / "stream.jsonl")
    monkeypatch.setattr(settings, "STREAM_ARCHIVE_DIR", runtime / "archive")
    monkeypatch.setattr(settings, "COMPACT_HISTORY_PATH", runtime / "ui_quote_history.jsonl")
    monkeypatch.setattr(settings, "SAMPLE_HISTORY_PATH", sample)
    monkeypatch.setattr(settings, "RAW_ARCHIVE_RETENTION_SESSIONS", 0)
    return runtime, sample


def test_compacts_latest_quote_per_symbol_minute_without_raw(monkeypatch, tmp_path):
    runtime, _ = _paths(monkeypatch, tmp_path)
    archive = runtime / "archive" / "stream-2026-11-30.jsonl"
    first = _quote("2026-11-30", "09:15", bid=100)
    latest = _quote("2026-11-30", "09:15", bid=101)
    latest["event_time"] = "2026-11-30T09:15:59+07:00"
    next_minute = _quote("2026-11-30", "09:16", bid=102)
    _write(archive, [first, latest, next_minute])

    result = history.compact_completed_sessions(date(2026, 12, 1))

    rows = list(history._iter_jsonl(Path(result["output"])))
    assert result["samples"] == 2
    assert rows[0]["payload"]["bids"][0][0] == 101
    assert all("raw" not in row for row in rows)
    assert archive.exists()


def test_prunes_only_validated_completed_archive(monkeypatch, tmp_path):
    runtime, _ = _paths(monkeypatch, tmp_path)
    completed = runtime / "archive" / "stream-2026-11-30.jsonl"
    current = runtime / "stream.jsonl"
    _write(completed, [_quote("2026-11-30", "14:00")])
    _write(current, [_quote("2026-12-01", "09:15")])

    result = history.compact_completed_sessions(
        date(2026, 12, 1), prune_archives=True, raw_retention_sessions=0
    )

    assert not completed.exists()
    assert current.exists()
    assert str(completed) in result["removed_archives"]


def test_repository_sample_is_reusable_input(monkeypatch, tmp_path):
    runtime, sample = _paths(monkeypatch, tmp_path)
    _write(runtime / "archive" / "stream-2026-11-29.jsonl", [_quote("2026-11-29", "10:00")])
    history.publish_repository_sample(date(2026, 12, 1))
    assert sample.exists()

    # A clean runtime can rebuild compact history from the Git-tracked sample.
    for path in (runtime / "archive").glob("*.jsonl"):
        path.unlink()
    result = history.compact_completed_sessions(date(2026, 12, 1))
    assert result["samples"] == 1
    assert result["sessions"] == ["2026-11-29"]
