"""Collection-universe synchronization independent from user portfolios."""
from __future__ import annotations

from datetime import datetime
from typing import Any

import settings
from backend import data


def _is_continuous_session(now: datetime) -> bool:
    if now.weekday() >= 5:
        return False
    minute = now.hour * 60 + now.minute
    return 9 * 60 <= minute < 11 * 60 + 30 or 13 * 60 <= minute < 14 * 60 + 45


def _verified_stock_symbols(symbols: list[str], db_path=None) -> list[str]:
    metadata = {
        str(row["symbol"]).upper(): row
        for row in data.get_all_securities(limit=0, db_path=db_path)
    }
    result = []
    for symbol in sorted({str(s).strip().upper() for s in symbols if str(s).strip()}):
        row = metadata.get(symbol)
        if row and row.get("stock_type") == "Stock" and row.get("board") == "HOSE":
            result.append(symbol)
    return result


def sync_collection_universe(
    client,
    universe_code: str | None = None,
    *,
    db_path=None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Sync VN30 membership, falling back to the last valid cached universe."""
    code = str(universe_code or settings.COLLECTION_UNIVERSE).strip().upper()
    current = data.get_active_universe_symbols(code, db_path)
    now = now or datetime.now(settings.APP_TZ)
    try:
        received = client.get_index_components(code, as_of=now.date().isoformat(), expected_count=30)
        verified = _verified_stock_symbols(received, db_path)
        if len(verified) != 30:
            raise ValueError(
                f"{code} contains {len(verified)} verified HOSE stocks; expected 30"
            )
        changed = set(current) != set(verified)
        if current and changed and _is_continuous_session(now):
            data.record_universe_sync(
                code, verified, status="deferred", source="SSI FastConnect V3",
                error_redacted="Membership change deferred until outside continuous session",
                rate_limit=client.last_rate_limit, db_path=db_path,
            )
            return {"status": "deferred", "symbols": current, "candidate_symbols": verified,
                    "changed": True, "source": "cache"}
        data.record_universe_sync(
            code, verified, status="success", source="SSI FastConnect V3",
            rate_limit=client.last_rate_limit, db_path=db_path,
        )
        return {"status": "success", "symbols": verified, "changed": changed,
                "source": "SSI FastConnect V3"}
    except Exception as exc:
        clean_error = str(exc)
        if hasattr(client, "_all_secrets"):
            from API.ssi import sanitize_message
            clean_error = sanitize_message(clean_error, client._all_secrets())
        data.record_universe_sync(
            code, [], status="error", source="SSI FastConnect V3",
            error_redacted=clean_error, rate_limit=getattr(client, "last_rate_limit", {}),
            db_path=db_path,
        )
        cached = data.get_active_universe_symbols(code, db_path)
        if cached:
            valid_sync = data.get_latest_successful_universe_sync(code, db_path)
            latest_success = valid_sync.get("synced_at") if valid_sync else None
            parsed = data.parse_iso_time(latest_success)
            age_seconds = max(0.0, (now - parsed).total_seconds()) if parsed else None
            return {"status": "cached", "symbols": cached, "changed": False,
                    "source": "cache", "cache_synced_at": latest_success,
                    "cache_age_seconds": age_seconds,
                    "error": clean_error}
        return {"status": "error", "symbols": [], "changed": False,
                "source": "none", "error": clean_error}
