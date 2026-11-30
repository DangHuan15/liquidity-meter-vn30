"""Unit tests for data persistence, CSV validation, SSI authentication and streaming regression."""
import json
import os
import sqlite3
import tempfile
import time
from pathlib import Path
import pytest
from API import demo
from API.ssi import SSIClient
from backend import data, portfolio


def test_portfolio_csv_validation():
    """Spec test: CSV sai, mã lặp, quantity âm, cash âm bị từ chối."""
    # 1. Valid CSV
    valid_csv = """symbol,quantity,average_cost_vnd
DEMO_A,1000,50000
DEMO_B,2000,25000
"""
    positions, errors = portfolio.parse_portfolio_csv(valid_csv)
    assert errors == []
    assert len(positions) == 2

    # 2. Duplicate symbol
    dup_csv = """symbol,quantity,average_cost_vnd
DEMO_A,1000,50000
DEMO_A,2000,25000
"""
    positions, errors = portfolio.parse_portfolio_csv(dup_csv)
    assert positions is None
    assert any("trùng lặp" in e["reason"] or "lặp lại" in e["reason"] for e in errors)

    # 3. Negative quantity
    neg_qty_csv = """symbol,quantity,average_cost_vnd
DEMO_A,-500,50000
"""
    positions, errors = portfolio.parse_portfolio_csv(neg_qty_csv)
    assert positions is None
    assert any("không được âm" in e["reason"] for e in errors)

    # 4. Negative cash in portfolio validation
    invalid_pf = {
        "id": "p1",
        "cash_vnd": -100000,
        "positions": [{"symbol": "DEMO_A", "quantity": 100}],
    }
    errs = portfolio.validate_portfolio_dict(invalid_pf)
    assert any("Tiền mặt" in err for err in errs)


def test_demo_deterministic_seed():
    """Spec test: Demo ổn định sau rerun (deterministic generator)."""
    bars_1 = demo.generate_simulated_daily_bars(seed=42)
    bars_2 = demo.generate_simulated_daily_bars(seed=42)
    assert bars_1 == bars_2

    snap_1 = demo.generate_demo_market_snapshot(seed=42)
    snap_2 = demo.generate_demo_market_snapshot(seed=42)
    assert snap_1 == snap_2


def test_sqlite_unique_daily_bars():
    """Spec test: Cùng symbol/ngày không tạo daily row trùng."""
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = f.name

    try:
        data.init_db(db_path)
        bar_item = {
            "symbol": "DEMO_A",
            "trading_date": "2026-11-01",
            "open": 50000,
            "high": 52000,
            "low": 49000,
            "close": 51000,
            "volume": 100000,
        }
        data.save_daily_bars([bar_item], dataset_id="test_set", db_path=db_path)
        data.save_daily_bars([bar_item], dataset_id="test_set", db_path=db_path)

        df = data.get_daily_bars(symbol="DEMO_A", dataset_id="test_set", db_path=db_path)
        assert len(df) == 1
    finally:
        if os.path.exists(db_path):
            os.remove(db_path)


def test_ssi_missing_config():
    """Spec test: Thiếu key: Demo vẫn chạy, SSI báo missing_config."""
    class DummyConfig:
        SSI_API_KEY = ""
        SSI_API_SECRET = ""
        SSI_CONSUMER_ID = ""
        SSI_CONSUMER_SECRET = ""
        SSI_BASE_URL = ""
        SSI_STREAM_URL = ""
        def has_ssi_credentials(self):
            return False
        def get_redacted_config(self):
            return {"configured": "false"}

    client = SSIClient(DummyConfig())
    health = client.health()
    assert health["status"] == "missing_config"
    assert "Chưa cấu hình SSI" in health["message"]


# ==============================================================================
# REGRESSION TESTS
# ==============================================================================

def test_regression_ssi_empty_does_not_mix_with_demo():
    """Regression test: Khi dataset_id là ssi_live mà DB rỗng, snapshot tuyệt đối không trộn dữ liệu demo_v1."""
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = f.name

    try:
        data.init_db(db_path)
        # Seed demo bars in demo_v1 only
        demo_bar = {
            "symbol": "DEMO_A",
            "trading_date": "2026-11-01",
            "open": 50000,
            "high": 50000,
            "low": 50000,
            "close": 50000,
            "volume": 100000,
        }
        data.save_daily_bars([demo_bar], dataset_id="demo_v1", db_path=db_path)

        # Build snapshot for ssi_live
        ssi_snap = data.build_snapshot_from_db(dataset_id="ssi_live", db_path=db_path)
        assert ssi_snap["source"] == "ssi"
        assert ssi_snap["dataset_id"] == "ssi_live"
        assert len(ssi_snap["prices"]) == 0  # Must NOT contain DEMO_A from demo_v1
    finally:
        if os.path.exists(db_path):
            os.remove(db_path)


def test_regression_http200_without_token_rejects_connection(monkeypatch):
    """Regression test: HTTP 200 nhưng thiếu accessToken không được đặt trạng thái connected."""
    class DummyConfig:
        SSI_API_KEY = "test_key"
        SSI_API_SECRET = "test_secret"
        SSI_CONSUMER_ID = ""
        SSI_CONSUMER_SECRET = ""
        SSI_BASE_URL = "https://mock.ssi.com.vn"
        SSI_STREAM_URL = ""
        def has_ssi_credentials(self):
            return True
        def get_redacted_config(self):
            return {}

    client = SSIClient(DummyConfig())

    # Mock response returning HTTP 200 without accessToken
    class MockResponse:
        status_code = 200
        def json(self):
            return {"status": 200, "message": "Success but no token"}

    monkeypatch.setattr(client._http_client, "post", lambda *args, **kwargs: MockResponse())

    with pytest.raises(ValueError, match="accessToken"):
        client.connect()

    assert client.state == "error"
    assert client.access_token is None


def test_regression_late_quote_does_not_overwrite_newer():
    """Regression test: Quote cũ đến muộn không được ghi đè quote mới hơn trong latest_market."""
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = f.name

    try:
        data.init_db(db_path)
        dataset_id = "test_db"
        sym = "DEMO_A"

        # Newer quote (10:05)
        new_payload = {"bids": [[50000, 100]], "asks": [[50100, 100]], "session": "continuous"}
        data.save_latest_market_event(
            dataset_id, sym, "quote", new_payload,
            event_time="2026-11-19T10:05:00+07:00", received_at="2026-11-19T10:05:01+07:00", db_path=db_path
        )

        # Late-arriving older quote (10:02)
        old_payload = {"bids": [[49000, 100]], "asks": [[50500, 100]], "session": "continuous"}
        updated = data.save_latest_market_event(
            dataset_id, sym, "quote", old_payload,
            event_time="2026-11-19T10:02:00+07:00", received_at="2026-11-19T10:05:05+07:00", db_path=db_path
        )

        assert updated is False  # Must be rejected from overwriting latest_market

        # Verify latest_market still has the 50000 quote
        snap = data.build_snapshot_from_db(dataset_id, db_path=db_path)
        assert snap["quotes"][sym]["bids"][0][0] == 50000
    finally:
        if os.path.exists(db_path):
            os.remove(db_path)


def test_regression_volume_none_is_preserved_as_null():
    """Regression test: Missing volume must be stored as NULL/None, NOT coerced to 0."""
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = f.name

    try:
        data.init_db(db_path)
        bar = {
            "symbol": "DEMO_A",
            "trading_date": "2026-11-01",
            "open": 50000,
            "high": 50000,
            "low": 50000,
            "close": 50000,
            "volume": None,  # Missing volume
        }
        data.save_daily_bars([bar], dataset_id="test_db", db_path=db_path)

        df = data.get_daily_bars(symbol="DEMO_A", dataset_id="test_db", db_path=db_path)
        assert len(df) == 1
        assert df.iloc[0]["volume"] is None or pytest.isna(df.iloc[0]["volume"])
    finally:
        if os.path.exists(db_path):
            os.remove(db_path)


def test_regression_stream_mock_dispatches_and_saves():
    """Regression test: Mock stream transport thực sự phát event và được lưu vào stream.jsonl và SQLite."""
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f_db:
        db_path = f_db.name
    with tempfile.NamedTemporaryFile(suffix=".jsonl", delete=False) as f_jl:
        jsonl_path = f_jl.name

    try:
        data.init_db(db_path)

        class MockTransport:
            def __init__(self):
                self.messages = [
                    json.dumps({
                        "dataType": "quote",
                        "symbol": "SSI",
                        "bids": [[35000, 1000], [34900, 2000]],
                        "asks": [[35100, 1000], [35200, 2000]],
                        "time": "2026-11-19T10:00:00+07:00",
                        "session": "continuous",
                    }),
                    json.dumps({
                        "dataType": "trade",
                        "symbol": "SSI",
                        "price": 35050,
                        "volume": 500,
                        "time": "2026-11-19T10:00:05+07:00",
                    }),
                ]
            def subscribe(self, symbols):
                pass
            def poll_message(self, timeout=0.1):
                return self.messages.pop(0) if self.messages else None

        class DummyConfig:
            SSI_API_KEY = "key"
            SSI_API_SECRET = "secret"
            SSI_CONSUMER_ID = ""
            SSI_CONSUMER_SECRET = ""
            SSI_BASE_URL = "https://mock.ssi.com.vn"
            SSI_STREAM_URL = "wss://mock.ssi.com.vn"
            def has_ssi_credentials(self):
                return True
            def get_redacted_config(self):
                return {}

        client = SSIClient(DummyConfig())
        client.access_token = "mock_token"
        client.token_expiry = time.time() + 3600
        client.state = "authenticated"

        received_events = []
        def on_event(ev):
            received_events.append(ev)
            data.append_stream_event(ev, jsonl_path=jsonl_path)
            data.save_latest_market_event(
                dataset_id=ev["dataset_id"],
                symbol=ev["symbol"],
                kind=ev["kind"],
                payload=ev["payload"],
                event_time=ev["event_time"],
                received_at=ev["received_at"],
                db_path=db_path,
            )

        mock_tp = MockTransport()
        count = 0
        def stop_check():
            nonlocal count
            count += 1
            return count > 5 or len(received_events) >= 2

        client.stream(["SSI"], on_event, stop_check=stop_check, custom_ws_client=mock_tp)

        assert len(received_events) == 2
        assert received_events[0]["kind"] == "quote"
        assert received_events[1]["kind"] == "trade"
        assert received_events[1]["payload"]["price_vnd"] == 35050.0

        # Verify saved in JSONL
        events_read = data.read_stream_events(jsonl_path=jsonl_path)
        assert len(events_read) == 2

        # Verify saved in SQLite snapshot
        snap = data.build_snapshot_from_db(dataset_id="ssi_live", db_path=db_path)
        assert "SSI" in snap["prices"]
        assert snap["prices"]["SSI"]["price_vnd"] == 35050.0
    finally:
        if os.path.exists(db_path):
            os.remove(db_path)
        if os.path.exists(jsonl_path):
            os.remove(jsonl_path)


def test_ssi_v3_auth_payload_and_endpoint(monkeypatch):
    """Test SSI FastConnect V3: Endpoint is /api/v3/auth/token and payload uses apiKey & apiSecret."""
    class DummyConfig:
        SSI_API_KEY = "my_api_key_v3"
        SSI_API_SECRET = "my_api_secret_v3"
        SSI_CONSUMER_ID = ""
        SSI_CONSUMER_SECRET = ""
        SSI_BASE_URL = "https://api.ssi.com.vn"
        SSI_STREAM_URL = "wss://stream.ssi.com.vn/ws/v3"
        def has_ssi_credentials(self):
            return True
        def get_redacted_config(self):
            return {}

    client = SSIClient(DummyConfig())
    captured_call = {}

    class MockResponse:
        status_code = 200
        def json(self):
            return {
                "tokenType": "Bearer",
                "accessToken": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.dummy_v3_token",
                "expiresAt": int((time.time() + 3600) * 1000),
            }

    def mock_post(url, json=None, headers=None):
        captured_call["url"] = url
        captured_call["json"] = json
        captured_call["headers"] = headers
        return MockResponse()

    monkeypatch.setattr(client._http_client, "post", mock_post)
    success = client.connect()

    assert success is True
    assert client.state == "authenticated"
    assert client.access_token == "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.dummy_v3_token"
    assert captured_call["url"] == "https://api.ssi.com.vn/api/v3/auth/token"
    assert captured_call["json"] == {"apiKey": "my_api_key_v3", "apiSecret": "my_api_secret_v3"}
    assert "consumerID" not in captured_call["json"]


def test_ssi_v3_stream_parser_envelope():
    """Test SSI FastConnect V3: Parser handles official channel DATA topics trade.SYM@tick and quote.SYM."""
    client = SSIClient()

    # 1. Trade message
    v3_trade = {
        "channel": "DATA",
        "topic": "trade.SSI@tick",
        "data": {
            "RType": "X-TRADE",
            "TradingDate": "20/11/2026",
            "Time": "14:30:05",
            "Symbol": "SSI",
            "Price": 28500.0,
            "Volume": 1500,
            "Sequence": 10502,
        }
    }
    trade_ev = client.parse_market_stream_message(v3_trade)
    assert trade_ev is not None
    assert trade_ev["kind"] == "trade"
    assert trade_ev["symbol"] == "SSI"
    assert trade_ev["payload"]["price_vnd"] == 28500.0
    assert trade_ev["payload"]["volume"] == 1500
    assert trade_ev["sequence"] == 10502

    # 2. Quote message with BidPrice1..3 / AskPrice1..3
    v3_quote = {
        "channel": "DATA",
        "topic": "quote.SSI",
        "data": {
            "RType": "X-QUOTE",
            "t": "2026/11/20 14:30:05",
            "Symbol": "SSI",
            "BidPrice1": 28450.0,
            "BidVol1": 2000,
            "BidPrice2": 28400.0,
            "BidVol2": 3500,
            "AskPrice1": 28500.0,
            "AskVol1": 1800,
            "AskPrice2": 28550.0,
            "AskVol2": 4200,
            "Session": "continuous",
            "Sequence": 10503,
        }
    }
    quote_ev = client.parse_market_stream_message(v3_quote)
    assert quote_ev is not None
    assert quote_ev["kind"] == "quote"
    assert quote_ev["symbol"] == "SSI"
    assert quote_ev["payload"]["bids"] == [[28450.0, 2000], [28400.0, 3500]]
    assert quote_ev["payload"]["asks"] == [[28500.0, 1800], [28550.0, 4200]]
    assert quote_ev["payload"]["session"] == "continuous"


def test_ssi_v3_daily_bars_mapping(monkeypatch):
    """Test SSI FastConnect V3: securitiesSummary mapping maps open/high/low/close/totalMatch directly in VND."""
    client = SSIClient()
    client.access_token = "mock_v3_token"
    client.token_expiry = time.time() + 3600
    client.state = "authenticated"

    class MockResponse:
        status_code = 200
        def json(self):
            return {
                "code": 200,
                "msg": "",
                "data": [
                    {
                        "symbol": "SSI",
                        "tradingDate": "2026/11/18",
                        "open": "28100",
                        "high": "28600",
                        "low": "28000",
                        "close": "28500",
                        "totalMatch": "15200000",
                    }
                ],
                "pagesCount": 1,
            }

    monkeypatch.setattr(client._http_client, "get", lambda *args, **kwargs: MockResponse())

    bars = client.get_daily_bars("SSI", "2026-11-01", "2026-11-18")
    assert len(bars) == 1
    b = bars[0]
    assert b["symbol"] == "SSI"
    assert b["trading_date"] == "2026-11-18"
    assert b["open"] == 28100.0
    assert b["close"] == 28500.0
    assert b["volume"] == 15200000.0

