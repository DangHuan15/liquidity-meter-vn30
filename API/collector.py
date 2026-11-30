"""Market data background collector service.

Run standalone via: python -m API.collector
Features:
- Single-instance lock via collector.lock
- Heartbeat tracking in SQLite
- Graceful shutdown on SIGINT / Ctrl+C
- Supports both Simulated stream (demo) and SSI real WebSocket stream
"""
from __future__ import annotations

import atexit
import logging
import os
import random
import signal
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import settings
from backend import data, history, universe
from API import demo
from API.ssi import SSIClient, sanitize_message

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("Collector")

_RUNNING = True


def _handle_signal(signum, frame):
    global _RUNNING
    logger.info("Nhận tín hiệu dừng (SIGINT/SIGTERM), tiến hành dọn dẹp và thoát...")
    _RUNNING = False


signal.signal(signal.SIGINT, _handle_signal)
signal.signal(signal.SIGTERM, _handle_signal)


def acquire_lock(lock_path: Path) -> bool:
    """Acquire single-instance file lock."""
    if lock_path.exists():
        try:
            pid = int(lock_path.read_text().strip())
            import ctypes
            kernel32 = ctypes.windll.kernel32
            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            h_proc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
            if h_proc != 0:
                kernel32.CloseHandle(h_proc)
                logger.error(f"Collector đang chạy dưới PID {pid}. Dừng chạy để tránh trùng lặp.")
                return False
        except Exception:
            pass  # Stale lock file

    lock_path.write_text(str(os.getpid()))
    return True


def release_lock(lock_path: Path) -> None:
    """Release file lock."""
    if lock_path.exists():
        try:
            lock_path.unlink()
        except Exception:
            pass


def run_demo_collector(dataset_id: str = "demo_v1"):
    """Simulated continuous streaming collector for testing and demo environments."""
    logger.info(f"Khởi chạy Demo Collector cho dataset '{dataset_id}'...")
    symbols = demo.DEMO_SYMBOLS[:5]
    rng = random.Random(time.time())
    seq = 1000

    data.update_collector_status(dataset_id, status="streaming_active")

    while _RUNNING:
        time.sleep(2.0)
        now_str = data.get_current_iso_time()

        # Update heartbeat
        data.update_collector_status(dataset_id, status="streaming_active", last_event_at=now_str)

        # Emit simulated event for one random symbol
        sym = rng.choice(symbols)
        p_base = demo.BASE_PRICES[sym]
        step = 100.0 if p_base < 50000 else 500.0
        p_curr = p_base + rng.choice([-2 * step, -step, 0, step, 2 * step])

        # 1. Quote event
        quote_payload = {
            "bids": [
                [p_curr - step, rng.randint(1000, 5000)],
                [p_curr - 2 * step, rng.randint(2000, 8000)],
                [p_curr - 3 * step, rng.randint(3000, 10000)],
            ],
            "asks": [
                [p_curr + step, rng.randint(1000, 5000)],
                [p_curr + 2 * step, rng.randint(2000, 8000)],
                [p_curr + 3 * step, rng.randint(3000, 10000)],
            ],
            "session": "continuous",
        }
        quote_event = {
            "dataset_id": dataset_id,
            "source": "demo",
            "sequence": seq,
            "event_time": now_str,
            "received_at": now_str,
            "kind": "quote",
            "symbol": sym,
            "payload": quote_payload,
        }
        seq += 1

        # 2. Trade event
        trade_payload = {
            "price_vnd": p_curr,
            "volume": rng.randint(100, 2000),
            "price_type": "last",
        }
        trade_event = {
            "dataset_id": dataset_id,
            "source": "demo",
            "sequence": seq,
            "event_time": now_str,
            "received_at": now_str,
            "kind": "trade",
            "symbol": sym,
            "payload": trade_payload,
        }
        seq += 1

        # Persist to JSONL stream and SQLite latest_market
        data.append_stream_event(quote_event)
        data.append_stream_event(trade_event)

        data.save_latest_market_event(dataset_id, sym, "quote", quote_payload, now_str, now_str, sequence=quote_event["sequence"])
        data.save_latest_market_event(dataset_id, sym, "price", trade_payload, now_str, now_str, sequence=trade_event["sequence"])


def run_ssi_collector(dataset_id: str = "ssi_live"):
    """Live SSI FastConnect collector via WebSocket streaming."""
    logger.info(f"Khởi chạy SSI Collector cho dataset '{dataset_id}'...")
    client = SSIClient(settings)
    if not settings.has_ssi_credentials():
        msg = "Chưa cấu hình SSI_API_KEY / SSI_API_SECRET."
        logger.error(msg)
        data.update_collector_status(dataset_id, status="error", error_redacted=msg)
        client.close()
        return

    try:
        client.connect()
        data.update_collector_status(dataset_id, status="authenticated")

        # 0. Auto-sync full securities catalog if empty
        sec_stats = data.get_securities_count()
        if sec_stats["total"] == 0:
            try:
                logger.info("Chưa có danh mục mã SSI trong database, đang tải toàn bộ 2.200+ mã từ SSI...")
                all_sec = client.fetch_all_securities()
                if all_sec:
                    data.save_securities(all_sec)
                    logger.info(f"Đã lưu thành công {len(all_sec)} mã chứng khoán SSI vào SQLite.")
            except Exception as se:
                clean_se = sanitize_message(str(se), client._all_secrets())
                logger.warning(f"Không thể tự động tải danh mục mã: {clean_se}")

        # Event handler for incoming WebSocket stream messages. The collection
        # universe is VN30 and is deliberately independent from user portfolios.
        def on_event(ev: dict[str, Any]):
            now_str = data.get_current_iso_time()
            data.append_stream_event(ev)
            sym = ev.get("symbol", "")
            kind = ev.get("kind", "")
            payload = ev.get("payload", {})
            seq = ev.get("sequence")

            # Update latest market only if not older than existing event
            data.save_latest_market_event(
                dataset_id, sym, kind, payload, ev.get("event_time"), now_str, sequence=seq
            )
            data.update_collector_status(dataset_id, status="streaming_active", last_event_at=now_str)

        def on_status(status, error=None):
            data.update_collector_status(dataset_id, status=status, error_redacted=error)

        universe_code = settings.COLLECTION_UNIVERSE
        history_synced_on: str | None = None
        retry_seconds = 300
        while _RUNNING:
            # Before opening the new trading day's stream, preserve completed
            # sessions in the compact store used by charts and risk scoring.
            # This is idempotent and never removes the active stream.jsonl.
            try:
                maintenance = history.prepare_for_trading_day(datetime.now(settings.APP_TZ).date())
                if maintenance.get("status") == "completed":
                    logger.info(
                        "Đã rút gọn lịch sử trước phiên: %d mẫu, %d phiên; dọn %d archive raw.",
                        maintenance.get("samples", 0),
                        len(maintenance.get("sessions", [])),
                        len(maintenance.get("removed_archives", [])),
                    )
            except Exception as maintenance_error:
                # Fail closed: do not prune anything and continue collecting.
                logger.error("Không thể rút gọn lịch sử; raw được giữ nguyên: %s", maintenance_error)

            sync_result = universe.sync_collection_universe(client, universe_code)
            symbols = sync_result["symbols"]
            if not symbols:
                # The SSI index-basket WebSocket topic is server-side and does
                # not require us to invent or pass a local constituent list.
                # Keep collecting live VN30 while REST membership is retried.
                logger.warning(
                    "Chưa có danh sách %s hợp lệ từ REST/cache; vẫn thu trực tiếp topic %s và sẽ thử lại.",
                    universe_code, universe_code,
                )
            if sync_result["status"] == "success":
                logger.info("Đồng bộ %s thành công: %d cổ phiếu.", universe_code, len(symbols))
                retry_seconds = 300
            elif sync_result["status"] == "deferred":
                logger.warning("Thay đổi %s được hoãn đến ngoài phiên; tiếp tục dùng %d mã cache.",
                               universe_code, len(symbols))
            elif symbols:
                age_hours = sync_result.get("cache_age_seconds")
                age_label = f"{age_hours / 3600:.1f} giờ" if age_hours is not None else "không rõ"
                logger.warning(
                    "Không đồng bộ được %s; tiếp tục dùng cache %d mã (tuổi %s): %s",
                    universe_code, len(symbols), age_label, sync_result.get("error", ""),
                )
            else:
                logger.warning("Không đồng bộ được %s và chưa có cache: %s",
                               universe_code, sync_result.get("error", ""))

            now_dt = datetime.now(settings.APP_TZ)
            today_str = now_dt.strftime("%Y-%m-%d")
            if symbols and history_synced_on != today_str:
                start_date_str = (now_dt - timedelta(days=60)).strftime("%Y-%m-%d")
                logger.info("Đồng bộ nến lịch sử cho %d mã %s...", len(symbols), universe_code)
                for sym in symbols:
                    try:
                        bars = client.get_daily_bars(sym, start_date_str, today_str)
                        if bars:
                            data.save_daily_bars(bars, dataset_id=dataset_id)
                    except Exception as be:
                        clean_be = sanitize_message(str(be), client._all_secrets())
                        logger.warning("Không thể tải lịch sử cho %s: %s", sym, clean_be)
                history_synced_on = today_str

            # SSI documents index-basket topics; one DATA connection receives
            # trade and quote events for every current VN30 constituent.
            logger.info("Bắt đầu WebSocket cho collection_universe=%s (%d mã cache).",
                        universe_code, len(symbols))
            if sync_result["status"] in ("cached", "error"):
                next_sync = datetime.now(settings.APP_TZ) + timedelta(seconds=retry_seconds)
                retry_seconds = min(retry_seconds * 2, 1800)
            else:
                tomorrow = datetime.now(settings.APP_TZ).date() + timedelta(days=1)
                next_sync = datetime.combine(tomorrow, datetime.min.time(), settings.APP_TZ).replace(
                    hour=8, minute=30
                )

            def should_stop_stream():
                return (not _RUNNING) or datetime.now(settings.APP_TZ) >= next_sync

            client.stream([], on_event, stop_check=should_stop_stream,
                          on_status=on_status, index_code=universe_code)

    except Exception as e:
        err = sanitize_message(str(e), client._all_secrets())
        logger.error(f"Lỗi SSI Collector: {err}")
        data.update_collector_status(dataset_id, status="error", error_redacted=err)
    finally:
        client.close()


def main():
    """Collector main entry."""
    data.init_db()
    if not acquire_lock(settings.LOCK_PATH):
        sys.exit(1)

    atexit.register(release_lock, settings.LOCK_PATH)

    dataset_id = "ssi_live"
    try:
        run_ssi_collector(dataset_id)
    finally:
        previous = data.get_collector_status(dataset_id) or {}
        if previous.get("status") != "error":
            data.update_collector_status(dataset_id, status="stopped")
        release_lock(settings.LOCK_PATH)
        logger.info("Collector đã dừng an toàn.")


if __name__ == "__main__":
    main()
