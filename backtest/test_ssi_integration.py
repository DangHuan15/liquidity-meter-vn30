"""Regression coverage for real SSI schemas and persistence; no credentials/network."""
import json
import time
from types import SimpleNamespace
import pytest
from API.ssi import SSIClient
from backend import data, portfolio

@pytest.fixture
def client():
    c = SSIClient()
    yield c
    c.close()

def trade(t="2026/07/29 09:15:32", price="45500", qty="1000"):
    return {"channel":"DATA", "topic":"trade.SSI@tick", "data":{"s":"SSI", "t":t, "p":price, "q":qty, "v":"1250000"}}

def test_documented_trade_roundtrip(client, tmp_path):
    ev = client.parse_market_stream_message(trade())
    assert ev["event_time"] == "2026-07-29T09:15:32+07:00"
    assert ev["payload"]["price_vnd"] == 45500
    assert ev["payload"]["volume"] == 1000
    assert ev["payload"]["total_volume"] == 1250000
    assert ev["raw"] == trade()
    db, stream = tmp_path/"s.db", tmp_path/"s.jsonl"
    data.init_db(db)
    data.append_stream_event(ev, stream)
    data.save_latest_market_event("ssi_live", "SSI", "trade", ev["payload"], ev["event_time"], ev["received_at"], db, sequence=3)
    assert data.build_snapshot_from_db("ssi_live", db_path=db)["prices"]["SSI"]["price_vnd"] == 45500
    assert data.build_snapshot_from_db("demo_v1", db_path=db)["prices"] == {}
    assert data.read_stream_events(stream)[0]["raw"] == trade()

def test_documented_quote_units_order_and_timestamp(client):
    ev=client.parse_market_stream_message({"topic":"quote.SSI", "data":{"s":"SSI", "t":"2026/07/29 09:15:32", "bids":[["45.40","1500"],["45.45","3200"]], "asks":[["45.55","1900"],["45.50","2800"]]}})
    assert ev["payload"]["bids"][0] == [45450,3200]
    assert ev["payload"]["asks"][0] == [45500,2800]
    assert ev["event_time"] == "2026-07-29T09:15:32+07:00"
    assert ev["payload"]["session"] == "continuous"

@pytest.mark.parametrize("price,qty,t", [("nan","100","2026/07/29 09:15:32"),("inf","100","2026/07/29 09:15:32"),("45500","1.5","2026/07/29 09:15:32"),("45500","-1","2026/07/29 09:15:32"),("45500","100","bad")])
def test_malformed_frames_are_skipped(client,price,qty,t):
    assert client.parse_market_stream_message(trade(t,price,qty)) is None

def test_zero_quantity_is_not_cumulative_volume(client):
    assert client.parse_market_stream_message(trade(qty="0"))["payload"]["volume"] == 0

def test_heartbeat_has_correct_channel_and_server_time(client):
    assert client.heartbeat_response({"method":"PING", "channel":"HEARTBEAT", "time":"29-07-2026 09-15-32"}) == {"method":"PONG", "channel":"HEARTBEAT", "time":"29-07-2026 09-15-32"}
    assert client.heartbeat_response({"method":"PONG"}) is None

@pytest.mark.parametrize("qty", [1.9, float("inf"),float("nan"),True,-1])
def test_invalid_quantity_never_truncates_or_crashes(qty):
    assert portfolio.validate_portfolio_dict({"id":"p", "cash_vnd":0, "positions":[{"symbol":"SSI","quantity":qty,"average_cost_vnd":None}]})

def test_equal_timestamp_sequence_cannot_regress(tmp_path):
    db=tmp_path/"s.db"
    data.init_db(db)
    t="2026-07-29T09:15:32+07:00"
    data.save_latest_market_event("ssi_live","SSI","trade",{"price_vnd":45500},t,t,db,sequence=8)
    assert not data.save_latest_market_event("ssi_live","SSI","trade",{"price_vnd":40000},t,t,db,sequence=7)

def test_real_websocket_loop_sends_heartbeat_and_dispatches(client, monkeypatch):
    import websockets
    messages=[{"method":"PING","channel":"HEARTBEAT","time":"29-07-2026 09-15-32"},trade()]
    sent, received, states = [], [], []
    class Socket:
        async def __aenter__(self): return self
        async def __aexit__(self,*args): pass
        async def send(self, raw): sent.append(json.loads(raw))
        async def recv(self): return json.dumps(messages.pop(0))
    monkeypatch.setattr(websockets,"connect",lambda *args,**kwargs:Socket())
    monkeypatch.setattr(client,"_get_auth_headers",lambda:{"Authorization":"Bearer fake"})
    client.token_expiry=time.time()+3600
    client.stream(["SSI"],received.append,lambda:len(received)>=1,on_status=lambda state,error=None:states.append(state))
    assert sent[0]["method"] == "SUBSCRIBE"
    assert sent[1]["channel"] == "HEARTBEAT"
    assert sent[-1]["method"] == "UNSUBSCRIBE"
    assert received[0]["payload"]["price_vnd"] == 45500
    assert states[0] == "stream_connected" and states[-1] == "stopped"

def test_missing_source_time_is_not_replaced_with_now(client):
    msg = trade()
    del msg["data"]["t"]
    assert client.parse_market_stream_message(msg) is None

def test_auth_accepts_unix_seconds_expiry(client, monkeypatch):
    client.cfg = SimpleNamespace(has_ssi_credentials=lambda:True)
    expiry = int(time.time()) + 120
    class Response:
        status_code=200
        def json(self): return {"accessToken":"fake", "expiresAt":expiry}
    monkeypatch.setattr(client._http_client,"post",lambda *a,**k:Response())
    client.connect()
    assert abs(client.token_expiry-expiry) < 1


def test_quote_unit_cross_check_with_reference_prices(client):
    # Scenario A: Reference price exists at 130,000 VND (e.g. FPT).
    # Feed sends short-form quote prices in thousand VND (131.0).
    client.reference_prices["FPT"] = 130000.0
    quote_msg_thousand = {
        "topic": "quote.FPT",
        "data": {
            "s": "FPT",
            "t": "2026/07/29 09:15:32",
            "bids": [["131.0", "1000"]],
            "asks": [["131.5", "1500"]],
        },
    }
    ev = client.parse_market_stream_message(quote_msg_thousand)
    assert ev["payload"]["bids"][0][0] == 131000.0
    assert ev["payload"]["asks"][0][0] == 131500.0

    # Scenario B: Feed sends quote prices ALREADY in full VND (131000.0).
    quote_msg_vnd = {
        "topic": "quote.FPT",
        "data": {
            "s": "FPT",
            "t": "2026/07/29 09:15:32",
            "bids": [["131000.0", "1000"]],
            "asks": [["131500.0", "1500"]],
        },
    }
    ev_vnd = client.parse_market_stream_message(quote_msg_vnd)
    assert ev_vnd["payload"]["bids"][0][0] == 131000.0
    assert ev_vnd["payload"]["asks"][0][0] == 131500.0


def test_depth_chart_renders_gracefully_with_stale_or_empty_quote():
    from frontend import charts
    # Case 1: None quote
    fig1 = charts.create_depth_chart(None)
    assert fig1 is not None

    # Case 2: Stale quote with levels
    stale_quote = {
        "bids": [[130000, 1000]],
        "asks": [[131000, 1200]],
        "is_stale": True,
    }
    fig2 = charts.create_depth_chart(stale_quote)
    assert len(fig2.data) == 2


def test_default_portfolio_excludes_demo(tmp_path):
    from frontend import dashboard
    db = tmp_path / "test.db"
    data.init_db(db)
    # Save a demo portfolio and an SSI portfolio
    data.save_portfolio({"id": "demo_test", "name": "Demo", "cash_vnd": 100, "positions": [{"symbol": "DEMO_A", "quantity": 10}]}, db_path=db)
    data.save_portfolio({"id": "ssi_custom", "name": "SSI Custom", "cash_vnd": 100, "positions": [{"symbol": "FPT", "quantity": 10}]}, db_path=db)

    pf = dashboard.default_portfolio(db_path=db)
    assert pf["id"] == "ssi_custom"
    assert not any(pos["symbol"].startswith("DEMO_") for pos in pf["positions"])
