"""Financial analytics engine for Portfolio Sentinel.

Pure functions only. No Streamlit or network calls.
Formulas adhere strictly to the project specification and audit rules.
"""
from __future__ import annotations

import math
from typing import Any


def _is_valid_int_quantity(val: Any) -> bool:
    """Strictly validate that quantity is an integer >= 0 (rejecting float like 1.9, bool, NaN)."""
    if isinstance(val, bool):
        return False
    if isinstance(val, int):
        return val >= 0
    if isinstance(val, float):
        if math.isnan(val) or math.isinf(val):
            return False
        # Reject non-integer floats like 1.9
        if not val.is_integer():
            return False
        return val >= 0
    return False


def _is_valid_number(val: Any, min_val: float | None = None, max_val: float | None = None) -> bool:
    """Validate finite number within optional [min_val, max_val] range."""
    if isinstance(val, bool):
        return False
    if not isinstance(val, (int, float)):
        return False
    if math.isnan(val) or math.isinf(val):
        return False
    if min_val is not None and val < min_val:
        return False
    if max_val is not None and val > max_val:
        return False
    return True


def calculate_concentration(position_values: dict[str, float]) -> dict[str, Any]:
    """Calculate concentration metrics (HHI, Effective N, Top1, Top3) for equity portion.

    Cash is explicitly excluded from equity concentration calculations.
    """
    positive_positions = {k: v for k, v in position_values.items() if v > 0}
    equity_total = sum(positive_positions.values())

    if equity_total <= 0 or not positive_positions:
        return {
            "equity_total": equity_total,
            "weights": {},
            "hhi": None,
            "effective_n": None,
            "top1": None,
            "top3": None,
            "status": "zero_or_empty_equity",
        }

    weights = {k: v / equity_total for k, v in positive_positions.items()}
    sorted_weights = sorted(weights.values(), reverse=True)

    hhi = sum(w**2 for w in sorted_weights)
    effective_n = 1.0 / hhi if hhi > 0 else None
    top1 = sorted_weights[0] if sorted_weights else None
    top3 = sum(sorted_weights[:3]) if sorted_weights else None

    return {
        "equity_total": equity_total,
        "weights": weights,
        "hhi": hhi,
        "effective_n": effective_n,
        "top1": top1,
        "top3": top3,
        "status": "valid",
    }


def calculate_portfolio(portfolio: dict[str, Any], snapshot: dict[str, Any]) -> dict[str, Any]:
    """Evaluate portfolio NAV, unrealized PnL, weights and concentration.

    Strict input validation:
    - Rejects negative, NaN, Inf cash.
    - Rejects invalid quantities (e.g. 1.9, negative).
    - If a symbol has quantity == 0, lack of market price does not invalidate the portfolio.
    - If any held position (quantity > 0) lacks a valid price, full NAV is None (N/A).
    """
    cash_raw = portfolio.get("cash_vnd", 0.0)
    if not _is_valid_number(cash_raw, min_val=0.0):
        return {
            "is_complete": False,
            "nav": None,
            "equity": None,
            "cash": cash_raw,
            "cash_weight": None,
            "unrealized_pnl": None,
            "unrealized_pnl_pct": None,
            "concentration": {"hhi": None, "effective_n": None, "top1": None, "top3": None, "weights": {}, "status": "invalid_cash"},
            "subtotal_priced_equity": 0.0,
            "subtotal_priced_nav": 0.0,
            "missing_symbols": [],
            "positions": [],
            "status": "invalid_cash",
            "reason": f"Tiền mặt không hợp lệ hoặc âm: {cash_raw}",
        }

    cash = float(cash_raw)
    positions = portfolio.get("positions", [])
    prices_map = snapshot.get("prices", {})

    position_rows = []
    priced_values: dict[str, float] = {}
    total_cost_priced = 0.0
    total_pnl_priced = 0.0
    has_missing_price = False
    missing_symbols = []

    for pos in positions:
        symbol = str(pos.get("symbol", "")).strip().upper()
        raw_qty = pos.get("quantity", 0)

        if not _is_valid_int_quantity(raw_qty):
            return {
                "is_complete": False,
                "nav": None,
                "equity": None,
                "cash": cash,
                "cash_weight": None,
                "unrealized_pnl": None,
                "unrealized_pnl_pct": None,
                "concentration": {"hhi": None, "effective_n": None, "top1": None, "top3": None, "weights": {}, "status": "invalid_quantity"},
                "subtotal_priced_equity": 0.0,
                "subtotal_priced_nav": 0.0,
                "missing_symbols": [],
                "positions": [],
                "status": "invalid_quantity",
                "reason": f"Số lượng cổ phiếu {symbol} không phải số nguyên không âm: {raw_qty}",
            }

        qty = int(raw_qty)
        avg_cost = pos.get("average_cost_vnd")
        if avg_cost is not None and avg_cost != "":
            if not _is_valid_number(avg_cost, min_val=0.0):
                return {
                    "is_complete": False,
                    "nav": None,
                    "equity": None,
                    "cash": cash,
                    "cash_weight": None,
                    "unrealized_pnl": None,
                    "unrealized_pnl_pct": None,
                    "concentration": {"hhi": None, "effective_n": None, "top1": None, "top3": None, "weights": {}, "status": "invalid_cost"},
                    "subtotal_priced_equity": 0.0,
                    "subtotal_priced_nav": 0.0,
                    "missing_symbols": [],
                    "positions": [],
                    "status": "invalid_cost",
                    "reason": f"Giá vốn của {symbol} không hợp lệ: {avg_cost}",
                }
            avg_cost_val = float(avg_cost)
        else:
            avg_cost_val = None

        px_data = prices_map.get(symbol)
        raw_px = px_data.get("price_vnd") if px_data else None

        if raw_px is not None and _is_valid_number(raw_px, min_val=0.0):
            price = float(raw_px)
            price_type = px_data.get("price_type", "last")
            event_time = px_data.get("event_time")
            is_stale = bool(px_data.get("is_stale", False))
            val = qty * price
            priced_values[symbol] = val

            pnl = qty * (price - avg_cost_val) if avg_cost_val is not None else None
            pnl_pct = (price / avg_cost_val - 1.0) if (avg_cost_val and avg_cost_val > 0) else None

            if pnl is not None:
                total_pnl_priced += pnl
                if avg_cost_val is not None:
                    total_cost_priced += qty * avg_cost_val

            position_rows.append({
                "symbol": symbol,
                "quantity": qty,
                "average_cost_vnd": avg_cost_val,
                "price_vnd": price,
                "price_type": price_type,
                "event_time": event_time,
                "is_stale": is_stale,
                "market_value_vnd": val,
                "pnl_vnd": pnl,
                "pnl_pct": pnl_pct,
                "status": "priced",
            })
        else:
            # If quantity == 0, lack of price does not cause portfolio-wide missing price error
            if qty > 0:
                has_missing_price = True
                missing_symbols.append(symbol)

            position_rows.append({
                "symbol": symbol,
                "quantity": qty,
                "average_cost_vnd": avg_cost_val,
                "price_vnd": None,
                "price_type": None,
                "event_time": None,
                "is_stale": None,
                "market_value_vnd": 0.0 if qty == 0 else None,
                "pnl_vnd": None,
                "pnl_pct": None,
                "status": "zero_qty_unpriced" if qty == 0 else "missing_price",
            })

    priced_equity = sum(priced_values.values())
    priced_nav = priced_equity + cash

    if has_missing_price:
        return {
            "is_complete": False,
            "nav": None,
            "equity": None,
            "cash": cash,
            "cash_weight": None,
            "unrealized_pnl": None,
            "unrealized_pnl_pct": None,
            "concentration": {
                "hhi": None,
                "effective_n": None,
                "top1": None,
                "top3": None,
                "weights": {},
                "status": "incomplete_portfolio_prices",
            },
            "subtotal_priced_equity": priced_equity,
            "subtotal_priced_nav": priced_nav,
            "missing_symbols": missing_symbols,
            "positions": position_rows,
            "status": "missing_positions_prices",
        }

    # All held positions are priced
    equity = priced_equity
    nav = equity + cash

    if nav > 0:
        cash_weight = cash / nav
        for row in position_rows:
            row["weight_nav"] = row["market_value_vnd"] / nav if row["market_value_vnd"] is not None else 0.0
    else:
        cash_weight = None
        for row in position_rows:
            row["weight_nav"] = None

    concentration = calculate_concentration(priced_values)
    eq_weights = concentration.get("weights", {})
    for row in position_rows:
        row["weight_equity"] = eq_weights.get(row["symbol"])

    all_have_cost = all(r["average_cost_vnd"] is not None for r in position_rows if r["quantity"] > 0)
    unrealized_pnl = total_pnl_priced if all_have_cost else None
    unrealized_pnl_pct = (total_pnl_priced / total_cost_priced) if (all_have_cost and total_cost_priced > 0) else None

    return {
        "is_complete": True,
        "nav": nav,
        "equity": equity,
        "cash": cash,
        "cash_weight": cash_weight,
        "unrealized_pnl": unrealized_pnl,
        "unrealized_pnl_pct": unrealized_pnl_pct,
        "concentration": concentration,
        "subtotal_priced_equity": equity,
        "subtotal_priced_nav": nav,
        "missing_symbols": [],
        "positions": position_rows,
        "status": "valid",
    }


def calculate_book_metrics(quote: dict[str, Any] | None, k: int = 3) -> dict[str, Any]:
    """Calculate spread, depth, and book imbalance from continuous session quote.

    Strict rules:
    - Rejects stale quotes (is_stale == True).
    - Checks order book monotonicity (bids descending, asks ascending).
    - Only applies to valid continuous session order books.
    """
    if not quote:
        return {"status": "no_quote", "reason": "Không có dữ liệu sổ lệnh."}

    if quote.get("is_stale", False):
        return {"status": "stale_quote", "reason": "Sổ lệnh đã quá hạn (stale quote)."}

    session = quote.get("session", "continuous")
    if session not in ("continuous", "normal"):
        return {"status": "not_continuous", "reason": f"Phiên giao dịch là {session}, không tính spread liên tục."}

    bids = quote.get("bids", [])
    asks = quote.get("asks", [])

    if not bids or not asks:
        return {"status": "one_sided", "reason": "Sổ lệnh một phía (thiếu bên mua hoặc bên bán)."}

    try:
        best_bid = float(bids[0][0])
        best_ask = float(asks[0][0])
    except (ValueError, TypeError, IndexError):
        return {"status": "invalid_prices", "reason": "Giá trong sổ lệnh không hợp lệ."}

    if best_bid <= 0 or best_ask <= 0 or math.isnan(best_bid) or math.isnan(best_ask):
        return {"status": "invalid_prices", "reason": "Sổ lệnh chứa giá không hợp lệ hoặc <= 0."}

    # Monotonicity check
    for i in range(1, len(bids)):
        if float(bids[i][0]) > float(bids[i - 1][0]):
            return {"status": "invalid_book_order", "reason": "Sổ lệnh bên Mua không giảm dần theo giá."}
    for i in range(1, len(asks)):
        if float(asks[i][0]) < float(asks[i - 1][0]):
            return {"status": "invalid_book_order", "reason": "Sổ lệnh bên Bán không tăng dần theo giá."}

    if best_bid >= best_ask:
        return {"status": "crossed_book", "reason": f"Sổ lệnh chéo giá (Crossed book): Best bid {best_bid:,.0f} >= Best ask {best_ask:,.0f}."}

    mid = (best_bid + best_ask) / 2.0
    spread_bps = ((best_ask - best_bid) / mid) * 10000.0

    k_bids = bids[:k]
    k_asks = asks[:k]

    bid_depth = sum(int(level[1]) for level in k_bids)
    ask_depth = sum(int(level[1]) for level in k_asks)

    bid_depth_notional = sum(float(level[0]) * int(level[1]) for level in k_bids)
    ask_depth_notional = sum(float(level[0]) * int(level[1]) for level in k_asks)

    depth_sum = bid_depth + ask_depth
    imbalance = (bid_depth - ask_depth) / depth_sum if depth_sum > 0 else None

    return {
        "status": "valid",
        "mid": mid,
        "spread_bps": spread_bps,
        "best_bid": best_bid,
        "best_ask": best_ask,
        "k_levels": min(k, max(len(bids), len(asks))),
        "bid_depth": bid_depth,
        "ask_depth": ask_depth,
        "bid_depth_notional": bid_depth_notional,
        "ask_depth_notional": ask_depth_notional,
        "imbalance": imbalance,
    }


def simulate_book_sale(quantity: int, quote: dict[str, Any] | None) -> dict[str, Any]:
    """Simulate sweeping bids in the order book to liquidate a given quantity.

    Rules:
    - Strictly validates quantity (must be integer >= 0).
    - If no valid midquote exists, does NOT invent mid = best_bid; slippage is set to None.
    - If uncovered_qty > 0, full position proceeds and full vwap cannot be calculated.
    """
    if not _is_valid_int_quantity(quantity):
        return {
            "status": "invalid_quantity",
            "reason": f"Số lượng bán thử không hợp lệ: {quantity}",
            "covered_qty": 0,
            "covered_notional": 0.0,
            "covered_vwap": None,
            "uncovered_qty": 0,
            "slippage_bps": None,
        }

    quantity = int(quantity)

    if quantity == 0:
        return {
            "status": "zero_quantity",
            "covered_qty": 0,
            "covered_notional": 0.0,
            "covered_vwap": None,
            "uncovered_qty": 0,
            "slippage_bps": 0.0,
        }

    if not quote or not quote.get("bids"):
        return {
            "status": "no_bids",
            "covered_qty": 0,
            "covered_notional": 0.0,
            "covered_vwap": None,
            "uncovered_qty": quantity,
            "slippage_bps": None,
        }

    bids = sorted(quote["bids"], key=lambda x: float(x[0]), reverse=True)
    asks = sorted(quote.get("asks", []), key=lambda x: float(x[0]))

    # Midquote is only valid if both sides exist and best_bid < best_ask
    mid = None
    if asks and len(asks) > 0 and len(bids) > 0:
        best_b = float(bids[0][0])
        best_a = float(asks[0][0])
        if 0 < best_b < best_a:
            mid = (best_b + best_a) / 2.0

    remaining = quantity
    covered_notional = 0.0
    covered_qty = 0

    for level in bids:
        p = float(level[0])
        q = int(level[1])
        fill_q = min(remaining, q)
        if fill_q > 0:
            covered_notional += fill_q * p
            covered_qty += fill_q
            remaining -= fill_q
        if remaining <= 0:
            break

    covered_vwap = (covered_notional / covered_qty) if covered_qty > 0 else None
    uncovered_qty = remaining

    slippage_bps = None
    if mid is not None and mid > 0 and covered_vwap is not None:
        slippage_bps = ((mid - covered_vwap) / mid) * 10000.0

    status = "full_fill" if uncovered_qty == 0 else "partial_fill"

    return {
        "status": status,
        "covered_qty": covered_qty,
        "covered_notional": covered_notional,
        "covered_vwap": covered_vwap,
        "uncovered_qty": uncovered_qty,
        "slippage_bps": slippage_bps,
        "mid": mid,
    }


def calculate_liquidity(
    symbol: str,
    quantity: int,
    quote: dict[str, Any] | None,
    history_bars: list[dict[str, Any]] | None,
    as_of: str | None = None,
    participation: float = 0.10,
    adv_multiplier: float = 1.0,
) -> dict[str, Any]:
    """Calculate ADV20, PositionToADV, DaysToLiquidate and order book liquidity.

    Strict rules:
    - Input protection: quantity int >= 0, participation in (0, 1.0], adv_multiplier > 0.
    - Bars strictly completed prior to as_of date (no today / future bars).
    - If bars_count < 5: status is 'insufficient_data'; ADV20 is NOT emitted to estimate capacity/days.
    - If 5 <= bars_count < 20: status is 'partial' with actual n count.
    - If bars_count >= 20: status is 'valid'.
    - Quantity == 0 -> days_to_liquidate = 0.0.
    - ADV == 0 or unavailable and quantity > 0 -> days_to_liquidate = None (unestimable).
    """
    if not _is_valid_int_quantity(quantity):
        raise ValueError(f"Số lượng vị thế {symbol} không hợp lệ: {quantity}")

    if not _is_valid_number(participation) or participation <= 0.0 or participation > 1.0:
        raise ValueError(f"Tỷ lệ tham gia (Participation) phải thuộc khoảng (0, 1.0], nhận được: {participation}")

    if not _is_valid_number(adv_multiplier) or adv_multiplier <= 0.0:
        raise ValueError(f"Hệ số sốc thanh khoản ADV (adv_multiplier) phải > 0, nhận được: {adv_multiplier}")

    quantity = int(quantity)
    book_metrics = calculate_book_metrics(quote)

    adv_status = "insufficient_data"
    adv20 = None
    bars_count = 0

    if history_bars:
        # Deduplicate bars by trading_date and sort ascending
        seen_dates = set()
        dedup_bars = []
        for b in history_bars:
            d_str = str(b.get("trading_date", "")).strip()
            if d_str and d_str not in seen_dates:
                seen_dates.add(d_str)
                dedup_bars.append(b)

        sorted_bars = sorted(dedup_bars, key=lambda b: str(b.get("trading_date", "")))

        # Strictly exclude sessions on or after as_of date
        if as_of:
            as_of_date = as_of[:10]
            valid_bars = [b for b in sorted_bars if str(b.get("trading_date", "")) < as_of_date]
        else:
            valid_bars = sorted_bars

        # Extract up to last 20 completed sessions
        last_20_bars = valid_bars[-20:]
        volumes = [float(b["volume"]) for b in last_20_bars if b.get("volume") is not None and not math.isnan(float(b["volume"]))]
        bars_count = len(volumes)

        if bars_count >= 20:
            adv_status = "valid"
            adv20 = sum(volumes) / bars_count
        elif bars_count >= 5:
            adv_status = "partial"
            adv20 = sum(volumes) / bars_count
        else:
            adv_status = "insufficient_data"
            adv20 = None  # Do NOT emit unreliable ADV for < 5 bars

    # Calculate position to ADV and days to liquidate
    position_to_adv = None
    days_to_liquidate = None
    capacity = None

    if quantity == 0:
        days_to_liquidate = 0.0
        position_to_adv = 0.0 if (adv20 is not None and adv20 > 0) else None
    elif adv20 is not None and adv20 > 0:
        stressed_adv = adv20 * adv_multiplier
        position_to_adv = quantity / adv20
        if stressed_adv > 0 and participation > 0:
            capacity = participation * stressed_adv
            days_to_liquidate = quantity / capacity if capacity > 0 else None
    else:
        # ADV is unavailable, 0, or insufficient data
        days_to_liquidate = None
        position_to_adv = None

    return {
        "symbol": symbol,
        "quantity": quantity,
        "adv_status": adv_status,
        "bars_count": bars_count,
        "adv20": adv20,
        "adv_multiplier": adv_multiplier,
        "participation": participation,
        "capacity_per_day": capacity,
        "position_to_adv": position_to_adv,
        "days_to_liquidate": days_to_liquidate,
        "book": book_metrics,
    }


def run_stress(
    portfolio: dict[str, Any],
    snapshot: dict[str, Any],
    shocks: dict[str, float] | float,
    adv_multiplier: float = 1.0,
    haircut: dict[str, float] | float = 0.0,
    fees: float = 0.0,
    liquidity_history_map: dict[str, list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """Simulate stress test on portfolio prices and optional liquidation haircut.

    Strict rules:
    - Rejects shocks < -1.0 (-100%) or invalid numbers.
    - Rejects haircut < 0.0 or > 1.0.
    - Rejects negative fees.
    - Rejects adv_multiplier <= 0.
    - If NAV_base == 0, loss_rate is None (N/A).
    - ADV multiplier actively recalculates stressed liquidation days if history is provided.
    """
    if not _is_valid_number(adv_multiplier) or adv_multiplier <= 0.0:
        return {"status": "invalid_input", "reason": f"Hệ số ADV multiplier phải > 0, nhận được: {adv_multiplier}"}

    if not _is_valid_number(fees, min_val=0.0):
        return {"status": "invalid_input", "reason": f"Mức phí bán giả định không được âm: {fees}"}

    # Validate shocks
    if isinstance(shocks, dict):
        for sym, s_val in shocks.items():
            if not _is_valid_number(s_val, min_val=-1.0):
                return {"status": "invalid_input", "reason": f"Mức sốc cho {sym} không được nhỏ hơn -1.0 (-100%): {s_val}"}
    else:
        if not _is_valid_number(shocks, min_val=-1.0):
            return {"status": "invalid_input", "reason": f"Mức sốc chung không được nhỏ hơn -1.0 (-100%): {shocks}"}

    # Validate haircut
    if isinstance(haircut, dict):
        for sym, h_val in haircut.items():
            if not _is_valid_number(h_val, min_val=0.0, max_val=1.0):
                return {"status": "invalid_input", "reason": f"Tỷ lệ haircut của {sym} phải thuộc [0, 1.0]: {h_val}"}
    else:
        if not _is_valid_number(haircut, min_val=0.0, max_val=1.0):
            return {"status": "invalid_input", "reason": f"Tỷ lệ haircut chung phải thuộc [0, 1.0]: {haircut}"}

    base_res = calculate_portfolio(portfolio, snapshot)
    if not base_res["is_complete"] or base_res["nav"] is None:
        return {
            "status": "incomplete_base_portfolio",
            "reason": "Không thể stress test khi danh mục thiếu giá tài sản.",
        }

    nav_base = float(base_res["nav"])
    cash = float(base_res["cash"])
    positions = base_res["positions"]

    stressed_positions = []
    total_price_loss = 0.0
    total_stressed_value = 0.0
    total_haircut_loss = 0.0

    for pos in positions:
        sym = pos["symbol"]
        qty = pos["quantity"]
        p_base = pos["price_vnd"]

        sym_shock = float(shocks.get(sym, 0.0)) if isinstance(shocks, dict) else float(shocks)
        sym_haircut = float(haircut.get(sym, 0.0)) if isinstance(haircut, dict) else float(haircut)

        p_stressed = p_base * (1.0 + sym_shock)
        val_stressed = qty * p_stressed
        price_loss_i = -qty * p_base * sym_shock  # positive number represents loss

        val_haircut_loss_i = val_stressed * sym_haircut
        val_after_haircut = val_stressed - val_haircut_loss_i

        total_price_loss += price_loss_i
        total_stressed_value += val_stressed
        total_haircut_loss += val_haircut_loss_i

        # Calculate stressed liquidation days if history is provided
        stressed_days = None
        if liquidity_history_map and sym in liquidity_history_map:
            sym_bars = liquidity_history_map[sym]
            sym_quote = snapshot.get("quotes", {}).get(sym)
            try:
                liq_info = calculate_liquidity(
                    sym, qty, sym_quote, sym_bars, as_of=snapshot.get("as_of"), adv_multiplier=adv_multiplier
                )
                stressed_days = liq_info.get("days_to_liquidate")
            except Exception:
                stressed_days = None

        stressed_positions.append({
            "symbol": sym,
            "quantity": qty,
            "price_base": p_base,
            "shock_rate": sym_shock,
            "price_stressed": p_stressed,
            "value_stressed": val_stressed,
            "price_loss": price_loss_i,
            "haircut_rate": sym_haircut,
            "haircut_loss": val_haircut_loss_i,
            "value_after_haircut": val_after_haircut,
            "stressed_days_to_liquidate": stressed_days,
        })

    nav_stress = cash + total_stressed_value
    loss_price = nav_base - nav_stress
    loss_rate = (loss_price / nav_base) if nav_base > 0 else None

    liquidation_value = cash + (total_stressed_value - total_haircut_loss) - fees
    total_stress_loss = loss_price + total_haircut_loss + fees

    return {
        "status": "valid",
        "nav_base": nav_base,
        "cash": cash,
        "nav_stress": nav_stress,
        "loss_price": loss_price,
        "loss_rate": loss_rate,
        "haircut_loss": total_haircut_loss,
        "fees": fees,
        "liquidation_value": liquidation_value,
        "total_stress_loss": total_stress_loss,
        "positions": stressed_positions,
        "adv_multiplier": adv_multiplier,
    }


def rebalance_portfolio(
    portfolio: dict[str, Any],
    snapshot: dict[str, Any],
    target_quantities: dict[str, Any],
    buy_fee: float = 0.0,
    sell_fee: float = 0.0,
) -> dict[str, Any]:
    """Calculate portfolio adjustment / rebalance using a frozen market snapshot.

    Formula:
    Delta_i = q'_i - q_i
    Buys = sum(max(Delta_i, 0) * P_i)
    Sells = sum(max(-Delta_i, 0) * P_i)
    Fees = Buys * buy_fee + Sells * sell_fee
    Cash' = Cash + Sells - Buys - Fees
    NAV' = NAV - Fees
    If Cash' < 0: reject adjustment due to deficit.
    """
    if not _is_valid_number(buy_fee, min_val=0.0) or not _is_valid_number(sell_fee, min_val=0.0):
        return {"valid": False, "reason": f"Mức phí giao dịch không được âm: buy_fee={buy_fee}, sell_fee={sell_fee}"}

    base_res = calculate_portfolio(portfolio, snapshot)
    if not base_res["is_complete"] or base_res["nav"] is None:
        return {
            "valid": False,
            "reason": "Không thể tái phân bổ khi giá thị trường ban đầu chưa đầy đủ.",
        }

    prices_map = snapshot.get("prices", {})
    cash = float(portfolio.get("cash_vnd", 0.0))
    current_positions = {p["symbol"]: int(p["quantity"]) for p in portfolio.get("positions", [])}

    all_symbols = sorted(set(list(current_positions.keys()) + list(target_quantities.keys())))

    buys = 0.0
    sells = 0.0
    diff_rows = []

    for sym in all_symbols:
        q_curr = current_positions.get(sym, 0)
        raw_target = target_quantities.get(sym, q_curr)
        if not _is_valid_int_quantity(raw_target):
            return {"valid": False, "reason": f"Số lượng mục tiêu của {sym} không phải số nguyên không âm: {raw_target}"}

        q_target = int(raw_target)
        delta = q_target - q_curr

        px_info = prices_map.get(sym)
        if not px_info or px_info.get("price_vnd") is None:
            return {"valid": False, "reason": f"Thiếu giá thị trường cho mã {sym} trong snapshot."}

        p = float(px_info["price_vnd"])
        if p <= 0 or not _is_valid_number(p):
            return {"valid": False, "reason": f"Giá thị trường của {sym} không hợp lệ: {p}"}

        if delta > 0:
            buys += delta * p
        elif delta < 0:
            sells += (-delta) * p

        diff_rows.append({
            "symbol": sym,
            "current_quantity": q_curr,
            "target_quantity": q_target,
            "delta": delta,
            "price_vnd": p,
            "trade_value": abs(delta) * p,
            "trade_side": "BUY" if delta > 0 else ("SELL" if delta < 0 else "HOLD"),
        })

    fees = (buys * buy_fee) + (sells * sell_fee)
    cash_new = cash + sells - buys - fees
    nav_base = float(base_res["nav"])
    nav_new = nav_base - fees

    if cash_new < 0:
        return {
            "valid": False,
            "reason": f"Thiếu tiền mặt (Cash' = {cash_new:,.0f} VND < 0).",
            "shortfall": -cash_new,
            "buys": buys,
            "sells": sells,
            "fees": fees,
            "cash_before": cash,
            "cash_after": cash_new,
            "nav_before": nav_base,
            "diff_rows": diff_rows,
        }

    # Construct adjusted portfolio structure
    new_portfolio = {
        "id": f"{portfolio.get('id', 'temp')}_adjusted",
        "name": f"{portfolio.get('name', 'Danh mục')} (Điều chỉnh)",
        "cash_vnd": cash_new,
        "positions": [
            {
                "symbol": r["symbol"],
                "quantity": r["target_quantity"],
                "average_cost_vnd": None,  # Do not invent past cost basis for rebalanced portfolio
            }
            for r in diff_rows
            if r["target_quantity"] > 0
        ],
    }

    new_res = calculate_portfolio(new_portfolio, snapshot)

    return {
        "valid": True,
        "buys": buys,
        "sells": sells,
        "fees": fees,
        "cash_before": cash,
        "cash_after": cash_new,
        "nav_before": nav_base,
        "nav_after": nav_new,
        "diff_rows": diff_rows,
        "before_metrics": {
            "nav": nav_base,
            "cash": cash,
            "cash_weight": base_res["cash_weight"],
            "top1": base_res["concentration"]["top1"],
            "hhi": base_res["concentration"]["hhi"],
            "effective_n": base_res["concentration"]["effective_n"],
        },
        "after_metrics": {
            "nav": nav_new,
            "cash": cash_new,
            "cash_weight": new_res["cash_weight"],
            "top1": new_res["concentration"]["top1"],
            "hhi": new_res["concentration"]["hhi"],
            "effective_n": new_res["concentration"]["effective_n"],
        },
        "new_portfolio": new_portfolio,
    }


def generate_alerts(
    portfolio_res: dict[str, Any],
    liquidity_map: dict[str, dict[str, Any]],
    max_weight_threshold: float = 0.35,
    max_days_threshold: float = 5.0,
    as_of: str | None = None,
) -> list[dict[str, Any]]:
    """Generate rule-based alerts with factual metrics and thresholds."""
    alerts = []

    # Check missing prices
    if not portfolio_res.get("is_complete", True):
        for sym in portfolio_res.get("missing_symbols", []):
            alerts.append({
                "level": "DANGER",
                "symbol": sym,
                "reason": f"Mã {sym} thiếu dữ liệu giá thị trường; không thể định giá NAV hoàn chỉnh.",
                "actual": "Missing",
                "threshold": "Available Price",
                "as_of": as_of,
            })

    # Check concentration limits
    positions = portfolio_res.get("positions", [])
    for pos in positions:
        sym = pos["symbol"]
        weight_eq = pos.get("weight_equity")
        if weight_eq is not None and weight_eq > max_weight_threshold:
            alerts.append({
                "level": "WARNING",
                "symbol": sym,
                "reason": f"Tỷ trọng cổ phiếu {sym} đạt {weight_eq*100:.1f}%, vượt ngưỡng cảnh báo {max_weight_threshold*100:.1f}%.",
                "actual": f"{weight_eq*100:.1f}%",
                "threshold": f"{max_weight_threshold*100:.1f}%",
                "as_of": as_of,
            })

        # Check liquidity days
        liq = liquidity_map.get(sym)
        if liq:
            days = liq.get("days_to_liquidate")
            adv_status = liq.get("adv_status")
            if adv_status == "insufficient_data":
                alerts.append({
                    "level": "INFO",
                    "symbol": sym,
                    "reason": f"Mã {sym} có ít hơn 5 phiên lịch sử; không đủ dữ liệu ước tính ADV20 tin cậy.",
                    "actual": f"{liq.get('bars_count', 0)} phiên",
                    "threshold": ">= 5 phiên",
                    "as_of": as_of,
                })
            elif days is not None and days > max_days_threshold:
                alerts.append({
                    "level": "WARNING",
                    "symbol": sym,
                    "reason": f"Số phiên thoái vị thế giả định của {sym} là {days:.1f} phiên (vượt ngưỡng {max_days_threshold:.1f} phiên).",
                    "actual": f"{days:.1f} phiên",
                    "threshold": f"{max_days_threshold:.1f} phiên",
                    "as_of": as_of,
                })

    return alerts


# ==============================================================================
# LIQUIDITY METER ENGINE: SPREAD, DEPTH & RISK SCORE
# ==============================================================================

def calculate_spread_metrics(
    bids: list[tuple[float, int] | list[float | int]] | None,
    asks: list[tuple[float, int] | list[float | int]] | None,
    normal_mean: float = 0.0024,
    normal_std: float = 0.0010,
) -> dict[str, Any]:
    """Calculate percentage bid-ask spread and Z-score vs historical baseline."""
    valid_bids = [b for b in (bids or []) if len(b) >= 2 and float(b[0]) > 0 and int(b[1]) > 0]
    valid_asks = [a for a in (asks or []) if len(a) >= 2 and float(a[0]) > 0 and int(a[1]) > 0]

    if not valid_bids or not valid_asks:
        return {
            "spread_pct": None,
            "mid": None,
            "best_bid": float(valid_bids[0][0]) if valid_bids else None,
            "best_ask": float(valid_asks[0][0]) if valid_asks else None,
            "z_score": None,
            "is_exceeding_threshold": False,
            "is_onesided": True,
            "status": "onesided_or_empty",
        }

    best_bid = float(valid_bids[0][0])
    best_ask = float(valid_asks[0][0])

    if best_bid >= best_ask:
        mid = (best_bid + best_ask) / 2.0
        return {
            "spread_pct": 0.0,
            "mid": mid,
            "best_bid": best_bid,
            "best_ask": best_ask,
            "z_score": 0.0,
            "is_exceeding_threshold": False,
            "is_onesided": False,
            "status": "locked_or_crossed",
        }

    mid = (best_bid + best_ask) / 2.0
    spread_pct = (best_ask - best_bid) / mid if mid > 0 else 0.0

    z_score = None
    is_exceeding = False
    if normal_std > 0:
        z_score = (spread_pct - normal_mean) / normal_std
        if z_score >= 2.0:
            is_exceeding = True

    return {
        "spread_pct": spread_pct,
        "mid": mid,
        "best_bid": best_bid,
        "best_ask": best_ask,
        "z_score": z_score,
        "is_exceeding_threshold": is_exceeding,
        "is_onesided": False,
        "status": "valid",
    }


def calculate_3level_depth(
    bids: list[tuple[float, int] | list[float | int]] | None,
    asks: list[tuple[float, int] | list[float | int]] | None,
) -> dict[str, Any]:
    """Calculate aggregated 3-level order book depth in VND and shares, plus imbalance."""
    valid_bids = [b for b in (bids or []) if len(b) >= 2 and float(b[0]) > 0 and int(b[1]) > 0][:3]
    valid_asks = [a for a in (asks or []) if len(a) >= 2 and float(a[0]) > 0 and int(a[1]) > 0][:3]

    bid_qty_total = sum(int(b[1]) for b in valid_bids)
    ask_qty_total = sum(int(a[1]) for a in valid_asks)
    bid_depth_vnd = sum(float(b[0]) * int(b[1]) for b in valid_bids)
    ask_depth_vnd = sum(float(a[0]) * int(a[1]) for a in valid_asks)

    total_qty = bid_qty_total + ask_qty_total
    imbalance = (abs(bid_qty_total - ask_qty_total) / total_qty) if total_qty > 0 else 0.0

    return {
        "bid_qty_total": bid_qty_total,
        "ask_qty_total": ask_qty_total,
        "bid_depth_vnd": bid_depth_vnd,
        "ask_depth_vnd": ask_depth_vnd,
        "total_depth_vnd": bid_depth_vnd + ask_depth_vnd,
        "imbalance": imbalance,
        "is_bid_empty": len(valid_bids) == 0,
        "is_ask_empty": len(valid_asks) == 0,
    }


def calculate_liquidity_risk_score(
    symbol: str,
    spread_pct: float | None,
    bid_depth_vnd: float | None,
    imbalance: float | None = 0.0,
    normal_spread: float = 0.0024,
    benchmark_depth_vnd: float = 10_000_000_000.0,
) -> dict[str, Any]:
    """Evaluate unified Liquidity Risk Score (0-100) and primary risk driver."""
    if spread_pct is None:
        spread_score = 35.0
        spread_ratio = 5.0
    else:
        spread_ratio = spread_pct / normal_spread if normal_spread > 0 else 1.0
        spread_score = min(35.0, max(2.0, spread_ratio * 10.0))

    if bid_depth_vnd is None or bid_depth_vnd <= 0:
        depth_score = 35.0
    else:
        depth_ratio = bid_depth_vnd / benchmark_depth_vnd
        if depth_ratio >= 3.0:
            depth_score = 3.0
        elif depth_ratio >= 1.0:
            depth_score = 15.0 - (depth_ratio - 1.0) * 6.0
        else:
            depth_score = min(35.0, 15.0 + (1.0 - depth_ratio) * 26.0)

    imb = imbalance if imbalance is not None else 0.0
    imbalance_score = min(30.0, max(2.0, imb * 40.0))

    total_score = round(min(100.0, max(0.0, spread_score + depth_score + imbalance_score)))

    if total_score >= 75:
        level = "Rất cao"
    elif total_score >= 50:
        level = "Cao"
    elif total_score >= 30:
        level = "Trung bình"
    else:
        level = "Thấp"

    contribs = [
        (spread_score / 35.0, "spread", f"Spread giãn rộng {spread_pct*100:.2f}%, gấp {spread_ratio:.1f} lần bình thường" if spread_pct else "Không có báo giá đối ứng"),
        (depth_score / 35.0, "depth", f"Độ sâu mua mỏng ({bid_depth_vnd/1e9:.1f} tỷ ở 3 mức)" if bid_depth_vnd else "Không có dư mua ở sổ lệnh"),
        (imbalance_score / 30.0, "imbalance", f"Sổ lệnh lệch một bên ({imb*100:.0f}% mất cân đối)"),
    ]
    contribs.sort(key=lambda x: x[0], reverse=True)
    primary_reason = contribs[0][2]

    return {
        "symbol": symbol,
        "score": total_score,
        "level": level,
        "primary_reason": primary_reason,
        "breakdown": {
            "spread_score": spread_score,
            "depth_score": depth_score,
            "imbalance_score": imbalance_score,
        },
    }


def simulate_order_sweep(
    symbol: str,
    side: str,
    quantity: int,
    quote: dict[str, Any] | None,
    fee_rate: float = 0.0015,
    tax_rate: float = 0.0010,
) -> dict[str, Any]:
    """Simulate sweeping up to 3 price levels of the order book for Buy or Sell."""
    if not _is_valid_int_quantity(quantity) or quantity <= 0:
        return {
            "status": "invalid_quantity",
            "reason": f"Khối lượng mô phỏng không hợp lệ: {quantity}",
            "covered_qty": 0,
            "uncovered_qty": 0,
            "fill_rate_pct": 0.0,
            "vwap": None,
            "slippage_pct": None,
            "is_exceeded_depth": False,
            "notice": "Khối lượng phải là số nguyên dương.",
            "levels_filled": [],
            "gross_notional": 0.0,
            "net_notional": 0.0,
            "fee_vnd": 0.0,
            "tax_vnd": 0.0,
        }

    quantity = int(quantity)
    side = side.lower().strip()

    if not quote:
        return {
            "status": "no_quote",
            "reason": f"Không có dữ liệu sổ lệnh cho mã {symbol}",
            "covered_qty": 0,
            "uncovered_qty": quantity,
            "fill_rate_pct": 0.0,
            "vwap": None,
            "slippage_pct": None,
            "is_exceeded_depth": True,
            "notice": "100% vượt độ sâu quan sát, không ngoại suy.",
            "levels_filled": [],
            "gross_notional": 0.0,
            "net_notional": 0.0,
            "fee_vnd": 0.0,
            "tax_vnd": 0.0,
        }

    if side not in ("buy", "sell"):
        return {"status": "invalid_side", "reason": "Chiều mô phỏng phải là buy hoặc sell."}
    if quote.get("is_stale"):
        return {"status": "stale_quote", "reason": "Quote đã quá hạn; không mô phỏng như sổ lệnh hiện tại."}
    if quote.get("session", "continuous") not in ("continuous", "normal"):
        return {"status": "not_continuous", "reason": "Chỉ mô phỏng sổ lệnh trong phiên liên tục."}
    if quote.get("event_time"):
        from datetime import datetime
        try:
            event_dt = datetime.fromisoformat(quote["event_time"])
            age = (datetime.now(event_dt.tzinfo) - event_dt).total_seconds()
            if not -30 <= age <= 180:
                return {"status": "stale_quote", "reason": "Quote đã quá hạn hoặc có thời gian tương lai."}
        except (ValueError, TypeError):
            return {"status": "invalid_quote", "reason": "Thời gian quote không hợp lệ."}
    try:
        for levels in (quote.get("bids", []), quote.get("asks", [])):
            for level in levels:
                p, q = float(level[0]), float(level[1])
                if not math.isfinite(p) or not math.isfinite(q) or p <= 0 or q < 0 or not q.is_integer():
                    raise ValueError("Invalid level")
    except (ValueError, TypeError, IndexError, OverflowError):
        return {"status": "invalid_quote", "reason": "Giá hoặc khối lượng sổ lệnh không hợp lệ."}
    # Ignore zero-size levels before selecting the top three.
    quote = {**quote, "bids": [b for b in quote.get("bids", []) if float(b[1]) > 0],
             "asks": [a for a in quote.get("asks", []) if float(a[1]) > 0]}
    if not quote["bids"] or not quote["asks"]:
        return {"status": "one_sided", "reason": "Thiếu một phía sổ lệnh; không có mid hợp lệ để mô phỏng."}
    if max(float(b[0]) for b in quote["bids"]) >= min(float(a[0]) for a in quote["asks"]):
        return {"status": "crossed_book", "reason": "Sổ lệnh chéo hoặc khóa giá; không mô phỏng phiên liên tục."}

    bids = sorted(quote.get("bids", []), key=lambda x: float(x[0]), reverse=True)[:3]
    asks = sorted(quote.get("asks", []), key=lambda x: float(x[0]))[:3]

    mid = None
    if bids and asks and float(bids[0][0]) > 0 and float(asks[0][0]) > 0:
        mid = (float(bids[0][0]) + float(asks[0][0])) / 2.0

    target_book = bids if side == "sell" else asks

    remaining = quantity
    covered_notional = 0.0
    covered_qty = 0
    levels_filled = []

    for level in target_book:
        p = float(level[0])
        q = int(level[1])
        if p <= 0 or q <= 0:
            continue
        fill_q = min(remaining, q)
        if fill_q > 0:
            notional = fill_q * p
            covered_notional += notional
            covered_qty += fill_q
            levels_filled.append({"price": p, "qty": fill_q, "notional": notional})
            remaining -= fill_q
        if remaining <= 0:
            break

    uncovered_qty = remaining
    fill_rate_pct = (covered_qty / quantity) * 100.0 if quantity > 0 else 0.0
    uncovered_pct = 100.0 - fill_rate_pct
    is_exceeded = uncovered_qty > 0

    notice = f"{uncovered_pct:.0f}% vượt độ sâu quan sát, không ngoại suy." if is_exceeded else "Khớp hoàn toàn trong 3 mức giá."

    vwap = (covered_notional / covered_qty) if covered_qty > 0 else None

    slippage_pct = None
    if mid is not None and mid > 0 and vwap is not None:
        if side == "sell":
            slippage_pct = (vwap - mid) / mid * 100.0
        else:
            slippage_pct = (vwap - mid) / mid * 100.0

    fee_vnd = covered_notional * fee_rate
    tax_vnd = covered_notional * tax_rate if side == "sell" else 0.0
    if side == "sell":
        net_notional = covered_notional - fee_vnd - tax_vnd
    else:
        net_notional = covered_notional + fee_vnd

    return {
        "status": "partial_fill" if is_exceeded else "full_fill",
        "symbol": symbol,
        "side": side,
        "target_quantity": quantity,
        "covered_qty": covered_qty,
        "uncovered_qty": uncovered_qty,
        "fill_rate_pct": fill_rate_pct,
        "uncovered_pct": uncovered_pct,
        "vwap": vwap,
        "mid": mid,
        "slippage_pct": slippage_pct,
        "is_exceeded_depth": is_exceeded,
        "notice": notice,
        "levels_filled": levels_filled,
        "gross_notional": covered_notional,
        "net_notional": net_notional,
        "fee_vnd": fee_vnd,
        "tax_vnd": tax_vnd,
    }

