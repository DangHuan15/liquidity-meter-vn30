"""Plotly reusable chart builders for Portfolio Sentinel adhering to UI/UX Pro Max and Midnight Finance tokens."""
from __future__ import annotations

from typing import Any
import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

# Design Tokens Palette
CANVAS = "#0A0F1D"
SURFACE = "rgba(17, 27, 46, 0.75)"
PLOT_BG = "rgba(15, 23, 42, 0.4)"
BORDER = "rgba(255, 255, 255, 0.08)"
GRID_COLOR = "rgba(255, 255, 255, 0.05)"
ZERO_LINE = "rgba(255, 255, 255, 0.12)"

TEXT_PRIMARY = "#F8FAFC"
TEXT_SECONDARY = "#94A3B8"
ACCENT_TEAL = "#2DD4BF"
POSITIVE_GREEN = "#34D399"
NEGATIVE_ROSE = "#FB7185"
WARNING_AMBER = "#FBBF24"
COMPARISON_INDIGO = "#818CF8"
NEUTRAL_SLATE = "#64748B"

CHART_CONFIG = {
    "displaylogo": False,
    "modeBarButtonsToRemove": ["lasso2d", "select2d", "hoverClosestCartesian", "hoverCompareCartesian"],
    "responsive": True,
}


def apply_chart_theme(fig: go.Figure, height: int = 340) -> go.Figure:
    """Style every axis and subplot from the current session's palette."""
    from frontend.theme import palette
    p = palette()
    fig.update_layout(paper_bgcolor=p["surface"], plot_bgcolor=p["surface"], height=height,
        margin={"l": 48, "r": 24, "t": 45, "b": 38},
        font={"color": p["text"], "family": "Inter, Segoe UI, sans-serif", "size": 12},
        hoverlabel={"bgcolor": p["surface"], "bordercolor": p["border"], "font": {"color": p["text"]}},
        legend={"font": {"color": p["muted"], "size": 11}, "bgcolor": p["surface"],
                "orientation": "h", "yanchor": "bottom", "y": 1.02, "xanchor": "right", "x": 1})
    fig.update_xaxes(gridcolor=p["grid"], zerolinecolor=p["border"], linecolor=p["border"], tickfont={"color":p["muted"]})
    fig.update_yaxes(gridcolor=p["grid"], zerolinecolor=p["border"], linecolor=p["border"], tickfont={"color":p["muted"]})
    for trace in fig.data:
        if getattr(trace, "type", None) == "bar" and trace.marker.color == ACCENT_TEAL:
            trace.marker.color = p["accent"]
    return fig


def create_allocation_bar(positions: list[dict[str, Any]]) -> go.Figure:
    """Horizontal bar chart showing asset allocation weights (NAV vs Equity)."""
    valid_positions = [p for p in positions if p.get("market_value_vnd") and p.get("market_value_vnd") > 0]
    valid_positions.sort(key=lambda p: p.get("market_value_vnd", 0), reverse=False)

    symbols = [p["symbol"] for p in valid_positions]
    nav_weights = [p.get("weight_nav", 0) * 100 for p in valid_positions]
    eq_weights = [p.get("weight_equity", 0) * 100 if p.get("weight_equity") is not None else 0 for p in valid_positions]
    values_vnd = [p.get("market_value_vnd", 0) for p in valid_positions]

    fig = go.Figure()
    fig.add_trace(go.Bar(
        y=symbols,
        x=nav_weights,
        name="Tỷ trọng / NAV (%)",
        orientation="h",
        marker={"color": ACCENT_TEAL, "line": {"color": BORDER, "width": 1}},
        customdata=values_vnd,
        hovertemplate="<b>%{y}</b><br>Tỷ trọng NAV: %{x:.1f}%<br>Giá trị: %{customdata:,.0f} ₫<extra></extra>",
    ))
    fig.add_trace(go.Bar(
        y=symbols,
        x=eq_weights,
        name="Tỷ trọng / Cổ phiếu (%)",
        orientation="h",
        marker={"color": COMPARISON_INDIGO, "line": {"color": BORDER, "width": 1}},
        customdata=values_vnd,
        hovertemplate="<b>%{y}</b><br>Tỷ trọng Cổ phiếu: %{x:.1f}%<br>Giá trị: %{customdata:,.0f} ₫<extra></extra>",
    ))

    fig.update_layout(barmode="group", xaxis={"ticksuffix": "%", "gridcolor": GRID_COLOR})
    return apply_chart_theme(fig, height=320)


def create_depth_chart(quote: dict[str, Any] | None) -> go.Figure:
    """Stepped order book depth chart (Teal Bids, Rose Asks)."""
    fig = go.Figure()
    if not quote or not quote.get("bids") or not quote.get("asks"):
        fig.add_annotation(
            text="Chưa có dữ liệu sổ lệnh hai chiều từ SSI",
            showarrow=False,
            font={"color": WARNING_AMBER, "size": 13, "family": "Plus Jakarta Sans, sans-serif"},
        )
        fig.update_layout(
            xaxis={"visible": False},
            yaxis={"visible": False},
        )
        return apply_chart_theme(fig, height=320)

    # Bids descending, Asks ascending
    bids = sorted(quote["bids"], key=lambda x: float(x[0]), reverse=True)
    asks = sorted(quote["asks"], key=lambda x: float(x[0]))

    bid_prices = [float(b[0]) for b in bids]
    bid_cum_vol = list(np.cumsum([int(b[1]) for b in bids]))

    ask_prices = [float(a[0]) for a in asks]
    ask_cum_vol = list(np.cumsum([int(a[1]) for a in asks]))

    is_stale = bool(quote.get("is_stale", False))

    # Step-line with area fill
    fig.add_trace(go.Scatter(
        x=bid_prices,
        y=bid_cum_vol,
        fill="tozeroy",
        mode="lines+markers",
        name="Dư Mua (Bids)" + (" [Tham khảo]" if is_stale else ""),
        line={"color": POSITIVE_GREEN, "width": 2.5, "shape": "hv"},
        fillcolor="rgba(52, 211, 153, 0.2)",
        marker={"size": 6, "color": POSITIVE_GREEN},
        hovertemplate="<b>Giá Mua:</b> %{x:,.0f} ₫<br><b>KL Tích Lũy:</b> %{y:,} cp<extra></extra>",
    ))

    fig.add_trace(go.Scatter(
        x=ask_prices,
        y=ask_cum_vol,
        fill="tozeroy",
        mode="lines+markers",
        name="Dư Bán (Asks)" + (" [Tham khảo]" if is_stale else ""),
        line={"color": NEGATIVE_ROSE, "width": 2.5, "shape": "vh"},
        fillcolor="rgba(251, 113, 133, 0.2)",
        marker={"size": 6, "color": NEGATIVE_ROSE},
        hovertemplate="<b>Giá Bán:</b> %{x:,.0f} ₫<br><b>KL Tích Lũy:</b> %{y:,} cp<extra></extra>",
    ))

    if is_stale:
        fig.add_annotation(
            text="⚠️ Dữ liệu ngoài giờ giao dịch (Chỉ mang tính tham khảo)",
            xref="paper", yref="paper",
            x=0.5, y=0.98,
            showarrow=False,
            font={"color": WARNING_AMBER, "size": 11, "family": "Plus Jakarta Sans, sans-serif"},
            bgcolor="rgba(15, 23, 42, 0.8)",
            bordercolor="rgba(245, 158, 11, 0.3)",
            borderwidth=1,
        )

    fig.update_layout(
        xaxis={"title": "Mức Giá (VND)", "tickformat": ",.0f", "gridcolor": GRID_COLOR},
        yaxis={"title": "Khối Lượng Lũy Kế (CP)", "tickformat": ",.0f", "gridcolor": GRID_COLOR},
    )
    return apply_chart_theme(fig, height=320)


def create_stress_loss_bar(positions: list[dict[str, Any]]) -> go.Figure:
    """Horizontal bar chart of price loss contribution per symbol under stress."""
    pos_sorted = sorted(positions, key=lambda p: p["price_loss"], reverse=True)
    symbols = [p["symbol"] for p in pos_sorted]
    losses_m = [p["price_loss"] / 1_000_000.0 for p in pos_sorted]
    loss_pcts = [p.get("shock_rate", 0) * 100 for p in pos_sorted]

    fig = go.Figure()
    fig.add_trace(go.Bar(
        x=losses_m,
        y=symbols,
        orientation="h",
        marker={"color": NEGATIVE_ROSE, "line": {"color": "rgba(251, 113, 133, 0.5)", "width": 1}},
        name="Tổn thất giá (Triệu ₫)",
        customdata=loss_pcts,
        hovertemplate="<b>%{y}</b><br>Mức sốc: %{customdata:.1f}%<br>Tổn thất: %{x:,.2f} triệu ₫<extra></extra>",
    ))

    fig.update_layout(
        xaxis={"title": "Tổn Thất Dự Kiến (Triệu VND)", "gridcolor": GRID_COLOR},
        yaxis={"autorange": "reversed"},
    )
    return apply_chart_theme(fig, height=max(260, len(symbols) * 38))


def create_rebalance_comparison_bar(before_m: dict[str, Any], after_m: dict[str, Any]) -> go.Figure:
    """Grouped bar comparison of risk and allocation metrics before vs after rebalance."""
    categories = ["Tiền mặt (%)", "Top 1 CP (%)", "HHI (x100)"]
    val_before = [
        (before_m.get("cash_weight") or 0) * 100,
        (before_m.get("top1") or 0) * 100,
        (before_m.get("hhi") or 0) * 100,
    ]
    val_after = [
        (after_m.get("cash_weight") or 0) * 100,
        (after_m.get("top1") or 0) * 100,
        (after_m.get("hhi") or 0) * 100,
    ]

    fig = go.Figure()
    fig.add_trace(go.Bar(
        x=categories,
        y=val_before,
        name="Trước Điều Chỉnh",
        marker={"color": NEUTRAL_SLATE, "line": {"color": BORDER, "width": 1}},
        hovertemplate="%{x}: %{y:.2f}%<extra></extra>",
    ))
    fig.add_trace(go.Bar(
        x=categories,
        y=val_after,
        name="Sau Điều Chỉnh",
        marker={"color": ACCENT_TEAL, "line": {"color": "rgba(45, 212, 191, 0.5)", "width": 1}},
        hovertemplate="%{x}: %{y:.2f}%<extra></extra>",
    ))

    fig.update_layout(barmode="group", yaxis={"gridcolor": GRID_COLOR, "ticksuffix": "%"})
    return apply_chart_theme(fig, height=280)


def create_backtest_chart(result_df: pd.DataFrame) -> go.Figure:
    """Two-row synchronized subplot: Equity Curve (NAV) on top, Drawdown (%) on bottom."""
    fig = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.08,
        row_heights=[0.72, 0.28],
    )

    # 1. NAV Curve with gradient area fill
    nav_mil = result_df["nav"] / 1_000_000.0
    fig.add_trace(
        go.Scatter(
            x=result_df["trading_date"],
            y=nav_mil,
            mode="lines",
            name="NAV (Triệu ₫)",
            line={"color": ACCENT_TEAL, "width": 2.5},
            fill="tozeroy",
            fillcolor="rgba(45, 212, 191, 0.08)",
            hovertemplate="Ngày: %{x}<br><b>NAV:</b> %{y:,.2f} triệu ₫<extra></extra>",
        ),
        row=1,
        col=1,
    )

    # 2. Drawdown Area
    dd_pct = result_df["drawdown"] * 100.0
    fig.add_trace(
        go.Scatter(
            x=result_df["trading_date"],
            y=dd_pct,
            mode="lines",
            name="Drawdown (%)",
            line={"color": NEGATIVE_ROSE, "width": 1.5},
            fill="tozeroy",
            fillcolor="rgba(251, 113, 133, 0.18)",
            hovertemplate="Ngày: %{x}<br><b>Drawdown:</b> %{y:.2f}%<extra></extra>",
        ),
        row=2,
        col=1,
    )

    fig.update_yaxes(title_text="NAV (Triệu ₫)", gridcolor=GRID_COLOR, row=1, col=1)
    fig.update_yaxes(title_text="DD (%)", ticksuffix="%", gridcolor=GRID_COLOR, row=2, col=1)
    fig.update_xaxes(gridcolor=GRID_COLOR)

    return apply_chart_theme(fig, height=380)


def create_comparison_backtest_chart(df_a: pd.DataFrame, df_b: pd.DataFrame, name_a: str, name_b: str) -> go.Figure:
    """Line chart comparing NAV trajectories of two portfolios starting from identical capital."""
    fig = go.Figure()

    fig.add_trace(go.Scatter(
        x=df_a["trading_date"],
        y=df_a["nav"] / 1_000_000.0,
        mode="lines",
        name=f"{name_a} (Triệu ₫)",
        line={"color": ACCENT_TEAL, "width": 2.5},
        hovertemplate=f"<b>{name_a}</b><br>Ngày: %{{x}}<br>NAV: %{{y:,.2f}} triệu ₫<extra></extra>",
    ))

    fig.add_trace(go.Scatter(
        x=df_b["trading_date"],
        y=df_b["nav"] / 1_000_000.0,
        mode="lines",
        name=f"{name_b} (Triệu ₫)",
        line={"color": COMPARISON_INDIGO, "width": 2.5},
        hovertemplate=f"<b>{name_b}</b><br>Ngày: %{{x}}<br>NAV: %{{y:,.2f}} triệu ₫<extra></extra>",
    ))

    fig.update_layout(
        xaxis={"title": "Ngày Giao Dịch", "gridcolor": GRID_COLOR},
        yaxis={"title": "NAV (Triệu VND)", "gridcolor": GRID_COLOR},
    )
    return apply_chart_theme(fig, height=340)


# ==============================================================================
# LIQUIDITY METER CHARTS (FINTECH MODERN DARK THEME)
# ==============================================================================

def create_risk_distribution_donut(counts: dict[str, int] | None = None) -> go.Figure:
    """Donut chart for liquidity risk distribution with center label."""
    if not counts:
        counts = {}

    labels = ["Thấp", "Trung bình", "Cao", "Rất cao"]
    values = [counts.get(k, 0) for k in labels]
    colors = ["#B8F55A", "#F5C95A", "#FF9A5C", "#FF6B6B"]
    total = sum(values)

    fig = go.Figure(
        data=[
            go.Pie(
                labels=labels,
                values=values,
                hole=0.70,
                sort=False,
                direction="clockwise",
                marker={"colors": colors, "line": {"color": "#1F2226", "width": 2}},
                textinfo="none",
                hovertemplate="<b>%{label}</b>: %{value} mã (%{percent})<extra></extra>",
            )
        ]
    )

    fig.add_annotation(
        text=f"<b style='font-family:Space Grotesk;font-size:24px;color:#F2F4F0;'>{total}</b><br><span style='font-size:11px;color:#8F96A0;'>mã</span>",
        x=0.5,
        y=0.5,
        showarrow=False,
        align="center",
    )

    fig.update_layout(
        showlegend=False,
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        height=190,
        margin={"l": 10, "r": 10, "t": 10, "b": 10},
    )
    return fig


def create_intraday_spread_chart(
    symbol: str = "PVD",
    data_points: list[dict] | None = None,
    q25: float | None = None,
    q75: float | None = None,
) -> go.Figure:
    """Intraday spread area chart with 25-75th percentile normal band."""
    times = [p["time"] for p in (data_points or [])]
    spreads = [p["spread"] for p in (data_points or [])]

    fig = go.Figure()

    if q25 is not None and q75 is not None:
        # 1. Normal Band (Grey Shaded 25-75th percentile)
        fig.add_trace(
            go.Scatter(
                x=times,
                y=[q75 * 100.0] * len(times),
                mode="lines",
                line={"width": 0},
                showlegend=False,
                hoverinfo="skip",
            )
        )
        fig.add_trace(
            go.Scatter(
                x=times,
                y=[q25 * 100.0] * len(times),
                mode="lines",
                line={"width": 0},
                fill="tonexty",
                fillcolor="rgba(143, 150, 160, 0.12)",
                name="Mức bình thường (25-75%)",
                hoverinfo="skip",
            )
        )
    
    # 2. Main Lime Green Area Line
    fig.add_trace(
        go.Scatter(
            x=times,
            y=spreads,
            mode="lines",
            line={"color": "#B8F55A", "width": 2.5},
            fill="tozeroy",
            fillcolor="rgba(184, 245, 90, 0.12)",
            name=f"{symbol} Spread",
            hovertemplate="Giờ: %{x}<br>Spread: <b>%{y:.2f}%</b><extra></extra>",
        )
    )

    # 3. Highlighting alert points exceeding normal
    exceed_x = [times[i] for i, s in enumerate(spreads) if q75 is not None and s > (q75 * 100.0 * 1.5)]
    exceed_y = [spreads[i] for i, s in enumerate(spreads) if q75 is not None and s > (q75 * 100.0 * 1.5)]
    if exceed_x:
        fig.add_trace(
            go.Scatter(
                x=exceed_x,
                y=exceed_y,
                mode="markers",
                marker={"color": "#FF9A5C", "size": 7, "symbol": "circle"},
                name="Vượt ngưỡng",
                hovertemplate="Cảnh báo: %{x} (Spread %{y:.2f}%)<extra></extra>",
            )
        )

    fig.update_layout(
        showlegend=False,
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        height=145,
        margin={"l": 35, "r": 15, "t": 10, "b": 25},
        xaxis={
            "showgrid": False,
            "type": "date",
            "tickformat": "%H:%M",
            "tickfont": {"size": 9.5, "color": "#8F96A0"},
        },
        yaxis={
            "showgrid": True,
            "gridcolor": "#23262B",
            "ticksuffix": "%",
            "tickfont": {"size": 9.5, "color": "#8F96A0"},
        },
    )
    return fig


def create_symmetric_depth_bars(
    symbol: str = "PVD",
    quote: dict[str, Any] | None = None,
) -> go.Figure:
    """Symmetric 3-level depth ladder (Buy left #B8F55A, Sell right #FF9A5C)."""
    bids = (quote or {}).get("bids", [])[:3]
    asks = (quote or {}).get("asks", [])[:3]
    buy_vols = [int(b[1]) / 1000.0 for b in bids]
    sell_vols = [int(a[1]) / 1000.0 for a in asks]
    buy_prices = [float(b[0]) for b in bids]
    sell_prices = [float(a[0]) for a in asks]

    levels = ["Mức 1", "Mức 2", "Mức 3"]

    fig = go.Figure()

    # Buy Side (Left - negative values for mirror effect)
    fig.add_trace(
        go.Bar(
            y=levels[:len(buy_vols)],
            x=[-v for v in buy_vols],
            orientation="h",
            name="Mua (Bid)",
            marker={"color": "#B8F55A", "line": {"color": "#1F2226", "width": 1}},
            customdata=buy_prices,
            hovertemplate="Mua: %{customdata:,.0f} ₫<br>Khối lượng: %{text:,.0f}k cp<extra></extra>",
            text=[f"{v:.0f}k" for v in buy_vols],
            textposition="inside",
            insidetextanchor="middle",
        )
    )

    # Sell Side (Right - positive values)
    fig.add_trace(
        go.Bar(
            y=levels[:len(sell_vols)],
            x=sell_vols,
            orientation="h",
            name="Bán (Ask)",
            marker={"color": "#FF9A5C", "line": {"color": "#1F2226", "width": 1}},
            customdata=sell_prices,
            hovertemplate="Bán: %{customdata:,.0f} ₫<br>Khối lượng: %{text:,.0f}k cp<extra></extra>",
            text=[f"{v:.0f}k" for v in sell_vols],
            textposition="inside",
            insidetextanchor="middle",
        )
    )

    fig.update_layout(
        barmode="overlay",
        showlegend=False,
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        height=135,
        margin={"l": 10, "r": 10, "t": 8, "b": 18},
        xaxis={
            "visible": False,
        },
        yaxis={
            "visible": False,
            "autorange": "reversed",
        },
    )
    return fig

