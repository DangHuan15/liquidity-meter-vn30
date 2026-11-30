"""Reproducible Streamlit checks using isolated, explicitly synthetic fixtures.

Does not access SSI or modify the operational database.
"""
from datetime import datetime, timedelta
from pathlib import Path
import json
import os
import uuid

import settings
from backend import data
from streamlit.testing.v1 import AppTest

PAGES = ('overview', 'risk_ranking', 'ticker_detail', 'simulation', 'alerts',
         'data_quality', 'methodology', 'portfolio', 'liquidity', 'stress', 'rebalance', 'backtest')


def run_checks():
    isolated = Path(os.environ.get('TEMP', '.')) / ('liquidity-meter-ui-' + uuid.uuid4().hex)
    isolated.mkdir(parents=True)
    original = (settings.DB_PATH, settings.STREAM_PATH, settings.SSI_SYMBOLS)
    settings.DB_PATH = isolated / 'test.db'
    settings.STREAM_PATH = isolated / 'stream.jsonl'
    settings.SSI_SYMBOLS = ['DIG']
    app = str(Path(__file__).parents[1] / 'app.py')
    try:
        data.init_db()
        for page in PAGES:
            at = AppTest.from_file(app, default_timeout=30)
            at.session_state['nav_page'] = page
            at.run()
            assert not at.exception, (page, [x.message for x in at.exception])
            assert set(data.list_portfolios()[0]['positions']) == set(), 'Startup must not seed holdings'
            print('PASS empty SSI:', page)
        data.save_securities([{'symbol': 'DIG', 'symbol_name_vi': 'Fixture DIG', 'board': 'HOSE', 'stock_type': 'STOCK'}])
        now = datetime.now(settings.APP_TZ)
        quote = {'bids': [[27000, 32000], [26950, 26000], [26900, 21000]],
                 'asks': [[27250, 55000], [27300, 45000], [27350, 41000]], 'session': 'continuous'}
        data.save_latest_market_event('ssi_live', 'DIG', 'quote', quote, now.isoformat(), now.isoformat())
        data.save_latest_market_event('ssi_live', 'DIG', 'trade', {'price_vnd': 27150}, now.isoformat(), now.isoformat())
        data.save_portfolio({'id': 'user_portfolio', 'name': 'Test fixture', 'cash_vnd': 1000000,
                             'positions': [{'symbol': 'DIG', 'quantity': 100, 'average_cost_vnd': 27000}]})
        for i in range(6):
            dt = now-timedelta(days=i)
            data.append_stream_event({'dataset_id': 'ssi_live', 'source': 'ssi', 'symbol': 'DIG', 'kind': 'quote',
                                      'event_time': dt.isoformat(), 'received_at': dt.isoformat(), 'payload': quote})
        for page in PAGES:
            at = AppTest.from_file(app, default_timeout=30)
            at.session_state['nav_page'] = page
            at.run()
            assert not at.exception, (page, [x.message for x in at.exception])
            print('PASS isolated quote fixture:', page)
        at = AppTest.from_file(app, default_timeout=30)
        at.session_state['nav_page'] = 'simulation'
        at.run()
        next(x for x in at.button if x.label == 'Chạy mô phỏng').click().run()
        assert not at.exception
        assert any('21% vượt độ sâu' in str(x.value) for x in at.warning)
        print('PASS partial-fill UI: 79,000 covered / 21,000 uncovered')
        at = AppTest.from_file(app, default_timeout=30)
        at.session_state['nav_page'] = 'risk_ranking'
        at.run()
        next(x for x in at.text_input if x.label.startswith('Tìm kiếm')).set_value('NO_MATCH').run()
        assert not at.exception
        assert any('Hiển thị 0 / 1' in str(x.value) for x in at.caption)
        print('PASS ranking search empty result')
        print('All 24 page renders and 2 interaction checks passed. Fixtures:', isolated)
    finally:
        settings.DB_PATH, settings.STREAM_PATH, settings.SSI_SYMBOLS = original


if __name__ == '__main__':
    run_checks()
