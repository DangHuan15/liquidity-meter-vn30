"""Database and data persistence layer for Portfolio Sentinel.

Handles SQLite connection, schema initialization, snapshot building,
and JSONL raw market event streaming / replay storage.
"""
from __future__ import annotations

import json
import math
import shutil
import sqlite3
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any
import pandas as pd

import settings

DATETIME_FORMAT = "%Y-%m-%dT%H:%M:%S%z"


def get_current_iso_time() -> str:
    """Return current aware timestamp in Asia/Ho_Chi_Minh timezone."""
    now = datetime.now(settings.APP_TZ)
    s = now.strftime("%Y-%m-%dT%H:%M:%S%z")
    if len(s) >= 5 and (s[-5] in ("+", "-")) and s[-3] != ":":
        s = s[:-2] + ":" + s[-2:]
    return s


def parse_iso_time(time_str: str | None) -> datetime | None:
    """Safely parse ISO datetime string into aware datetime."""
    if not time_str:
        return None
    try:
        dt = datetime.fromisoformat(time_str)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=settings.APP_TZ)
        return dt.astimezone(settings.APP_TZ)
    except Exception:
        return None


def get_connection(db_path: Path | str | None = None) -> sqlite3.Connection:
    """Open SQLite connection with WAL mode and busy timeout."""
    path = str(db_path or settings.DB_PATH)
    conn = sqlite3.connect(path, timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db(db_path: Path | str | None = None) -> None:
    """Initialize SQLite database tables if not exist."""
    target_path = Path(db_path or settings.DB_PATH).resolve()
    operational_path = (Path(settings.BACKEND_DATA_DIR) / "sentinel.db").resolve()
    conn = get_connection(db_path)
    try:
        with conn:
            conn.execute("""
            CREATE TABLE IF NOT EXISTS datasets (
                dataset_id TEXT PRIMARY KEY,
                source_kind TEXT NOT NULL,
                metadata_json TEXT,
                created_at TEXT NOT NULL
            );
            """)

            conn.execute("""
            CREATE TABLE IF NOT EXISTS portfolios (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                cash_vnd REAL NOT NULL DEFAULT 0.0,
                positions_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            """)

            conn.execute("""
            CREATE TABLE IF NOT EXISTS daily_bars (
                dataset_id TEXT NOT NULL,
                symbol TEXT NOT NULL,
                trading_date TEXT NOT NULL,
                open REAL,
                high REAL,
                low REAL,
                close REAL,
                volume REAL,
                adjustment_status TEXT DEFAULT 'unadjusted',
                PRIMARY KEY (dataset_id, symbol, trading_date)
            );
            """)

            conn.execute("""
            CREATE TABLE IF NOT EXISTS latest_market (
                dataset_id TEXT NOT NULL,
                symbol TEXT NOT NULL,
                kind TEXT NOT NULL,
                event_time TEXT,
                received_at TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                PRIMARY KEY (dataset_id, symbol, kind)
            );
            """)

            conn.execute("""
            CREATE TABLE IF NOT EXISTS collector_status (
                dataset_id TEXT PRIMARY KEY,
                status TEXT NOT NULL,
                heartbeat_at TEXT NOT NULL,
                last_event_at TEXT,
                error_redacted TEXT
            );
            """)

            conn.execute("""
            CREATE TABLE IF NOT EXISTS securities (
                symbol TEXT PRIMARY KEY,
                symbol_name_vi TEXT,
                symbol_name_en TEXT,
                board TEXT NOT NULL,
                stock_type TEXT,
                lot_size INTEGER DEFAULT 100,
                icb_code TEXT,
                icb_name TEXT,
                updated_at TEXT NOT NULL
            );
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_securities_board ON securities(board);")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_securities_type ON securities(stock_type);")

            conn.execute("""
            CREATE TABLE IF NOT EXISTS universe_syncs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                universe_code TEXT NOT NULL,
                synced_at TEXT NOT NULL,
                source TEXT NOT NULL,
                status TEXT NOT NULL,
                member_count INTEGER NOT NULL DEFAULT 0,
                symbols_json TEXT NOT NULL DEFAULT '[]',
                error_redacted TEXT,
                rate_limit TEXT,
                rate_remaining TEXT,
                rate_reset TEXT
            );
            """)
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_universe_syncs_code_time "
                "ON universe_syncs(universe_code, synced_at DESC);"
            )
            conn.execute("""
            CREATE TABLE IF NOT EXISTS universe_members (
                universe_code TEXT NOT NULL,
                symbol TEXT NOT NULL,
                first_seen_at TEXT NOT NULL,
                last_seen_at TEXT NOT NULL,
                active INTEGER NOT NULL DEFAULT 1,
                source TEXT NOT NULL,
                PRIMARY KEY (universe_code, symbol)
            );
            """)
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_universe_members_active "
                "ON universe_members(universe_code, active, symbol);"
            )

            # A clean Git clone has no SSI cache yet. Seed only public VN30
            # metadata from the repository sample so historical charts are
            # immediately navigable. A real SSI sync later upserts these rows.
            cur = conn.execute(
                "SELECT COUNT(*) FROM universe_members WHERE universe_code = ? AND active = 1",
                (settings.COLLECTION_UNIVERSE,),
            )
            if target_path == operational_path and cur.fetchone()[0] == 0 and settings.SAMPLE_UNIVERSE_PATH.exists():
                try:
                    sample = json.loads(settings.SAMPLE_UNIVERSE_PATH.read_text(encoding="utf-8"))
                    items = sample.get("symbols", []) if sample.get("universe_code") == settings.COLLECTION_UNIVERSE else []
                    now_str = get_current_iso_time()
                    symbols = []
                    for item in items:
                        symbol = str(item.get("symbol", "")).strip().upper()
                        if not symbol or not symbol.isalnum():
                            continue
                        symbols.append(symbol)
                        conn.execute(
                            """
                            INSERT OR IGNORE INTO securities
                            (symbol, symbol_name_vi, symbol_name_en, board, stock_type, lot_size, icb_code, icb_name, updated_at)
                            VALUES (?, ?, ?, ?, 'Stock', 100, '', '', ?)
                            """,
                            (symbol, item.get("name_vi") or symbol, item.get("name_en") or symbol,
                             str(item.get("board") or "HOSE").upper(), now_str),
                        )
                        conn.execute(
                            """
                            INSERT OR REPLACE INTO universe_members
                            (universe_code, symbol, first_seen_at, last_seen_at, active, source)
                            VALUES (?, ?, ?, ?, 1, 'repository_sample')
                            """,
                            (settings.COLLECTION_UNIVERSE, symbol, now_str, now_str),
                        )
                    if symbols:
                        conn.execute(
                            """
                            INSERT INTO universe_syncs
                            (universe_code, synced_at, source, status, member_count, symbols_json, error_redacted)
                            VALUES (?, ?, 'repository_sample', 'sample', ?, ?, NULL)
                            """,
                            (settings.COLLECTION_UNIVERSE, now_str, len(symbols), json.dumps(symbols)),
                        )
                except (OSError, ValueError, TypeError, AttributeError):
                    # The app remains usable and the collector can still fetch
                    # the authoritative universe when credentials are present.
                    pass
    finally:
        conn.close()


def save_securities(items: list[dict[str, Any]], db_path: Path | str | None = None) -> int:
    """Save or update securities metadata in SQLite."""
    if not items:
        return 0
    conn = get_connection(db_path)
    now_str = get_current_iso_time()
    count = 0
    try:
        with conn:
            for it in items:
                sym = str(it.get("symbol", "")).strip().upper()
                if not sym:
                    continue
                conn.execute(
                    """
                    INSERT INTO securities (symbol, symbol_name_vi, symbol_name_en, board, stock_type, lot_size, icb_code, icb_name, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(symbol) DO UPDATE SET
                        symbol_name_vi = excluded.symbol_name_vi,
                        symbol_name_en = excluded.symbol_name_en,
                        board = excluded.board,
                        stock_type = excluded.stock_type,
                        lot_size = excluded.lot_size,
                        icb_code = excluded.icb_code,
                        icb_name = excluded.icb_name,
                        updated_at = excluded.updated_at;
                    """,
                    (
                        sym,
                        it.get("symbol_name_vi") or it.get("symbolNameVi", ""),
                        it.get("symbol_name_en") or it.get("symbolNameEn", ""),
                        str(it.get("board", "HOSE")).strip().upper(),
                        it.get("stock_type") or it.get("stockType", "Stock"),
                        int(it.get("lot_size") or it.get("lotSize") or 100),
                        it.get("icb_code") or it.get("icbCode", ""),
                        it.get("icb_name") or it.get("icbName", ""),
                        it.get("updated_at") or now_str,
                    ),
                )
                count += 1
        return count
    finally:
        conn.close()


def get_securities_count(db_path: Path | str | None = None) -> dict[str, Any]:
    """Return count of securities overall, by board, and by stock type."""
    conn = get_connection(db_path)
    try:
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM securities")
        total = cur.fetchone()[0]
        cur.execute("SELECT board, COUNT(*) FROM securities GROUP BY board")
        by_board = dict(cur.fetchall())
        cur.execute("SELECT stock_type, COUNT(*) FROM securities GROUP BY stock_type")
        by_type = dict(cur.fetchall())
        return {"total": total, "by_board": by_board, "by_type": by_type}
    finally:
        conn.close()


def get_all_securities(
    board: str | None = None,
    stock_type: str | None = None,
    search: str | None = None,
    limit: int = 1000,
    db_path: Path | str | None = None,
) -> list[dict[str, Any]]:
    """Query securities with optional board, stock_type, and search filters."""
    conn = get_connection(db_path)
    try:
        cur = conn.cursor()
        query = "SELECT symbol, symbol_name_vi, symbol_name_en, board, stock_type, lot_size, icb_code, icb_name, updated_at FROM securities WHERE 1=1"
        params: list[Any] = []
        if board and board.upper() != "ALL":
            query += " AND board = ?"
            params.append(board.upper())
        if stock_type and stock_type.upper() != "ALL":
            query += " AND stock_type = ?"
            params.append(stock_type)
        if search and search.strip():
            s = f"%{search.strip().upper()}%"
            query += " AND (symbol LIKE ? OR UPPER(symbol_name_vi) LIKE ? OR UPPER(symbol_name_en) LIKE ? OR UPPER(icb_name) LIKE ?)"
            params.extend([s, s, s, s])
        query += " ORDER BY symbol ASC"
        if limit and limit > 0:
            query += " LIMIT ?"
            params.append(limit)
        cur.execute(query, tuple(params))
        return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def get_security_info(symbol: str, db_path: Path | str | None = None) -> dict[str, Any] | None:
    """Get metadata for a single security symbol."""
    conn = get_connection(db_path)
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT symbol, symbol_name_vi, symbol_name_en, board, stock_type, lot_size, icb_code, icb_name, updated_at FROM securities WHERE symbol = ?",
            (symbol.strip().upper(),),
        )
        row = cur.fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def get_all_symbols(board: str | None = None, stock_type: str | None = None, db_path: Path | str | None = None) -> list[str]:
    """Get list of symbols from securities table."""
    conn = get_connection(db_path)
    try:
        cur = conn.cursor()
        query = "SELECT symbol FROM securities WHERE 1=1"
        params: list[Any] = []
        if board and board.upper() != "ALL":
            query += " AND board = ?"
            params.append(board.upper())
        if stock_type and stock_type.upper() != "ALL":
            query += " AND stock_type = ?"
            params.append(stock_type)
        query += " ORDER BY symbol ASC"
        cur.execute(query, tuple(params))
        return [r[0] for r in cur.fetchall()]
    finally:
        conn.close()


def save_portfolio(portfolio: dict[str, Any], db_path: Path | str | None = None) -> None:
    """Save or update portfolio in SQLite."""
    conn = get_connection(db_path)
    p_id = str(portfolio["id"]).strip()
    name = str(portfolio.get("name", "Danh mục")).strip()
    cash = float(portfolio.get("cash_vnd", 0.0))
    positions = portfolio.get("positions", [])
    updated_at = portfolio.get("updated_at") or get_current_iso_time()

    try:
        with conn:
            conn.execute(
                """
                INSERT INTO portfolios (id, name, cash_vnd, positions_json, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name = excluded.name,
                    cash_vnd = excluded.cash_vnd,
                    positions_json = excluded.positions_json,
                    updated_at = excluded.updated_at;
                """,
                (p_id, name, cash, json.dumps(positions, ensure_ascii=False), updated_at),
            )
    finally:
        conn.close()


def get_portfolio(p_id: str, db_path: Path | str | None = None) -> dict[str, Any] | None:
    """Retrieve portfolio by ID."""
    conn = get_connection(db_path)
    try:
        cur = conn.cursor()
        cur.execute("SELECT id, name, cash_vnd, positions_json, updated_at FROM portfolios WHERE id = ?", (p_id,))
        row = cur.fetchone()
        if not row:
            return None
        return {
            "id": row["id"],
            "name": row["name"],
            "cash_vnd": float(row["cash_vnd"]),
            "positions": json.loads(row["positions_json"]),
            "updated_at": row["updated_at"],
        }
    finally:
        conn.close()


def list_portfolios(db_path: Path | str | None = None) -> list[dict[str, Any]]:
    """List all saved portfolios."""
    conn = get_connection(db_path)
    try:
        cur = conn.cursor()
        cur.execute("SELECT id, name, cash_vnd, positions_json, updated_at FROM portfolios ORDER BY updated_at DESC")
        results = []
        for row in cur.fetchall():
            results.append({
                "id": row["id"],
                "name": row["name"],
                "cash_vnd": float(row["cash_vnd"]),
                "positions": json.loads(row["positions_json"]),
                "updated_at": row["updated_at"],
            })
        return results
    finally:
        conn.close()


def delete_portfolio(p_id: str, db_path: Path | str | None = None) -> bool:
    """Delete portfolio by ID."""
    conn = get_connection(db_path)
    try:
        with conn:
            cur = conn.cursor()
            cur.execute("DELETE FROM portfolios WHERE id = ?", (p_id,))
            return cur.rowcount > 0
    finally:
        conn.close()


def save_daily_bars(bars: list[dict[str, Any]], dataset_id: str, db_path: Path | str | None = None) -> int:
    """Batch insert or replace daily historical bars.

    Preserves missing volume as NULL/None instead of coercing to 0.0.
    """
    if not bars:
        return 0
    conn = get_connection(db_path)
    try:
        with conn:
            cur = conn.cursor()
            rows = []
            for b in bars:
                vol = b.get("volume")
                vol_val = None
                if vol is not None and not (isinstance(vol, float) and math.isnan(vol)):
                    vol_val = float(vol)

                rows.append((
                    dataset_id,
                    str(b["symbol"]).upper().strip(),
                    str(b["trading_date"]).strip(),
                    float(b["open"]) if b.get("open") is not None and not math.isnan(float(b["open"])) else None,
                    float(b["high"]) if b.get("high") is not None and not math.isnan(float(b["high"])) else None,
                    float(b["low"]) if b.get("low") is not None and not math.isnan(float(b["low"])) else None,
                    float(b["close"]) if b.get("close") is not None and not math.isnan(float(b["close"])) else None,
                    vol_val,
                    str(b.get("adjustment_status", "unadjusted")),
                ))

            cur.executemany(
                """
                INSERT OR REPLACE INTO daily_bars
                (dataset_id, symbol, trading_date, open, high, low, close, volume, adjustment_status)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                rows,
            )
            return len(rows)
    finally:
        conn.close()


def get_daily_bars(
    symbol: str | None = None,
    dataset_id: str = "demo_v1",
    start_date: str | None = None,
    end_date: str | None = None,
    db_path: Path | str | None = None,
) -> pd.DataFrame:
    """Query daily bars as a DataFrame."""
    conn = get_connection(db_path)
    try:
        query = "SELECT dataset_id, symbol, trading_date, open, high, low, close, volume, adjustment_status FROM daily_bars WHERE dataset_id = ?"
        params: list[Any] = [dataset_id]

        if symbol:
            query += " AND symbol = ?"
            params.append(symbol.upper().strip())
        if start_date:
            query += " AND trading_date >= ?"
            params.append(start_date)
        if end_date:
            query += " AND trading_date <= ?"
            params.append(end_date)

        query += " ORDER BY symbol ASC, trading_date ASC"
        df = pd.read_sql_query(query, conn, params=params)
        return df
    finally:
        conn.close()


def save_latest_market_event(
    dataset_id: str,
    symbol: str,
    kind: str,
    payload: dict[str, Any],
    event_time: str | None,
    received_at: str,
    db_path: Path | str | None = None,
    sequence: int | None = None,
) -> bool:
    """Upsert latest market event (quote/trade/price) only if not older than existing record.

    Returns True if updated, False if skipped due to late arrival.
    """
    conn = get_connection(db_path)
    sym = symbol.upper().strip()
    try:
        with conn:
            cur = conn.cursor()
            cur.execute(
                "SELECT event_time, payload_json FROM latest_market WHERE dataset_id = ? AND symbol = ? AND kind = ?",
                (dataset_id, sym, kind),
            )
            existing = cur.fetchone()

            if existing and existing["event_time"] and event_time:
                existing_dt = parse_iso_time(existing["event_time"])
                new_dt = parse_iso_time(event_time)

                if existing_dt and new_dt:
                    if new_dt < existing_dt:
                        # Event is older than existing record, do not overwrite latest_market
                        return False
                    elif new_dt == existing_dt and sequence is not None:
                        # Compare sequence if timestamps are identical
                        try:
                            old_payload = json.loads(existing["payload_json"])
                            old_seq = old_payload.get("sequence", 0)
                            if sequence < old_seq:
                                return False
                        except Exception:
                            pass

            conn.execute(
                """
                INSERT OR REPLACE INTO latest_market
                (dataset_id, symbol, kind, event_time, received_at, payload_json)
                VALUES (?, ?, ?, ?, ?, ?);
                """,
                (
                    dataset_id,
                    sym,
                    kind,
                    event_time,
                    received_at,
                    json.dumps({**payload, **({"sequence": sequence} if sequence is not None else {})}, ensure_ascii=False),
                ),
            )
            return True
    finally:
        conn.close()


def build_snapshot_from_db(
    dataset_id: str,
    stale_threshold_seconds: int = 180,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Assemble market snapshot dict from latest_market and fallback daily_bars close.

    Rules:
    - Never mix datasets: demo_v1 is purely simulation; ssi_live is purely SSI.
    - Accurately identifies stale quotes based on event timestamp vs current time.
    - EOD fallback strictly ignores future dates or incomplete trading sessions.
    """
    conn = get_connection(db_path)
    now_dt = datetime.now(settings.APP_TZ)
    as_of = get_current_iso_time()
    as_of_date = as_of[:10]

    prices: dict[str, Any] = {}
    quotes: dict[str, Any] = {}

    try:
        cur = conn.cursor()
        # 1. Fetch latest_market entries
        cur.execute(
            "SELECT symbol, kind, event_time, received_at, payload_json FROM latest_market WHERE dataset_id = ?",
            (dataset_id,),
        )
        for row in cur.fetchall():
            sym = row["symbol"]
            kind = row["kind"]
            ev_time_str = row["event_time"]
            payload = json.loads(row["payload_json"])

            # Check staleness based on event_time
            ev_dt = parse_iso_time(ev_time_str)
            is_stale = ev_dt is None
            if ev_dt:
                age_sec = (now_dt - ev_dt).total_seconds()
                if age_sec > stale_threshold_seconds or age_sec < -30:
                    is_stale = True

            session = payload.get("session", "continuous")
            if session in ("ato", "atc", "closed"):
                is_stale = True

            if kind in ("price", "trade"):
                px = payload.get("price_vnd") or payload.get("price")
                if px is not None:
                    prices[sym] = {
                        "price_vnd": float(px),
                        "event_time": ev_time_str,
                        "price_type": payload.get("price_type", "last"),
                        "is_stale": is_stale,
                    }
            elif kind == "quote":
                quotes[sym] = {
                    "bids": payload.get("bids", []),
                    "asks": payload.get("asks", []),
                    "event_time": ev_time_str,
                    "session": session,
                    "is_stale": is_stale,
                }

        # 2. EOD Fallback: strictly completed sessions prior to current trading day
        # (or <= as_of_date only if current time is past 15:00 on that day)
        cutoff_date = as_of_date
        if now_dt.hour < 15:
            # Current session has not completed, fallback must be strictly before today
            yesterday_dt = now_dt - timedelta(days=1)
            cutoff_date = yesterday_dt.strftime("%Y-%m-%d")

        cur.execute(
            """
            SELECT symbol, trading_date, close FROM daily_bars
            WHERE dataset_id = ? AND close IS NOT NULL AND trading_date <= ?
            ORDER BY symbol ASC, trading_date DESC
            """,
            (dataset_id, cutoff_date),
        )
        for row in cur.fetchall():
            sym = row["symbol"]
            if sym not in prices:
                prices[sym] = {
                    "price_vnd": float(row["close"]),
                    "event_time": f"{row['trading_date']}T15:00:00+07:00",
                    "price_type": "close_previous",
                    "is_stale": True,
                }

        source = "ssi" if "ssi" in dataset_id.lower() else "demo"

        return {
            "dataset_id": dataset_id,
            "source": source,
            "as_of": as_of,
            "prices": prices,
            "quotes": quotes,
        }
    finally:
        conn.close()


def append_stream_event(event: dict[str, Any], jsonl_path: Path | str | None = None) -> None:
    """Append a raw market event to the stream JSONL file.

    Raw events are always preserved for audit trail.
    """
    path = Path(jsonl_path or settings.STREAM_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    event_date = str(event.get("received_at") or event.get("event_time") or get_current_iso_time())[:10]
    marker = path.with_suffix(path.suffix + ".date")
    # Keep an overridden/test stream and its archives on the same volume.
    # In production this still resolves to backend/data/archive.
    archive_dir = path.parent / "archive"
    previous_date = marker.read_text(encoding="utf-8").strip() if marker.exists() else ""
    if previous_date and previous_date != event_date and path.exists() and path.stat().st_size:
        archive_dir.mkdir(parents=True, exist_ok=True)
        archived = archive_dir / f"{path.stem}-{previous_date}{path.suffix}"
        if archived.exists():
            archived = archive_dir / f"{path.stem}-{previous_date}-{datetime.now(settings.APP_TZ):%H%M%S}{path.suffix}"
        try:
            path.replace(archived)
        except PermissionError:
            # Windows refuses to rename a JSONL file while Streamlit or an
            # audit tool is reading it. Preserve a complete copy of the old
            # session, then start a fresh active file. If truncation is also
            # denied, keep the mixed file rather than interrupt WebSocket;
            # history compaction groups by event date and de-duplicates it.
            shutil.copy2(path, archived)
            try:
                path.write_text("", encoding="utf-8")
            except PermissionError:
                pass
    if previous_date != event_date:
        marker.write_text(event_date, encoding="utf-8")
    line = json.dumps(event, ensure_ascii=False) + "\n"
    with open(path, "a", encoding="utf-8") as f:
        f.write(line)


def read_stream_events(
    jsonl_path: Path | str | None = None,
    dataset_id: str | None = None,
    cutoff_time: str | None = None,
) -> list[dict[str, Any]]:
    """Read events from JSONL up to received_at <= cutoff_time (strictly point-in-time)."""
    path = Path(jsonl_path or settings.STREAM_PATH)
    paths: list[Path] = []
    if jsonl_path is None:
        archive_dir = path.parent / "archive"
        if archive_dir.exists():
            paths.extend(sorted(archive_dir.glob(f"{path.stem}-*{path.suffix}")))
    if path.exists():
        paths.append(path)
    if not paths:
        return []

    events = []
    for candidate in paths:
        with open(candidate, "r", encoding="utf-8") as f:
            for line in f:
                line_str = line.strip()
                if not line_str:
                    continue
                try:
                    ev = json.loads(line_str)
                except Exception:
                    continue
                if dataset_id and ev.get("dataset_id") != dataset_id:
                    continue
                if cutoff_time and ev.get("received_at", "") > cutoff_time:
                    continue
                events.append(ev)

    events.sort(key=lambda x: (x.get("received_at", ""), x.get("sequence", 0)))
    return events


def update_collector_status(
    dataset_id: str,
    status: str,
    error_redacted: str | None = None,
    last_event_at: str | None = None,
    db_path: Path | str | None = None,
) -> None:
    """Update collector heartbeat and health in SQLite."""
    conn = get_connection(db_path)
    now_str = get_current_iso_time()
    try:
        with conn:
            conn.execute(
                """
                INSERT INTO collector_status (dataset_id, status, heartbeat_at, last_event_at, error_redacted)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(dataset_id) DO UPDATE SET
                    status = excluded.status,
                    heartbeat_at = excluded.heartbeat_at,
                    last_event_at = coalesce(excluded.last_event_at, collector_status.last_event_at),
                    error_redacted = excluded.error_redacted;
                """,
                (dataset_id, status, now_str, last_event_at, error_redacted),
            )
    finally:
        conn.close()


def get_collector_status(dataset_id: str, db_path: Path | str | None = None) -> dict[str, Any] | None:
    """Retrieve collector heartbeat and status."""
    conn = get_connection(db_path)
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT dataset_id, status, heartbeat_at, last_event_at, error_redacted FROM collector_status WHERE dataset_id = ?",
            (dataset_id,),
        )
        row = cur.fetchone()
        if not row:
            return None
        return dict(row)
    finally:
        conn.close()


def record_universe_sync(
    universe_code: str,
    symbols: list[str] | None,
    *,
    status: str,
    source: str = "SSI FastConnect V3",
    error_redacted: str | None = None,
    rate_limit: dict[str, str | None] | None = None,
    db_path: Path | str | None = None,
) -> int:
    """Append a universe sync audit record and update active membership on success."""
    code = str(universe_code).strip().upper()
    clean_symbols = sorted({str(s).strip().upper() for s in (symbols or []) if str(s).strip()})
    now = get_current_iso_time()
    rates = rate_limit or {}
    conn = get_connection(db_path)
    try:
        with conn:
            cur = conn.execute(
                """
                INSERT INTO universe_syncs
                (universe_code, synced_at, source, status, member_count, symbols_json,
                 error_redacted, rate_limit, rate_remaining, rate_reset)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (code, now, source, status, len(clean_symbols), json.dumps(clean_symbols),
                 error_redacted, rates.get("limit"), rates.get("remaining"), rates.get("reset")),
            )
            if status == "success" and clean_symbols:
                conn.execute(
                    "UPDATE universe_members SET active = 0 WHERE universe_code = ?",
                    (code,),
                )
                for symbol in clean_symbols:
                    conn.execute(
                        """
                        INSERT INTO universe_members
                        (universe_code, symbol, first_seen_at, last_seen_at, active, source)
                        VALUES (?, ?, ?, ?, 1, ?)
                        ON CONFLICT(universe_code, symbol) DO UPDATE SET
                            last_seen_at = excluded.last_seen_at,
                            active = 1,
                            source = excluded.source
                        """,
                        (code, symbol, now, now, source),
                    )
            return int(cur.lastrowid)
    finally:
        conn.close()


def get_active_universe_symbols(
    universe_code: str = "VN30", db_path: Path | str | None = None
) -> list[str]:
    conn = get_connection(db_path)
    try:
        rows = conn.execute(
            "SELECT symbol FROM universe_members WHERE universe_code = ? AND active = 1 ORDER BY symbol",
            (str(universe_code).strip().upper(),),
        ).fetchall()
        return [str(row[0]) for row in rows]
    finally:
        conn.close()


def get_latest_universe_sync(
    universe_code: str = "VN30", db_path: Path | str | None = None
) -> dict[str, Any] | None:
    conn = get_connection(db_path)
    try:
        row = conn.execute(
            """
            SELECT id, universe_code, synced_at, source, status, member_count, symbols_json,
                   error_redacted, rate_limit, rate_remaining, rate_reset
            FROM universe_syncs WHERE universe_code = ? ORDER BY id DESC LIMIT 1
            """,
            (str(universe_code).strip().upper(),),
        ).fetchone()
        if not row:
            return None
        result = dict(row)
        result["symbols"] = json.loads(result.pop("symbols_json") or "[]")
        return result
    finally:
        conn.close()


def get_latest_successful_universe_sync(
    universe_code: str = "VN30", db_path: Path | str | None = None
) -> dict[str, Any] | None:
    """Return the last valid membership snapshot, not merely the last attempt."""
    conn = get_connection(db_path)
    try:
        row = conn.execute(
            """
            SELECT id, universe_code, synced_at, source, status, member_count, symbols_json,
                   error_redacted, rate_limit, rate_remaining, rate_reset
            FROM universe_syncs
            WHERE universe_code = ? AND status = 'success'
            ORDER BY id DESC LIMIT 1
            """,
            (str(universe_code).strip().upper(),),
        ).fetchone()
        if not row:
            return None
        result = dict(row)
        result["symbols"] = json.loads(result.pop("symbols_json") or "[]")
        return result
    finally:
        conn.close()


def get_universe_members(
    universe_code: str = "VN30", *, include_inactive: bool = False,
    db_path: Path | str | None = None,
) -> list[dict[str, Any]]:
    conn = get_connection(db_path)
    try:
        query = (
            "SELECT universe_code, symbol, first_seen_at, last_seen_at, active, source "
            "FROM universe_members WHERE universe_code = ?"
        )
        params: list[Any] = [str(universe_code).strip().upper()]
        if not include_inactive:
            query += " AND active = 1"
        query += " ORDER BY symbol"
        return [dict(row) for row in conn.execute(query, params).fetchall()]
    finally:
        conn.close()


def get_dataset_statistics(dataset_id: str, db_path: Path | str | None = None) -> dict[str, Any]:
    """Retrieve statistics for a specific dataset (bars count, distinct dates, gap detection)."""
    conn = get_connection(db_path)
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT COUNT(*), COUNT(DISTINCT symbol), COUNT(DISTINCT trading_date), MIN(trading_date), MAX(trading_date) FROM daily_bars WHERE dataset_id = ?",
            (dataset_id,),
        )
        row = cur.fetchone()

        total_bars = row[0] if row else 0
        symbols_count = row[1] if row else 0
        distinct_dates = row[2] if row else 0
        min_date = row[3] if row else None
        max_date = row[4] if row else None

        # Check gap between consecutive trading dates (> 4 calendar days indicates weekend + gap)
        cur.execute(
            "SELECT DISTINCT trading_date FROM daily_bars WHERE dataset_id = ? ORDER BY trading_date ASC",
            (dataset_id,),
        )
        date_rows = [r[0] for r in cur.fetchall()]
        gaps = []
        for i in range(1, len(date_rows)):
            try:
                d1 = datetime.fromisoformat(date_rows[i - 1])
                d2 = datetime.fromisoformat(date_rows[i])
                diff_days = (d2 - d1).days
                if diff_days > 4:  # gap larger than regular weekend
                    gaps.append(f"{date_rows[i-1]} -> {date_rows[i]} ({diff_days} ngày)")
            except Exception:
                pass

        return {
            "dataset_id": dataset_id,
            "total_bars": total_bars,
            "symbols_count": symbols_count,
            "distinct_dates_count": distinct_dates,
            "start_date": min_date,
            "end_date": max_date,
            "gaps_count": len(gaps),
            "gaps": gaps,
        }
    finally:
        conn.close()
