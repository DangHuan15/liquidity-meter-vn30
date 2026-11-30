from datetime import datetime
import json

import settings
from API.ssi import SSIClient
from backend import data, universe, watchlist


def _seed_stocks(db, symbols):
    data.save_securities([
        {"symbol": symbol, "symbol_name_vi": symbol, "symbol_name_en": symbol,
         "board": "HOSE", "stock_type": "Stock", "lot_size": 100,
         "icb_code": "", "icb_name": "", "updated_at": data.get_current_iso_time()}
        for symbol in symbols
    ], db)


def test_universe_migration_is_idempotent_and_preserves_existing_rows(tmp_path):
    db = tmp_path / "u.db"
    data.init_db(db)
    data.save_portfolio({"id": "p", "name": "P", "cash_vnd": 0, "positions": []}, db)
    data.init_db(db)
    data.init_db(db)
    assert data.get_portfolio("p", db)["id"] == "p"
    data.record_universe_sync("VN30", ["SSI"], status="success", db_path=db)
    assert data.get_active_universe_symbols("VN30", db) == ["SSI"]


def test_successful_sync_records_exact_verified_vn30(tmp_path):
    db = tmp_path / "u.db"
    data.init_db(db)
    symbols = [f"S{i:02d}" for i in range(30)]
    _seed_stocks(db, symbols)
    class Client:
        last_rate_limit = {"limit": "10", "remaining": "9", "reset": "1"}
        def get_index_components(self, *args, **kwargs): return symbols
        def _all_secrets(self): return []
    result = universe.sync_collection_universe(
        Client(), "VN30", db_path=db,
        now=datetime(2026, 11, 25, 8, 0, tzinfo=settings.APP_TZ),
    )
    assert result["status"] == "success"
    assert data.get_active_universe_symbols("VN30", db) == symbols
    assert data.get_latest_universe_sync("VN30", db)["member_count"] == 30


def test_failed_sync_uses_last_valid_cache_without_deactivation(tmp_path):
    db = tmp_path / "u.db"
    data.init_db(db)
    symbols = [f"S{i:02d}" for i in range(30)]
    _seed_stocks(db, symbols)
    data.record_universe_sync("VN30", symbols, status="success", db_path=db)
    class Client:
        last_rate_limit = {}
        def get_index_components(self, *args, **kwargs): raise RuntimeError("offline")
        def _all_secrets(self): return []
    result = universe.sync_collection_universe(Client(), "VN30", db_path=db)
    assert result["status"] == "cached"
    assert result["symbols"] == symbols
    assert data.get_active_universe_symbols("VN30", db) == symbols


def test_membership_change_is_deferred_during_continuous_session(tmp_path):
    db = tmp_path / "u.db"
    data.init_db(db)
    old = [f"S{i:02d}" for i in range(30)]
    new = old[1:] + ["NEW"]
    _seed_stocks(db, sorted(set(old + new)))
    data.record_universe_sync("VN30", old, status="success", db_path=db)
    class Client:
        last_rate_limit = {}
        def get_index_components(self, *args, **kwargs): return new
        def _all_secrets(self): return []
    result = universe.sync_collection_universe(
        Client(), "VN30", db_path=db,
        now=datetime(2026, 11, 25, 10, 0, tzinfo=settings.APP_TZ),
    )
    assert result["status"] == "deferred"
    assert data.get_active_universe_symbols("VN30", db) == old


def test_index_component_parser_and_index_subscription_topics(monkeypatch):
    client = SSIClient()
    client.state = "authenticated"
    client.access_token = "fake"
    client.token_expiry = 9999999999
    symbols = [f"S{i:02d}" for i in range(30)]
    class Response:
        status_code = 200
        headers = {"X-RATELIMIT-LIMIT": "20", "X-RATELIMIT-REMAINING": "19"}
        def json(self): return [{"symbol": s, "board": "HOSE"} for s in symbols]
    captured = {}
    def fake_get(url, **kwargs):
        captured["url"] = url
        captured["params"] = kwargs.get("params")
        return Response()
    monkeypatch.setattr(client._http_client, "get", fake_get)
    assert client.get_index_components("VN30") == symbols
    assert captured["url"].endswith("/api/v3/data/securitiesByBoard")
    assert captured["params"] == {"index": "VN30"}
    assert client.last_rate_limit["remaining"] == "19"
    client.close()


def test_index_subscription_uses_constituent_topics(monkeypatch):
    client = SSIClient()
    client.state = "authenticated"
    client.access_token = "fake"
    client.token_expiry = 9999999999

    class StopAfterSubscribe:
        sent = []
        async def __aenter__(self): return self
        async def __aexit__(self, *args): return None
        async def send(self, value):
            self.sent.append(json.loads(value))
        async def recv(self): return json.dumps({"method": "PING"})

    transport = StopAfterSubscribe()
    monkeypatch.setattr("websockets.connect", lambda *a, **k: transport)
    calls = {"count": 0}
    def stop_check():
        calls["count"] += 1
        return calls["count"] >= 3
    client.stream([], lambda event: None, stop_check, index_code="VN30")
    subscribe = next(msg for msg in transport.sent if msg.get("method") == "SUBSCRIBE")
    assert subscribe["topics"] == ["trade.vn30@*", "quote.vn30@*"]
    client.close()


def test_outside_vn30_is_not_scored_even_if_old_quote_exists(tmp_path):
    db = tmp_path / "u.db"
    data.init_db(db)
    data.record_universe_sync("VN30", ["SSI"], status="success", db_path=db)
    now = data.get_current_iso_time()
    quote = {"bids": [[10000, 100]], "asks": [[10100, 100]],
             "event_time": now, "session": "continuous", "is_stale": False}
    row = watchlist.analyze({"as_of": now, "quotes": {"AAA": quote}}, ["AAA"],
                            {"events": [], "duplicates": 0}, db)[0]
    assert row["score"] is None
    assert not row["in_collection_universe"]
    assert "ngoài phạm vi VN30" in row["reason"]


def test_stream_rotation_archives_without_deleting(tmp_path):
    path = tmp_path / "stream.jsonl"
    first = {"dataset_id": "ssi_live", "received_at": "2026-11-24T14:00:00+07:00"}
    second = {"dataset_id": "ssi_live", "received_at": "2026-11-25T09:00:00+07:00"}
    data.append_stream_event(first, path)
    data.append_stream_event(second, path)
    archives = list((tmp_path / "archive").glob("stream-2026-11-24*.jsonl"))
    assert len(archives) == 1
    assert json.loads(archives[0].read_text(encoding="utf-8"))["received_at"].startswith("2026-11-24")
    assert json.loads(path.read_text(encoding="utf-8"))["received_at"].startswith("2026-11-25")
