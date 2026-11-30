"""SSI FastConnect Market Data Client (API V3).

Official documentation: https://developers.ssi.com.vn/
Endpoints:
- Auth: POST /api/v3/auth/token
- Securities: GET /api/v3/data/securitiesByBoard
- Daily History: GET /api/v3/data/securitiesSummary
- WebSocket: wss://stream.ssi.com.vn/ws/v3

All API credentials, tokens, and secrets are strictly redacted from error messages, health checks, and logs.
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
import time
from datetime import datetime
from typing import Any, Callable
import httpx

import settings
from backend import data

logger = logging.getLogger(__name__)


def redact_text(text: str | None) -> str:
    """Mask credentials or sensitive strings."""
    if not text:
        return ""
    if len(text) <= 6:
        return "***"
    return text[:2] + "***" + text[-2:]


def sanitize_message(msg: str, secrets: list[str | None]) -> str:
    """Remove secrets from any message string."""
    clean = str(msg)
    for s in secrets:
        if s and str(s) in clean:
            clean = clean.replace(str(s), redact_text(str(s)))
    return clean


class SSIClient:
    """Client for SSI FastConnect Market Data API V3."""

    def __init__(self, cfg=None):
        self.cfg = cfg or settings
        self.base_url = (getattr(self.cfg, "SSI_BASE_URL", "") or "https://api.ssi.com.vn").rstrip("/")
        self.stream_url = (getattr(self.cfg, "SSI_STREAM_URL", "") or "wss://stream.ssi.com.vn/ws/v3").rstrip("/")
        if self.stream_url in ("wss://stream.ssi.com.vn", "wss://stream.ssi.com.vn/"):
            self.stream_url = "wss://stream.ssi.com.vn/ws/v3"

        self.api_key = getattr(self.cfg, "SSI_API_KEY", "") or getattr(self.cfg, "SSI_CONSUMER_ID", "")
        self.api_secret = getattr(self.cfg, "SSI_API_SECRET", "") or getattr(self.cfg, "SSI_CONSUMER_SECRET", "")
        self.consumer_id = getattr(self.cfg, "SSI_CONSUMER_ID", "")
        self.consumer_secret = getattr(self.cfg, "SSI_CONSUMER_SECRET", "")

        self.access_token: str | None = None
        self.token_expiry: float = 0.0
        # Granular states: disconnected | authenticated | stream_connected | streaming_active | error | stopped
        self.state = "disconnected"
        self._http_client = httpx.Client(timeout=10.0)
        self.reference_prices: dict[str, float] = {}
        self.last_rate_limit: dict[str, str | None] = {}

    def _all_secrets(self) -> list[str | None]:
        return [self.api_key, self.api_secret, self.consumer_id, self.consumer_secret, self.access_token]

    def health(self) -> dict[str, Any]:
        """Check connection and credentials health without exposing secrets."""
        if not self.cfg.has_ssi_credentials():
            return {
                "status": "missing_config",
                "message": "Chưa cấu hình SSI API Key/Secret trong .env.",
                "details": self.cfg.get_redacted_config(),
            }

        if not self.base_url:
            return {
                "status": "missing_config",
                "message": "Thiếu SSI_BASE_URL trong tệp .env.",
                "details": self.cfg.get_redacted_config(),
            }

        try:
            if not self.access_token or time.time() >= self.token_expiry:
                self.connect()

            is_auth = bool(self.access_token and time.time() < self.token_expiry)
            return {
                "status": "authenticated" if is_auth else "error",
                "message": "Đã xác thực REST với SSI FastConnect V3 thành công." if is_auth else "Không thể xác thực với SSI V3.",
                "details": {
                    "api_version": "V3",
                    "base_url": self.base_url,
                    "stream_url": self.stream_url,
                    "token_valid": is_auth,
                    "client_state": self.state,
                },
            }
        except Exception as e:
            clean_err = sanitize_message(str(e), self._all_secrets())
            return {
                "status": "error",
                "message": f"Lỗi xác thực SSI V3: {clean_err}",
                "details": self.cfg.get_redacted_config(),
            }

    def _build_url(self, endpoint_path: str) -> str:
        """Construct full API URL honoring base_url path if already specified."""
        ep = endpoint_path.lstrip("/")
        base = self.base_url.rstrip("/")
        # Check path component of base URL
        after_scheme = base.split("://", 1)[-1]
        path_part = after_scheme[after_scheme.find("/"):] if "/" in after_scheme else ""

        if path_part.rstrip("/").endswith("/api/v3"):
            sub_ep = ep.replace("api/v3/", "")
            return f"{base}/{sub_ep}"
        elif path_part.rstrip("/").endswith("/api"):
            sub_ep = ep.replace("api/", "")
            return f"{base}/{sub_ep}"
        return f"{base}/{ep}"

    def connect(self, max_retries: int = 3) -> bool:
        """Authenticate with SSI FastConnect V3 gateway using API Key & API Secret.

        Endpoint: POST /api/v3/auth/token
        Strict validation:
        - Checks HTTP status code 200.
        - Verifies accessToken is present in response.
        - Retries up to max_retries with backoff on network errors or 429.
        """
        if not self.cfg.has_ssi_credentials():
            self.state = "error"
            raise ValueError("Chưa thiết lập thông tin xác thực SSI trong .env.")

        auth_url = self._build_url("api/v3/auth/token")

        payload = {
            "apiKey": self.api_key,
            "apiSecret": self.api_secret,
        }
        headers = {"Content-Type": "application/json", "Accept": "application/json"}

        attempt = 0
        while attempt < max_retries:
            attempt += 1
            try:
                resp = self._http_client.post(auth_url, json=payload, headers=headers)

                if resp.status_code == 200:
                    try:
                        res_json = resp.json()
                    except Exception:
                        self.state = "error"
                        raise ValueError("Phản hồi từ SSI không phải định dạng JSON hợp lệ.")

                    token = None
                    expires_in = 3600.0

                    if isinstance(res_json, dict):
                        # V3 standard response: {"tokenType": "Bearer", "accessToken": "...", "expiresAt": 177...}
                        token = res_json.get("accessToken")
                        if not token and isinstance(res_json.get("data"), dict):
                            token = res_json["data"].get("accessToken")

                        # Parse expiry
                        expires_at = res_json.get("expiresAt") or (res_json.get("data", {}).get("expiresAt") if isinstance(res_json.get("data"), dict) else None)
                        if expires_at:
                            stamp = float(expires_at)
                            expires_in = stamp / 1000.0 - time.time() if stamp > 1e11 else stamp - time.time()
                        else:
                            nested = res_json.get("data", {})
                            expires_in = float(res_json.get("expiresIn", nested.get("expiresIn", 3600) if isinstance(nested, dict) else 3600))
                        if expires_in <= 0:
                            raise ValueError("SSI returned an expired accessToken")

                    if not token:
                        self.state = "error"
                        self.access_token = None
                        msg = res_json.get("message") or res_json.get("msg") or "Không có token" if isinstance(res_json, dict) else "Unknown"
                        raise ValueError(f"Xác thực SSI thất bại: Phản hồi không chứa accessToken hợp lệ ({msg}).")

                    self.access_token = str(token)
                    self.token_expiry = time.time() + float(expires_in)
                    self.state = "authenticated"
                    logger.info("Xác thực SSI FastConnect V3 thành công.")
                    return True

                elif resp.status_code == 429:
                    retry_after = float(resp.headers.get("Retry-After", "3"))
                    logger.warning(f"SSI Rate limited (429). Thử lại sau {retry_after}s (lần {attempt}/{max_retries}).")
                    if attempt < max_retries:
                        time.sleep(retry_after)
                        continue
                    raise RuntimeError("SSI Rate Limited (429). Vui lòng thử lại sau.")

                elif resp.status_code in (401, 403):
                    self.state = "error"
                    raise PermissionError("SSI Authentication Failed: Sai thông tin API Key hoặc Secret (HTTP 401/403).")

                else:
                    self.state = "error"
                    raise RuntimeError(f"SSI Connect failed HTTP {resp.status_code}: {resp.text[:200]}")

            except (httpx.RequestError, httpx.TimeoutException) as e:
                clean_err = sanitize_message(str(e), self._all_secrets())
                if attempt < max_retries:
                    wait_time = 2.0 * attempt
                    logger.warning(f"Lỗi mạng khi kết nối SSI V3: {clean_err}. Thử lại sau {wait_time}s.")
                    time.sleep(wait_time)
                else:
                    self.state = "error"
                    raise ConnectionError(f"Không thể kết nối đến SSI V3 endpoint sau {max_retries} lần: {clean_err}")

        self.state = "error"
        return False

    def _get_auth_headers(self) -> dict[str, str]:
        if not self.access_token or time.time() >= self.token_expiry:
            self.connect()
        return {
            "Authorization": f"Bearer {self.access_token}",
            "Accept": "application/json",
        }

    def _capture_rate_limit(self, response) -> None:
        """Keep SSI's authoritative quota headers without guessing fixed limits."""
        headers = getattr(response, "headers", {}) or {}
        self.last_rate_limit = {
            "limit": headers.get("X-RATELIMIT-LIMIT"),
            "remaining": headers.get("X-RATELIMIT-REMAINING"),
            "reset": headers.get("X-RATELIMIT-RESET"),
        }

    def get_symbols(self) -> list[str]:
        """Fetch active listed securities across HOSE, HNX, and UPCOM boards in V3."""
        if self.state not in ("authenticated", "stream_connected", "streaming_active"):
            self.connect()

        url = self._build_url("api/v3/data/securitiesByBoard")
        symbols = set()

        for board in ["HOSE", "HNX", "UPCOM"]:
            headers = self._get_auth_headers()
            params = {"board": board}
            resp = self._http_client.get(url, params=params, headers=headers)

            if resp.status_code != 200:
                continue

            res_json = resp.json()
            data_items = res_json if isinstance(res_json, list) else res_json.get("data", [])
            if isinstance(data_items, list):
                for item in data_items:
                    sym = item.get("symbol") or item.get("Symbol")
                    if sym:
                        symbols.add(str(sym).upper().strip())

        return sorted(list(symbols))

    def fetch_all_securities(self) -> list[dict[str, Any]]:
        """Fetch complete securities catalog across HOSE, HNX, and UPCOM boards with metadata."""
        if self.state not in ("authenticated", "stream_connected", "streaming_active"):
            self.connect()

        url = self._build_url("api/v3/data/securitiesByBoard")
        all_items: list[dict[str, Any]] = []

        for board in ["HOSE", "HNX", "UPCOM"]:
            headers = self._get_auth_headers()
            params = {"board": board}
            resp = self._http_client.get(url, params=params, headers=headers)

            if resp.status_code != 200:
                logger.warning(f"Không thể tải danh mục mã sàn {board}: HTTP {resp.status_code}")
                continue

            res_json = resp.json()
            data_items = res_json if isinstance(res_json, list) else res_json.get("data", [])
            if isinstance(data_items, list):
                for item in data_items:
                    sym = item.get("symbol") or item.get("Symbol")
                    if not sym:
                        continue
                    lot_raw = item.get("lotSize") or item.get("LotSize") or 100
                    try:
                        lot_val = int(lot_raw) if lot_raw else 100
                    except (ValueError, TypeError):
                        lot_val = 100

                    all_items.append({
                        "symbol": str(sym).upper().strip(),
                        "symbol_name_vi": item.get("symbolNameVi") or item.get("symbolName") or "",
                        "symbol_name_en": item.get("symbolNameEn") or "",
                        "board": board,
                        "stock_type": item.get("stockType") or "Stock",
                        "lot_size": lot_val,
                        "icb_code": item.get("icbCode") or "",
                        "icb_name": item.get("icbName") or "",
                        "updated_at": data.get_current_iso_time(),
                    })

        return all_items

    def get_daily_bars(self, symbol: str, start_date: str, end_date: str) -> list[dict[str, Any]]:
        """Fetch daily historical OHLCV bars mapped to internal schema with V3 pagination.

        Endpoint: GET /api/v3/data/securitiesSummary
        Date format: YYYY/MM/DD (SSI V3 standard)
        Units: Price in VND/share, Volume in shares.
        """
        if self.state not in ("authenticated", "stream_connected", "streaming_active"):
            self.connect()

        url = self._build_url("api/v3/data/securitiesSummary")
        bars = []
        page = 1
        page_size = 100

        # Convert date format to YYYY/MM/DD
        from_date = str(start_date).replace("-", "/")
        to_date = str(end_date).replace("-", "/")

        while True:
            headers = self._get_auth_headers()
            params = {
                "symbol": symbol.upper().strip(),
                "from": from_date,
                "to": to_date,
                "pageIndex": page,
                "pageSize": page_size,
            }
            resp = self._http_client.get(url, params=params, headers=headers)
            self._capture_rate_limit(resp)

            if resp.status_code != 200:
                raise RuntimeError(f"Lỗi lấy lịch sử SSI V3 cho {symbol}: HTTP {resp.status_code} - {resp.text[:200]}")

            res_json = resp.json()
            raw_items = res_json.get("data", [])
            if not raw_items:
                break

            for item in raw_items:
                p_close = float(item.get("close") or item.get("Close") or 0)
                p_open = float(item.get("open") or item.get("Open") or 0)
                p_high = float(item.get("high") or item.get("High") or 0)
                p_low = float(item.get("low") or item.get("Low") or 0)

                # Verified V3 fields: totalMatch / totalMatchVolume / volume
                vol_raw = next((item[k] for k in ("totalMatch", "totalMatchVolume", "volume", "Volume") if item.get(k) is not None), None)
                vol = float(vol_raw) if vol_raw is not None else None

                t_date_raw = item.get("tradingDate") or item.get("TradingDate") or item.get("date")
                t_date = str(t_date_raw).replace("/", "-")[:10] if t_date_raw else ""

                bars.append({
                    "dataset_id": "ssi_live",
                    "symbol": symbol.upper().strip(),
                    "trading_date": t_date,
                    "open": p_open,
                    "high": p_high,
                    "low": p_low,
                    "close": p_close,
                    "volume": vol,
                    "adjustment_status": "unadjusted",
                })

            pages_count = int(res_json.get("pagesCount", 1))
            if page >= pages_count or len(raw_items) < page_size:
                break
            page += 1

        if bars:
            self.reference_prices[symbol.upper().strip()] = float(bars[-1]["close"])
        return bars

    def get_index_components(
        self, index_code: str = "VN30", *, as_of: str | None = None,
        expected_count: int | None = 30,
    ) -> list[str]:
        """Return current index constituents from V3 securitiesByBoard?index=... .

        ``securitiesSummary?index=VN30`` is the summary of the VN30 index
        itself, not its constituent list.  The V3 securities endpoint accepts
        exactly one of ``symbol``, ``board`` or ``index`` as its filter.
        ``as_of`` is kept for API compatibility; SSI exposes current membership
        here rather than a historical membership date.
        """
        if self.state not in ("authenticated", "stream_connected", "streaming_active"):
            self.connect()
        code = str(index_code).strip().upper()
        url = self._build_url("api/v3/data/securitiesByBoard")
        symbols: set[str] = set()
        resp = self._http_client.get(
            url, params={"index": code}, headers=self._get_auth_headers(),
        )
        self._capture_rate_limit(resp)
        if resp.status_code == 429:
            raise RuntimeError("SSI rate limit reached while syncing index components")
        if resp.status_code != 200:
            raise RuntimeError(f"SSI index component sync failed HTTP {resp.status_code}")
        payload = resp.json()
        items = payload if isinstance(payload, list) else payload.get("data", [])
        if not isinstance(items, list):
            raise ValueError("SSI index component response has invalid data format")
        for item in items:
            if not isinstance(item, dict):
                continue
            symbol = item.get("symbol") or item.get("Symbol") or item.get("stockSymbol")
            if symbol:
                symbols.add(str(symbol).strip().upper())
        result = sorted(symbols)
        if expected_count is not None and len(result) != expected_count:
            raise ValueError(
                f"SSI returned {len(result)} constituents for {code}; expected {expected_count}"
            )
        return result

    def parse_market_stream_message(self, raw_msg: str | dict[str, Any]) -> dict[str, Any] | None:
        """Normalize SSI V3 data; reject malformed events rather than inventing a timestamp."""
        try:
            msg = json.loads(raw_msg) if isinstance(raw_msg, (str, bytes)) else raw_msg
            if not isinstance(msg, dict) or msg.get("method") or msg.get("status") == "ok":
                return None
            body = msg.get("data", msg)
            if isinstance(body, str):
                body = json.loads(body)
            if not isinstance(body, dict):
                return None
            topic = str(msg.get("topic", ""))
            symbol = str(body.get("s") or body.get("Symbol") or body.get("symbol") or msg.get("symbol") or "").strip().upper()
            if not symbol and "." in topic:
                symbol = topic.split(".")[1].split("@")[0].upper()
            if not symbol:
                return None
            raw_time = body.get("t") or body.get("Time") or body.get("time") or msg.get("event_time") or msg.get("time")
            if not raw_time:
                return None
            if len(str(raw_time)) == 8 and body.get("TradingDate"):
                dt = datetime.strptime(str(body["TradingDate"]) + " " + str(raw_time), "%d/%m/%Y %H:%M:%S")
            else:
                dt = datetime.fromisoformat(str(raw_time).replace("/", "-").replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=settings.APP_TZ)
            dt = dt.astimezone(settings.APP_TZ)
            sequence = int(body.get("Sequence") or body.get("sequence") or msg.get("sequence") or 0)
            dtype = msg.get("dataType") or body.get("RType") or msg.get("type") or msg.get("kind")
            kind = None
            payload = {}
            if topic.startswith("trade.") or dtype in ("X-TRADE", "trade", "T", "last_price", "price") or (not topic and "p" in body):
                price = next((body[k] for k in ("p", "Price", "price", "matchedPrice", "price_vnd") if body.get(k) is not None), None)
                volume = next((body[k] for k in ("q", "Volume", "volume", "matchedVolume") if body.get(k) is not None), 0)
                price, volume = float(price), float(volume)
                if not math.isfinite(price) or price <= 0 or not math.isfinite(volume) or volume < 0 or not volume.is_integer():
                    return None
                payload = {"price_vnd": price, "volume": int(volume), "price_type": "last"}
                if body.get("v") is not None:
                    total = float(body["v"])
                    if math.isfinite(total) and total >= 0:
                        payload["total_volume"] = int(total)
                self.reference_prices[symbol] = price
                kind = "trade"
            elif topic.startswith("quote.") or dtype in ("X-QUOTE", "quote", "B", "orderbook") or (not topic and "bids" in body):
                # Verify quote unit against trade/REST reference price for the same symbol
                ref_price = self.reference_prices.get(symbol)
                scale = None
                first_px = None
                raw_b = body.get("bids")
                if raw_b and isinstance(raw_b, list) and len(raw_b) > 0 and raw_b[0]:
                    try:
                        p_cand = float(raw_b[0][0])
                        if math.isfinite(p_cand) and p_cand > 0:
                            first_px = p_cand
                    except (ValueError, TypeError, IndexError):
                        pass
                if not first_px:
                    for k in ("BidPrice1", "bidPrice1", "AskPrice1", "askPrice1"):
                        if body.get(k) is not None:
                            try:
                                p_cand = float(body[k])
                                if math.isfinite(p_cand) and p_cand > 0:
                                    first_px = p_cand
                                    break
                            except (ValueError, TypeError):
                                pass

                if ref_price and ref_price > 0 and first_px and first_px > 0:
                    ratio = first_px / ref_price
                    if 0.4 <= ratio <= 2.5:
                        scale = 1.0  # Already in VND
                    elif 0.0004 <= ratio <= 0.0025:
                        scale = 1000.0  # Quoted in thousand VND

                if scale is None:
                    # Configured override or short-field indicator
                    scale = float(getattr(self.cfg, "SSI_QUOTE_PRICE_MULTIPLIER", 1000.0)) if "s" in body else 1.0

                if not math.isfinite(scale) or scale <= 0:
                    raise ValueError("SSI_QUOTE_PRICE_MULTIPLIER must be positive")
                def levels(side, legacy):
                    raw = body.get(side)
                    if raw is None:
                        raw = [[body.get(f"{legacy}Price{i}", body.get(f"{legacy.lower()}Price{i}")), body.get(f"{legacy}Vol{i}", body.get(f"{legacy.lower()}Vol{i}", 0))] for i in range(1, 4)]
                    if not isinstance(raw, list):
                        raise ValueError("Invalid book levels")
                    result = []
                    for level in raw:
                        if not isinstance(level, (list, tuple)) or len(level) < 2 or level[0] in (None, "", "ATO", "ATC"):
                            continue
                        px, qty = float(level[0]) * scale, float(level[1])
                        if not math.isfinite(px) or not math.isfinite(qty) or px < 0 or qty < 0 or not qty.is_integer():
                            raise ValueError("Invalid book level")
                        if px > 0 and qty > 0:
                            result.append([px, int(qty)])
                    return sorted(result, key=lambda row: row[0], reverse=side == "bids")[:3]
                bids, asks = levels("bids", "Bid"), levels("asks", "Ask")
                session = str(body.get("Session") or body.get("session") or msg.get("session") or "").lower()
                if not session:
                    minute = dt.hour * 60 + dt.minute
                    session = "ato" if 540 <= minute < 555 else "atc" if 870 <= minute < 885 else "continuous" if (555 <= minute < 690 or 780 <= minute < 870) else "closed"
                session = {"lo": "continuous", "ato": "ato", "atc": "atc"}.get(session, session)
                payload = {"bids": bids, "asks": asks, "session": session, "quote_price_multiplier": scale}
                kind = "quote"
            if kind is None:
                return None
            return {"dataset_id": "ssi_live", "source": "ssi", "kind": kind,
                    "symbol": symbol, "sequence": sequence, "event_time": dt.isoformat(),
                    "received_at": data.get_current_iso_time(), "payload": payload,
                    "raw": msg}
        except (ValueError, TypeError, KeyError, OverflowError):
            logger.debug("Ignored malformed/non-market SSI frame")
            return None

    @staticmethod
    def heartbeat_response(message):
        """Application heartbeat is separate from the WebSocket protocol ping frames."""
        if isinstance(message, dict) and message.get("method", "").upper() == "PING":
            return {"method": "PONG", "channel": "HEARTBEAT", "time": message.get("time") or datetime.now(settings.APP_TZ).strftime("%d-%m-%Y %H-%M-%S")}
        return None

    def stream(self, symbols, on_event, stop_check, custom_ws_client=None, on_status=None,
               index_code: str | None = None):
        """Receive market-only data, renew expired tokens and subscribe again after reconnect."""
        if custom_ws_client:
            self._run_custom_stream(custom_ws_client, symbols, on_event, stop_check)
            return
        import websockets
        if index_code:
            code = str(index_code).strip().lower()
            # SSI SubscribeIndex/SubscribeIndexConstituents uses @* for the
            # trade/quote feeds of every symbol inside the index basket.
            topics = [f"trade.{code}@*", f"quote.{code}@*"]
        else:
            topics = [topic for s in symbols for topic in
                      (f"trade.{s.upper().strip()}@tick", f"quote.{s.upper().strip()}@tick")]
        def report(status, error=None):
            self.state = status
            if on_status:
                on_status(status, error)
        async def loop():
            backoff = 1.0
            while not stop_check():
                try:
                    headers = await asyncio.to_thread(self._get_auth_headers)
                    async with websockets.connect(self.stream_url, additional_headers=headers,
                                                  ping_interval=20, ping_timeout=10, open_timeout=15) as ws:
                        report("stream_connected")
                        await ws.send(json.dumps({"method": "SUBSCRIBE", "channel": "DATA", "topics": topics}))
                        last_event = 0.0
                        while not stop_check():
                            # Reopen before token expiration; next connection refreshes and resubscribes.
                            if time.time() >= self.token_expiry:
                                break
                            try:
                                raw = await asyncio.wait_for(ws.recv(), timeout=5.0)
                            except asyncio.TimeoutError:
                                report("streaming_active" if last_event and time.monotonic() - last_event < 60 else "stream_connected")
                                continue
                            try:
                                msg = json.loads(raw)
                            except (ValueError, TypeError):
                                continue
                            response = self.heartbeat_response(msg)
                            if response:
                                await ws.send(json.dumps(response))
                                report("streaming_active" if last_event and time.monotonic() - last_event < 60 else "stream_connected")
                                continue
                            if isinstance(msg, dict) and str(msg.get("code", "")) in ("401", "403", "429"):
                                if str(msg.get("code")) == "401":
                                    self.token_expiry = 0
                                raise RuntimeError(f"SSI stream rejected request (code {msg['code']}); check credentials/scopes/connection limit")
                            if isinstance(msg, dict) and str(msg.get("status", "")).lower() == "error":
                                # A rejected subscription need not include an HTTP-style code.
                                raise RuntimeError("SSI rejected the WebSocket command; check subscription scopes and topics")
                            event = self.parse_market_stream_message(msg)
                            if event:
                                on_event(event)
                                last_event = time.monotonic()
                                backoff = 1.0
                                report("streaming_active")
                        try:
                            await ws.send(json.dumps({"method": "UNSUBSCRIBE", "channel": "DATA", "topics": topics}))
                        except Exception:
                            pass
                except Exception as exc:
                    error = sanitize_message(str(exc), self._all_secrets())
                    report("reconnecting", error)
                    logger.warning("SSI stream interrupted: %s", error)
                    deadline = time.monotonic() + backoff
                    while not stop_check() and time.monotonic() < deadline:
                        await asyncio.sleep(0.25)
                    backoff = min(backoff * 2, 30.0)
            report("stopped")
        asyncio.run(loop())

    def _run_custom_stream(
        self,
        transport: Any,
        symbols: list[str],
        on_event: Callable[[dict[str, Any]], None],
        stop_check: Callable[[], bool],
    ):
        """Run streaming using mock transport for verification and automated tests."""
        self.state = "stream_connected"
        transport.subscribe(symbols)

        while not stop_check():
            msg = transport.poll_message(timeout=0.1)
            if msg:
                event = self.parse_market_stream_message(msg)
                if event:
                    self.state = "streaming_active"
                    on_event(event)
            else:
                time.sleep(0.05)

        self.state = "stopped"

    def close(self):
        """Close client and cleanup resources."""
        self.state = "stopped"
        self._http_client.close()
