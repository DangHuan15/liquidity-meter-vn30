"""Application settings and configuration.

Configured for SSI FastConnect Market Data API V3.
"""
from __future__ import annotations

import os
from pathlib import Path
from zoneinfo import ZoneInfo
from dotenv import load_dotenv

# Base paths
BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

# Runtime data paths
BACKEND_DATA_DIR = BASE_DIR / "backend" / "data"
BACKEND_DATA_DIR.mkdir(parents=True, exist_ok=True)

SAMPLE_DATA_DIR = BASE_DIR / "data_sample"

DB_PATH = BACKEND_DATA_DIR / "sentinel.db"
STREAM_PATH = BACKEND_DATA_DIR / "stream.jsonl"
STREAM_ARCHIVE_DIR = BACKEND_DATA_DIR / "archive"
LOCK_PATH = BACKEND_DATA_DIR / "collector.lock"
COMPACT_HISTORY_PATH = BACKEND_DATA_DIR / "ui_quote_history.jsonl"
SAMPLE_HISTORY_PATH = SAMPLE_DATA_DIR / "historical_quotes.jsonl"
SAMPLE_UNIVERSE_PATH = SAMPLE_DATA_DIR / "vn30.json"

# Completed raw archives are pruned only after compact-history validation.
# Zero means no completed archive is retained; stream.jsonl is never deleted.
AUTO_PRUNE_RAW_ARCHIVES = os.getenv("AUTO_PRUNE_RAW_ARCHIVES", "true").strip().lower() in {"1", "true", "yes", "on"}
RAW_ARCHIVE_RETENTION_SESSIONS = max(0, int(os.getenv("RAW_ARCHIVE_RETENTION_SESSIONS", "0")))
AUTO_UPDATE_REPOSITORY_SAMPLE = os.getenv("AUTO_UPDATE_REPOSITORY_SAMPLE", "true").strip().lower() in {"1", "true", "yes", "on"}

# Collection universe. Portfolio holdings only control what the UI displays.
COLLECTION_UNIVERSE = os.getenv("COLLECTION_UNIVERSE", "VN30").strip().upper()

# Timezone
TIMEZONE_STR = os.getenv("APP_TIMEZONE", "Asia/Ho_Chi_Minh")
try:
    APP_TZ = ZoneInfo(TIMEZONE_STR)
except Exception:
    APP_TZ = ZoneInfo("Asia/Ho_Chi_Minh")

# App Mode: demo | ssi
APP_MODE = os.getenv("APP_MODE", "ssi").lower()

# SSI FastConnect API V3 Configuration
SSI_API_VERSION = os.getenv("SSI_API_VERSION", "V3").strip().upper()
SSI_BASE_URL = (os.getenv("SSI_BASE_URL") or "https://api.ssi.com.vn").strip().rstrip("/")
SSI_STREAM_URL = (os.getenv("SSI_STREAM_URL") or "wss://stream.ssi.com.vn/ws/v3").strip().rstrip("/")
# Short-field quote arrays in SSI examples are quoted in thousand VND. Set 1 if your feed returns VND.
SSI_QUOTE_PRICE_MULTIPLIER = float(os.getenv("SSI_QUOTE_PRICE_MULTIPLIER", "1000"))
SSI_API_KEY = os.getenv("SSI_API_KEY", "").strip()
SSI_API_SECRET = os.getenv("SSI_API_SECRET", "").strip()
SSI_CONSUMER_ID = os.getenv("SSI_CONSUMER_ID", "").strip()
SSI_CONSUMER_SECRET = os.getenv("SSI_CONSUMER_SECRET", "").strip()
SSI_SYMBOLS = [s.strip().upper() for s in os.getenv("SSI_SYMBOLS", "SSI,VND,VCI,HCM,HPG,FPT,VCB").split(",") if s.strip()]


def has_ssi_credentials() -> bool:
    """Check if minimal required SSI credentials are provided."""
    has_v3 = bool(SSI_API_KEY and SSI_API_SECRET)
    has_legacy = bool(SSI_CONSUMER_ID and SSI_CONSUMER_SECRET)
    return has_v3 or has_legacy


def get_redacted_config() -> dict[str, str]:
    """Return non-sensitive configuration summary for health checks/UI."""
    return {
        "app_mode": APP_MODE,
        "timezone": TIMEZONE_STR,
        "ssi_api_version": SSI_API_VERSION,
        "ssi_base_url": SSI_BASE_URL,
        "ssi_stream_url": SSI_STREAM_URL,
        "has_credentials": str(has_ssi_credentials()),
        "configured_symbols_count": str(len(SSI_SYMBOLS)),
    }
