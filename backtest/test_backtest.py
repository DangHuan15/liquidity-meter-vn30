"""Unit tests for backtest engine and replay logic with regression verification."""
import numpy as np
import pandas as pd
import pytest
from backtest import engine


def test_buy_and_hold_exact_spec_case():
    """Spec test:

    Một cổ phiếu quantity=10; cash=500:
    - Close=[100, 110, 99].
    - NAV=[1500, 1600, 1490].
    - Return lũy kế cuối = 1490/1500-1.
    - Max drawdown = 1490/1600-1 = -6.875%.
    - Không đọc dữ liệu sau ngày kết thúc.
    - Thiếu close ở giữa -> NAV mốc đó N/A, không phát daily return xuyên gap.
    """
    bars_data = [
        {"trading_date": "2026-11-01", "symbol": "TEST", "close": 100.0},
        {"trading_date": "2026-11-02", "symbol": "TEST", "close": 110.0},
        {"trading_date": "2026-11-03", "symbol": "TEST", "close": 99.0},
        {"trading_date": "2026-11-04", "symbol": "TEST", "close": 200.0},
    ]
    df = pd.DataFrame(bars_data)
    positions = {"TEST": 10}
    cash = 500.0

    res = engine.run_buy_and_hold(positions, cash, df, start_date="2026-11-01", end_date="2026-11-03")

    assert res["status"] == "valid"
    assert res["initial_nav"] == pytest.approx(1500.0)
    assert res["final_nav"] == pytest.approx(1490.0)
    assert res["cumulative_return"] == pytest.approx(1490.0 / 1500.0 - 1.0)
    assert res["max_drawdown"] == pytest.approx(-0.06875)

    assert res["bars_count"] == 3
    result_df = res["result_df"]
    assert list(result_df["trading_date"]) == ["2026-11-01", "2026-11-02", "2026-11-03"]
    assert list(result_df["nav"]) == [1500.0, 1600.0, 1490.0]


def test_buy_and_hold_gap_handling():
    """Verify that a missing price session keeps NAV as NaN and doesn't emit return across the gap."""
    bars_data = [
        {"trading_date": "2026-11-01", "symbol": "A", "close": 100.0},
        {"trading_date": "2026-11-01", "symbol": "B", "close": 200.0},
        {"trading_date": "2026-11-02", "symbol": "A", "close": 110.0},
        {"trading_date": "2026-11-02", "symbol": "B", "close": np.nan},
        {"trading_date": "2026-11-03", "symbol": "A", "close": 120.0},
        {"trading_date": "2026-11-03", "symbol": "B", "close": 210.0},
    ]
    df = pd.DataFrame(bars_data)
    positions = {"A": 10, "B": 5}
    cash = 1000.0

    res = engine.run_buy_and_hold(positions, cash, df, start_date="2026-11-01", end_date="2026-11-03")

    assert res["status"] == "valid"
    result_df = res["result_df"]
    assert np.isnan(result_df.loc[result_df["trading_date"] == "2026-11-02", "nav"].values[0])
    assert result_df.loc[result_df["trading_date"] == "2026-11-03", "daily_return"].values[0] is None


def test_portfolio_comparison():
    """Two portfolios must start with the same budget and identical initial NAV_0."""
    bars_data = [
        {"trading_date": "2026-11-01", "symbol": "A", "close": 100.0},
        {"trading_date": "2026-11-01", "symbol": "B", "close": 50.0},
        {"trading_date": "2026-11-02", "symbol": "A", "close": 110.0},
        {"trading_date": "2026-11-02", "symbol": "B", "close": 45.0},
    ]
    df = pd.DataFrame(bars_data)
    pos_a = {"A": 500}
    pos_b = {"B": 1000}
    budget = 100000.0

    comp = engine.compare_portfolios(pos_a, pos_b, total_budget=budget, bars_df=df, buy_fee=0.001)

    assert comp["status"] == "valid"
    assert comp["portfolio_a"]["nav_0"] == pytest.approx(comp["portfolio_b"]["nav_0"])
    assert comp["portfolio_a"]["fees"] == pytest.approx(50.0)
    assert comp["portfolio_b"]["fees"] == pytest.approx(50.0)


def test_point_in_time_replay():
    """Test strictly point-in-time replay without lookahead, handling late-arriving events."""
    events = [
        {
            "sequence": 1,
            "received_at": "2026-11-19T10:00:00+07:00",
            "event_time": "2026-11-19T10:00:00+07:00",
            "kind": "quote",
            "symbol": "DEMO_A",
            "payload": {"bids": [[50000, 100]], "asks": [[50200, 100]]},
        },
        {
            "sequence": 2,
            "received_at": "2026-11-19T10:01:00+07:00",
            "event_time": "2026-11-19T10:01:00+07:00",
            "kind": "price",
            "symbol": "DEMO_A",
            "payload": {"price_vnd": 50100},
        },
        {
            "sequence": 3,
            "received_at": "2026-11-19T10:05:00+07:00",
            "event_time": "2026-11-19T10:05:00+07:00",
            "kind": "price",
            "symbol": "DEMO_A",
            "payload": {"price_vnd": 60000},
        },
        {
            "sequence": 4,
            "received_at": "2026-11-19T10:02:00+07:00",
            "event_time": "2026-11-19T09:59:00+07:00",
            "kind": "quote",
            "symbol": "DEMO_A",
            "payload": {"bids": [[49000, 10]], "asks": [[51000, 10]]},
        },
    ]

    res = engine.replay_events(events, received_cutoff="2026-11-19T10:03:00+07:00")
    assert res["status"] == "valid"
    assert res["processed_events_count"] == 3
    assert res["prices"]["DEMO_A"]["price_vnd"] == 50100.0
    assert res["quotes"]["DEMO_A"]["bids"][0][0] == 50000


# ==============================================================================
# REGRESSION TESTS
# ==============================================================================

def test_regression_missing_symbol_in_backtest_does_not_raise_keyerror():
    """Regression test: Backtest containing a symbol with zero history returns a clear error instead of KeyError."""
    bars_data = [
        {"trading_date": "2026-11-01", "symbol": "A", "close": 100.0},
    ]
    df = pd.DataFrame(bars_data)
    # Positions contains 'MISSING_SYM' not present in df
    positions = {"A": 100, "MISSING_SYM": 50}

    res = engine.run_buy_and_hold(positions, 10000.0, df)
    assert res["status"] == "error"
    assert "Thiếu dữ liệu lịch sử" in res["reason"]
    assert "MISSING_SYM" in res["reason"]


def test_regression_fees_reflected_in_portfolio_comparison():
    """Regression test: Initial buy fees must reduce net_return_on_budget compared to gross return."""
    bars_data = [
        {"trading_date": "2026-11-01", "symbol": "A", "close": 100.0},
        {"trading_date": "2026-11-01", "symbol": "B", "close": 50.0},
        {"trading_date": "2026-11-02", "symbol": "A", "close": 100.0},  # Flat price
        {"trading_date": "2026-11-02", "symbol": "B", "close": 50.0},   # Flat price
    ]
    df = pd.DataFrame(bars_data)
    pos_a = {"A": 500}
    pos_b = {"B": 1000}
    budget = 100000.0

    # 1% buy fee: cost = 50000, fee = 500
    comp = engine.compare_portfolios(pos_a, pos_b, total_budget=budget, bars_df=df, buy_fee=0.01)

    assert comp["status"] == "valid"
    p_a = comp["portfolio_a"]
    assert p_a["fees"] == pytest.approx(500.0)
    # Because prices are flat, final_nav = 99500 (100000 - 500 fee)
    # Net return on budget = (99500 - 100000) / 100000 = -0.5%
    assert p_a["net_return_on_budget"] == pytest.approx(-0.005)
    # Cumulative return on NAV_0 (99500 / 99500 - 1) = 0.0
    assert p_a["cumulative_return"] == pytest.approx(0.0)


def test_regression_replay_strictly_isolates_datasets():
    """Regression test: Replay ignores events belonging to other datasets (never mixes demo and ssi)."""
    events = [
        {
            "dataset_id": "demo_v1",
            "received_at": "2026-11-19T10:00:00+07:00",
            "event_time": "2026-11-19T10:00:00+07:00",
            "kind": "price",
            "symbol": "DEMO_A",
            "payload": {"price_vnd": 50000},
        },
        {
            "dataset_id": "ssi_live",
            "received_at": "2026-11-19T10:00:01+07:00",
            "event_time": "2026-11-19T10:00:01+07:00",
            "kind": "price",
            "symbol": "SSI_STOCK",
            "payload": {"price_vnd": 35000},
        },
    ]

    # Replay specifically for ssi_live
    res = engine.replay_events(events, dataset_id="ssi_live")
    assert "SSI_STOCK" in res["prices"]
    assert "DEMO_A" not in res["prices"]  # Demo event must be excluded
    assert res["processed_events_count"] == 1
