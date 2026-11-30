"""Portfolio Sentinel - Main Streamlit Application Entry.

Platform: Windows, Python, Streamlit, Plotly, SSI FastConnect.
Design Theme: Midnight Finance.
"""
from __future__ import annotations

import streamlit as st
import streamlit.components.v1 as components

import settings
from backend import data
from frontend import dashboard, screens, screen_data
from frontend.theme import apply_theme

# 1. Page Configuration
st.set_page_config(
    page_title="Liquidity Meter",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="auto",
)


def ensure_initialized():
    """Ensure database schema exists; never seed synthetic holdings on startup."""
    data.init_db()


def schedule_live_refresh(seconds: int = 15) -> None:
    """Rerun the live detail page without resetting Streamlit session state."""
    delay_ms = max(5, int(seconds)) * 1000
    components.html(
        f"""
        <script>
        const timer = window.setTimeout(() => {{
            const buttons = Array.from(
                window.parent.document.querySelectorAll("button")
            );
            const refresh = buttons.find((button) =>
                button.textContent.trim().includes("Làm mới dữ liệu")
            );
            if (refresh) refresh.click();
        }}, {delay_ms});
        window.addEventListener(
            "beforeunload",
            () => window.clearTimeout(timer),
            {{ once: true }}
        );
        </script>
        """,
        height=0,
    )


def main():
    """Main application loop."""
    ensure_initialized()
    apply_theme()
    dashboard.init_session_state()

    # 1. Sidebar Navigation (returns active page)
    selected_page = dashboard.render_sidebar()
    if selected_page == "ticker_detail" and not st.session_state.design_demo:
        schedule_live_refresh()

    # 2. Market Snapshot Loading with Strict SSI Real Data
    dataset_id = "ssi_live"
    snapshot = data.build_snapshot_from_db(dataset_id)
    current_pf = st.session_state["current_portfolio"]
    vn30_symbols = data.get_active_universe_symbols(settings.COLLECTION_UNIVERSE)
    vn30_set = set(vn30_symbols)
    scoped_pf = {
        **current_pf,
        "positions": [
            position for position in current_pf.get("positions", [])
            if str(position.get("symbol", "")).strip().upper() in vn30_set
        ],
    }

    # When SSI lacks market prices in DB, guide user on legacy views
    if not snapshot.get("prices") and selected_page in ("liquidity", "stress", "rebalance", "backtest"):
        st.warning(
            "⚠️ **Chưa có dữ liệu giá từ SSI FastConnect trong cơ sở dữ liệu.**\n\n"
            "- Hãy đảm bảo tệp `.env` đã có `SSI_API_KEY` và `SSI_API_SECRET`.\n"
            "- Nhấn **'📥 Tải nến danh mục'** tại thanh bên hoặc chạy lệnh thu thập dữ liệu:\n"
            "  ```powershell\n"
            "  python -m API.collector\n"
            "  ```\n"
            "- Các chỉ số định giá đang hiển thị **—** (không sử dụng dữ liệu giả lập)."
        )

    # 3. Lazy Page Rendering (renders only the selected page)
    if selected_page in screens.PAGES:
        if st.session_state.design_demo:
            model = screen_data.sample_model()
        else:
            model = screen_data.live_model(snapshot, vn30_symbols)
            if model.get("history_deferred"):
                st.info(
                    "Giao diện đang dùng snapshot SQLite để phản hồi nhanh. "
                    "Lịch sử WebSocket thô vẫn được lưu đầy đủ; tạm hoãn quét toàn bộ "
                    f"{model.get('history_bytes', 0) / 1024 / 1024:.1f} MB trên mỗi lần mở trang."
                )
        if selected_page == "overview":
            screens.overview(model, scoped_pf)
        else:
            {"risk_ranking": screens.ranking, "ticker_detail": screens.detail,
             "simulation": screens.simulation, "alerts": screens.alerts,
             "data_quality": screens.quality, "methodology": screens.methodology}[selected_page](model)
    elif selected_page == "portfolio":
        dashboard.render_portfolio_editor(current_pf, snapshot)
    elif selected_page == "liquidity":
        dashboard.render_liquidity(scoped_pf, snapshot)
    elif selected_page == "stress":
        dashboard.render_stress_test(scoped_pf, snapshot)
    elif selected_page == "rebalance":
        dashboard.render_rebalance(scoped_pf, snapshot)
    elif selected_page == "backtest":
        dashboard.render_backtest_and_replay(scoped_pf, snapshot)

    # 5. Global Footer
    st.markdown(
        """
        <div class="sentinel-footer">
            Liquidity Meter · Công cụ phân tích học thuật, không phải khuyến nghị đầu tư.
        </div>
        """,
        unsafe_allow_html=True,
    )


if __name__ == "__main__":
    main()
