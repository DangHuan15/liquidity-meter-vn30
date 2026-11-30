"""Synchronize SSI securities catalog and historical bars to SQLite.

Usage:
    python -m API.sync_securities
    python -m API.sync_securities --history
    python -m API.sync_securities --symbols FPT,VNM,MWG,HPG,SSI
"""
from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime, timedelta
from pathlib import Path

import settings
from API.ssi import SSIClient, sanitize_message
from backend import data

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("SyncSecurities")

DEFAULT_VN30_SAMPLE = [
    "FPT", "HPG", "VCB", "SSI", "VNM", "MWG", "VIC", "VHM", "TCB", "MBB",
    "VND", "VCI", "HCM", "CTG", "BID", "DGC", "PNJ", "GMD", "MSN", "STB",
]


def sync_all_securities(client: SSIClient | None = None, db_path: Path | str | None = None) -> int:
    """Fetch all securities across HOSE, HNX, UPCOM from SSI and save to SQLite."""
    own_client = False
    if client is None:
        client = SSIClient(settings)
        own_client = True

    try:
        data.init_db(db_path)
        logger.info("Đang kết nối SSI FastConnect V3 để tải danh mục toàn bộ mã niêm yết...")
        client.connect()

        securities = client.fetch_all_securities()
        if not securities:
            logger.warning("Không nhận được dữ liệu mã nào từ SSI.")
            return 0

        saved = data.save_securities(securities, db_path=db_path)
        stats = data.get_securities_count(db_path=db_path)
        logger.info(
            f"✅ Đã lưu thành công {saved} mã chứng khoán SSI vào SQLite! "
            f"(Tổng: {stats['total']}, Sàn: {stats['by_board']}, Loại: {stats['by_type']})"
        )
        return saved
    finally:
        if own_client:
            client.close()


def sync_daily_history(
    symbols: list[str],
    days: int = 60,
    client: SSIClient | None = None,
    dataset_id: str = "ssi_live",
    db_path: Path | str | None = None,
) -> dict[str, int]:
    """Fetch historical daily bars for specified symbols."""
    own_client = False
    if client is None:
        client = SSIClient(settings)
        own_client = True

    results = {}
    try:
        client.connect()
        now_dt = datetime.now(settings.APP_TZ)
        today_str = now_dt.strftime("%Y-%m-%d")
        start_date_str = (now_dt - timedelta(days=days)).strftime("%Y-%m-%d")

        logger.info(f"Đang đồng bộ nến lịch sử {days} ngày gần nhất cho {len(symbols)} mã...")

        for sym in symbols:
            clean_sym = sym.strip().upper()
            if not clean_sym:
                continue
            try:
                bars = client.get_daily_bars(clean_sym, start_date_str, today_str)
                if bars:
                    data.save_daily_bars(bars, dataset_id=dataset_id, db_path=db_path)
                    results[clean_sym] = len(bars)
                    logger.info(f"  + {clean_sym}: đã lưu {len(bars)} phiên")
                else:
                    results[clean_sym] = 0
            except Exception as e:
                err = sanitize_message(str(e), client._all_secrets())
                logger.warning(f"  - {clean_sym} lỗi: {err}")
                results[clean_sym] = 0

        return results
    finally:
        if own_client:
            client.close()


def seed_ssi_preset_portfolios(db_path: Path | str | None = None) -> None:
    """Seed sample SSI portfolios covering top liquid stocks."""
    presets = [
        {
            "id": "ssi_sample",
            "name": "SSI · Danh mục Cơ bản",
            "cash_vnd": 50_000_000.0,
            "positions": [
                {"symbol": "SSI", "quantity": 1000, "average_cost_vnd": 28500.0},
                {"symbol": "VND", "quantity": 1000, "average_cost_vnd": 18200.0},
                {"symbol": "VCI", "quantity": 500, "average_cost_vnd": 42000.0},
                {"symbol": "HCM", "quantity": 600, "average_cost_vnd": 29000.0},
                {"symbol": "HPG", "quantity": 1500, "average_cost_vnd": 27000.0},
                {"symbol": "FPT", "quantity": 400, "average_cost_vnd": 130000.0},
                {"symbol": "VCB", "quantity": 300, "average_cost_vnd": 92000.0},
            ],
        },
        {
            "id": "ssi_vn30",
            "name": "SSI · Rổ VN30 Blue-chips",
            "cash_vnd": 100_000_000.0,
            "positions": [
                {"symbol": "FPT", "quantity": 500, "average_cost_vnd": 130000.0},
                {"symbol": "HPG", "quantity": 2000, "average_cost_vnd": 26500.0},
                {"symbol": "VCB", "quantity": 500, "average_cost_vnd": 91000.0},
                {"symbol": "SSI", "quantity": 1500, "average_cost_vnd": 28000.0},
                {"symbol": "VNM", "quantity": 800, "average_cost_vnd": 66000.0},
                {"symbol": "MWG", "quantity": 1000, "average_cost_vnd": 62000.0},
                {"symbol": "TCB", "quantity": 1500, "average_cost_vnd": 23500.0},
                {"symbol": "MBB", "quantity": 2000, "average_cost_vnd": 24000.0},
            ],
        },
        {
            "id": "ssi_financial",
            "name": "SSI · Nhóm Tài chính & Ngân hàng",
            "cash_vnd": 80_000_000.0,
            "positions": [
                {"symbol": "VCB", "quantity": 600, "average_cost_vnd": 92000.0},
                {"symbol": "TCB", "quantity": 2000, "average_cost_vnd": 23500.0},
                {"symbol": "MBB", "quantity": 2500, "average_cost_vnd": 24000.0},
                {"symbol": "SSI", "quantity": 2000, "average_cost_vnd": 28000.0},
                {"symbol": "VND", "quantity": 1500, "average_cost_vnd": 18000.0},
                {"symbol": "VCI", "quantity": 800, "average_cost_vnd": 41500.0},
            ],
        },
        {
            "id": "ssi_growth",
            "name": "SSI · Sản xuất & Công nghệ",
            "cash_vnd": 60_000_000.0,
            "positions": [
                {"symbol": "FPT", "quantity": 800, "average_cost_vnd": 131000.0},
                {"symbol": "HPG", "quantity": 3000, "average_cost_vnd": 26800.0},
                {"symbol": "MWG", "quantity": 1200, "average_cost_vnd": 61500.0},
                {"symbol": "VNM", "quantity": 1000, "average_cost_vnd": 66000.0},
            ],
        },
    ]

    for p in presets:
        data.save_portfolio(p, db_path=db_path)
    logger.info(f"Đã cập nhật {len(presets)} danh mục mẫu SSI.")


def main():
    parser = argparse.ArgumentParser(description="Sync SSI securities catalog and historical bars.")
    parser.add_argument("--history", action="store_true", help="Also sync historical bars for top symbols")
    parser.add_argument("--symbols", type=str, default="", help="Comma-separated symbols to sync history")
    parser.add_argument("--days", type=int, default=60, help="Days of history to fetch")
    args = parser.parse_args()

    data.init_db()

    # 1. Sync all securities
    saved = sync_all_securities()
    print(f"-> Đã đồng bộ {saved} mã chứng khoán từ SSI.")

    # Portfolio holdings are entered by the user, never seeded during market-data sync.

    # 3. Sync history if requested or if specific symbols passed
    if args.symbols:
        sym_list = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
        res = sync_daily_history(sym_list, days=args.days)
        print(f"-> Đã đồng bộ lịch sử cho {len(res)} mã: {res}")
    elif args.history:
        res = sync_daily_history(DEFAULT_VN30_SAMPLE, days=args.days)
        print(f"-> Đã đồng bộ lịch sử cho {len(res)} mã VN30: {res}")


if __name__ == "__main__":
    main()
