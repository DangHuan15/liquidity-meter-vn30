"""Bounded SSI market-data check. Run: python -m API.check_connection --seconds 60"""
import argparse
import time
from collections import Counter
import settings
from API.ssi import SSIClient, sanitize_message
from backend import data


def main():
    parser = argparse.ArgumentParser(description="Verify SSI REST + WebSocket without placing orders")
    parser.add_argument("--seconds", type=int, default=60)
    args = parser.parse_args()
    if not 5 <= args.seconds <= 300:
        parser.error("--seconds must be between 5 and 300")
    data.init_db()
    client = SSIClient(settings)
    counts = Counter()
    try:
        client.connect()
        print("REST authenticated. Starting market-data WebSocket...", flush=True)
        data.update_collector_status("ssi_live", "authenticated")
        deadline = time.monotonic() + args.seconds
        def on_event(event):
            data.append_stream_event(event)
            data.save_latest_market_event("ssi_live", event["symbol"], event["kind"], event["payload"], event["event_time"], event["received_at"], sequence=event.get("sequence"))
            data.update_collector_status("ssi_live", "streaming_active", last_event_at=event["received_at"])
            counts[event["kind"]] += 1
            if sum(counts.values()) <= 5:
                print("Saved:", event["kind"], event["symbol"], event["event_time"], flush=True)
        def on_status(status, error=None):
            data.update_collector_status("ssi_live", status, error_redacted=error)
            if error:
                print("Stream:", error, flush=True)
        client.stream(settings.SSI_SYMBOLS, on_event, lambda:time.monotonic() >= deadline, on_status=on_status)
        print("Saved events:", dict(counts), flush=True)
        if not counts:
            print("No market events observed. Check trading session, scopes, subscription and the collector status. Authentication alone does not prove streaming.")
            return 2
        return 0
    except KeyboardInterrupt:
        data.update_collector_status("ssi_live", "stopped")
        return 130
    except Exception as exc:
        error = sanitize_message(str(exc), client._all_secrets())
        data.update_collector_status("ssi_live", "error", error_redacted=error)
        print("Check failed:", error)
        return 1
    finally:
        client.close()

if __name__ == "__main__":
    raise SystemExit(main())
