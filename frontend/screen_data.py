"""Read-only view models for the dark dashboard and its explicit illustration mode."""
from collections import defaultdict
from datetime import datetime, timedelta
from math import sin
from pathlib import Path

import settings
from backend import data, watchlist


DEMO_TIME = "2026-11-24T14:30:00+07:00"
# Fixed examples from the design brief. These never enter the SSI store.
EXAMPLES = [
    ("FPT", 84, 27000, 27250, [32000, 26000, 21000], [55000, 45000, 41000]),
    ("HPG", 71, 31200, 31400, [50000, 47000, 13000], [63000, 56000, 47000]),
    ("SSI", 66, 17000, 17100, [93000, 81000, 62000], [81000, 60000, 44000]),
    ("STB", 44, 27950, 28000, [140000, 120000, 92000], [98000, 110000, 89000]),
    ("ACB", 27, 29980, 30000, [250000, 240000, 230000], [240000, 250000, 200000]),
    ("VCB", 19, 24990, 25000, [480000, 460000, 430000], [470000, 450000, 440000]),
]
LEVELS = ["Rất cao", "Cao", "Trung bình", "Thấp"]

# Raw WebSocket logs can grow by tens of MB per session.  Replaying the entire
# audit log synchronously on every Streamlit rerun blocks the page and competes
# for CPU with the collector.  Above this conservative limit the UI keeps using
# the latest SQLite snapshot and defers historical replay; raw data remains
# untouched for later aggregation/replay.
MAX_INTERACTIVE_HISTORY_BYTES = 8 * 1024 * 1024


def _raw_history_size() -> int:
    current = Path(settings.STREAM_PATH)
    paths = [current]
    archive = current.parent / "archive"
    if archive.exists():
        paths.extend(archive.glob(f"{current.stem}-*{current.suffix}"))
    total = 0
    for path in paths:
        try:
            total += path.stat().st_size
        except OSError:
            continue
    return total


def sample_model():
    rows, series = [], defaultdict(list)
    end = datetime.fromisoformat(DEMO_TIME)
    for idx, (symbol, score, bid, ask, buys, sells) in enumerate(EXAMPLES):
        step = 50 if idx < 4 else 10
        book = {"bids": [[bid-i*step, q] for i, q in enumerate(buys)],
                "asks": [[ask+i*step, q] for i, q in enumerate(sells)], "session": "continuous"}
        metrics = watchlist.quote_metrics(book)
        spread = metrics["spread_bps"] / 10000
        baseline = spread / (3.07 if idx == 0 else 1.4)
        level = LEVELS[0 if score >= 75 else 1 if score >= 50 else 2 if score >= 30 else 3]
        rows.append(dict(symbol=symbol, board="HOSE", name=symbol, price=27150 if symbol=="DIG" else bid, price_type="last",
                         price_time=DEMO_TIME, quote_time=DEMO_TIME, book=metrics, score=score, level=level,
                         spread=spread, bid_depth=metrics["bid_depth_notional"], ask_depth=metrics["ask_depth_notional"],
                         imbalance=metrics["imbalance"], baseline_sessions=5, normal_spread=baseline,
                         normal_depth=metrics["bid_depth_notional"]*(2.57 if idx == 0 else 1.2),
                         z_score=3.1 if idx==0 else 2.2 if idx==1 else .4,
                         breakdown=dict(spread_score=38,depth_score=27,absorption=22,imbalance_score=13),
                         reason=f"Spread gấp {spread/baseline:.1f} lần mức bình thường của {symbol}.".replace(".", ",",1)))
        # Six trading dates, with a lunch break and no future samples.
        for j, offset in enumerate([7, 6, 5, 4, 1, 0]):
            for k, minute in enumerate(list(range(9*60, 11*60+31, 10)) + list(range(13*60, 14*60+31, 10))):
                dt = (end-timedelta(days=offset)).replace(hour=minute//60, minute=minute%60)
                value = baseline*(.85 + j*.07 + .09*sin(k*.9+idx) + (.15+j*.035)*k/25)
                if j==5:
                    value = baseline*(.86 + .07*sin(k*1.3) + .015*k) + (spread-baseline*1.22)*max(0,(k-13)/12)
                    if k==25:
                        value=spread
                series[symbol].append((dt, value, rows[-1]["bid_depth"]*(1+.22*sin(k/6+j))))
    return dict(rows=rows, series=series, demo=True, now=end, status={}, stats={}, duplicates=148, events=[])


def live_model(snapshot, symbols):
    history_bytes = _raw_history_size()
    compact_history = Path(settings.COMPACT_HISTORY_PATH)
    sample_history = Path(settings.SAMPLE_HISTORY_PATH)
    history_deferred = (history_bytes > MAX_INTERACTIVE_HISTORY_BYTES
                        and not compact_history.exists() and not sample_history.exists())
    history = ({"events": [], "duplicates": 0}
               if history_deferred else watchlist.load_history(snapshot))
    collection_symbols = data.get_active_universe_symbols(settings.COLLECTION_UNIVERSE)
    allowed_symbols = set(collection_symbols)
    history = {
        **history,
        "events": [
            event for event in history["events"]
            if not event.get("symbol") or event.get("symbol") in allowed_symbols
        ],
    }
    rows = watchlist.analyze(snapshot, symbols, history)
    collection_rows = watchlist.analyze(snapshot, collection_symbols, history) if collection_symbols else []
    series = defaultdict(list)
    for e in history["events"]:
        if e.get("kind") != "quote":
            continue
        m = watchlist.quote_metrics(e["payload"], historical=True)
        dt = data.parse_iso_time(e["event_time"])
        if m["status"] == "valid" and dt:
            series[e["symbol"]].append((dt, m["spread_bps"]/10000, m["bid_depth_notional"]))
    for points in series.values():
        points.sort(key=lambda point: point[0])
    return dict(rows=rows, series=series, demo=False, now=data.parse_iso_time(snapshot["as_of"]),
                status=data.get_collector_status("ssi_live") or {}, stats=data.get_dataset_statistics("ssi_live"),
                duplicates=history["duplicates"], events=history["events"],
                collection_rows=collection_rows, collection_symbols=collection_symbols,
                universe_sync=data.get_latest_universe_sync(),
                universe_valid_sync=data.get_latest_successful_universe_sync(),
                history_deferred=history_deferred, history_bytes=history_bytes)


def alert_conditions(model, rules):
    result = []
    for row in model["rows"]:
        checks = []
        if row["book"]["status"] != "valid":
            status = row["book"]["status"]
            locked = status in {"crossed_book", "locked_book", "one_sided"}
            checks.append(("book" if locked else "data", "Dữ liệu", row["reason"]))
        else:
            z = row["z_score"]
            if z is not None and z >= rules["sigma"]:
                checks.append(("spread", "Cao", f'Spread cao hơn mức bình thường {z:.1f}σ.'.replace(".", ",", 1)))
            if row["normal_depth"]:
                loss = 100*(1-row["bid_depth"]/row["normal_depth"])
                if loss >= rules["loss"]:
                    checks.append(("depth", "Vừa", f"Độ sâu mua giảm {loss:.0f}% so với mức tham chiếu."))
            imbalance = 100*abs(row["imbalance"])
            if imbalance >= rules["imb"]:
                checks.append(("imbalance", "Thấp", f"Chênh lệch khối lượng hai phía đạt {imbalance:.0f}%."))
        for kind, priority, message in checks:
            if rules.get(kind, True):
                result.append((row["symbol"], kind, priority, message, row["quote_time"]))
    return result

