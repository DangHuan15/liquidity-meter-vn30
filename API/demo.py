"""Demo data generator with deterministic seed.

Generates 10 simulated symbols (DEMO_A to DEMO_J), >= 60 simulated daily bars,
realistic order books (including normal, wide spread, one-sided, and stale),
and two default sample portfolios (Balanced and Concentrated).
"""
from __future__ import annotations

import random
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
import settings
from backend import data

DEMO_DATASET_ID = "demo_v1"

DEMO_SYMBOLS = [
    "DEMO_A",
    "DEMO_B",
    "DEMO_C",
    "DEMO_D",
    "DEMO_E",
    "DEMO_F",
    "DEMO_G",
    "DEMO_H",
    "DEMO_I",
    "DEMO_J",
]

# Base price level per symbol
BASE_PRICES = {
    "DEMO_A": 50000.0,
    "DEMO_B": 25000.0,
    "DEMO_C": 35000.0,
    "DEMO_D": 18000.0,
    "DEMO_E": 82000.0,
    "DEMO_F": 45000.0,
    "DEMO_G": 12500.0,
    "DEMO_H": 64000.0,
    "DEMO_I": 95000.0,
    "DEMO_J": 30000.0,
}

BASE_VOLUMES = {
    "DEMO_A": 150000.0,
    "DEMO_B": 300000.0,
    "DEMO_C": 80000.0,
    "DEMO_D": 500000.0,
    "DEMO_E": 45000.0,
    "DEMO_F": 120000.0,
    "DEMO_G": 600000.0,
    "DEMO_H": 75000.0,
    "DEMO_I": 30000.0,
    "DEMO_J": 200000.0,
}


def get_sample_portfolios() -> list[dict[str, Any]]:
    """Return two fixed deterministic sample portfolios: Balanced and Concentrated."""
    return [
        {
            "id": "demo_balanced",
            "name": "Danh mục Mẫu Cân Bằng (Demo)",
            "cash_vnd": 50000000.0,
            "positions": [
                {"symbol": "DEMO_A", "quantity": 1000, "average_cost_vnd": 48000.0},
                {"symbol": "DEMO_B", "quantity": 2000, "average_cost_vnd": 24000.0},
                {"symbol": "DEMO_C", "quantity": 1500, "average_cost_vnd": 34000.0},
                {"symbol": "DEMO_D", "quantity": 2500, "average_cost_vnd": 17500.0},
                {"symbol": "DEMO_E", "quantity": 600, "average_cost_vnd": 80000.0},
            ],
            "updated_at": "2026-11-19T09:00:00+07:00",
        },
        {
            "id": "demo_concentrated",
            "name": "Danh mục Mẫu Tập Trung (Demo)",
            "cash_vnd": 20000000.0,
            "positions": [
                {"symbol": "DEMO_A", "quantity": 5000, "average_cost_vnd": 49000.0},
                {"symbol": "DEMO_B", "quantity": 500, "average_cost_vnd": 26000.0},
                {"symbol": "DEMO_C", "quantity": 300, "average_cost_vnd": 36000.0},
            ],
            "updated_at": "2026-11-19T09:00:00+07:00",
        },
    ]


def generate_simulated_daily_bars(
    symbols: list[str] = DEMO_SYMBOLS,
    n_days: int = 70,
    seed: int = 42,
) -> list[dict[str, Any]]:
    """Generate daily bars for symbols deterministically over weekdays."""
    rng = random.Random(seed)
    end_date = datetime(2026, 11, 19).date()

    # Generate list of working days (Mon-Fri)
    dates = []
    curr = end_date
    while len(dates) < n_days:
        if curr.weekday() < 5:  # Monday to Friday
            dates.append(curr.isoformat())
        curr -= timedelta(days=1)
    dates.reverse()

    bars = []
    for sym in symbols:
        price = BASE_PRICES[sym]
        base_vol = BASE_VOLUMES[sym]

        for d_str in dates:
            # Random walk with slight mean reversion
            change_pct = rng.gauss(0.0005, 0.018)
            open_px = round(price * (1.0 + rng.uniform(-0.005, 0.005)) / 100) * 100
            close_px = round(price * (1.0 + change_pct) / 100) * 100
            high_px = max(open_px, close_px, round(max(open_px, close_px) * (1.0 + rng.uniform(0.001, 0.015)) / 100) * 100)
            low_px = min(open_px, close_px, round(min(open_px, close_px) * (1.0 - rng.uniform(0.001, 0.015)) / 100) * 100)
            vol = round(base_vol * rng.uniform(0.6, 1.4) / 100) * 100

            bars.append({
                "dataset_id": DEMO_DATASET_ID,
                "symbol": sym,
                "trading_date": d_str,
                "open": open_px,
                "high": high_px,
                "low": low_px,
                "close": close_px,
                "volume": vol,
                "adjustment_status": "unadjusted",
            })
            price = close_px

    return bars


def generate_demo_market_snapshot(seed: int = 42) -> dict[str, Any]:
    """Generate rich snapshot with diverse book conditions."""
    rng = random.Random(seed)
    as_of = "2026-11-19T10:00:00+07:00"
    prices = {}
    quotes = {}

    for sym in DEMO_SYMBOLS:
        p_base = BASE_PRICES[sym]
        # Specific scenario mapping to test edge cases:
        if sym == "DEMO_A":
            # Normal book with 3 tight levels matching the spec test case:
            # Bids: [[49900, 1000], [49800, 2000], [49700, 3000]]
            # Asks: [[50100, 1000], [50200, 2000], [50300, 3000]]
            prices[sym] = {"price_vnd": 50000.0, "event_time": as_of, "price_type": "last", "is_stale": False}
            quotes[sym] = {
                "bids": [[49900.0, 1000], [49800.0, 2000], [49700.0, 3000]],
                "asks": [[50100.0, 1000], [50200.0, 2000], [50300.0, 3000]],
                "event_time": as_of,
                "session": "continuous",
            }
        elif sym == "DEMO_B":
            # Matching spec test case: price 25000
            prices[sym] = {"price_vnd": 25000.0, "event_time": as_of, "price_type": "last", "is_stale": False}
            quotes[sym] = {
                "bids": [[24900.0, 5000], [24800.0, 8000], [24700.0, 12000]],
                "asks": [[25100.0, 6000], [25200.0, 7000], [25300.0, 10000]],
                "event_time": as_of,
                "session": "continuous",
            }
        elif sym == "DEMO_F":
            # Wide spread scenario (illiquid order book)
            p = 45000.0
            prices[sym] = {"price_vnd": p, "event_time": as_of, "price_type": "last", "is_stale": False}
            quotes[sym] = {
                "bids": [[p - 2000.0, 500], [p - 3000.0, 1000]],
                "asks": [[p + 2500.0, 400], [p + 4000.0, 800]],
                "event_time": as_of,
                "session": "continuous",
            }
        elif sym == "DEMO_G":
            # Missing ask side (one-sided / limit up)
            p = 12500.0
            prices[sym] = {"price_vnd": p, "event_time": as_of, "price_type": "last", "is_stale": False}
            quotes[sym] = {
                "bids": [[p, 50000], [p - 100.0, 20000]],
                "asks": [],
                "event_time": as_of,
                "session": "continuous",
            }
        elif sym == "DEMO_H":
            # Stale quote / auction session
            p = 64000.0
            prices[sym] = {"price_vnd": p, "event_time": "2026-11-19T09:14:00+07:00", "price_type": "last", "is_stale": True}
            quotes[sym] = {
                "bids": [[p - 500.0, 1000]],
                "asks": [[p + 500.0, 1000]],
                "event_time": "2026-11-19T09:14:00+07:00",
                "session": "ato",
            }
        else:
            # Generic valid continuous book
            step = 100.0 if p_base < 50000 else 500.0
            prices[sym] = {"price_vnd": p_base, "event_time": as_of, "price_type": "last", "is_stale": False}
            quotes[sym] = {
                "bids": [
                    [p_base - step, rng.randint(1000, 5000)],
                    [p_base - 2 * step, rng.randint(2000, 8000)],
                    [p_base - 3 * step, rng.randint(3000, 10000)],
                ],
                "asks": [
                    [p_base + step, rng.randint(1000, 5000)],
                    [p_base + 2 * step, rng.randint(2000, 8000)],
                    [p_base + 3 * step, rng.randint(3000, 10000)],
                ],
                "event_time": as_of,
                "session": "continuous",
            }

    return {
        "dataset_id": DEMO_DATASET_ID,
        "source": "demo",
        "as_of": as_of,
        "prices": prices,
        "quotes": quotes,
    }


def generate_replay_stream_events(seed: int = 42) -> list[dict[str, Any]]:
    """Generate time-sequenced stream events for DEMO_A and DEMO_B replay."""
    rng = random.Random(seed)
    events = []
    base_dt = datetime(2026, 11, 19, 9, 30, 0, tzinfo=settings.APP_TZ)

    seq = 1
    current_time = base_dt

    for step in range(30):
        current_time += timedelta(seconds=rng.randint(5, 20))
        t_str = current_time.strftime("%Y-%m-%dT%H:%M:%S%z")
        if len(t_str) >= 5 and (t_str[-5] in ("+", "-")) and t_str[-3] != ":":
            t_str = t_str[:-2] + ":" + t_str[-2:]

        for sym in ["DEMO_A", "DEMO_B"]:
            # Alternate between quote update and trade update
            p_base = BASE_PRICES[sym] + rng.choice([-200.0, -100.0, 0.0, 100.0, 200.0])

            # Quote event
            quote_event = {
                "dataset_id": DEMO_DATASET_ID,
                "source": "demo",
                "sequence": seq,
                "event_time": t_str,
                "received_at": t_str,
                "kind": "quote",
                "symbol": sym,
                "payload": {
                    "bids": [[p_base - 100.0, rng.randint(1000, 4000)], [p_base - 200.0, rng.randint(2000, 5000)]],
                    "asks": [[p_base + 100.0, rng.randint(1000, 4000)], [p_base + 200.0, rng.randint(2000, 5000)]],
                    "session": "continuous",
                },
            }
            events.append(quote_event)
            seq += 1

            # Trade event
            trade_event = {
                "dataset_id": DEMO_DATASET_ID,
                "source": "demo",
                "sequence": seq,
                "event_time": t_str,
                "received_at": t_str,
                "kind": "trade",
                "symbol": sym,
                "payload": {
                    "price_vnd": p_base,
                    "volume": rng.randint(100, 1500),
                    "price_type": "last",
                },
            }
            events.append(trade_event)
            seq += 1

    return events


def seed_demo_data(db_path: Path | str | None = None, jsonl_path: Path | str | None = None) -> None:
    """Populate database and stream JSONL with deterministic demo data."""
    data.init_db(db_path)

    # 1. Register demo dataset metadata
    conn = data.get_connection(db_path)
    try:
        with conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO datasets (dataset_id, source_kind, metadata_json, created_at)
                VALUES (?, ?, ?, ?);
                """,
                (
                    DEMO_DATASET_ID,
                    "simulation",
                    '{"name": "Dữ liệu Mô phỏng Demo Sentinel", "seed": 42}',
                    data.get_current_iso_time(),
                ),
            )
    finally:
        conn.close()

    # 2. Save sample portfolios
    for pf in get_sample_portfolios():
        data.save_portfolio(pf, db_path)

    # 3. Seed daily bars
    bars = generate_simulated_daily_bars(n_days=70, seed=42)
    data.save_daily_bars(bars, DEMO_DATASET_ID, db_path)

    # 4. Seed latest market snapshot
    snapshot = generate_demo_market_snapshot(seed=42)
    for sym, px_info in snapshot["prices"].items():
        data.save_latest_market_event(
            dataset_id=DEMO_DATASET_ID,
            symbol=sym,
            kind="price",
            payload=px_info,
            event_time=px_info.get("event_time"),
            received_at=px_info.get("event_time") or data.get_current_iso_time(),
            db_path=db_path,
        )
    for sym, q_info in snapshot["quotes"].items():
        data.save_latest_market_event(
            dataset_id=DEMO_DATASET_ID,
            symbol=sym,
            kind="quote",
            payload=q_info,
            event_time=q_info.get("event_time"),
            received_at=q_info.get("event_time") or data.get_current_iso_time(),
            db_path=db_path,
        )

    # 5. Seed replay stream events to JSONL
    replay_events = generate_replay_stream_events(seed=42)
    stream_file = Path(jsonl_path or settings.STREAM_PATH)
    if not stream_file.exists() or stream_file.stat().st_size == 0:
        for ev in replay_events:
            data.append_stream_event(ev, stream_file)
