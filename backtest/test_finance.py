"""Unit tests for financial calculations adhering to Spec Section 9 and Regression rules."""
import math
import pytest
from backend import finance


def test_portfolio_valuation_and_concentration():
    """Spec test:

    A: quantity=1000, price=50000, cost=40000.
    B: quantity=2000, price=25000, cost=30000.
    Cash=20000000.
    Expected:
    - Equity=100000000; NAV=120000000.
    - PnL_A=10000000; PnL_B=-10000000; tổng=0.
    - e_A=e_B=0.5; HHI=0.5; EffectiveN=2.
    - Cash weight=1/6.
    """
    portfolio = {
        "id": "spec_test",
        "cash_vnd": 20000000,
        "positions": [
            {"symbol": "A", "quantity": 1000, "average_cost_vnd": 40000},
            {"symbol": "B", "quantity": 2000, "average_cost_vnd": 30000},
        ],
    }
    snapshot = {
        "prices": {
            "A": {"price_vnd": 50000, "price_type": "last"},
            "B": {"price_vnd": 25000, "price_type": "last"},
        }
    }

    res = finance.calculate_portfolio(portfolio, snapshot)

    assert res["is_complete"] is True
    assert res["equity"] == pytest.approx(100000000.0)
    assert res["nav"] == pytest.approx(120000000.0)
    assert res["cash_weight"] == pytest.approx(1.0 / 6.0)

    # Individual position checks
    pos_map = {p["symbol"]: p for p in res["positions"]}
    assert pos_map["A"]["pnl_vnd"] == pytest.approx(10000000.0)
    assert pos_map["B"]["pnl_vnd"] == pytest.approx(-10000000.0)
    assert res["unrealized_pnl"] == pytest.approx(0.0)

    # Concentration checks
    conc = res["concentration"]
    assert conc["weights"]["A"] == pytest.approx(0.5)
    assert conc["weights"]["B"] == pytest.approx(0.5)
    assert conc["hhi"] == pytest.approx(0.5)
    assert conc["effective_n"] == pytest.approx(2.0)
    assert conc["top1"] == pytest.approx(0.5)


def test_order_book_metrics_and_simulation():
    """Spec test:

    Bids: [[49900,1000],[49800,2000],[49700,3000]].
    Asks: [[50100,1000],[50200,2000],[50300,3000]].
    - Mid=50000; spread=40 bps; depth hai phía=6000; imbalance=0.
    - Bán 1500: proceeds=74800000; VWAP=49866.6666667.
    - Bán 7000: covered=6000; uncovered=1000; không trả full-position proceeds.
    - Thiếu bid: không có spread hoặc kết quả bán toàn bộ.
    """
    quote = {
        "bids": [[49900, 1000], [49800, 2000], [49700, 3000]],
        "asks": [[50100, 1000], [50200, 2000], [50300, 3000]],
        "session": "continuous",
    }

    # 1. Book metrics
    bm = finance.calculate_book_metrics(quote, k=3)
    assert bm["status"] == "valid"
    assert bm["mid"] == pytest.approx(50000.0)
    assert bm["spread_bps"] == pytest.approx(40.0)
    assert bm["bid_depth"] == 6000
    assert bm["ask_depth"] == 6000
    assert bm["imbalance"] == pytest.approx(0.0)

    # 2. Sweep sell 1500 shares
    sim_1500 = finance.simulate_book_sale(1500, quote)
    assert sim_1500["status"] == "full_fill"
    assert sim_1500["covered_qty"] == 1500
    assert sim_1500["uncovered_qty"] == 0
    assert sim_1500["covered_notional"] == pytest.approx(74800000.0)
    assert sim_1500["covered_vwap"] == pytest.approx(49866.6666667)

    # 3. Sweep sell 7000 shares
    sim_7000 = finance.simulate_book_sale(7000, quote)
    assert sim_7000["status"] == "partial_fill"
    assert sim_7000["covered_qty"] == 6000
    assert sim_7000["uncovered_qty"] == 1000
    assert sim_7000["covered_notional"] == pytest.approx(1000 * 49900 + 2000 * 49800 + 3000 * 49700)

    # 4. Missing bid side (slippage must be None, not inventing mid=best_bid)
    quote_no_bid = {"bids": [], "asks": [[50100, 1000]], "session": "continuous"}
    bm_no_bid = finance.calculate_book_metrics(quote_no_bid)
    assert bm_no_bid["status"] == "one_sided"

    sim_no_bid = finance.simulate_book_sale(1000, quote_no_bid)
    assert sim_no_bid["status"] == "no_bids"
    assert sim_no_bid["uncovered_qty"] == 1000
    assert sim_no_bid["slippage_bps"] is None


def test_adv_and_stress():
    """Spec test:

    ADV=100000, quantity=20000, participation=0.1:
    - PositionToADV=20%; days=2.
    - ADV multiplier=0.5 -> days=4.
    - ADV=0 và q>0 -> không ước tính được.
    Với danh mục trên, A shock=-10%, B=-20%:
    - Loss=15000000; NAV_stress=105000000; LossRate=12.5%.
    """
    # 20 bars with 100,000 volume each
    history_bars = [{"trading_date": f"2026-10-{i:02d}", "volume": 100000.0} for i in range(1, 21)]

    # Normal ADV
    liq_normal = finance.calculate_liquidity(
        symbol="TEST",
        quantity=20000,
        quote=None,
        history_bars=history_bars,
        participation=0.10,
        adv_multiplier=1.0,
    )
    assert liq_normal["adv20"] == pytest.approx(100000.0)
    assert liq_normal["position_to_adv"] == pytest.approx(0.20)
    assert liq_normal["days_to_liquidate"] == pytest.approx(2.0)

    # Stressed ADV (multiplier 0.5)
    liq_stressed = finance.calculate_liquidity(
        symbol="TEST",
        quantity=20000,
        quote=None,
        history_bars=history_bars,
        participation=0.10,
        adv_multiplier=0.5,
    )
    assert liq_stressed["days_to_liquidate"] == pytest.approx(4.0)

    # Zero ADV with positive quantity
    zero_bars = [{"trading_date": "2026-10-01", "volume": 0.0}]
    liq_zero = finance.calculate_liquidity("TEST", 20000, None, zero_bars)
    assert liq_zero["days_to_liquidate"] is None

    # Stress testing portfolio
    portfolio = {
        "id": "spec_stress",
        "cash_vnd": 20000000,
        "positions": [
            {"symbol": "A", "quantity": 1000, "average_cost_vnd": 40000},
            {"symbol": "B", "quantity": 2000, "average_cost_vnd": 30000},
        ],
    }
    snapshot = {
        "prices": {
            "A": {"price_vnd": 50000, "price_type": "last"},
            "B": {"price_vnd": 25000, "price_type": "last"},
        }
    }
    shocks = {"A": -0.10, "B": -0.20}

    stress_res = finance.run_stress(portfolio, snapshot, shocks)
    assert stress_res["status"] == "valid"
    assert stress_res["loss_price"] == pytest.approx(15000000.0)
    assert stress_res["nav_stress"] == pytest.approx(105000000.0)
    assert stress_res["loss_rate"] == pytest.approx(0.125)


def test_rebalancing():
    """Spec test:

    Target A=800, B=2000; sell_fee=0.001, buy_fee=0:
    - Sells=10000000; fees=10000.
    - Cash'=29990000; NAV'=119990000.
    - HHI'=41/81 > 0.5. Hành động bán không mặc định là cải thiện.
    Target A=2000, B=2000: reject vì thiếu tiền.
    """
    portfolio = {
        "id": "rebalance_test",
        "cash_vnd": 20000000,
        "positions": [
            {"symbol": "A", "quantity": 1000, "average_cost_vnd": 40000},
            {"symbol": "B", "quantity": 2000, "average_cost_vnd": 30000},
        ],
    }
    snapshot = {
        "prices": {
            "A": {"price_vnd": 50000, "price_type": "last"},
            "B": {"price_vnd": 25000, "price_type": "last"},
        }
    }

    # Scenario 1: Partial sale of A
    targets_valid = {"A": 800, "B": 2000}
    reb_res = finance.rebalance_portfolio(portfolio, snapshot, targets_valid, buy_fee=0.0, sell_fee=0.001)

    assert reb_res["valid"] is True
    assert reb_res["sells"] == pytest.approx(10000000.0)
    assert reb_res["buys"] == pytest.approx(0.0)
    assert reb_res["fees"] == pytest.approx(10000.0)
    assert reb_res["cash_after"] == pytest.approx(29990000.0)
    assert reb_res["nav_after"] == pytest.approx(119990000.0)
    assert reb_res["after_metrics"]["hhi"] == pytest.approx(41.0 / 81.0)
    assert reb_res["after_metrics"]["hhi"] > 0.5

    # Scenario 2: Overspending buy order exceeding cash
    targets_overspend = {"A": 2000, "B": 2000}
    reb_invalid = finance.rebalance_portfolio(portfolio, snapshot, targets_overspend, buy_fee=0.0, sell_fee=0.0)
    assert reb_invalid["valid"] is False
    assert "Thiếu tiền mặt" in reb_invalid["reason"]


# ==============================================================================
# REGRESSION TESTS
# ==============================================================================

def test_regression_float_quantity_rejected():
    """Regression test: Quantity 1.9 must be strictly rejected (not silently coerced to 1)."""
    portfolio = {
        "id": "p_invalid_qty",
        "cash_vnd": 10000000,
        "positions": [{"symbol": "DEMO_A", "quantity": 1.9, "average_cost_vnd": 50000}],
    }
    snapshot = {"prices": {"DEMO_A": {"price_vnd": 50000}}}

    res = finance.calculate_portfolio(portfolio, snapshot)
    assert res["status"] == "invalid_quantity"
    assert res["nav"] is None


def test_regression_negative_or_nan_prices_rejected():
    """Regression test: Negative, NaN prices are rejected."""
    portfolio = {
        "id": "p_invalid_px",
        "cash_vnd": 10000000,
        "positions": [{"symbol": "DEMO_A", "quantity": 100}],
    }
    snapshot_neg = {"prices": {"DEMO_A": {"price_vnd": -50000}}}
    res_neg = finance.calculate_portfolio(portfolio, snapshot_neg)
    assert res_neg["is_complete"] is False

    snapshot_nan = {"prices": {"DEMO_A": {"price_vnd": float("nan")}}}
    res_nan = finance.calculate_portfolio(portfolio, snapshot_nan)
    assert res_nan["is_complete"] is False


def test_regression_participation_over_100_rejected():
    """Regression test: Participation 200% (2.0) must be rejected."""
    history = [{"trading_date": f"2026-10-{i:02d}", "volume": 100000.0} for i in range(1, 21)]
    with pytest.raises(ValueError, match="Participation"):
        finance.calculate_liquidity("TEST", 1000, None, history, participation=2.0)


def test_regression_three_sessions_adv_insufficient():
    """Regression test: 3 sessions of history must yield insufficient_data and NO days-to-liquidate."""
    history = [{"trading_date": f"2026-10-{i:02d}", "volume": 100000.0} for i in range(1, 4)]
    res = finance.calculate_liquidity("TEST", 1000, None, history)
    assert res["adv_status"] == "insufficient_data"
    assert res["adv20"] is None
    assert res["days_to_liquidate"] is None


def test_regression_stale_book_not_valid():
    """Regression test: Stale order book is marked stale_quote and NOT valid."""
    quote = {
        "bids": [[50000, 1000]],
        "asks": [[50200, 1000]],
        "session": "continuous",
        "is_stale": True,
    }
    bm = finance.calculate_book_metrics(quote)
    assert bm["status"] == "stale_quote"


def test_regression_shock_under_minus_100_rejected():
    """Regression test: Shock under -100% (e.g. -1.2) must be rejected, not silently clamped."""
    portfolio = {
        "id": "p_stress",
        "cash_vnd": 10000000,
        "positions": [{"symbol": "DEMO_A", "quantity": 100}],
    }
    snapshot = {"prices": {"DEMO_A": {"price_vnd": 50000}}}
    res = finance.run_stress(portfolio, snapshot, shocks=-1.2)
    assert res["status"] == "invalid_input"
    assert "-100%" in res["reason"]


def test_regression_zero_quantity_does_not_break_nav():
    """Regression test: A position with quantity=0 lacking price must not invalidate portfolio NAV."""
    portfolio = {
        "id": "p_zero_qty",
        "cash_vnd": 10000000,
        "positions": [
            {"symbol": "HELD", "quantity": 100, "average_cost_vnd": 50000},
            {"symbol": "SOLD_OUT", "quantity": 0, "average_cost_vnd": 40000},
        ],
    }
    snapshot = {
        "prices": {
            "HELD": {"price_vnd": 50000},
            # "SOLD_OUT" has no price in snapshot
        }
    }
    res = finance.calculate_portfolio(portfolio, snapshot)
    assert res["is_complete"] is True
    assert res["nav"] == pytest.approx(15000000.0)


# ==============================================================================
# LIQUIDITY METER UNIT TESTS (SPREAD, DEPTH, RISK SCORE & SWEEP SIMULATION)
# ==============================================================================

def test_spread_metrics_and_zscore():
    """Test spread percentage, Z-score, and one-sided edge cases."""
    # 1. Normal case
    bids = [[29800.0, 80000], [29750.0, 50000], [29700.0, 30000]]
    asks = [[30000.0, 110000], [30050.0, 70000], [30100.0, 40000]]
    res = finance.calculate_spread_metrics(bids, asks, normal_mean=0.0024, normal_std=0.0010)

    assert res["status"] == "valid"
    assert res["is_onesided"] is False
    assert res["mid"] == pytest.approx(29900.0)
    # Spread = (30000 - 29800) / 29900 = 200 / 29900 ≈ 0.006689
    assert res["spread_pct"] == pytest.approx(200.0 / 29900.0)
    # Z-score = (spread_pct - 0.0024) / 0.0010 ≈ 4.29 > 2.0 -> is_exceeding_threshold
    assert res["z_score"] > 2.0
    assert res["is_exceeding_threshold"] is True

    # 2. One-sided order book (empty asks)
    res_empty_asks = finance.calculate_spread_metrics(bids, [])
    assert res_empty_asks["is_onesided"] is True
    assert res_empty_asks["spread_pct"] is None
    assert res_empty_asks["mid"] is None

    # 3. Crossed / Locked order book
    res_locked = finance.calculate_spread_metrics([[30000.0, 100]], [[30000.0, 100]])
    assert res_locked["status"] == "locked_or_crossed"
    assert res_locked["spread_pct"] == 0.0


def test_3level_depth_and_imbalance():
    """Test 3-level depth aggregation in VND and order book imbalance."""
    bids = [[29800.0, 80000], [29750.0, 50000], [29700.0, 30000], [29600.0, 99999]]
    asks = [[30000.0, 110000], [30050.0, 70000], [30100.0, 40000], [30200.0, 99999]]

    res = finance.calculate_3level_depth(bids, asks)

    # Top 3 levels only
    assert res["bid_qty_total"] == 80000 + 50000 + 30000  # 160,000 shares
    assert res["ask_qty_total"] == 110000 + 70000 + 40000  # 220,000 shares
    expected_bid_vnd = 29800.0 * 80000 + 29750.0 * 50000 + 29700.0 * 30000
    assert res["bid_depth_vnd"] == pytest.approx(expected_bid_vnd)

    # Imbalance: |160000 - 220000| / (160000 + 220000) = 60000 / 380000 ≈ 0.1579
    assert res["imbalance"] == pytest.approx(60000.0 / 380000.0)


def test_liquidity_risk_score_and_primary_reason():
    """Test Liquidity Risk Score (0-100), classifications, and Vietnamese driver explanation."""
    # High risk case: wide spread, low depth, high imbalance
    res_high = finance.calculate_liquidity_risk_score(
        symbol="DIG",
        spread_pct=0.0092,
        bid_depth_vnd=2_100_000_000.0,
        imbalance=0.25,
    )
    assert res_high["score"] >= 75
    assert res_high["level"] == "Rất cao"
    assert "Spread" in res_high["primary_reason"] or "Độ sâu" in res_high["primary_reason"]

    # Low risk case: tight spread, massive depth, low imbalance
    res_low = finance.calculate_liquidity_risk_score(
        symbol="HPG",
        spread_pct=0.0004,
        bid_depth_vnd=34_200_000_000.0,
        imbalance=0.03,
    )
    assert res_low["score"] < 30
    assert res_low["level"] == "Thấp"


def test_simulate_order_sweep_uncovered_notice():
    """Test order book sweeping, slippage, and 'vượt độ sâu quan sát' notice."""
    quote = {
        "symbol": "PVD",
        "bids": [[29800.0, 80000], [29750.0, 50000], [29700.0, 30000]],
        "asks": [[30000.0, 110000], [30050.0, 70000], [30100.0, 40000]],
    }

    # 1. Sweep within 3 levels (qty = 100,000 < 160,000 total bids)
    res_fill = finance.simulate_order_sweep("PVD", "sell", 100000, quote)
    assert res_fill["is_exceeded_depth"] is False
    assert res_fill["covered_qty"] == 100000
    assert res_fill["uncovered_qty"] == 0
    assert res_fill["fill_rate_pct"] == 100.0
    assert "Khớp hoàn toàn" in res_fill["notice"]

    # 2. Sweep exceeding 3 levels (qty = 200,000 > 160,000 total bids)
    res_exceed = finance.simulate_order_sweep("PVD", "sell", 200000, quote)
    assert res_exceed["is_exceeded_depth"] is True
    assert res_exceed["covered_qty"] == 160000
    assert res_exceed["uncovered_qty"] == 40000
    assert res_exceed["fill_rate_pct"] == pytest.approx(80.0)
    assert "vượt độ sâu quan sát, không ngoại suy" in res_exceed["notice"]

    # 3. Invalid inputs
    res_inv = finance.simulate_order_sweep("PVD", "sell", -500, quote)
    assert res_inv["status"] == "invalid_quantity"

