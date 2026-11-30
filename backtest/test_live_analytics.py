from datetime import datetime, timedelta
import json
import math

import pytest

import settings
from backend import data, finance, watchlist
from frontend import charts


@pytest.fixture
def market_db(tmp_path):
    db = tmp_path / 'test.db'
    data.init_db(db)
    return db


def fresh_quote(**changes):
    return {'bids': [[27000, 32000], [26950, 26000], [26900, 21000]],
            'asks': [[27250, 55000], [27300, 45000], [27350, 41000]],
            'event_time': datetime.now(settings.APP_TZ).isoformat(),
            'session': 'continuous', 'is_stale': False, **changes}


def test_no_quotes_never_create_market_metrics(market_db):
    snap = {'as_of': datetime.now(settings.APP_TZ).isoformat(), 'prices': {'DIG': {'price_vnd': 27150}}, 'quotes': {}}
    row = watchlist.analyze(snap, ['DIG'], {'events': [], 'duplicates': 0}, market_db)[0]
    assert row['price'] == 27150
    assert all(row[k] is None for k in ('score', 'spread', 'bid_depth', 'z_score'))


def test_score_requires_five_completed_quote_sessions(market_db):
    now = datetime.now(settings.APP_TZ)
    quote = fresh_quote()
    snap = {'as_of': now.isoformat(), 'quotes': {'DIG': quote}}
    events = []
    # Historical samples are isolated fixtures, never used in operational storage.
    for i in range(1, 6):
        dt = now - timedelta(days=i)
        payload = fresh_quote(bids=[[27000-i*10, 100000]], asks=[[27250, 100000]])
        events.append({'symbol': 'DIG', 'kind': 'quote', 'event_time': dt.isoformat(), 'payload': payload})
    partial = watchlist.analyze(snap, ['DIG'], {'events': events[:4]}, market_db)[0]
    assert partial['score'] is None
    assert partial['spread'] is not None
    complete = watchlist.analyze(snap, ['DIG'], {'events': events}, market_db)[0]
    assert complete['score'] is not None
    assert complete['baseline_sessions'] == 5
    assert complete['z_score'] is not None


@pytest.mark.parametrize('changes,status', [
    ({'is_stale': True}, 'stale_quote'),
    ({'event_time': '2000-01-01T10:00:00+07:00'}, 'stale_quote'),
    ({'session': 'atc'}, 'not_continuous'),
    ({'bids': [[28000, 100]]}, 'crossed_book'),
    ({'asks': []}, 'one_sided'),
    ({'bids': [[float('nan'), 100]]}, 'invalid_quote'),
    ({'bids': [[27000, 1.5]]}, 'invalid_quote'),
])
def test_sweep_rejects_unusable_quotes(changes, status):
    assert finance.simulate_order_sweep('DIG', 'sell', 50000, fresh_quote(**changes))['status'] == status


def test_sweep_consistent_partial_fill_both_directions():
    q = fresh_quote()
    result = finance.simulate_order_sweep('DIG', 'sell', 100000, q)
    assert result['covered_qty'] == 79000
    assert result['uncovered_qty'] == 21000
    assert result['vwap'] == pytest.approx((27000*32000 + 26950*26000 + 26900*21000)/79000)
    buy = finance.simulate_order_sweep('DIG', 'buy', 200000, q)
    assert buy['covered_qty'] == 141000
    assert buy['net_notional'] == pytest.approx(buy['gross_notional'] + buy['fee_vnd'])
    assert buy['tax_vnd'] == 0


def test_history_dataset_cutoff_and_duplicate_identity(tmp_path):
    now = datetime.now(settings.APP_TZ)
    ev = {'dataset_id': 'ssi_live', 'source': 'ssi', 'symbol': 'DIG', 'kind': 'quote',
          'event_time': now.isoformat(), 'received_at': now.isoformat(), 'sequence': 0, 'payload': fresh_quote()}
    path = tmp_path/'stream.jsonl'
    different = {**ev, 'payload': fresh_quote(bids=[[26900, 3000]])}
    entries = [ev, ev, different, {**ev, 'dataset_id': 'demo_v1'},
               {**ev, 'received_at': (now+timedelta(minutes=5)).isoformat()}]
    path.write_text('\n'.join(json.dumps(x) for x in entries), encoding='utf-8')
    history = watchlist.load_history({'as_of': now.isoformat()}, path)
    assert len(history['events']) == 2
    assert history['duplicates'] == 1


def test_chart_empty_input_cannot_invent_series():
    assert sum(charts.create_risk_distribution_donut().data[0].values) == 0
    for fig in (charts.create_intraday_spread_chart(), charts.create_symmetric_depth_bars()):
        assert all(len(trace.x or []) == 0 for trace in fig.data)


def test_stale_quote_never_scored(market_db):
    q = fresh_quote(event_time='2000-01-01T10:00:00+07:00')
    snap = {'as_of': datetime.now(settings.APP_TZ).isoformat(), 'quotes': {'DIG': q}}
    row = watchlist.analyze(snap, ['DIG'], {'events': []}, market_db)[0]
    assert row['score'] is None and row['spread'] is None
