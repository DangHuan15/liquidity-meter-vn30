"""SSI analytics from persisted snapshots and received quote events only.

Daily OHLCV bars are deliberately not used as order-book history.
"""
from __future__ import annotations

import math
import json
import statistics
import threading
from collections import defaultdict
from datetime import datetime
from functools import lru_cache
from pathlib import Path

import settings
from backend import data, finance


UI_HISTORY_PATH = Path(settings.COMPACT_HISTORY_PATH)
SAMPLE_HISTORY_PATH = Path(settings.SAMPLE_HISTORY_PATH)
LIVE_TAIL_BYTES = 8 * 1024 * 1024
_LIVE_TAIL_LOCK = threading.Lock()
_LIVE_TAIL_STATE = {
    'key': None,
    'offset': 0,
    'events': {},
}


@lru_cache(maxsize=4)
def _read_ui_history_cache(path_text: str, size: int, mtime_ns: int):
    """Parse the compact, minute-sampled UI cache once per file version."""
    del size, mtime_ns
    return tuple(data.read_stream_events(path_text, dataset_id='ssi_live'))


def _read_live_tail(path: Path, stream_date: str = '', max_bytes: int = LIVE_TAIL_BYTES):
    """Incrementally parse the recent raw tail instead of replaying it per rerun.

    Streamlit reruns as soon as a select box changes. Re-reading and decoding the
    same multi-megabyte tail during that rerun leaves the new select-box value on
    screen next to the previous symbol's cards for a few seconds. Keep a small,
    process-local parsed tail and only consume bytes appended by the collector.
    The collector and the audit JSONL are read-only from this function.
    """
    try:
        size = path.stat().st_size
        key = (str(path.resolve()), stream_date)
        with _LIVE_TAIL_LOCK:
            state = _LIVE_TAIL_STATE
            if state['key'] != key or size < state['offset']:
                state['key'] = key
                state['offset'] = max(0, size - max_bytes)
                state['events'].clear()

            with path.open('rb') as handle:
                handle.seek(state['offset'])
                if state['offset'] and not state['events']:
                    # The initial tail can begin in the middle of a JSON record.
                    handle.readline()
                    state['offset'] = handle.tell()

                while True:
                    line_start = handle.tell()
                    raw_line = handle.readline()
                    if not raw_line:
                        break
                    if not raw_line.endswith(b'\n'):
                        # Leave an in-progress collector write for the next call.
                        state['offset'] = line_start
                        break
                    state['offset'] = handle.tell()
                    try:
                        event = json.loads(raw_line.decode('utf-8'))
                    except (UnicodeDecodeError, ValueError, TypeError):
                        continue
                    if event.get('dataset_id') == 'ssi_live':
                        # The UI charts need a representative observation, not
                        # every duplicate WebSocket delivery. One latest event
                        # per symbol/kind/minute keeps a full-session curve while
                        # making symbol switches independent of stream volume.
                        event_time = str(event.get('event_time') or '')
                        sample_key = (
                            event.get('symbol'), event.get('kind'), event_time[:16]
                        )
                        state['events'][sample_key] = event

            return list(state['events'].values())
    except OSError:
        return []


def load_history(snapshot, jsonl_path=None):
    """Read SSI events received by the snapshot cutoff; do not fabricate missing days."""
    cutoff = snapshot.get('as_of') or data.get_current_iso_time()
    if jsonl_path is None and (UI_HISTORY_PATH.exists() or SAMPLE_HISTORY_PATH.exists()):
        events = []
        # Runtime compact history already imports the repository sample. Prefer
        # it when available so sample/runtime copies are not reported as market
        # duplicates. A clean clone falls back to the Git-tracked sample.
        history_path = UI_HISTORY_PATH if UI_HISTORY_PATH.exists() else SAMPLE_HISTORY_PATH
        stat = history_path.stat()
        events.extend(_read_ui_history_cache(
            str(history_path), stat.st_size, stat.st_mtime_ns
        ))
        # Only read the raw tail when it belongs to the current snapshot day.
        # Before the first event/rotation of a new day, stream.jsonl still holds
        # yesterday's 60 MB file and is already represented by the compact cache.
        stream_path = Path(settings.STREAM_PATH)
        marker = stream_path.with_suffix(stream_path.suffix + '.date')
        try:
            stream_date = marker.read_text(encoding='utf-8').strip()
        except OSError:
            stream_date = ''
        if stream_date == str(cutoff)[:10]:
            events.extend(_read_live_tail(stream_path, stream_date))
    else:
        events = data.read_stream_events(jsonl_path, dataset_id='ssi_live')
    cutoff_dt = data.parse_iso_time(cutoff)
    result, seen = [], set()
    duplicates = 0
    for ev in events:
        received = data.parse_iso_time(ev.get('received_at'))
        event_dt = data.parse_iso_time(ev.get('event_time'))
        if not received or not event_dt or received > cutoff_dt or event_dt > cutoff_dt:
            continue
        if ev.get('source') != 'ssi' or ev.get('kind') not in ('trade', 'quote'):
            continue
        identity = (ev.get('symbol'), ev.get('kind'), event_dt.isoformat(),
                    ev.get('sequence'), json.dumps(ev.get('payload'), sort_keys=True))
        if identity in seen:
            duplicates += 1
            continue
        seen.add(identity)
        result.append(ev)
    return {'events': result, 'duplicates': duplicates}


def quote_metrics(quote, *, historical=False):
    """Normalize levels and reject invalid, non-continuous, stale or crossed books."""
    if not quote:
        return {'status': 'no_quote', 'reason': 'Chưa có quote SSI được lưu.'}
    clean = dict(quote)
    try:
        for side in ('bids', 'asks'):
            levels = []
            for row in quote.get(side, []):
                p, q = float(row[0]), float(row[1])
                if not math.isfinite(p) or not math.isfinite(q) or p <= 0 or q < 0 or not q.is_integer():
                    raise ValueError('Giá hoặc khối lượng không hợp lệ')
                if q:
                    levels.append([p, int(q)])
            clean[side] = sorted(levels, key=lambda x: x[0], reverse=side == 'bids')[:3]
    except (ValueError, TypeError, IndexError, OverflowError):
        return {'status': 'invalid_book', 'reason': 'Quote có mức giá/khối lượng không hợp lệ.'}
    if historical:
        clean['is_stale'] = False
    result = finance.calculate_book_metrics(clean)
    result['quote'] = clean
    return result


def analyze(snapshot, symbols, history=None, db_path=None, sessions=5):
    """Score only fresh valid quotes with >=5 completed quote sessions as baseline.

    Historical samples are reduced to daily medians so busy sessions do not
    outweigh quiet sessions. This is an academic heuristic, not a calibrated model.
    """
    history = history if history is not None else load_history(snapshot)
    now = data.parse_iso_time(snapshot.get('as_of')) or datetime.now(settings.APP_TZ)
    by_symbol = defaultdict(lambda: defaultdict(list))
    for ev in history['events']:
        if ev.get('kind') != 'quote':
            continue
        dt = data.parse_iso_time(ev.get('event_time'))
        if not dt or dt.date() >= now.date():
            continue
        m = quote_metrics(ev.get('payload'), historical=True)
        if m['status'] == 'valid':
            by_symbol[ev['symbol']][dt.date().isoformat()].append(m)
    metadata = {r['symbol']: r for r in data.get_all_securities(limit=0, db_path=db_path)}
    collection_symbols = set(data.get_active_universe_symbols(settings.COLLECTION_UNIVERSE, db_path))
    # A sync attempt with no valid cache means membership is unknown: do not
    # silently treat arbitrary portfolio symbols as collected.  A database
    # with no universe records at all retains compatibility with isolated
    # analytics/replay fixtures created before the VN30 migration.
    collection_is_defined = bool(collection_symbols) or bool(
        data.get_latest_universe_sync(settings.COLLECTION_UNIVERSE, db_path)
    )
    rows = []
    for symbol in sorted(set(symbols)):
        if symbol.startswith('DEMO_'):
            continue
        in_collection = not collection_is_defined or symbol in collection_symbols
        quote = snapshot.get('quotes', {}).get(symbol) if in_collection else None
        if quote:
            quote = dict(quote)
            dt = data.parse_iso_time(quote.get('event_time'))
            if not dt or not -30 <= (now - dt).total_seconds() <= 180:
                quote['is_stale'] = True
        book = quote_metrics(quote)
        price = snapshot.get('prices', {}).get(symbol, {})
        meta = metadata.get(symbol, {})
        outside_reason = (
            f'{symbol} ngoài phạm vi {settings.COLLECTION_UNIVERSE}: '
            'chưa được thu thập, không có lịch sử quote.'
        )
        row = {'symbol': symbol, 'name': meta.get('symbol_name_vi') or symbol,
               'board': meta.get('board') or '—', 'price': price.get('price_vnd'),
               'price_type': price.get('price_type'), 'price_time': price.get('event_time'),
               'quote_time': quote.get('event_time') if quote else None,
               'book': book, 'score': None, 'level': 'Chưa đủ dữ liệu',
               'spread': None, 'z_score': None, 'bid_depth': None, 'ask_depth': None,
               'imbalance': None, 'baseline_sessions': 0, 'normal_spread': None,
               'normal_depth': None, 'breakdown': {}, 'reason': outside_reason if not in_collection else book.get('reason', ''),
               'in_collection_universe': in_collection,
               'collection_universe': settings.COLLECTION_UNIVERSE}
        days = sorted(by_symbol[symbol])[-sessions:]
        row['baseline_sessions'] = len(days)
        if in_collection and book['status'] == 'valid':
            row.update(spread=book['spread_bps'] / 10000, bid_depth=book['bid_depth_notional'],
                       ask_depth=book['ask_depth_notional'], imbalance=book['imbalance'])
            row['reason'] = f'Chưa đủ lịch sử ({len(days)}/5 phiên quote hoàn tất).'
            if len(days) >= 5:
                spreads = [statistics.median(m['spread_bps'] / 10000 for m in by_symbol[symbol][d]) for d in days]
                depths = [statistics.median(m['bid_depth_notional'] for m in by_symbol[symbol][d]) for d in days]
                mean, std = statistics.mean(spreads), statistics.stdev(spreads)
                depth = statistics.median(depths)
                row.update(normal_spread=mean, normal_depth=depth)
                if std > 0:
                    row['z_score'] = (row['spread'] - mean) / std
                if mean > 0 and depth > 0:
                    risk = finance.calculate_liquidity_risk_score(symbol, row['spread'], row['bid_depth'],
                                                                 abs(row['imbalance']), mean, depth)
                    row.update(score=risk['score'], level=risk['level'], reason=risk['primary_reason'],
                               breakdown=risk['breakdown'])
        rows.append(row)
    return rows


def current_alerts(rows):
    """Evaluate current observed conditions; this is not an alert event history."""
    alerts = []
    for row in rows:
        reasons = []
        if row['book']['status'] != 'valid':
            reasons.append(('Dữ liệu', row['reason']))
        else:
            if row['z_score'] is not None and row['z_score'] >= 2:
                reasons.append(('Cao', f"Spread Z-score {row['z_score']:+.2f}σ ≥ 2σ."))
            if row['normal_depth'] and row['bid_depth'] < .6 * row['normal_depth']:
                reasons.append(('Cao', 'Độ sâu mua giảm hơn 40% so với trung vị các phiên quote tham chiếu.'))
            if abs(row['imbalance']) > .7:
                reasons.append(('Cao', 'Mất cân đối khối lượng 3 mức vượt 70%.'))
        for level, message in reasons:
            alerts.append({'Mã': row['symbol'], 'Loại': level, 'Nội dung': message,
                           'Thời gian quote (UTC+7)': row['quote_time'] or '—'})
    return alerts
