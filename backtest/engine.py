"""Backtest and Market Event Replay Engine.

Implements:
1. Buy-and-Hold historical simulation on daily bars.
2. Two-portfolio comparative evaluation on identical budget and period.
3. Strictly point-in-time Market Event Replay (no lookahead, no dataset mixing).
"""
from __future__ import annotations

import math
from typing import Any
import numpy as np
import pandas as pd

from backend import data


def run_buy_and_hold(
    positions: dict[str, int],
    initial_cash: float,
    bars_df: pd.DataFrame,
    start_date: str | None = None,
    end_date: str | None = None,
) -> dict[str, Any]:
    """Execute buy-and-hold historical simulation.

    Rules:
    - Input validation: positions must have shares > 0, cash >= 0.
    - If any held symbol is completely absent from bars_df, returns a clear error instead of raising KeyError.
    - Bars DataFrame must have required columns ['symbol', 'trading_date', 'close'] without duplicate rows.
    - t0 shifts to the first session where all held symbols have valid, positive, finite close prices.
    - If a symbol has missing close on a session, that session's NAV is np.nan (no forward-filling).
    - Daily return is NOT calculated across gaps.
    """
    if not isinstance(initial_cash, (int, float)) or math.isnan(initial_cash) or initial_cash < 0:
        return {"status": "error", "reason": f"Tiền mặt ban đầu không hợp lệ: {initial_cash}"}

    if not positions or all(int(q) <= 0 for q in positions.values()):
        return {"status": "error", "reason": "Danh mục không có cổ phiếu nắm giữ."}

    held_symbols = [str(s).upper().strip() for s, q in positions.items() if int(q) > 0]

    # Validate DataFrame
    if bars_df is None or bars_df.empty:
        return {"status": "error", "reason": "Không có dữ liệu lịch sử giá daily."}

    req_cols = {"symbol", "trading_date", "close"}
    if not req_cols.issubset(set(bars_df.columns)):
        return {"status": "error", "reason": f"Dữ liệu thiếu các cột bắt buộc: {req_cols - set(bars_df.columns)}"}

    df = bars_df.copy()
    df["symbol"] = df["symbol"].astype(str).str.upper().str.strip()
    df["trading_date"] = df["trading_date"].astype(str).str.strip()

    # Deduplicate symbol and date
    df = df.drop_duplicates(subset=["symbol", "trading_date"], keep="last")

    # Check for symbols completely missing in the dataset
    available_symbols = set(df["symbol"].unique())
    missing_symbols = [s for s in held_symbols if s not in available_symbols]
    if missing_symbols:
        return {
            "status": "error",
            "reason": f"Thiếu dữ liệu lịch sử cho các mã: {', '.join(missing_symbols)}.",
        }

    df = df[df["symbol"].isin(held_symbols)]
    if start_date:
        df = df[df["trading_date"] >= start_date]
    if end_date:
        df = df[df["trading_date"] <= end_date]

    if df.empty:
        return {"status": "error", "reason": "Không tìm thấy phiên giao dịch nào trong khoảng ngày đã chọn."}

    # Ensure close prices are numeric
    df["close"] = pd.to_numeric(df["close"], errors="coerce")

    # Pivot to get close prices by date and symbol
    pivot_df = df.pivot(index="trading_date", columns="symbol", values="close").sort_index()

    # Find valid common dates where all held symbols have valid, positive close prices
    valid_mask = pd.Series(True, index=pivot_df.index)
    for sym in held_symbols:
        col = pivot_df[sym]
        valid_mask = valid_mask & col.notna() & (col > 0) & (~col.apply(math.isinf))

    valid_common_dates = pivot_df.index[valid_mask].tolist()
    if not valid_common_dates:
        return {
            "status": "error",
            "reason": f"Không có phiên giao dịch nào đủ giá đóng cửa dương cho toàn bộ các mã: {', '.join(held_symbols)}.",
        }

    t0_date = valid_common_dates[0]
    sub_pivot = pivot_df.loc[t0_date:]

    nav_series = []
    dates_list = []
    has_gap_series = []

    for d, row in sub_pivot.iterrows():
        dates_list.append(d)
        is_missing = False
        equity_t = 0.0

        for sym in held_symbols:
            px = row.get(sym)
            if px is None or pd.isna(px) or px <= 0 or math.isinf(float(px)):
                is_missing = True
                break
            equity_t += int(positions[sym]) * float(px)

        if is_missing:
            nav_series.append(np.nan)
            has_gap_series.append(True)
        else:
            nav_series.append(initial_cash + equity_t)
            has_gap_series.append(False)

    nav_arr = np.array(nav_series, dtype=float)
    nav_0 = nav_arr[0]

    if nav_0 <= 0 or np.isnan(nav_0):
        return {"status": "error", "reason": f"NAV khởi điểm tại {t0_date} không dương ({nav_0})."}

    # Cumulative return
    cum_returns = nav_arr / nav_0 - 1.0

    # Drawdown computation (ignoring NaNs for cummax)
    running_max = np.maximum.accumulate(np.nan_to_num(nav_arr, nan=-np.inf))
    drawdowns = np.where(np.isnan(nav_arr), np.nan, nav_arr / running_max - 1.0)

    valid_dds = drawdowns[~np.isnan(drawdowns)]
    max_dd = float(np.min(valid_dds)) if len(valid_dds) > 0 else 0.0
    final_nav = nav_arr[-1] if not np.isnan(nav_arr[-1]) else None
    final_return = float(cum_returns[-1]) if not np.isnan(cum_returns[-1]) else None

    # Daily returns (only where consecutive sessions have valid NAV without gaps)
    daily_returns = [None]
    for i in range(1, len(nav_arr)):
        if not np.isnan(nav_arr[i]) and not np.isnan(nav_arr[i - 1]) and nav_arr[i - 1] > 0:
            daily_returns.append(float(nav_arr[i] / nav_arr[i - 1] - 1.0))
        else:
            daily_returns.append(None)

    result_df = pd.DataFrame({
        "trading_date": dates_list,
        "nav": nav_series,
        "cumulative_return": cum_returns,
        "daily_return": daily_returns,
        "drawdown": drawdowns,
    })

    return {
        "status": "valid",
        "t0_date": t0_date,
        "end_date": dates_list[-1],
        "initial_nav": nav_0,
        "initial_cash": initial_cash,
        "final_nav": final_nav,
        "cumulative_return": final_return,
        "max_drawdown": max_dd,
        "bars_count": len(dates_list),
        "gap_count": sum(has_gap_series),
        "result_df": result_df,
        "disclaimer": "Lưu ý: Giá chưa điều chỉnh sự kiện quyền (unadjusted). Mô phỏng mua và giữ giả định, không bao gồm cổ tức tiền mặt.",
    }


def compare_portfolios(
    positions_a: dict[str, int],
    positions_b: dict[str, int],
    total_budget: float,
    bars_df: pd.DataFrame,
    start_date: str | None = None,
    end_date: str | None = None,
    buy_fee: float = 0.0,
) -> dict[str, Any]:
    """Compare two portfolios under identical initial budget and time horizon.

    Rules:
    - total_budget is the shared pre-fee capital for both portfolios.
    - Initial fee deducted: cash_j = total_budget - cost_j - fees_j.
    - If cash_j < 0: rejected due to budget deficit.
    - NAV_0 = total_budget - fees_j.
    - Both cumulative return on NAV_0 AND net return on total pre-fee budget are computed:
      net_return_on_budget = (final_nav - total_budget) / total_budget.
    """
    if total_budget <= 0:
        return {"status": "error", "reason": "Ngân sách ban đầu phải lớn hơn 0."}

    all_symbols = sorted(set(list(positions_a.keys()) + list(positions_b.keys())))

    # Validate input data
    if bars_df is None or bars_df.empty:
        return {"status": "error", "reason": "Không có dữ liệu lịch sử giá daily."}

    df = bars_df.copy()
    df["symbol"] = df["symbol"].astype(str).str.upper().str.strip()
    df["trading_date"] = df["trading_date"].astype(str).str.strip()
    df = df.drop_duplicates(subset=["symbol", "trading_date"], keep="last")

    # Check for completely missing symbols
    available_symbols = set(df["symbol"].unique())
    missing = [s for s in all_symbols if s not in available_symbols]
    if missing:
        return {"status": "error", "reason": f"Thiếu dữ liệu lịch sử cho các mã: {', '.join(missing)}."}

    df = df[df["symbol"].isin(all_symbols)]
    if start_date:
        df = df[df["trading_date"] >= start_date]
    if end_date:
        df = df[df["trading_date"] <= end_date]

    pivot_df = df.pivot(index="trading_date", columns="symbol", values="close").sort_index()

    valid_mask = pd.Series(True, index=pivot_df.index)
    for sym in all_symbols:
        col = pivot_df[sym]
        valid_mask = valid_mask & col.notna() & (col > 0)

    valid_common_dates = pivot_df.index[valid_mask].tolist()
    if not valid_common_dates:
        return {"status": "error", "reason": "Không có ngày chung hợp lệ đủ giá cho cả hai danh mục."}

    t0_date = valid_common_dates[0]
    t0_prices = pivot_df.loc[t0_date].to_dict()

    # Cost computation A
    cost_a = sum(positions_a.get(s, 0) * float(t0_prices.get(s, 0)) for s in positions_a)
    fee_a = cost_a * buy_fee
    cash_a = total_budget - cost_a - fee_a
    if cash_a < 0:
        return {"status": "error", "reason": f"Danh mục A vượt ngân sách tại t0 ({t0_date}): thiếu {-cash_a:,.0f} VND."}

    # Cost computation B
    cost_b = sum(positions_b.get(s, 0) * float(t0_prices.get(s, 0)) for s in positions_b)
    fee_b = cost_b * buy_fee
    cash_b = total_budget - cost_b - fee_b
    if cash_b < 0:
        return {"status": "error", "reason": f"Danh mục B vượt ngân sách tại t0 ({t0_date}): thiếu {-cash_b:,.0f} VND."}

    res_a = run_buy_and_hold(positions_a, cash_a, bars_df, start_date=t0_date, end_date=end_date)
    res_b = run_buy_and_hold(positions_b, cash_b, bars_df, start_date=t0_date, end_date=end_date)

    if res_a["status"] != "valid" or res_b["status"] != "valid":
        return {
            "status": "error",
            "reason": f"Lỗi tính toán: A: {res_a.get('reason')} | B: {res_b.get('reason')}",
        }

    # Net return on initial pre-fee budget
    final_nav_a = res_a["final_nav"]
    final_nav_b = res_b["final_nav"]
    net_ret_budget_a = (final_nav_a - total_budget) / total_budget if final_nav_a is not None else None
    net_ret_budget_b = (final_nav_b - total_budget) / total_budget if final_nav_b is not None else None

    return {
        "status": "valid",
        "t0_date": t0_date,
        "total_budget": total_budget,
        "portfolio_a": {
            "cash": cash_a,
            "cost": cost_a,
            "fees": fee_a,
            "nav_0": total_budget - fee_a,
            "final_nav": final_nav_a,
            "cumulative_return": res_a["cumulative_return"],
            "net_return_on_budget": net_ret_budget_a,
            "max_drawdown": res_a["max_drawdown"],
            "df": res_a["result_df"],
        },
        "portfolio_b": {
            "cash": cash_b,
            "cost": cost_b,
            "fees": fee_b,
            "nav_0": total_budget - fee_b,
            "final_nav": final_nav_b,
            "cumulative_return": res_b["cumulative_return"],
            "net_return_on_budget": net_ret_budget_b,
            "max_drawdown": res_b["max_drawdown"],
            "df": res_b["result_df"],
        },
    }


def replay_events(
    events: list[dict[str, Any]],
    received_cutoff: str | None = None,
    dataset_id: str | None = None,
) -> dict[str, Any]:
    """Strictly point-in-time replay without lookahead.

    Rules:
    - Pure function that reconstructs snapshot from scratch (seeking backward resets state completely).
    - Ignores events from other datasets (never mixes demo and ssi).
    - Ignores events received after received_cutoff.
    - Late quote/trade arrivals do not revert current state to older event timestamps.
    """
    sorted_events = sorted(events, key=lambda e: (e.get("received_at", ""), e.get("sequence", 0)))

    prices: dict[str, Any] = {}
    quotes: dict[str, Any] = {}
    last_event_time = None
    processed_count = 0

    for ev in sorted_events:
        # Dataset isolation check
        if dataset_id and ev.get("dataset_id") != dataset_id:
            continue

        rec_at = ev.get("received_at", "")
        if received_cutoff and rec_at > received_cutoff:
            break

        processed_count += 1
        sym = str(ev.get("symbol", "")).upper().strip()
        kind = ev.get("kind")
        ev_time = ev.get("event_time")
        last_event_time = ev_time or rec_at
        payload = ev.get("payload", {})

        if kind in ("price", "trade"):
            px = payload.get("price_vnd") or payload.get("price")
            if px is not None:
                # Do not revert if existing price has a newer event_time
                existing_p = prices.get(sym)
                if existing_p and existing_p.get("event_time") and ev_time:
                    p_dt = data.parse_iso_time(ev_time)
                    e_dt = data.parse_iso_time(existing_p["event_time"])
                    if p_dt and e_dt and p_dt < e_dt:
                        continue

                prices[sym] = {
                    "price_vnd": float(px),
                    "event_time": ev_time,
                    "price_type": payload.get("price_type", "last"),
                    "is_stale": False,
                }
        elif kind == "quote":
            # Do not overwrite if existing quote has a newer event_time
            existing_q = quotes.get(sym)
            if existing_q and existing_q.get("event_time") and ev_time:
                q_dt = data.parse_iso_time(ev_time)
                eq_dt = data.parse_iso_time(existing_q["event_time"])
                if q_dt and eq_dt and q_dt < eq_dt:
                    continue

            quotes[sym] = {
                "bids": payload.get("bids", []),
                "asks": payload.get("asks", []),
                "event_time": ev_time,
                "session": payload.get("session", "continuous"),
            }

    return {
        "status": "valid",
        "dataset_id": dataset_id,
        "cutoff": received_cutoff,
        "processed_events_count": processed_count,
        "total_events_count": len(events),
        "as_of": last_event_time or received_cutoff,
        "prices": prices,
        "quotes": quotes,
    }
