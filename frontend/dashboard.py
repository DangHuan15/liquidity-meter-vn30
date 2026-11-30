"""Streamlit dashboard views and UI components for Portfolio Sentinel.

Adheres strictly to Midnight Finance "UI/UX Pro Max" Design System:
- Sidebar-driven navigation rendering only the selected page
- High-contrast typography and Vietnamese financial formatting
- Interactive data editing with validation and clean feedback
- Strict source dataset isolation
- High-density visual depth ladders and glassmorphic micro-cards
"""
from __future__ import annotations

import html
import json
from typing import Any
import pandas as pd
import streamlit as st

import settings
from API.ssi import SSIClient, sanitize_message
from backend import data, finance, portfolio, watchlist
from backtest import engine
from frontend import charts
from frontend.theme import render_theme_switch


# ==============================================================================
# FORMATTING & UI HELPERS
# ==============================================================================

def format_vnd(val: float | None, compact: bool = False) -> str:
    """Format currency in Vietnamese standard (e.g. 120.000.000 ₫ or 120,0 triệu ₫)."""
    if val is None or pd.isna(val):
        return "—"
    try:
        f_val = float(val)
        if compact:
            if abs(f_val) >= 1_000_000_000:
                return f"{f_val / 1_000_000_000:,.2f} tỷ ₫".replace(",", "X").replace(".", ",").replace("X", ".")
            elif abs(f_val) >= 1_000_000:
                return f"{f_val / 1_000_000:,.1f} triệu ₫".replace(",", "X").replace(".", ",").replace("X", ".")
        # Full formatted number
        formatted = f"{f_val:,.0f}".replace(",", ".")
        return f"{formatted} ₫"
    except (ValueError, TypeError):
        return "—"


def format_pct(val: float | None, sign: bool = False) -> str:
    """Format percentage (e.g. 12,5% or +12,5%)."""
    if val is None or pd.isna(val):
        return "—"
    try:
        f_val = float(val) * 100.0
        prefix = "+" if (sign and f_val > 0) else ""
        formatted = f"{prefix}{f_val:.2f}".replace(".", ",")
        return f"{formatted}%"
    except (ValueError, TypeError):
        return "—"


def render_table(frame, **kwargs):
    """Accessible tables inherit the page palette, including headers and empty states."""
    df = frame if isinstance(frame, pd.DataFrame) else pd.DataFrame(frame)
    if df.empty:
        st.caption("Chưa có dữ liệu để hiển thị.")
        return
    st.markdown('<div class="sentinel-table">' + df.to_html(index=False, escape=True, border=0) + '</div>', unsafe_allow_html=True)


def render_metric_card(
    label: str,
    value: str,
    sub_text: str = "",
    val_class: str = "sentinel-kpi-value",
    sub_class: str = "sentinel-val-neutral",
    icon: str = "",
) -> None:
    """Render a standalone Midnight Finance KPI card with Bento aesthetics."""
    icon_html = f"<span style='font-size:1.05rem;'>{icon}</span>" if icon else ""
    card_html = f"""
    <div class="sentinel-kpi-card">
        <div class="sentinel-kpi-label">
            <span>{html.escape(label)}</span>
            {icon_html}
        </div>
        <div class="{val_class}">{html.escape(value)}</div>
        {"<div class='sentinel-kpi-sub " + sub_class + "'>" + html.escape(sub_text) + "</div>" if sub_text else ""}
    </div>
    """
    st.markdown("".join(line.strip() for line in card_html.splitlines()), unsafe_allow_html=True)


def render_header(
    title: str,
    desc: str,
    snapshot: dict[str, Any],
    collector_st: dict[str, Any] | None,
) -> None:
    """Render content header bar with source badge, pulsing live dot and freshness info."""
    as_of = snapshot.get("as_of", "—")
    badge_html = '<span class="sentinel-badge sentinel-badge-ssi">● SSI FASTCONNECT V3</span>'

    status_txt = collector_st.get("status", "chưa chạy") if collector_st else "chưa chạy"
    heartbeat = data.parse_iso_time(collector_st.get("heartbeat_at")) if collector_st else None
    age = (pd.Timestamp.now(tz=settings.APP_TZ).to_pydatetime() - heartbeat).total_seconds() if heartbeat else float("inf")
    event_dt = data.parse_iso_time(collector_st.get("last_event_at")) if collector_st else None
    event_age = (pd.Timestamp.now(tz=settings.APP_TZ).to_pydatetime() - event_dt).total_seconds() if event_dt else float("inf")

    if status_txt in ("streaming_active", "stream_connected", "authenticated", "reconnecting") and age > 30:
        status_txt = "offline"
    if status_txt == "streaming_active" and event_age > 60:
        status_txt = "stream_connected"

    if status_txt == "streaming_active":
        conn_html = '<span class="sentinel-badge sentinel-badge-active"><span class="sentinel-pulse-dot"></span> STREAM LIVE</span>'
    elif status_txt == "stream_connected":
        conn_html = '<span class="sentinel-badge sentinel-badge-ssi">● WS KẾT NỐI</span>'
    elif status_txt == "authenticated":
        conn_html = '<span class="sentinel-badge sentinel-badge-ssi">● REST AUTH</span>'
    elif status_txt == "reconnecting":
        conn_html = '<span class="sentinel-badge sentinel-badge-warning">● ĐANG KẾT NỐI LẠI</span>'
    elif status_txt == "offline":
        conn_html = '<span class="sentinel-badge sentinel-badge-warning">● COLLECTOR MẤT TÍN HIỆU</span>'
    elif status_txt == "error":
        conn_html = '<span class="sentinel-badge sentinel-badge-warning">● LỖI KẾT NỐI SSI</span>'
    elif not collector_st:
        conn_html = '<span class="sentinel-badge sentinel-badge-warning">● COLLECTOR CHƯA KHỞI CHẠY</span>'
    else:
        conn_html = '<span class="sentinel-badge sentinel-badge-warning">● COLLECTOR ĐÃ DỪNG</span>' 

    header_html = f"""
    <div class="sentinel-header-row">
        <div>
            <h2 class="sentinel-header-title">{html.escape(title)}</h2>
            <p class="sentinel-header-desc">{html.escape(desc)}</p>
        </div>
        <div class="sentinel-header-meta">
            {badge_html}
            {conn_html}
            <span>Cập nhật trang (UTC+7): <b>{html.escape(as_of[:19].replace('T', ' '))}</b></span>
        </div>
    </div>
    """
    st.markdown("".join(line.strip() for line in header_html.splitlines()), unsafe_allow_html=True)


# ==============================================================================
# STATE INITIALIZATION
# ==============================================================================

def default_portfolio(mode=None, db_path=None):
    saved = [p for p in data.list_portfolios(db_path) if not any(str(x.get("symbol", "")).startswith("DEMO_") for x in p.get("positions", []))]
    if saved:
        return next((p for p in saved if p["id"] == "user_portfolio"), saved[0])
    empty = {"id": "user_portfolio", "name": "Danh mục của tôi", "cash_vnd": 0.0, "positions": []}
    data.save_portfolio(empty, db_path)
    return empty


def clear_analysis():
    for key in ("last_reb_result", "last_bt_res", "frozen_snapshot", "analysis_context"):
        st.session_state.pop(key, None)
    st.session_state["frozen_snapshot"] = None
    st.session_state["target_quantities"] = {}


def init_session_state():
    """Initialize Streamlit persistent session state keys strictly for SSI operations."""
    st.session_state["selected_mode"] = "ssi"

    if "current_portfolio" not in st.session_state or any(str(x.get("symbol", "")).startswith("DEMO_") for x in st.session_state["current_portfolio"].get("positions", [])):
        st.session_state["current_portfolio"] = default_portfolio()

    if "frozen_snapshot" not in st.session_state:
        st.session_state["frozen_snapshot"] = None

    if "nav_page" not in st.session_state:
        st.session_state["nav_page"] = "overview"

    if "target_quantities" not in st.session_state:
        st.session_state["target_quantities"] = {}

    if "last_reb_result" not in st.session_state:
        st.session_state["last_reb_result"] = None

    if "editing_portfolio" not in st.session_state:
        st.session_state["editing_portfolio"] = False


# ==============================================================================
# SIDEBAR NAVIGATION
# ==============================================================================

def render_sidebar(db_path=None) -> str:
    """Render 232px Liquidity Meter sidebar with logo and grouped navigation."""
    with st.sidebar:
        # Logo: Rounded square lime green + wave line
        st.markdown(
            """
            <div class="sentinel-logo-container">
                <div class="sentinel-logo-box">
                    <svg viewBox="0 0 24 24" fill="none" stroke="#10190A" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" style="width:20px;height:20px;">
                        <polyline points="2 15 6 11 10 13 15 8 19 10 22 7"></polyline>
                    </svg>
                </div>
                <div>
                    <div class="sentinel-logo-title">Liquidity Meter</div>
                    <div class="sentinel-logo-subtitle">Đo rủi ro thanh khoản</div>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        from frontend.screens import PAGES, go
        legacy={"portfolio":"Danh mục & vị thế","liquidity":"Thanh khoản","stress":"Stress test","rebalance":"Điều chỉnh","backtest":"Backtest & Replay"}
        if "layout_initialized" not in st.session_state:
            url_page = st.query_params.get("page")
            if url_page in {**PAGES, **legacy}:
                st.session_state.nav_page = url_page
            st.session_state.design_demo = st.query_params.get("mode") == "demo"
            st.session_state.layout_initialized = True
        active=st.session_state.nav_page
        def change_mode():
            st.session_state.design_demo=st.session_state.design_mode_toggle
            st.query_params["mode"]="demo" if st.session_state.design_demo else "ssi"
            st.session_state.pop("sweep_request",None)
        for i,(page,label) in enumerate(PAGES.items()):
            if i in (0,4):
                group="BẢNG ĐIỀU KHIỂN" if i==0 else "HỆ THỐNG"
                st.markdown(f'<div class="sentinel-menu-category">{group}</div>',unsafe_allow_html=True)
            st.button(label,key="nav_"+page,type="primary" if active==page else "secondary",
                      use_container_width=True,on_click=go,args=(page,))
        with st.expander("Công cụ & nguồn dữ liệu"):
            if active in PAGES:
                st.toggle("Dữ liệu minh họa",value=st.session_state.design_demo,key="design_mode_toggle",on_change=change_mode)
            st.button("Làm mới dữ liệu",key="refresh_snapshot")
            for page,label in legacy.items():
                st.button(label,key="nav_"+page,type="primary" if active==page else "secondary",on_click=go,args=(page,))
        selected_page = active
        if active in legacy:
            # Portfolio Switcher in a neat expander
            with st.expander("📁 Danh mục theo dõi", expanded=False):
                saved_pfs = [p for p in data.list_portfolios(db_path) if not any(str(x.get("symbol", "")).startswith("DEMO_") for x in p.get("positions", []))]
                pf_options = {p["id"]: f"{p['name']} ({p['id']})" for p in saved_pfs}
                curr_id = st.session_state["current_portfolio"].get("id")
                selected_id = st.selectbox(
                    "Chọn danh mục",
                    options=list(pf_options.values()) or [curr_id],
                    index=list(pf_options.keys()).index(curr_id) if curr_id in pf_options else 0,
                    label_visibility="collapsed",
                )
                selected_id = next((k for k, v in pf_options.items() if v == selected_id), selected_id)
                if selected_id != curr_id:
                    loaded_pf = data.get_portfolio(selected_id, db_path)
                    if loaded_pf:
                        st.session_state["current_portfolio"] = loaded_pf
                        clear_analysis()
                        st.rerun()

            # Connection status & API actions
            with st.expander("Trạng thái SSI V3", expanded=False):
                status = data.get_collector_status("ssi_live", db_path) or {}
                st.caption(f"Collector: **{status.get('status', 'Chưa khởi chạy')}**")
                st.caption(f"Heartbeat: {(status.get('heartbeat_at') or '—')[:19]}")
                sec_stats = data.get_securities_count(db_path)
                st.caption(f"Mã niêm yết: **{sec_stats.get('total', 0):,}** mã")

                col_btn1, col_btn2 = st.columns(2)
                with col_btn1:
                    if st.button("🔄 Đồng bộ mã", use_container_width=True):
                        from API import sync_securities
                        with st.spinner("Đang tải danh mục mã từ SSI..."):
                            try:
                                count = sync_securities.sync_all_securities(db_path=db_path)
                                if count:
                                    st.success(f"Đã đồng bộ {count} mã.")
                                else:
                                    st.warning("SSI chưa trả danh mục mã.")
                            except Exception:
                                st.error("Không đồng bộ được danh mục mã SSI. Kiểm tra cấu hình và kết nối.")
                with col_btn2:
                    if st.button("📥 Nến danh mục", use_container_width=True):
                        from API import sync_securities
                        with st.spinner("Đang tải nến lịch sử..."):
                            symbols = [p["symbol"] for p in st.session_state["current_portfolio"].get("positions", [])]
                            try:
                                results = sync_securities.sync_daily_history(symbols, db_path=db_path)
                                succeeded = sum(n > 0 for n in results.values())
                                if succeeded:
                                    st.success(f"Đã tải nến cho {succeeded} / {len(symbols)} mã.")
                                else:
                                    st.warning("Chưa tải được nến. Kiểm tra mã trong danh mục và kết nối SSI.")
                            except Exception:
                                st.error("Không tải được nến SSI. Kiểm tra cấu hình và kết nối.")

        # Sidebar footer disclaimer
        st.markdown(
            '<div class="sentinel-sidebar-disclaimer">Công cụ phân tích học thuật, không phải khuyến nghị đầu tư.</div>',
            unsafe_allow_html=True,
        )

        return selected_page


# ==============================================================================
# PAGE 1: OVERVIEW (TỔNG QUAN)
# ==============================================================================

# ==============================================================================
# PAGE 1: OVERVIEW (BỘ ĐO THANH KHOẢN CỔ PHIẾU - 3 CỘT RESPONSIVE)
# ==============================================================================

def _header(title, desc, snapshot, db_path=None):
    render_header(title, desc, snapshot, data.get_collector_status('ssi_live', db_path))


def _symbols(snapshot, db_path=None):
    pf = st.session_state.get('current_portfolio') or {}
    vn30 = set(data.get_active_universe_symbols(settings.COLLECTION_UNIVERSE, db_path))
    return sorted({str(p['symbol']).strip().upper() for p in pf.get('positions', [])
                   if str(p.get('symbol', '')).strip() and
                   str(p['symbol']).strip().upper() in vn30})


def _analysis(snapshot, db_path=None, symbols=None, sessions=5):
    history = watchlist.load_history(snapshot)
    rows = watchlist.analyze(snapshot, symbols if symbols is not None else _symbols(snapshot, db_path),
                             history, db_path, sessions)
    return rows, history


def _price_label(kind):
    return {'close_previous': 'Đóng cửa', 'last': 'Khớp gần nhất'}.get(kind, kind or '—')


def _ranking_table(rows, compact=False):
    frame = pd.DataFrame([{'Mã': r['symbol'], 'Tên doanh nghiệp': r['name'],
                   'Giá tham chiếu': format_vnd(r['price']),
                   'Loại giá / ngày': f"{_price_label(r['price_type'])} · {(r['price_time'] or '—')[:10]}",
                   'Điểm / 100': r['score'] if r['score'] is not None else '—',
                   'Mức': r['level'], 'Spread': format_pct(r['spread']),
                   'Z-score': f"{r['z_score']:+.2f}σ" if r['z_score'] is not None else '—',
                   'Độ sâu mua': format_vnd(r['bid_depth'], True),
                   'Độ sâu bán': format_vnd(r['ask_depth'], True),
                   'Lệch KL mua/bán': format_pct(r['imbalance'], True),
                   'Phiên quote tham chiếu': r['baseline_sessions'],
                   'Diễn giải': r['reason']} for r in rows])
    if compact and not frame.empty:
        frame = frame[['Mã', 'Giá tham chiếu', 'Loại giá / ngày', 'Điểm / 100', 'Spread', 'Mức']]
    render_table(frame)


def _empty_quote_notice():
    st.info('Chưa có sổ lệnh SSI hợp lệ, còn mới trong phiên liên tục. '
            'Cần chạy collector và nhận quote thật để phân tích. Nến ngày không thay thế sổ lệnh.')


def render_overview(portfolio_data, snapshot, db_path=None):
    _header('Bộ đo thanh khoản cổ phiếu', 'Giám sát dữ liệu SSI đã lưu · quản trị rủi ro thanh khoản', snapshot, db_path)
    f1, f2 = st.columns(2)
    with f1:
        scope = st.selectbox('Nhóm mã', ['Danh mục hiện tại', 'Mã có dữ liệu SSI', 'Mã cấu hình collector'])
    with f2:
        sessions = st.selectbox('Số phiên quote tham chiếu', [5, 10, 20])
    if scope == 'Danh mục hiện tại':
        symbols = [p['symbol'] for p in portfolio_data.get('positions', [])]
    elif scope == 'Mã có dữ liệu SSI':
        symbols = sorted(set(snapshot.get('prices', {})) | set(snapshot.get('quotes', {})))
    else:
        symbols = settings.SSI_SYMBOLS
    rows, history = _analysis(snapshot, db_path, symbols, sessions)
    valid = [r for r in rows if r['book']['status'] == 'valid']
    scored = [r for r in valid if r['score'] is not None]
    cols = st.columns(4)
    with cols[0]:
        render_metric_card('Quote hợp lệ / Mã theo dõi', f'{len(valid)} / {len(rows)}', 'Quote ≤ 180 giây, phiên liên tục')
    with cols[1]:
        render_metric_card('Spread trung bình', format_pct(sum(r['spread'] for r in valid) / len(valid) if valid else None), f'Tính trên {len(valid)} mã có quote hợp lệ')
    with cols[2]:
        render_metric_card('Mã Cao / Rất cao', str(sum(r['score'] >= 50 for r in scored)) if scored else '—', f'{len(scored)} mã đủ dữ liệu chấm điểm')
    with cols[3]:
        lowest = min(valid, key=lambda r: r['bid_depth']) if valid else None
        render_metric_card('Độ sâu mua thấp nhất', lowest['symbol'] if lowest else '—', format_vnd(lowest['bid_depth'], True) if lowest else 'Chưa có quote hợp lệ')
    if not valid:
        _empty_quote_notice()
    left, right = st.columns([2, 1])
    with left:
        st.subheader('Theo dõi thanh khoản')
        _ranking_table(sorted(rows, key=lambda r: r['score'] if r['score'] is not None else -1, reverse=True), compact=True)
    with right:
        st.subheader('Phân bố rủi ro')
        if scored:
            counts = {level: sum(r['level'] == level for r in scored) for level in ('Thấp', 'Trung bình', 'Cao', 'Rất cao')}
            st.plotly_chart(charts.create_risk_distribution_donut(counts), use_container_width=True)
        else:
            st.caption('Chưa có mã đủ lịch sử quote để chấm điểm. Không gán mức rủi ro cho dữ liệu thiếu.')
        st.subheader('Tình trạng hiện tại')
        alerts = watchlist.current_alerts(rows)
        if alerts:
            st.caption(f'{len(alerts)} điều kiện cần chú ý; xem trang Cảnh báo để biết lý do.')
        else:
            st.caption('Không phát hiện điều kiện cảnh báo trên dữ liệu đang có.')
        st.caption('Nguồn: SSI trong SQLite/JSONL. Trang đọc lại dữ liệu khi thao tác hoặc nhấn Làm mới dữ liệu.')
    with st.expander('Danh mục & vị thế', expanded=False):
        render_portfolio_editor(portfolio_data, snapshot, db_path, browse=False)


def render_risk_ranking(snapshot, db_path=None):
    _header('Xếp hạng rủi ro thanh khoản', 'Chỉ chấm điểm khi có quote hợp lệ và ít nhất 5 phiên quote tham chiếu.', snapshot, db_path)
    rows, _ = _analysis(snapshot, db_path)
    a, b, c = st.columns([2, 1, 2])
    with a:
        query = st.text_input('Tìm kiếm mã hoặc tên công ty').strip().casefold()
    with b:
        level = st.selectbox('Mức rủi ro', ['Tất cả mức', 'Rất cao', 'Cao', 'Trung bình', 'Thấp', 'Chưa đủ dữ liệu'])
    with c:
        sort = st.selectbox('Sắp xếp theo', ['Điểm giảm dần', 'Điểm tăng dần', 'Spread lớn nhất', 'Độ sâu mua thấp nhất'])
    total = len(rows)
    rows = [r for r in rows if (not query or query in (r['symbol'] + ' ' + r['name']).casefold()) and (level == 'Tất cả mức' or r['level'] == level)]
    key = 'spread' if sort == 'Spread lớn nhất' else 'bid_depth' if sort == 'Độ sâu mua thấp nhất' else 'score'
    descending = sort in ('Điểm giảm dần', 'Spread lớn nhất')
    rows.sort(key=lambda r: (r[key] is None, -r[key] if descending and r[key] is not None else r[key] or 0))
    st.caption(f'Hiển thị {len(rows)} / {total} mã theo dõi. Điểm là mô hình học thuật, xem Phương pháp.')
    _ranking_table(rows)


def render_ticker_detail(snapshot, db_path=None):
    _header('Chi tiết thanh khoản mã', 'Giá, sổ lệnh và lịch sử quote từ SSI đã lưu', snapshot, db_path)
    symbols = _symbols(snapshot, db_path)
    if not symbols:
        st.info('Chưa có mã theo dõi. Hãy thêm mã vào danh mục.')
        return
    sym = st.selectbox('Chọn mã chứng khoán', symbols)
    rows, history = _analysis(snapshot, db_path, [sym])
    row = rows[0]
    cols = st.columns(4)
    with cols[0]:
        render_metric_card('Giá tham chiếu', format_vnd(row['price']), f"{_price_label(row['price_type'])} · {row['price_time'] or 'Chưa có giá'}")
    with cols[1]:
        render_metric_card('Spread hiện tại', format_pct(row['spread']), f"Quote: {row['quote_time'] or '—'}")
    with cols[2]:
        render_metric_card('Độ sâu mua 3 mức', format_vnd(row['bid_depth'], True))
    with cols[3]:
        render_metric_card('Điểm / 100', str(row['score']) if row['score'] is not None else '—', row['level'])
    if row['book']['status'] != 'valid':
        st.info(row['reason'])
    else:
        st.caption(f"Mất cân đối khối lượng có dấu: {format_pct(row['imbalance'], True)}. {row['reason']}")
    points = []
    day = snapshot['as_of'][:10]
    for ev in history['events']:
        if ev.get('symbol') == sym and ev.get('kind') == 'quote' and ev.get('event_time', '')[:10] == day:
            metrics = watchlist.quote_metrics(ev['payload'], historical=True)
            if metrics['status'] == 'valid':
                points.append({'time': ev['event_time'], 'spread': metrics['spread_bps'] / 100})
    st.subheader('Spread trong phiên đã ghi nhận')
    if points:
        st.plotly_chart(charts.create_intraday_spread_chart(sym, points, q25=None, q75=None), use_container_width=True)
        st.caption('Không hiển thị dải phân vị khi chưa tính được từ lịch sử tương ứng.')
    else:
        st.caption('Chưa có lịch sử quote hợp lệ trong ngày. Nến OHLCV không chứa spread.')
    quote = snapshot.get('quotes', {}).get(sym)
    if quote:
        st.subheader('Sổ lệnh SSI gần nhất')
        st.caption(f"Thời gian quote: {quote.get('event_time', '—')} (UTC+7). " + ('Chỉ tham khảo; không dùng mô phỏng hiện tại.' if row['book']['status'] != 'valid' else 'Phiên liên tục, còn mới.'))
        st.plotly_chart(charts.create_symmetric_depth_bars(sym, quote), use_container_width=True)
        ladder = []
        for side, label in [('bids', 'Mua'), ('asks', 'Bán')]:
            for i, (price, qty) in enumerate(quote.get(side, [])[:3], 1):
                ladder.append({'Chiều': label, 'Mức': i, 'Giá': format_vnd(price), 'Khối lượng (cp)': qty, 'Giá trị': format_vnd(price * qty)})
        render_table(ladder)
    if row['breakdown']:
        st.subheader('Đóng góp điểm')
        render_table([{'Thành phần': k, 'Điểm': round(v, 2)} for k, v in row['breakdown'].items()])


def render_simulation(snapshot, db_path=None):
    _header('Mô phỏng bán / mua sổ lệnh', 'Quét tối đa 3 mức quote SSI hợp lệ · không gửi lệnh thật', snapshot, db_path)
    symbols = _symbols(snapshot, db_path)
    if not symbols:
        _empty_quote_notice()
        return
    with st.form('order_sweep'):
        a, b, c = st.columns(3)
        with a:
            sym = st.selectbox('Mã cổ phiếu', symbols)
        with b:
            side_label = st.selectbox('Chiều giao dịch', ['Bán', 'Mua'])
        with c:
            qty = st.number_input('Khối lượng đặt lệnh (cp)', min_value=1, value=100000, step=100)
        submitted = st.form_submit_button('Chạy mô phỏng', use_container_width=True)
    if not submitted:
        st.caption('Chọn mã, chiều và khối lượng rồi chạy mô phỏng với snapshot hiện tại.')
        return
    quote = snapshot.get('quotes', {}).get(sym)
    result = finance.simulate_order_sweep(sym, 'sell' if side_label == 'Bán' else 'buy', qty, quote)
    if result['status'] not in ('full_fill', 'partial_fill'):
        st.warning(result['reason'])
        return
    a, b, c = st.columns(3)
    with a:
        render_metric_card('VWAP phần được bao phủ', format_vnd(result['vwap']), f"Quote: {quote.get('event_time', '—')}")
    with b:
        render_metric_card('Trượt giá so với mid', format_pct(result['slippage_pct'] / 100 if result['slippage_pct'] is not None else None, True), 'Chỉ tính phần được bao phủ')
    with c:
        render_metric_card('Tỷ lệ được bao phủ', format_pct(result['fill_rate_pct'] / 100), f"{result['covered_qty']:,} cp / {qty:,} cp")
    if result['is_exceeded_depth']:
        st.warning(result['notice'])
    else:
        st.success('Toàn bộ khối lượng nằm trong độ sâu đang quan sát; không bảo đảm khớp thực tế.')
    render_table([{'Mức': i, 'Giá': format_vnd(l['price']), 'Số cổ phiếu': l['qty'], 'Giá trị': format_vnd(l['notional'])} for i, l in enumerate(result['levels_filled'], 1)])
    render_table([{'Giá trị phần bao phủ': format_vnd(result['gross_notional']), 'Phí giả định (0,15%)': format_vnd(result['fee_vnd']),
                   'Thuế giả định khi bán (0,10%)': format_vnd(result['tax_vnd']),
                   'Tiền thu / chi phần bao phủ': format_vnd(result['net_notional']), 'Chưa bao phủ (cp)': result['uncovered_qty']}])
    st.caption('Phí/thuế là tham số giả định của bài mô phỏng. Không ngoại suy tiền thu/chi cho phần vượt độ sâu.')


def render_alerts(snapshot, db_path=None):
    _header('Cảnh báo thanh khoản', 'Đánh giá snapshot hiện tại; chưa phải nhật ký cảnh báo theo thời gian', snapshot, db_path)
    rows, _ = _analysis(snapshot, db_path)
    alerts = watchlist.current_alerts(rows)
    level = st.selectbox('Loại cảnh báo', ['Tất cả', 'Cao', 'Dữ liệu'])
    filtered = [a for a in alerts if level == 'Tất cả' or a['Loại'] == level]
    st.caption(f'{len(filtered)} / {len(alerts)} điều kiện. Ngưỡng được giải thích tại trang Phương pháp.')
    render_table(filtered)
    if not alerts:
        st.info('Không có điều kiện cảnh báo trên dữ liệu đang có; không đồng nghĩa mọi mã đều an toàn.')


def render_data_quality(snapshot, db_path=None):
    _header('Chất lượng dữ liệu & Hệ thống', 'Thống kê SQLite/JSONL thực tế; nến ngày tách biệt với phiên streaming', snapshot, db_path)
    stats = data.get_dataset_statistics('ssi_live', db_path)
    status = data.get_collector_status('ssi_live', db_path) or {}
    rows, history = _analysis(snapshot, db_path)
    cols = st.columns(4)
    with cols[0]:
        render_metric_card('Nến ngày SSI đã lưu', str(stats['total_bars']), f"{stats['symbols_count']} mã")
    with cols[1]:
        render_metric_card('Ngày nến phân biệt', str(stats['distinct_dates_count']), f"{stats['start_date'] or '—'} → {stats['end_date'] or '—'}")
    with cols[2]:
        render_metric_card('Quote hợp lệ / Quote gần nhất', f"{sum(r['book']['status'] == 'valid' for r in rows)} / {len(snapshot.get('quotes', {}))}")
    with cols[3]:
        render_metric_card('Sự kiện SSI trong JSONL', str(len(history['events'])), 'Đã lọc dataset và thời điểm nhận')
    render_table([{'Trạng thái lưu gần nhất': status.get('status', 'chưa chạy'), 'Heartbeat (UTC+7)': status.get('heartbeat_at') or '—',
                   'Nhận sự kiện gần nhất (UTC+7)': status.get('last_event_at') or '—'}])
    quote_days = {ev['event_time'][:10] for ev in history['events'] if ev.get('kind') == 'quote'}
    st.write(f'Số ngày có quote trong JSONL: {len(quote_days)}. Đây không phải số phiên thu thập đầy đủ.')
    st.write(f"Bản ghi trùng nhận diện khi đọc log: {history['duplicates']}. Log gốc được giữ nguyên; không gọi đây là số đã loại khi thu thập.")
    st.info('Chưa đo uptime, độ trễ heartbeat, tỷ lệ đầy đủ và tốc độ gọi API. Không hiển thị số ước đoán cho các chỉ tiêu này.')
    st.caption('Heartbeat cũ quá 30 giây được hiển thị mất tín hiệu ở header. Giá nến đóng cửa không chứng minh WebSocket đang hoạt động.')
    render_table([{'Trường': 'price_vnd / giá quote', 'Đơn vị': 'VND / cổ phiếu'},
                  {'Trường': 'volume / khối lượng book', 'Đơn vị': 'Cổ phiếu'},
                  {'Trường': 'Độ sâu giá trị', 'Đơn vị': 'VND, tổng giá × lượng ở tối đa 3 mức'},
                  {'Trường': 'event_time / received_at', 'Đơn vị': 'Thời điểm sự kiện / nhận, UTC+7'}])


def render_methodology():
    st.title('Phương pháp & Giới hạn')
    st.markdown('''Công cụ phân tích học thuật cho người theo dõi và quản trị rủi ro thanh khoản cổ phiếu. Nguồn vận hành: dữ liệu SSI đã lưu; không tự tạo giá, book hoặc lịch sử.

Spread = (ask tốt nhất − bid tốt nhất) / mid, với mid = (ask + bid) / 2. Hiển thị phần trăm bằng cách nhân 100. Chỉ tính trên book liên tục, hai phía hợp lệ, bid < ask và tuổi quote không quá 180 giây.

Độ sâu mua/bán = tổng giá × khối lượng tại tối đa 3 mức. Mất cân đối **khối lượng có dấu** = (tổng lượng mua − tổng lượng bán) / (tổng lượng mua + tổng lượng bán); dương là nghiêng mua. Chấm điểm dùng trị tuyệt đối.

Baseline lấy tối đa số phiên quote hoàn tất đã chọn, tối thiểu 5 phiên. Mỗi phiên dùng trung vị spread và trung vị độ sâu mua; baseline spread là trung bình các trung vị ngày, baseline depth là trung vị các trung vị ngày. Z-score dùng độ lệch chuẩn mẫu của các trung vị spread; nếu độ lệch chuẩn bằng 0 thì không có Z-score. Không dùng nến OHLCV thay lịch sử quote; số ngày có mẫu không bảo đảm thu đầy đủ phiên.

Điểm rủi ro là **heuristic học thuật chưa hiệu chỉnh thực nghiệm**, chỉ công bố khi có baseline và book hiện tại hợp lệ. Đặt r = spread / baseline spread, d = depth mua / baseline depth, i = |imbalance|:

- Điểm spread = min(35, max(2, 10r)).
- Điểm depth = 3 nếu d ≥ 3; = 15 − 6(d − 1) nếu 1 ≤ d < 3; = min(35, 15 + 26(1 − d)) nếu d < 1.
- Điểm imbalance = min(30, max(2, 40i)).
- Tổng làm tròn về số nguyên, giới hạn 0–100. Thấp: <30; Trung bình: 30–49; Cao: 50–74; Rất cao: ≥75. Đây không phải xác suất tổn thất.

Cảnh báo snapshot: Z-score ≥2; depth mua giảm hơn 40% so với baseline; |imbalance| >70%; hoặc dữ liệu thiếu/cũ/không hợp lệ. Chưa có kho lưu lịch sử xử lý cảnh báo.

Mô phỏng bán quét bid giảm dần, mua quét ask tăng dần. VWAP = giá trị được bao phủ / lượng được bao phủ; trượt giá = (VWAP − mid) / mid. Không ngoại suy giá hoặc tiền cho phần vượt 3 mức. Book cũ, ATO/ATC, ngoài phiên, crossed/locked book bị chặn mô phỏng.

ADV dùng tối đa 20 phiên nến hoàn tất trước ngày phân tích: dưới 5 phiên không ước tính, 5–19 phiên ghi rõ chưa đủ 20. Số phiên thoái vị thế = lượng / (ADV × tỷ lệ tham gia). Không bảo đảm thời gian bán thực tế. Backtest mua và giữ dùng giá chưa điều chỉnh quyền, không phải total return.

Giao diện đọc lại dữ liệu khi thao tác hoặc làm mới; không tự chứng minh feed còn sống từ trạng thái lưu cũ. JSONL giữ sự kiện gốc để kiểm chứng, SQLite giữ snapshot gần nhất. Không đặt lệnh thật, không phải khuyến nghị đầu tư và không bảo đảm khớp lệnh.''')


def render_portfolio_editor(portfolio_data, snapshot, db_path=None, browse=True):
    if browse:
        st.title("Danh mục & vị thế")
    vn30_symbols = set(data.get_active_universe_symbols(settings.COLLECTION_UNIVERSE, db_path))
    visible_positions = [
        position for position in portfolio_data.get('positions', [])
        if str(position.get('symbol', '')).strip().upper() in vn30_symbols
    ]
    hidden_positions = [
        position for position in portfolio_data.get('positions', [])
        if str(position.get('symbol', '')).strip().upper() not in vn30_symbols
    ]
    scoped_portfolio = {**portfolio_data, 'positions': visible_positions}
    result = finance.calculate_portfolio(scoped_portfolio, snapshot)
    st.caption('Danh mục phân tích chỉ hiển thị cổ phiếu thuộc rổ VN30.')
    render_metric_card('NAV danh mục', format_vnd(result.get('nav'), True))
    positions = pd.DataFrame(visible_positions, columns=['symbol', 'quantity', 'average_cost_vnd'])
    with st.form('portfolio_editor'):
        name = st.text_input('Tên danh mục', value=portfolio_data.get('name') or 'Danh mục của tôi')
        cash = st.number_input('Tiền mặt (VND)', min_value=0.0, value=float(portfolio_data.get('cash_vnd', 0)))
        edited = st.data_editor(positions, num_rows='dynamic', use_container_width=True, hide_index=True)
        csv_text = st.text_area('Hoặc dán CSV danh mục (symbol,quantity,average_cost_vnd)', help='CSV có nội dung sẽ thay bảng nhập khi lưu.')
        save = st.form_submit_button('Lưu danh mục')
    if save:
        if csv_text.strip():
            new_positions, errors = portfolio.parse_portfolio_csv(csv_text)
            if errors:
                render_table(errors)
                return
        else:
            new_positions = edited.where(pd.notnull(edited), None).to_dict('records')
            for pos in new_positions:
                if pd.isna(pos.get('average_cost_vnd')):
                    pos['average_cost_vnd'] = None
                pos['symbol'] = str(pos.get('symbol') or '').strip().upper()
        outside_vn30 = sorted({
            str(pos.get('symbol') or '').strip().upper() for pos in new_positions
            if str(pos.get('symbol') or '').strip().upper() not in vn30_symbols
        })
        if outside_vn30:
            st.error('Chỉ hỗ trợ mã thuộc VN30: ' + ', '.join(outside_vn30))
            return
        new_positions = hidden_positions + new_positions
        updated = {'id': portfolio_data.get('id', 'user_portfolio'), 'name': name, 'cash_vnd': cash, 'positions': new_positions}
        errors = portfolio.validate_portfolio_dict(updated)
        if errors:
            st.error('\n'.join(errors))
            return
        data.save_portfolio(updated, db_path)
        st.session_state['current_portfolio'] = updated
        clear_analysis()
        st.rerun()
    if browse:
        render_ssi_securities_browser(portfolio_data, db_path)


def render_ssi_securities_browser(portfolio_data: dict[str, Any], db_path=None):
    """Interactive searchable explorer restricted to the active VN30 universe."""
    vn30_symbols = set(data.get_active_universe_symbols(settings.COLLECTION_UNIVERSE, db_path))
    if not vn30_symbols:
        return

    st.markdown("<div style='margin-top: 14px;'></div>", unsafe_allow_html=True)
    with st.expander(f"🔍 Tra cứu {len(vn30_symbols)} cổ phiếu VN30", expanded=False):
        kw = st.text_input("Tìm kiếm theo mã hoặc tên doanh nghiệp:", placeholder="VD: FPT, HPG, SSI...", key="sec_kw")
        results = [
            row for row in data.get_all_securities(stock_type="Stock", search=kw, limit=0, db_path=db_path)
            if row["symbol"] in vn30_symbols
        ]

        st.caption(f"Tìm thấy **{len(results)}** mã VN30 phù hợp:")
        if results:
            df_sec = pd.DataFrame([
                {
                    "Mã": r["symbol"],
                    "Tên Công Ty": r["symbol_name_vi"] or r["symbol_name_en"],
                    "Sàn": r["board"],
                    "Loại": {"Stock": "Cổ phiếu", "ETF Product": "ETF", "CW Product": "Chứng quyền", "Bond": "Trái phiếu"}.get(r["stock_type"], r["stock_type"]),
                    "Ngành": r["icb_name"] or "—",
                    "Lô": r["lot_size"],
                }
                for r in results
            ])
            st.dataframe(df_sec, use_container_width=True, hide_index=True)

            # Quick add to portfolio
            st.markdown("---")
            q_col1, q_col2, q_col3 = st.columns([2, 1.5, 1.5])
            with q_col1:
                sel_sym = st.selectbox("Chọn mã để thêm vào danh mục hiện tại:", options=[r["symbol"] for r in results], format_func=lambda s: f"{s} - {next((r['symbol_name_vi'] for r in results if r['symbol'] == s), '')}")
            with q_col2:
                add_qty = st.number_input("Số lượng (CP):", min_value=100, step=100, value=500)
            with q_col3:
                st.write("")
                st.write("")
                if st.button("➕ Thêm vào Danh mục", use_container_width=True, type="primary"):
                    existing_symbols = {p.get("symbol") for p in portfolio_data.get("positions", [])}
                    if sel_sym in existing_symbols:
                        st.warning(f"Mã '{sel_sym}' đã có trong danh mục. Hãy dùng nút 'Chỉnh sửa' để thay đổi số lượng.")
                    else:
                        new_positions = list(portfolio_data.get("positions", []))
                        new_positions.append({"symbol": sel_sym, "quantity": int(add_qty), "average_cost_vnd": None})
                        updated_pf = dict(portfolio_data)
                        updated_pf["positions"] = new_positions
                        updated_pf["updated_at"] = data.get_current_iso_time()
                        data.save_portfolio(updated_pf, db_path)
                        st.session_state["current_portfolio"] = updated_pf
                        clear_analysis()
                        st.success(f"✅ Đã thêm {add_qty:,} CP {sel_sym} vào danh mục. Phạm vi collector không thay đổi.")
                        st.rerun()


# ==============================================================================
# PAGE 2: LIQUIDITY (THANH KHOẢN)
# ==============================================================================

def render_liquidity(portfolio_data: dict[str, Any], snapshot: dict[str, Any], db_path=None):
    """Page 2: Liquidity Analysis, Stepped Depth Chart, ADV Capacity, and Sweep Simulator."""
    render_header(
        title="Phân tích thanh khoản & Sổ lệnh",
        desc="Kiểm tra mức độ sẵn sàng thanh lý vị thế, độ sâu khớp lệnh và trượt giá tĩnh.",
        snapshot=snapshot,
        collector_st=data.get_collector_status(snapshot.get("dataset_id", "demo_v1"), db_path),
    )

    held_symbols = [p["symbol"] for p in portfolio_data.get("positions", []) if p.get("quantity", 0) > 0]
    # This is a business page: portfolio membership controls visibility only.
    # The collector can keep gathering the full VN30 in the background.
    all_symbols = sorted(set(held_symbols))

    if not all_symbols:
        st.warning("Không có mã cổ phiếu nào có dữ liệu sổ lệnh trong thị trường.")
        return

    # 1. Selection Toolbar
    col_sym, col_qty, col_part = st.columns([1.5, 1.2, 1.3])
    with col_sym:
        selected_sym = st.selectbox("Mã cổ phiếu phân tích", options=all_symbols)

    current_qty = next((p["quantity"] for p in portfolio_data.get("positions", []) if p["symbol"] == selected_sym), 0)
    with col_qty:
        st.text_input("Vị thế đang nắm giữ", value=f"{current_qty:,} cp", disabled=True)
    with col_part:
        part_rate = st.slider("Tỷ lệ tham gia (Participation)", min_value=0.01, max_value=0.50, value=0.10, step=0.01, format="%.2f")

    # Fetch daily bars
    dataset_id = snapshot.get("dataset_id", "demo_v1")
    bars_df = data.get_daily_bars(symbol=selected_sym, dataset_id=dataset_id, db_path=db_path)
    sym_bars = bars_df.to_dict("records") if not bars_df.empty else []
    sym_quote = snapshot.get("quotes", {}).get(selected_sym)

    try:
        liq_res = finance.calculate_liquidity(
            symbol=selected_sym,
            quantity=current_qty,
            quote=sym_quote,
            history_bars=sym_bars,
            as_of=snapshot.get("as_of"),
            participation=part_rate,
            adv_multiplier=1.0,
        )
    except Exception as e:
        st.error(f"Lỗi tham số thanh khoản: {str(e)}")
        return

    # 2. Four Liquidity KPI Cards
    k1, k2, k3, k4 = st.columns(4)
    with k1:
        bm = liq_res.get("book", {})
        spread = bm.get("spread_bps")
        render_metric_card("Bid-Ask Spread", f"{spread:.1f} bps" if spread is not None else "—", sub_text="Độ rộng sổ lệnh", icon="📏")
    with k2:
        depth = bm.get("bid_depth")
        render_metric_card("Độ Sâu Mua (3 Mức)", f"{depth:,} cp" if depth is not None else "—", sub_text="Tổng khối lượng dư mua", icon="🌊")
    with k3:
        adv_val = liq_res.get("adv20")
        adv_st = liq_res.get("adv_status", "")
        adv_sub = f"{liq_res.get('bars_count')} phiên ({adv_st})" if adv_st else "—"
        render_metric_card("Khối Lượng ADV (20p)", f"{adv_val:,.0f} cp" if adv_val is not None else "—", sub_text=adv_sub, icon="📊")
    with k4:
        days = liq_res.get("days_to_liquidate")
        render_metric_card("Thời Gian Thoái Vị Thế", f"{days:.1f} phiên" if days is not None else "—", sub_text=f"Tham gia {part_rate*100:.0f}% volume/ngày", icon="⏱️")

    # 3. Two columns: Depth Chart (60%) vs Order Book Table (40%)
    st.markdown("<div style='margin-top: 14px;'></div>", unsafe_allow_html=True)
    c_left, c_right = st.columns([1.8, 1.2])

    with c_left:
        st.markdown(
            """
            <div class="sentinel-panel">
                <div class="sentinel-panel-title">
                    <span>Biểu Đồ Độ Sâu Khớp Lệnh (Depth Chart)</span>
                    <span style="font-size:0.75rem; color:var(--sentinel-text-secondary);">Khối lượng lũy kế Bids & Asks</span>
                </div>
            """,
            unsafe_allow_html=True,
        )
        fig_depth = charts.create_depth_chart(sym_quote)
        st.plotly_chart(fig_depth, use_container_width=True, config=charts.CHART_CONFIG)
        st.markdown("</div>", unsafe_allow_html=True)

    with c_right:
        st.markdown(
            """
            <div class="sentinel-panel">
                <div class="sentinel-panel-title">
                    <span>Sổ Lệnh 3 Mức Giá</span>
                    <span style="font-size:0.75rem; color:var(--sentinel-text-secondary);">Thang khớp lệnh & chiều sâu</span>
                </div>
            """,
            unsafe_allow_html=True,
        )
        has_levels = bool(sym_quote and sym_quote.get("bids") and sym_quote.get("asks"))
        is_stale_quote = bool(sym_quote and sym_quote.get("is_stale"))
        ev_time = sym_quote.get("event_time", "") if sym_quote else ""

        if is_stale_quote and has_levels:
            st.markdown(
                f"""
                <div class="sentinel-alert-item sentinel-alert-warning" style="margin-bottom:10px;">
                    <span>ℹ️ <b>Dữ liệu ngoài phiên ({ev_time[:19].replace('T', ' ')}):</b> Các mức giá sổ lệnh dưới đây ghi nhận từ phiên gần nhất, mang tính chất tham khảo cho phiên tiếp theo.</span>
                </div>
                """,
                unsafe_allow_html=True,
            )

        if has_levels:
            bids = sym_quote["bids"][:3]
            asks = sym_quote["asks"][:3]
            max_vol = max([int(b[1]) for b in bids] + [int(a[1]) for a in asks] + [1])

            ladder_html = """
            <div class="sentinel-ob-container">
                <div class="sentinel-ob-ladder">
                    <div class="sentinel-ob-header" style="color:var(--sentinel-positive);">
                        <span>Mức Mua (Bid)</span>
                        <span>Khối Lượng</span>
                    </div>
            """
            for b_px, b_vol in bids:
                pct = min(100, int((int(b_vol) / max_vol) * 100))
                ladder_html += f"""
                    <div class="sentinel-ob-row">
                        <div class="sentinel-ob-bar-bid" style="width:{pct}%;"></div>
                        <div class="sentinel-ob-content">
                            <span style="color:var(--sentinel-positive); font-weight:700;">{format_vnd(b_px)}</span>
                            <span style="color:var(--sentinel-text-primary); font-weight:500;">{int(b_vol):,}</span>
                        </div>
                    </div>
                """
            ladder_html += """
                </div>
                <div class="sentinel-ob-ladder">
                    <div class="sentinel-ob-header" style="color:var(--sentinel-negative);">
                        <span>Mức Bán (Ask)</span>
                        <span>Khối Lượng</span>
                    </div>
            """
            for a_px, a_vol in asks:
                pct = min(100, int((int(a_vol) / max_vol) * 100))
                ladder_html += f"""
                    <div class="sentinel-ob-row">
                        <div class="sentinel-ob-bar-ask" style="width:{pct}%;"></div>
                        <div class="sentinel-ob-content">
                            <span style="color:var(--sentinel-negative); font-weight:700;">{format_vnd(a_px)}</span>
                            <span style="color:var(--sentinel-text-primary); font-weight:500;">{int(a_vol):,}</span>
                        </div>
                    </div>
                """
            ladder_html += """
                </div>
            </div>
            """
            st.markdown(ladder_html, unsafe_allow_html=True)

            mid_val = bm.get("mid")
            spread_bps = bm.get("spread_bps")
            if mid_val:
                st.markdown(
                    f"""
                    <div style="display:flex; justify-content:space-between; align-items:center; background:rgba(15,23,42,0.8); border:1px solid var(--sentinel-border); border-radius:8px; padding:8px 14px; margin-top:10px; font-size:0.82rem;">
                        <span>Mid: <b style="color:var(--sentinel-accent);">{format_vnd(mid_val)}</b></span>
                        <span>Spread: <b style="color:var(--sentinel-warning);">{spread_bps:.1f} bps</b></span>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
        else:
            st.markdown(
                f"""
                <div class="sentinel-alert-item sentinel-alert-warning" style="margin-top:20px;">
                    <span>⚠️ Sổ lệnh của {html.escape(selected_sym)} chưa có dữ liệu thời gian thực từ luồng WebSocket SSI. Hãy khởi chạy Collector trong giờ giao dịch để nhận dữ liệu sổ lệnh.</span>
                </div>
                """,
                unsafe_allow_html=True,
            )
        st.markdown("</div>", unsafe_allow_html=True)

    # 4. Sweep Simulation Panel
    st.markdown(
        """
        <div class="sentinel-panel">
            <div class="sentinel-panel-title">
                <span>⚡ Thử Bán Theo Sổ Lệnh Hiển Thị (Order Book Sweep)</span>
                <span style="font-size:0.75rem; color:var(--sentinel-text-secondary);">Mô phỏng khớp lệnh tĩnh</span>
            </div>
        """,
        unsafe_allow_html=True,
    )

    s_c1, s_c2 = st.columns([1.5, 2.5])
    with s_c1:
        sim_qty = st.number_input("Số lượng bán thử (cổ phiếu)", min_value=1, value=max(1000, current_qty or 1000), step=1000)
        calc_sweep = st.button("Chạy Thử Bán", type="primary", use_container_width=True)

    with s_c2:
        if calc_sweep:
            sweep = finance.simulate_book_sale(sim_qty, sym_quote)
            if sweep["status"] == "full_fill":
                st.markdown(
                    f"""
                    <div class="sentinel-alert-item sentinel-alert-info">
                        <div>
                            <b>Khớp 100% ({sweep['covered_qty']:,} cp)</b><br/>
                            - Tiền thu được: <b>{format_vnd(sweep['covered_notional'])}</b><br/>
                            - Giá bình quân (VWAP): <b>{format_vnd(sweep['covered_vwap'])}</b><br/>
                            - Trượt giá so với Mid: <b>{sweep['slippage_bps']:.1f} bps</b>
                        </div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
            elif sweep["status"] == "partial_fill":
                st.markdown(
                    f"""
                    <div class="sentinel-alert-item sentinel-alert-warning">
                        <div>
                            <b>Khớp một phần ({sweep['covered_qty']:,} / {sim_qty:,} cp)</b><br/>
                            - Thiếu hụt khối lượng đối ứng: <b>{sweep['uncovered_qty']:,} cp</b><br/>
                            - Tiền phần khớp được: <b>{format_vnd(sweep['covered_notional'])}</b> (VWAP: {format_vnd(sweep['covered_vwap'])})
                        </div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
            else:
                st.error("Không có lệnh mua đối ứng trên sổ lệnh.")

        st.caption("ℹ️ Lưu ý: Đây là quét sổ lệnh tĩnh; không tính toán tác động thị trường động hay bảo đảm thanh khoản thực tế.")

    st.markdown("</div>", unsafe_allow_html=True)


# ==============================================================================
# PAGE 3: STRESS TEST
# ==============================================================================

def render_stress_test(portfolio_data: dict[str, Any], snapshot: dict[str, Any], db_path=None):
    """Page 3: Stress Testing with left-hand controls (30%) and right-hand results (70%)."""
    render_header(
        title="Thử nghiệm áp lực (Stress Test)",
        desc="Kiểm tra độ chịu đựng của danh mục trước các cú sốc giảm giá và suy giảm thanh khoản.",
        snapshot=snapshot,
        collector_st=data.get_collector_status(snapshot.get("dataset_id", "demo_v1"), db_path),
    )

    positions = portfolio_data.get("positions", [])
    if not positions:
        st.warning("Danh mục không có vị thế cổ phiếu để kiểm tra áp lực.")
        return

    # Two columns layout: Controls (30%) vs Results (70%)
    c_ctrl, c_res = st.columns([1.1, 2.9])

    with c_ctrl:
        st.markdown(
            """
            <div class="sentinel-panel">
                <div class="sentinel-panel-title">
                    <span>Tham Số Kịch Bản</span>
                </div>
            """,
            unsafe_allow_html=True,
        )

        with st.form("stress_test_form"):
            preset = st.selectbox(
                "Kịch bản giá",
                options=["down_5", "down_10", "down_20", "custom"],
                format_func=lambda x: {
                    "down_5": "📉 Thị trường -5%",
                    "down_10": "⚡ Điều chỉnh -10%",
                    "down_20": "💥 Khủng hoảng -20%",
                    "custom": "🛠️ Tùy chỉnh từng mã",
                }[x],
            )

            shocks: dict[str, float] = {}
            if preset == "down_5":
                shocks = {p["symbol"]: -0.05 for p in positions}
            elif preset == "down_10":
                shocks = {p["symbol"]: -0.10 for p in positions}
            elif preset == "down_20":
                shocks = {p["symbol"]: -0.20 for p in positions}
            else:
                st.caption("Nhập mức sốc riêng từng mã (%):")
                for p in positions:
                    sym = p["symbol"]
                    val = st.number_input(f"{sym} (%)", min_value=-100.0, max_value=50.0, value=-10.0, step=1.0, key=f"inp_shock_{sym}")
                    shocks[sym] = val / 100.0

            adv_mult = st.slider("Hệ số co hẹp ADV", min_value=0.1, max_value=1.0, value=0.7, step=0.1, help="Giảm dung lượng khớp lệnh thị trường")

            with st.expander("Giả định nâng cao", expanded=False):
                haircut_pct = st.slider("Chiết khấu thanh lý (Haircut %)", min_value=0.0, max_value=30.0, value=0.0, step=1.0)
                fee_pct = st.slider("Phí bán giả định (%)", min_value=0.0, max_value=2.0, value=0.15, step=0.05)

            btn_run = st.form_submit_button("⚡ Chạy Kịch Bản", type="primary", use_container_width=True)

        st.markdown("</div>", unsafe_allow_html=True)

    with c_res:
        dataset_id = snapshot.get("dataset_id", "demo_v1")
        bars_df = data.get_daily_bars(dataset_id=dataset_id, db_path=db_path)
        liq_hist = {p["symbol"]: bars_df[bars_df["symbol"] == p["symbol"]].to_dict("records") for p in positions}

        stress_res = finance.run_stress(
            portfolio=portfolio_data,
            snapshot=snapshot,
            shocks=shocks,
            adv_multiplier=adv_mult,
            haircut=haircut_pct / 100.0,
            fees=0.0,
            liquidity_history_map=liq_hist,
        )

        if stress_res["status"] != "valid":
            st.error(f"Lỗi kiểm tra áp lực: {stress_res.get('reason')}")
            return

        stressed_val = sum(p["value_stressed"] for p in stress_res["positions"])
        fees_val = stressed_val * (fee_pct / 100.0)
        liq_val = stress_res["cash"] + (stressed_val - stress_res["haircut_loss"]) - fees_val

        # 3 KPI Cards
        k1, k2, k3 = st.columns(3)
        with k1:
            render_metric_card(
                label="NAV Sau Cú Sốc",
                value=format_vnd(stress_res["nav_stress"], compact=True),
                sub_text=f"Tổn thất: {format_pct(stress_res['loss_rate'])}",
                sub_class="sentinel-val-negative",
                icon="⚡",
            )
        with k2:
            render_metric_card(
                label="Thiệt Hại Do Giảm Giá",
                value=format_vnd(stress_res["loss_price"], compact=True),
                sub_text=format_vnd(stress_res["loss_price"]),
                val_class="sentinel-kpi-value sentinel-val-negative",
                icon="💥",
            )
        with k3:
            render_metric_card(
                label="Giá Trị Thu Hồi Cuối",
                value=format_vnd(liq_val, compact=True),
                sub_text=f"Đã trừ haircut & phí ({format_vnd(stress_res['haircut_loss'] + fees_val, compact=True)})",
                icon="🛡️",
            )

        # Chart: Price loss contribution by symbol
        st.markdown(
            """
            <div class="sentinel-panel">
                <div class="sentinel-panel-title">
                    <span>Đóng Góp Khoản Lỗ Theo Cổ Phiếu</span>
                    <span style="font-size:0.75rem; color:var(--sentinel-text-secondary);">Triệu VND</span>
                </div>
            """,
            unsafe_allow_html=True,
        )
        fig_loss = charts.create_stress_loss_bar(stress_res["positions"])
        st.plotly_chart(fig_loss, use_container_width=True, config=charts.CHART_CONFIG)
        st.markdown("</div>", unsafe_allow_html=True)

        # Detail Table
        st.markdown(
            """
            <div class="sentinel-panel">
                <div class="sentinel-panel-title">
                    <span>Bảng Chi Tiết Giá & Khả Năng Thoái Vị Thế Sau Sốc</span>
                </div>
            """,
            unsafe_allow_html=True,
        )
        tbl_stress = []
        for p in stress_res["positions"]:
            days_s = f"{p['stressed_days_to_liquidate']:.1f} phiên" if p.get("stressed_days_to_liquidate") is not None else "—"
            tbl_stress.append({
                "Mã CP": p["symbol"],
                "Số lượng": f"{p['quantity']:,}",
                "Giá hiện tại": format_vnd(p["price_base"]),
                "Giá sau sốc": format_vnd(p["price_stressed"]),
                "Tổn thất giá": format_vnd(p["price_loss"]),
                "Thoái vị thế (Stressed)": days_s,
            })
        render_table(pd.DataFrame(tbl_stress), use_container_width=True, hide_index=True)
        st.caption("ℹ️ Lưu ý: Đây là kịch bản giả định (what-if), không phải dự báo tương lai.")
        st.markdown("</div>", unsafe_allow_html=True)


# ==============================================================================
# PAGE 4: REBALANCE (ĐIỀU CHỈNH)
# ==============================================================================

def render_rebalance(portfolio_data: dict[str, Any], snapshot: dict[str, Any], db_path=None):
    """Page 4: Portfolio Rebalancing with 3-step indicator, data editor, and side-by-side comparison."""
    render_header(
        title="Điều chỉnh & Tái phân bổ danh mục",
        desc="Thử nghiệm điều chỉnh số lượng cổ phiếu mục tiêu trên cùng mặt bằng giá thị trường đóng băng.",
        snapshot=snapshot,
        collector_st=data.get_collector_status(snapshot.get("dataset_id", "demo_v1"), db_path),
    )

    context = json.dumps([portfolio_data, snapshot.get("dataset_id")], sort_keys=True, default=str)
    if st.session_state.get("analysis_context") != context:
        clear_analysis()
        st.session_state["analysis_context"] = context
    if st.button("Lấy snapshot giá mới", key="refresh_frozen"):
        st.session_state["frozen_snapshot"] = snapshot
        st.session_state["last_reb_result"] = None
    # 1. Step Indicator Bar
    st.markdown(
        """
        <div class="sentinel-step-bar">
            <div class="sentinel-step-item active">
                <span class="sentinel-step-num">1</span>
                <span>Đóng băng Snapshot Giá</span>
            </div>
            <div style="color:rgba(255,255,255,0.2);">➔</div>
            <div class="sentinel-step-item active">
                <span class="sentinel-step-num">2</span>
                <span>Nhập Số Lượng Mục Tiêu</span>
            </div>
            <div style="color:rgba(255,255,255,0.2);">➔</div>
            <div class="sentinel-step-item active">
                <span class="sentinel-step-num">3</span>
                <span>So Sánh Rủi Ro & Cơ Cấu</span>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    if st.session_state["frozen_snapshot"] is None:
        st.session_state["frozen_snapshot"] = snapshot

    frozen_snap = st.session_state["frozen_snapshot"]
    prices_map = frozen_snap.get("prices", {})

    positions = portfolio_data.get("positions", [])
    current_cash = portfolio_data.get("cash_vnd", 0.0)

    # 2. Input Editor Form
    with st.container():
        st.markdown(
            f"""
            <div class="sentinel-panel">
                <div class="sentinel-panel-title">
                    <span>Bảng Thiết Lập Vị Thế Mục Tiêu</span>
                    <span style="font-size:0.75rem; color:var(--sentinel-text-secondary);">Snapshot: {html.escape(frozen_snap.get('as_of', '—')[:19].replace('T', ' '))}</span>
                </div>
            """,
            unsafe_allow_html=True,
        )

        f_c1, f_c2 = st.columns(2)
        with f_c1:
            buy_fee = st.number_input("Phí mua giả định (%)", min_value=0.0, max_value=1.0, value=0.10, step=0.01) / 100.0
        with f_c2:
            sell_fee = st.number_input("Phí bán giả định (%)", min_value=0.0, max_value=2.0, value=0.20, step=0.01) / 100.0

        # Data editor for target quantities
        editor_rows = []
        for p in positions:
            sym = p["symbol"]
            curr_q = p["quantity"]
            target_q = st.session_state["target_quantities"].get(sym, curr_q)
            px = prices_map.get(sym, {}).get("price_vnd", 0.0)
            editor_rows.append({
                "Mã CP": sym,
                "Số lượng hiện tại": curr_q,
                "Số lượng mục tiêu": target_q,
                "Giá snapshot (VND)": px,
            })

        df_editor = pd.DataFrame(editor_rows, columns=["Mã CP", "Số lượng hiện tại", "Số lượng mục tiêu", "Giá snapshot (VND)"])
        res_edited = st.data_editor(
            df_editor,
            disabled=["Mã CP", "Số lượng hiện tại", "Giá snapshot (VND)"],
            use_container_width=True,
            column_config={
                "Số lượng mục tiêu": st.column_config.NumberColumn("Số lượng mục tiêu", min_value=0, step=100, required=True),
                "Giá snapshot (VND)": st.column_config.NumberColumn("Giá snapshot (VND)", format="%,.0f ₫"),
            },
        )

        col_b1, col_b2 = st.columns([1, 1])
        with col_b1:
            calc_btn = st.button("⚖️ Tính Toán Phương Án", type="primary", use_container_width=True)
        with col_b2:
            reset_btn = st.button("Đặt lại số lượng ban đầu", use_container_width=True)
            if reset_btn:
                st.session_state["target_quantities"] = {}
                st.session_state["last_reb_result"] = None
                st.rerun()

        st.markdown("</div>", unsafe_allow_html=True)

    # Calculate
    if calc_btn:
        target_dict = {}
        for _, r in res_edited.iterrows():
            value = r["Số lượng mục tiêu"]
            if pd.isna(value) or not float(value).is_integer() or value < 0:
                st.error("Số lượng mục tiêu phải là số nguyên không âm.")
                return
            target_dict[r["Mã CP"]] = int(value)
            st.session_state["target_quantities"][r["Mã CP"]] = int(r["Số lượng mục tiêu"])

        reb_res = finance.rebalance_portfolio(
            portfolio=portfolio_data,
            snapshot=frozen_snap,
            target_quantities=target_dict,
            buy_fee=buy_fee,
            sell_fee=sell_fee,
        )
        st.session_state["last_reb_result"] = reb_res

    reb_res = st.session_state.get("last_reb_result")
    if reb_res is not None:
        if not reb_res["valid"]:
            st.markdown(
                f"""
                <div class="sentinel-alert-item sentinel-alert-danger">
                    <span>❌ <b>Phương án không khả thi:</b> {html.escape(reb_res.get('reason', 'Lỗi'))}</span>
                </div>
                """,
                unsafe_allow_html=True,
            )
            return

        # 3. Success Metrics & Comparison Panels
        k1, k2, k3, k4 = st.columns(4)
        with k1:
            render_metric_card("Giá Trị Mua / Bán", f"+{format_vnd(reb_res['buys'], compact=True)}", sub_text=f"-{format_vnd(reb_res['sells'], compact=True)} bán", icon="🔄")
        with k2:
            render_metric_card("Tổng Phí Giao Dịch", format_vnd(reb_res["fees"]), sub_text="Khấu trừ từ tiền mặt", icon="🧾")
        with k3:
            c_diff = reb_res["cash_after"] - reb_res["cash_before"]
            c_cls = "sentinel-val-positive" if c_diff >= 0 else "sentinel-val-negative"
            render_metric_card("Tiền Mặt Mới", format_vnd(reb_res["cash_after"], compact=True), sub_text=f"{c_diff:+,.0f} ₫", sub_class=c_cls, icon="💵")
        with k4:
            render_metric_card("NAV Sau Điều Chỉnh", format_vnd(reb_res["nav_after"], compact=True), sub_text=f"-{format_vnd(reb_res['fees'])} phí", icon="⚖️")

        # Two columns: Grouped Bar Chart vs Metric Comparison Table
        st.markdown("<div style='margin-top: 14px;'></div>", unsafe_allow_html=True)
        col_c_left, col_c_right = st.columns([1.5, 1.5])

        with col_c_left:
            st.markdown(
                """
                <div class="sentinel-panel">
                    <div class="sentinel-panel-title">
                        <span>Biểu Đồ So Sánh Cơ Cấu Trước & Sau</span>
                    </div>
                """,
                unsafe_allow_html=True,
            )
            fig_reb = charts.create_rebalance_comparison_bar(reb_res["before_metrics"], reb_res["after_metrics"])
            st.plotly_chart(fig_reb, use_container_width=True, config=charts.CHART_CONFIG)
            st.markdown("</div>", unsafe_allow_html=True)

        with col_c_right:
            st.markdown(
                """
                <div class="sentinel-panel">
                    <div class="sentinel-panel-title">
                        <span>Bảng So Sánh Chỉ Số Chi Tiết</span>
                    </div>
                """,
                unsafe_allow_html=True,
            )
            bm = reb_res["before_metrics"]
            am = reb_res["after_metrics"]
            df_comp = pd.DataFrame([
                {"Chỉ số": "Tổng NAV", "Trước": format_vnd(bm["nav"]), "Sau": format_vnd(am["nav"])},
                {"Chỉ số": "Tiền mặt", "Trước": format_vnd(bm["cash"]), "Sau": format_vnd(am["cash"])},
                {"Chỉ số": "Tỷ trọng tiền mặt", "Trước": format_pct(bm["cash_weight"]), "Sau": format_pct(am["cash_weight"])},
                {"Chỉ số": "Tỷ trọng Top 1 CP", "Trước": format_pct(bm["top1"]), "Sau": format_pct(am["top1"])},
                {"Chỉ số": "Chỉ số HHI", "Trước": f"{bm['hhi']:.4f}", "Sau": f"{am['hhi']:.4f}"},
                {"Chỉ số": "Effective N", "Trước": f"{bm['effective_n']:.2f}", "Sau": f"{am['effective_n']:.2f}"},
            ])
            render_table(df_comp, use_container_width=True, hide_index=True)
            st.markdown("</div>", unsafe_allow_html=True)

        # Save as new portfolio option
        with st.expander("💾 Lưu phương án thành danh mục mới", expanded=False):
            save_name = st.text_input("Tên danh mục mới", value=f"{portfolio_data.get('name')} (Đã điều chỉnh)")
            save_id = st.text_input("Mã danh mục mới (ID)", value=f"{portfolio_data.get('id')}_rebalanced")
            if st.button("Xác nhận lưu danh mục mới", type="primary"):
                new_pf = reb_res["new_portfolio"]
                new_pf["id"] = save_id.strip()
                new_pf["name"] = save_name.strip()
                new_pf["updated_at"] = data.get_current_iso_time()
                data.save_portfolio(new_pf, db_path)
                st.success(f"✅ Đã lưu danh mục mới '{save_name}' thành công!")


# ==============================================================================
# PAGE 5: BACKTEST & REPLAY
# ==============================================================================

def render_backtest_and_replay(portfolio_data: dict[str, Any], snapshot: dict[str, Any], db_path=None):
    """Page 5: Buy-and-Hold Backtest and Point-in-time Market Event Replay."""
    render_header(
        title="Kiểm thử lịch sử & Phát lại thị trường",
        desc="Mô phỏng mua và giữ (Buy & Hold) trên dữ liệu daily và phát lại quote/trade từng thời điểm.",
        snapshot=snapshot,
        collector_st=data.get_collector_status(snapshot.get("dataset_id", "demo_v1"), db_path),
    )

    sub_mode = st.radio(
        "Chế độ",
        options=["backtest", "replay"],
        format_func=lambda x: "📈 Danh mục lịch sử (Backtest Mua & Giữ)" if x == "backtest" else "⏱️ Phát lại thị trường (Replay Không Nhìn Trước)",
        horizontal=True,
        label_visibility="collapsed",
    )

    # 1. Backtest Subview
    if sub_mode == "backtest":
        st.markdown(
            """
            <div class="sentinel-panel">
                <div class="sentinel-panel-title">
                    <span>Mô Phỏng Mua & Giữ Lịch Sử (Daily Buy-and-Hold)</span>
                    <span style="font-size:0.75rem; color:var(--sentinel-text-secondary);">Giả định nắm giữ tại phiên t0</span>
                </div>
            """,
            unsafe_allow_html=True,
        )

        dataset_id = snapshot.get("dataset_id", "ssi_live")
        bars_df = data.get_daily_bars(dataset_id=dataset_id, db_path=db_path)
        if bars_df.empty:
            st.warning(f"Chưa có dữ liệu nến lịch sử SSI cho dataset '{dataset_id}'. Vui lòng nhấn '📥 Tải nến danh mục' tại thanh bên để tải dữ liệu.")
            st.markdown("</div>", unsafe_allow_html=True)
            return

        dates = sorted(bars_df["trading_date"].unique())
        if not dates:
            st.warning("Không tìm thấy ngày giao dịch hợp lệ.")
            st.markdown("</div>", unsafe_allow_html=True)
            return

        candidates = data.list_portfolios(db_path)
        available = set(bars_df["symbol"])
        candidates = [p for p in candidates if all(x["symbol"] in available for x in p.get("positions", []) if x.get("quantity", 0) > 0)]
        if not candidates:
            candidates = [portfolio_data]
        options = {p["id"]: p for p in candidates}
        historical_max = bars_df.groupby("symbol")["close"].max().to_dict()
        suggested_budget = max(1_000_000.0, max(sum(p.get("quantity", 0) * historical_max.get(p["symbol"], 0) for p in pf.get("positions", [])) + pf.get("cash_vnd", 0) for pf in candidates + [portfolio_data]) * 1.02)
        suggested_budget = float((int(suggested_budget) // 1_000_000 + 1) * 1_000_000)
        with st.form("backtest_form"):
            c1, c2 = st.columns(2)
            with c1:
                start_date = st.selectbox("Ngày bắt đầu (t0)", options=dates, index=0)
            with c2:
                end_date = st.selectbox("Ngày kết thúc", options=dates, index=len(dates) - 1)
            compare_mode = st.radio("Mô phỏng", ["single", "compare"], format_func=lambda x: "Danh mục hiện tại" if x == "single" else "So sánh cùng ngân sách", horizontal=True)
            selected_b = st.selectbox("Danh mục đối chứng", list(options), format_func=lambda k: options[k]["name"])
            budget = st.number_input("Ngân sách so sánh (VND)", min_value=1_000_000.0, value=suggested_budget, step=10_000_000.0)
            fee = st.number_input("Phí mua khi so sánh (%)", min_value=0.0, max_value=2.0, value=0.1, step=0.01) / 100
            run_bt = st.form_submit_button("Chạy mô phỏng", type="primary", use_container_width=True)
        st.caption("Mua và giữ dùng số lượng/cash hiện tại tại t0. So sánh giữ số lượng từng danh mục trên cùng ngân sách, trừ phí mua và giữ tiền dư; không mô phỏng tái cân bằng định kỳ.")
        st.markdown("</div>", unsafe_allow_html=True)
        context = json.dumps([portfolio_data, dataset_id], sort_keys=True, default=str)
        cached = st.session_state.get("last_bt_res")
        if cached and cached.get("context") != context:
            st.session_state["last_bt_res"] = None
            cached = None
        if run_bt:
            positions = {p["symbol"]: p["quantity"] for p in portfolio_data.get("positions", [])}
            if compare_mode == "single":
                result = engine.run_buy_and_hold(positions, portfolio_data.get("cash_vnd", 0), bars_df, start_date=start_date, end_date=end_date)
            else:
                other = options[selected_b]
                other_positions = {p["symbol"]: p["quantity"] for p in other.get("positions", [])}
                result = engine.compare_portfolios(positions, other_positions, budget, bars_df, start_date=start_date, end_date=end_date, buy_fee=fee)
            cached = {"context": context, "result": result, "mode": compare_mode, "other_name": options[selected_b]["name"], "budget": budget, "start": start_date, "end": end_date}
            st.session_state["last_bt_res"] = cached
        if cached:
            result = cached["result"]
            st.caption(f"Kết quả lần chạy đã lưu: {cached['start']} → {cached['end']}. Bấm Chạy mô phỏng để áp dụng đầu vào mới.")
            if result["status"] != "valid":
                st.error(result.get("reason", "Không đủ dữ liệu cho mô phỏng."))
                return
            k1, k2, k3, k4 = st.columns(4)
            if cached["mode"] == "single":
                with k1: render_metric_card("NAV ban đầu", format_vnd(result["initial_nav"], True))
                with k2: render_metric_card("NAV cuối kỳ", format_vnd(result["final_nav"], True))
                with k3: render_metric_card("Lợi nhuận", format_pct(result["cumulative_return"], True))
                with k4: render_metric_card("Max drawdown", format_pct(result["max_drawdown"]))
                fig = charts.create_backtest_chart(result["result_df"])
                st.caption(result.get("disclaimer", "Dữ liệu chưa điều chỉnh quyền; kết quả chỉ phục vụ mô phỏng."))
            else:
                a, b = result["portfolio_a"], result["portfolio_b"]
                with k1: render_metric_card("Ngân sách mỗi danh mục", format_vnd(cached["budget"], True))
                with k2: render_metric_card("Lợi nhuận A sau phí", format_pct(a["net_return_on_budget"], True))
                with k3: render_metric_card("Lợi nhuận B sau phí", format_pct(b["net_return_on_budget"], True))
                with k4: render_metric_card("Chênh lệch A − B", format_pct(a["net_return_on_budget"] - b["net_return_on_budget"], True))
                fig = charts.create_comparison_backtest_chart(a["df"], b["df"], portfolio_data.get("name", "A"), cached["other_name"])
            st.plotly_chart(fig, use_container_width=True, config=charts.CHART_CONFIG)

    # 2. Replay Subview
    else:
        st.markdown(
            """
            <div class="sentinel-panel">
                <div class="sentinel-panel-title">
                    <span>Phát Lại Sự Kiện Thị Trường (Point-in-Time Market Replay)</span>
                    <span style="font-size:0.75rem; color:var(--sentinel-text-secondary);">Tái hiện chính xác trạng thái không nhìn trước tương lai</span>
                </div>
            """,
            unsafe_allow_html=True,
        )

        dataset_id = snapshot.get("dataset_id", "ssi_live")
        all_events = data.read_stream_events(dataset_id=dataset_id)
        if not all_events:
            st.info(f"ℹ️ **Chưa có sự kiện streaming SSI trong tệp stream.jsonl.**\n\nĐể phát lại luồng sự kiện thực tế, hãy khởi chạy Collector trong giờ giao dịch để thu thập dữ liệu:\n```powershell\npython -m API.collector\n```")
            st.markdown("</div>", unsafe_allow_html=True)
            return

        timestamps = sorted(list(set([e.get("received_at") for e in all_events if e.get("received_at")])))
        if not timestamps:
            st.warning("Không tìm thấy sự kiện nào có thời gian nhận hợp lệ.")
            st.markdown("</div>", unsafe_allow_html=True)
            return

        step_idx = st.slider("Mốc thời gian phát lại (Timeline)", min_value=0, max_value=len(timestamps) - 1, value=len(timestamps) - 1) if len(timestamps) > 1 else 0
        selected_cutoff = timestamps[step_idx]

        r_snap = engine.replay_events(all_events, received_cutoff=selected_cutoff, dataset_id=dataset_id)

        st.markdown(
            f"""
            <div style="display:flex; justify-content:space-between; align-items:center; background:var(--sentinel-surface); border:1px solid var(--sentinel-border); padding:10px 18px; border-radius:10px; margin-bottom:14px;">
                <span>⏱️ Thời gian phát lại: <b>{html.escape(selected_cutoff[:19].replace('T', ' '))}</b></span>
                <span class="sentinel-badge sentinel-badge-ssi">REPLAY · SSI V3</span>
                <span>Đã xử lý: <b>{r_snap['processed_events_count']}</b> / {r_snap['total_events_count']} sự kiện</span>
            </div>
            """,
            unsafe_allow_html=True,
        )

        col_rp1, col_rp2 = st.columns(2)
        with col_rp1:
            st.caption("GIÁ KHỚP LỆNH TẠI MỐC NÀY:")
            px_rows = [{"Mã CP": s, "Giá khớp": format_vnd(p_d["price_vnd"]), "Thời gian": p_d.get("event_time", "—")[:19]} for s, p_d in r_snap.get("prices", {}).items()]
            render_table(pd.DataFrame(px_rows), use_container_width=True, hide_index=True)

        with col_rp2:
            st.caption("SỔ LỆNH TẠI MỐC NÀY:")
            q_rows = []
            for s, q_d in r_snap.get("quotes", {}).items():
                best_bid = q_d["bids"][0][0] if q_d.get("bids") else None
                best_ask = q_d["asks"][0][0] if q_d.get("asks") else None
                q_rows.append({
                    "Mã CP": s,
                    "Best Bid": format_vnd(best_bid),
                    "Best Ask": format_vnd(best_ask),
                    "Phiên": q_d.get("session", "continuous"),
                })
            render_table(pd.DataFrame(q_rows), use_container_width=True, hide_index=True)

        st.markdown("</div>", unsafe_allow_html=True)
