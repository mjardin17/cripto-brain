"""Read-only modular provider adapters for Smart Money Intelligence.

Supported providers:
1. Hyperliquid (LIVE public read-only API: leaderboard, clearinghouseState, userFills,
   portfolio, metaAndAssetCtxs, candleSnapshot)
2. OKX (LIVE public read-only API: public-lead-traders, public-stats,
   public-preference-currency, public-subpositions-history, market/candles)
3. DEX Screener (LIVE public read-only API: multi-chain pair search, token boosts,
   volume/liquidity/buy-sell txn anomalies)
4. Nansen (Authorized API via server-side NANSEN_API_KEY; clearly reports HTTP 402
   subscription/credential requirement when unavailable)
5. Arkham Intelligence (Authorized API via server-side ARKHAM_API_KEY; clearly reports
   credential/access restriction when unavailable)

All outbound calls are strictly read-only with bounded timeouts, strict identifier
validation, and explicit provenance reporting. Never fabricates transactions.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

import httpx

DEFAULT_USER_AGENT = "TheCertaintyStack/1.0 (+read-only-smart-money-research)"
_ETH_ADDR_RE = re.compile(r"^0x[a-fA-F0-9]{40}$")
_OKX_CODE_RE = re.compile(r"^[A-Za-z0-9_-]{6,64}$")
_SYMBOL_RE = re.compile(r"^[A-Z0-9-]{2,24}$")


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _safe_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(num):
        return None
    return num


def _ms_to_iso(ms: Any) -> str:
    try:
        v = float(ms)
        if v > 1e12:
            v = v / 1000.0
        return datetime.fromtimestamp(v, tz=timezone.utc).isoformat()
    except Exception:
        return utc_now_iso()


@dataclass(frozen=True)
class ProviderCapabilityStatus:
    provider: str
    display_name: str
    access_tier: str  # PUBLIC_READ_ONLY | API_KEY_REQUIRED | SUBSCRIPTION_REQUIRED
    status: str  # AVAILABLE | API_KEY_REQUIRED | SUBSCRIPTION_REQUIRED | DEGRADED | ERROR
    configured: bool
    read_only: bool = True
    capabilities: list[str] = field(default_factory=list)
    restrictions: str = ""
    subscription_note: str = ""
    env_var_required: str | None = None
    last_checked_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "display_name": self.display_name,
            "access_tier": self.access_tier,
            "status": self.status,
            "configured": self.configured,
            "read_only": self.read_only,
            "capabilities": list(self.capabilities),
            "restrictions": self.restrictions,
            "subscription_note": self.subscription_note,
            "env_var_required": self.env_var_required,
            "last_checked_at": self.last_checked_at,
        }


@dataclass
class RawTraderSnapshot:
    trader_id: str
    provider: str
    wallet_or_code: str
    display_name: str
    entity_label: str | None = None
    account_value_usd: float | None = None
    realized_pnl_usd: float | None = None
    unrealized_pnl_usd: float | None = None
    total_pnl_usd: float | None = None
    roi_pct: float | None = None
    reported_win_rate: float | None = None
    active_days: int = 0
    observed_leverage: float | None = None
    asset_preferences: list[dict[str, Any]] = field(default_factory=list)
    equity_curve: list[tuple[int, float]] = field(default_factory=list)  # (ts_ms, equity_usd)
    pnl_ratio_series: list[tuple[int, float]] = field(default_factory=list)
    transactions: list[dict[str, Any]] = field(default_factory=list)
    verified_fields: list[str] = field(default_factory=list)
    estimated_fields: list[str] = field(default_factory=list)
    unavailable_fields: list[str] = field(default_factory=list)
    raw_summary: dict[str, Any] = field(default_factory=dict)
    provenance: str = "LIVE"
    fetched_at: str = field(default_factory=utc_now_iso)


@dataclass(frozen=True)
class MarketCandle:
    timestamp_ms: int
    timestamp_iso: str
    open: float
    high: float
    low: float
    close: float
    volume: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "timestamp_ms": self.timestamp_ms,
            "timestamp_iso": self.timestamp_iso,
            "open": self.open,
            "high": self.high,
            "low": self.low,
            "close": self.close,
            "volume": self.volume,
        }


class HyperliquidSmartMoneyAdapter:
    """Public read-only Hyperliquid adapter for trader discovery, fills, equity history & candles."""

    INFO_URL = "https://api.hyperliquid.xyz/info"
    LEADERBOARD_URL = "https://stats-data.hyperliquid.xyz/Mainnet/leaderboard"

    def __init__(
        self,
        timeout_seconds: float = 10.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.timeout_seconds = timeout_seconds
        self._transport = transport

    def capability_status(self, *, status: str = "AVAILABLE", note: str = "") -> ProviderCapabilityStatus:
        return ProviderCapabilityStatus(
            provider="hyperliquid",
            display_name="Hyperliquid Public Intelligence",
            access_tier="PUBLIC_READ_ONLY",
            status=status,
            configured=True,
            capabilities=[
                "public_leaderboard_discovery",
                "verified_user_fills",
                "clearinghouse_positions_and_leverage",
                "portfolio_equity_curve",
                "perp_funding_oi_and_candles",
            ],
            restrictions=note or "Public rate-limited read-only endpoints; leaderboard payload is streamed with a bounded prefix window.",
            subscription_note="No API key or paid subscription required for public read-only market/trader data.",
            env_var_required=None,
        )

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            timeout=self.timeout_seconds,
            headers={"User-Agent": DEFAULT_USER_AGENT},
            transport=self._transport,
        )

    async def discover_leaderboard_rows(self, *, limit: int = 6, max_bytes: int = 160_000) -> list[dict[str, Any]]:
        """Stream only the leading prefix of Hyperliquid's public leaderboard to extract top traders safely."""
        buf = bytearray()
        async with self._client() as client:
            async with client.stream("GET", self.LEADERBOARD_URL) as resp:
                resp.raise_for_status()
                async for chunk in resp.aiter_bytes():
                    buf.extend(chunk)
                    if len(buf) >= max_bytes:
                        break
        text = buf.decode("utf-8", errors="ignore")
        # Extract complete JSON objects inside leaderboardRows array safely without downloading 39MB
        rows: list[dict[str, Any]] = []
        idx = text.find("[")
        if idx < 0:
            return rows
        pos = idx + 1
        n = len(text)
        while len(rows) < limit and pos < n:
            start = text.find("{", pos)
            if start < 0:
                break
            depth = 0
            in_str = False
            escape = False
            end = -1
            for i in range(start, n):
                ch = text[i]
                if in_str:
                    if escape:
                        escape = False
                    elif ch == "\\":
                        escape = True
                    elif ch == '"':
                        in_str = False
                else:
                    if ch == '"':
                        in_str = True
                    elif ch == "{":
                        depth += 1
                    elif ch == "}":
                        depth -= 1
                        if depth == 0:
                            end = i
                            break
            if end < 0:
                break
            try:
                obj = json.loads(text[start : end + 1])
                if isinstance(obj, dict) and _ETH_ADDR_RE.match(str(obj.get("ethAddress") or "")):
                    rows.append(obj)
            except json.JSONDecodeError:
                pass
            pos = end + 1
        return rows

    async def fetch_trader_snapshot(
        self,
        eth_address: str,
        *,
        leaderboard_row: dict[str, Any] | None = None,
        max_fills: int = 120,
    ) -> RawTraderSnapshot:
        addr = eth_address.strip()
        if not _ETH_ADDR_RE.match(addr):
            raise ValueError(f"Invalid Ethereum address for Hyperliquid lookup: '{eth_address}'")

        async with self._client() as client:
            ch_resp = await client.post(self.INFO_URL, json={"type": "clearinghouseState", "user": addr})
            ch_resp.raise_for_status()
            ch = ch_resp.json() or {}

            fills_resp = await client.post(self.INFO_URL, json={"type": "userFills", "user": addr})
            fills_resp.raise_for_status()
            raw_fills = fills_resp.json() or []
            if not isinstance(raw_fills, list):
                raw_fills = []

            port_resp = await client.post(self.INFO_URL, json={"type": "portfolio", "user": addr})
            port_resp.raise_for_status()
            raw_port = port_resp.json() or []

        margin_summary = ch.get("marginSummary") or ch.get("crossMarginSummary") or {}
        account_value = _safe_float(margin_summary.get("accountValue"))
        if account_value is None and leaderboard_row:
            account_value = _safe_float(leaderboard_row.get("accountValue"))

        asset_positions = ch.get("assetPositions") or []
        unrealized_pnl = 0.0
        has_unrealized = False
        max_lev = 0.0
        for ap in asset_positions:
            pos_obj = (ap or {}).get("position") or {}
            upnl = _safe_float(pos_obj.get("unrealizedPnl"))
            if upnl is not None:
                unrealized_pnl += upnl
                has_unrealized = True
            lev_obj = pos_obj.get("leverage") or {}
            lev_val = _safe_float(lev_obj.get("value") if isinstance(lev_obj, dict) else lev_obj)
            if lev_val is not None and lev_val > max_lev:
                max_lev = lev_val

        # Parse equity curve from portfolio (prefer month / allTime window)
        equity_curve: list[tuple[int, float]] = []
        month_pnl: float | None = None
        month_roi: float | None = None
        if isinstance(raw_port, list):
            by_window = {item[0]: item[1] for item in raw_port if isinstance(item, list) and len(item) == 2}
            chosen = by_window.get("month") or by_window.get("allTime") or by_window.get("week")
            if isinstance(chosen, dict):
                for pt in chosen.get("accountValueHistory") or []:
                    if isinstance(pt, list) and len(pt) == 2:
                        val = _safe_float(pt[1])
                        if val is not None:
                            equity_curve.append((int(pt[0]), val))

        if leaderboard_row:
            for w in leaderboard_row.get("windowPerformances") or []:
                if isinstance(w, list) and len(w) == 2 and w[0] in ("month", "allTime"):
                    perf = w[1] or {}
                    if w[0] == "month" or month_pnl is None:
                        month_pnl = _safe_float(perf.get("pnl"))
                        roi_raw = _safe_float(perf.get("roi"))
                        month_roi = roi_raw * 100.0 if roi_raw is not None else None

        # Parse verified fills
        trader_id = f"hl:{addr.lower()}"
        txns: list[dict[str, Any]] = []
        asset_notional: dict[str, float] = {}
        realized_sum = 0.0
        timestamps_ms: list[int] = []
        for f in raw_fills[:max_fills]:
            if not isinstance(f, dict):
                continue
            coin = str(f.get("coin") or "UNKNOWN").strip().upper()
            px = _safe_float(f.get("px")) or 0.0
            sz = _safe_float(f.get("sz")) or 0.0
            notional = abs(px * sz)
            closed_pnl = _safe_float(f.get("closedPnl"))
            fee = _safe_float(f.get("fee"))
            ts_ms = int(f.get("time") or 0)
            if ts_ms > 0:
                timestamps_ms.append(ts_ms)
            if closed_pnl is not None:
                realized_sum += closed_pnl
            asset_notional[coin] = asset_notional.get(coin, 0.0) + notional
            tx_hash = str(f.get("hash") or "")
            oid = str(f.get("oid") or "")
            raw_id = f"{trader_id}|{ts_ms}|{oid}|{tx_hash}|{coin}|{sz}"
            tx_id = f"HLTX-{hashlib.sha256(raw_id.encode('utf-8')).hexdigest()[:14].upper()}"
            dir_str = str(f.get("dir") or "")
            side_raw = str(f.get("side") or "").upper()
            side = "BUY" if side_raw == "B" else ("SELL" if side_raw == "A" else side_raw or "UNKNOWN")
            direction = (
                "LONG"
                if "long" in dir_str.lower() or side == "BUY"
                else ("SHORT" if "short" in dir_str.lower() or side == "SELL" else "UNKNOWN")
            )
            txns.append(
                {
                    "tx_id": tx_id,
                    "trader_id": trader_id,
                    "provider": "hyperliquid",
                    "asset": coin,
                    "side": side,
                    "direction": direction,
                    "entry_price": px if px > 0 else None,
                    "exit_price": px if closed_pnl and closed_pnl != 0 else None,
                    "size_usd": round(notional, 2),
                    "leverage": max_lev if max_lev > 0 else None,
                    "realized_pnl_usd": round(closed_pnl, 4) if closed_pnl is not None else None,
                    "fee_usd": round(abs(fee), 4) if fee is not None else None,
                    "holding_hours": None,
                    "tx_timestamp": _ms_to_iso(ts_ms) if ts_ms else utc_now_iso(),
                    "tx_hash": tx_hash or None,
                    "is_transfer_suspect": False,
                    "verified": True,
                    "raw": {"dir": dir_str, "crossed": f.get("crossed"), "oid": oid},
                }
            )

        total_notional = sum(asset_notional.values()) or 1.0
        prefs = [
            {"asset": coin, "share_pct": round((val / total_notional) * 100.0, 2), "notional_usd": round(val, 2)}
            for coin, val in sorted(asset_notional.items(), key=lambda kv: kv[1], reverse=True)[:6]
        ]

        active_days = 0
        if len(equity_curve) >= 2:
            span_ms = max(pt[0] for pt in equity_curve) - min(pt[0] for pt in equity_curve)
            active_days = max(1, int(span_ms / 86_400_000))
        elif len(timestamps_ms) >= 2:
            span_ms = max(timestamps_ms) - min(timestamps_ms)
            active_days = max(1, int(span_ms / 86_400_000))
        elif timestamps_ms:
            active_days = 1

        display_name = (
            str((leaderboard_row or {}).get("displayName") or "").strip()
            or f"HL {addr[:6]}...{addr[-4:]}"
        )
        realized_out = month_pnl if month_pnl is not None else (realized_sum if txns else None)
        total_pnl = (
            (realized_out or 0.0) + (unrealized_pnl if has_unrealized else 0.0)
            if (realized_out is not None or has_unrealized)
            else None
        )

        verified = ["wallet_or_code", "account_value_usd", "transactions", "realized_pnl_usd"]
        if has_unrealized:
            verified.append("unrealized_pnl_usd")
        if max_lev > 0:
            verified.append("observed_leverage")
        if equity_curve:
            verified.append("max_drawdown_pct")
        estimated = ["avg_holding_hours", "favorable_conditions"]
        unavailable: list[str] = []
        if max_lev <= 0:
            unavailable.append("observed_leverage_currently_flat")
        if not has_unrealized:
            unavailable.append("unrealized_pnl_no_open_positions")

        return RawTraderSnapshot(
            trader_id=trader_id,
            provider="hyperliquid",
            wallet_or_code=addr,
            display_name=display_name,
            entity_label=None,
            account_value_usd=round(account_value, 2) if account_value is not None else None,
            realized_pnl_usd=round(realized_out, 2) if realized_out is not None else None,
            unrealized_pnl_usd=round(unrealized_pnl, 2) if has_unrealized else None,
            total_pnl_usd=round(total_pnl, 2) if total_pnl is not None else None,
            roi_pct=round(month_roi, 2) if month_roi is not None else None,
            reported_win_rate=None,
            active_days=active_days,
            observed_leverage=round(max_lev, 2) if max_lev > 0 else None,
            asset_preferences=prefs,
            equity_curve=equity_curve,
            transactions=txns,
            verified_fields=verified,
            estimated_fields=estimated,
            unavailable_fields=unavailable,
            raw_summary={
                "source": "hyperliquid_public_info",
                "open_positions_count": len(asset_positions),
                "fills_inspected": len(txns),
                "equity_points": len(equity_curve),
            },
            provenance="LIVE",
        )

    async def fetch_market_contexts(self, *, coins: tuple[str, ...] = ("BTC", "ETH", "SOL")) -> list[dict[str, Any]]:
        """Fetch live Hyperliquid perpetual funding, open interest, volume, and mark prices."""
        async with self._client() as client:
            resp = await client.post(self.INFO_URL, json={"type": "metaAndAssetCtxs"})
            resp.raise_for_status()
            data = resp.json()
        if not isinstance(data, list) or len(data) < 2:
            return []
        universe = (data[0] or {}).get("universe") or []
        ctxs = data[1] or []
        target = {c.upper() for c in coins}
        out: list[dict[str, Any]] = []
        for meta, ctx in zip(universe, ctxs):
            name = str((meta or {}).get("name") or "").upper()
            if target and name not in target:
                continue
            mark_px = _safe_float((ctx or {}).get("markPx"))
            prev_day_px = _safe_float((ctx or {}).get("prevDayPx"))
            funding = _safe_float((ctx or {}).get("funding"))
            oi = _safe_float((ctx or {}).get("openInterest"))
            day_vol = _safe_float((ctx or {}).get("dayNtlVlm"))
            pct_24h = (
                ((mark_px - prev_day_px) / prev_day_px) * 100.0
                if (mark_px and prev_day_px and prev_day_px > 0)
                else None
            )
            out.append(
                {
                    "asset": name,
                    "mark_price": mark_px,
                    "prev_day_price": prev_day_px,
                    "change_24h_pct": round(pct_24h, 3) if pct_24h is not None else None,
                    "funding_rate_hourly": funding,
                    "open_interest_usd": round(oi * mark_px, 2) if (oi is not None and mark_px) else None,
                    "volume_24h_usd": round(day_vol, 2) if day_vol is not None else None,
                    "provider": "hyperliquid",
                    "fetched_at": utc_now_iso(),
                }
            )
        return out

    async def fetch_candles(
        self, coin: str = "BTC", *, interval: str = "4h", lookback_days: int = 45
    ) -> list[MarketCandle]:
        sym = coin.strip().upper().replace("-USDT", "")
        if not _SYMBOL_RE.match(sym):
            raise ValueError(f"Invalid Hyperliquid coin symbol: '{coin}'")
        now_ms = int(time.time() * 1000)
        start_ms = now_ms - max(1, int(lookback_days)) * 86_400_000
        async with self._client() as client:
            resp = await client.post(
                self.INFO_URL,
                json={
                    "type": "candleSnapshot",
                    "req": {
                        "coin": sym,
                        "interval": interval,
                        "startTime": start_ms,
                        "endTime": now_ms,
                    },
                },
            )
            resp.raise_for_status()
            rows = resp.json() or []
        candles: list[MarketCandle] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            ts = int(row.get("t") or 0)
            o = _safe_float(row.get("o"))
            h = _safe_float(row.get("h"))
            l_val = _safe_float(row.get("l"))
            c_val = _safe_float(row.get("c"))
            v = _safe_float(row.get("v")) or 0.0
            if ts > 0 and o and h and l_val and c_val:
                candles.append(
                    MarketCandle(
                        timestamp_ms=ts,
                        timestamp_iso=_ms_to_iso(ts),
                        open=o,
                        high=h,
                        low=l_val,
                        close=c_val,
                        volume=v,
                    )
                )
        candles.sort(key=lambda x: x.timestamp_ms)
        return candles


class OkxSmartMoneyAdapter:
    """Public read-only OKX adapter for lead-trader rankings, history, stats & market OHLCV candles."""

    BASE_URL = "https://www.okx.com/api/v5"

    def __init__(
        self,
        timeout_seconds: float = 10.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.timeout_seconds = timeout_seconds
        self._transport = transport

    def capability_status(self, *, status: str = "AVAILABLE", note: str = "") -> ProviderCapabilityStatus:
        return ProviderCapabilityStatus(
            provider="okx",
            display_name="OKX Public Lead Traders & Market Data",
            access_tier="PUBLIC_READ_ONLY",
            status=status,
            configured=True,
            capabilities=[
                "public_lead_trader_rankings",
                "public_trader_stats_and_win_ratio",
                "public_closed_subposition_history",
                "public_asset_preferences",
                "public_spot_ohlcv_candles",
            ],
            restrictions=note or "Public read-only OKX v5 endpoints; private account positions, fee schedules, and real-time order execution are intentionally excluded.",
            subscription_note="No API key or subscription required for OKX public lead-trader & market candle endpoints.",
            env_var_required=None,
        )

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            timeout=self.timeout_seconds,
            headers={"User-Agent": DEFAULT_USER_AGENT},
            transport=self._transport,
        )

    async def discover_lead_traders(self, *, limit: int = 5) -> list[RawTraderSnapshot]:
        async with self._client() as client:
            resp = await client.get(
                f"{self.BASE_URL}/copytrading/public-lead-traders",
                params={"instType": "SWAP"},
            )
            resp.raise_for_status()
            payload = resp.json() or {}
            data = payload.get("data") or []
            ranks = (data[0] or {}).get("ranks") or [] if data else []

            snapshots: list[RawTraderSnapshot] = []
            for rank_row in ranks[:limit]:
                unique_code = str(rank_row.get("uniqueCode") or "").strip()
                if not _OKX_CODE_RE.match(unique_code):
                    continue
                stats_row: dict[str, Any] = {}
                prefs_rows: list[dict[str, Any]] = []
                hist_rows: list[dict[str, Any]] = []
                try:
                    sr = await client.get(
                        f"{self.BASE_URL}/copytrading/public-stats",
                        params={"instType": "SWAP", "uniqueCode": unique_code, "lastDays": "4"},
                    )
                    if sr.status_code == 200:
                        sdata = (sr.json() or {}).get("data") or []
                        if sdata and isinstance(sdata[0], dict):
                            stats_row = sdata[0]
                except Exception:
                    pass
                try:
                    pr = await client.get(
                        f"{self.BASE_URL}/copytrading/public-preference-currency",
                        params={"instType": "SWAP", "uniqueCode": unique_code},
                    )
                    if pr.status_code == 200:
                        prefs_rows = (pr.json() or {}).get("data") or []
                except Exception:
                    pass
                try:
                    hr = await client.get(
                        f"{self.BASE_URL}/copytrading/public-subpositions-history",
                        params={"instType": "SWAP", "uniqueCode": unique_code, "limit": "50"},
                    )
                    if hr.status_code == 200:
                        hist_rows = (hr.json() or {}).get("data") or []
                except Exception:
                    pass

                trader_id = f"okx:{unique_code}"
                txns: list[dict[str, Any]] = []
                max_lev = 0.0
                for h in hist_rows:
                    if not isinstance(h, dict):
                        continue
                    inst = str(h.get("instId") or "UNKNOWN").split("-")[0].upper()
                    open_px = _safe_float(h.get("openAvgPx"))
                    close_px = _safe_float(h.get("closeAvgPx"))
                    margin = _safe_float(h.get("margin"))
                    lev = _safe_float(h.get("lever"))
                    if lev and lev > max_lev:
                        max_lev = lev
                    notional = (margin * lev) if (margin and lev) else margin
                    pnl = _safe_float(h.get("pnl"))
                    open_ms = int(h.get("openTime") or 0)
                    close_ms = int(h.get("closeTime") or 0)
                    hold_h = ((close_ms - open_ms) / 3_600_000.0) if (open_ms > 0 and close_ms > open_ms) else None
                    pos_side = str(h.get("posSide") or "net").upper()
                    direction = "LONG" if pos_side == "LONG" else ("SHORT" if pos_side == "SHORT" else "UNKNOWN")
                    sub_id = str(h.get("subPosId") or f"{open_ms}-{close_ms}-{inst}")
                    tx_id = f"OKXTX-{hashlib.sha256(f'{trader_id}|{sub_id}'.encode('utf-8')).hexdigest()[:14].upper()}"
                    txns.append(
                        {
                            "tx_id": tx_id,
                            "trader_id": trader_id,
                            "provider": "okx",
                            "asset": inst,
                            "side": "CLOSE",
                            "direction": direction,
                            "entry_price": open_px,
                            "exit_price": close_px,
                            "size_usd": round(notional, 2) if notional is not None else None,
                            "leverage": round(lev, 2) if lev is not None else None,
                            "realized_pnl_usd": round(pnl, 4) if pnl is not None else None,
                            "fee_usd": None,
                            "holding_hours": round(hold_h, 3) if hold_h is not None else None,
                            "tx_timestamp": _ms_to_iso(close_ms or open_ms),
                            "tx_hash": sub_id,
                            "is_transfer_suspect": False,
                            "verified": True,
                            "raw": {"instId": h.get("instId"), "mgnMode": h.get("mgnMode"), "pnlRatio": h.get("pnlRatio")},
                        }
                    )

                pnl_ratios: list[tuple[int, float]] = []
                for pr_pt in rank_row.get("pnlRatios") or []:
                    ts = int(pr_pt.get("beginTs") or 0)
                    ratio = _safe_float(pr_pt.get("pnlRatio"))
                    if ts > 0 and ratio is not None:
                        pnl_ratios.append((ts, ratio))
                pnl_ratios.sort(key=lambda x: x[0])

                prefs = [
                    {
                        "asset": str(p.get("ccy") or "UNKNOWN").upper(),
                        "share_pct": round((_safe_float(p.get("ratio")) or 0.0) * 100.0, 2),
                    }
                    for p in prefs_rows[:6]
                    if isinstance(p, dict)
                ]

                aum = _safe_float(rank_row.get("aum"))
                invest_amt = _safe_float(stats_row.get("investAmt"))
                pnl_val = _safe_float(rank_row.get("pnl"))
                roi_raw = _safe_float(rank_row.get("pnlRatio"))
                win_ratio = _safe_float(stats_row.get("winRatio"))
                lead_days = int(float(rank_row.get("leadDays") or 0))

                verified = ["wallet_or_code", "realized_pnl_usd", "roi_pct", "active_days", "asset_preferences"]
                if txns:
                    verified.extend(["transactions", "avg_holding_hours", "observed_leverage"])
                if win_ratio is not None:
                    verified.append("win_rate")
                estimated = ["max_drawdown_pct", "return_consistency", "favorable_conditions"]
                unavailable = ["fee_usd_per_fill", "unrealized_pnl_usd"]

                snapshots.append(
                    RawTraderSnapshot(
                        trader_id=trader_id,
                        provider="okx",
                        wallet_or_code=unique_code,
                        display_name=str(rank_row.get("nickName") or f"OKX {unique_code[:8]}").strip()[:64],
                        entity_label="OKX Public Lead Trader",
                        account_value_usd=round(invest_amt or aum or 0.0, 2) if (invest_amt or aum) else None,
                        realized_pnl_usd=round(pnl_val, 2) if pnl_val is not None else None,
                        unrealized_pnl_usd=None,
                        total_pnl_usd=round(pnl_val, 2) if pnl_val is not None else None,
                        roi_pct=round(roi_raw * 100.0, 2) if roi_raw is not None else None,
                        reported_win_rate=win_ratio,
                        active_days=max(lead_days, 1 if txns else 0),
                        observed_leverage=round(max_lev, 2) if max_lev > 0 else None,
                        asset_preferences=prefs,
                        pnl_ratio_series=pnl_ratios,
                        transactions=txns,
                        verified_fields=verified,
                        estimated_fields=estimated,
                        unavailable_fields=unavailable,
                        raw_summary={
                            "source": "okx_public_copytrading_v5",
                            "aum_usd": aum,
                            "copy_traders": rank_row.get("copyTraderNum"),
                            "profit_days": stats_row.get("profitDays"),
                            "loss_days": stats_row.get("lossDays"),
                        },
                        provenance="LIVE",
                    )
                )
            return snapshots

    async def fetch_candles(
        self, inst_id: str = "BTC-USDT", *, bar: str = "4H", limit: int = 180
    ) -> list[MarketCandle]:
        clean_inst = inst_id.strip().upper()
        if not _SYMBOL_RE.match(clean_inst):
            raise ValueError(f"Invalid OKX instrument ID: '{inst_id}'")
        candles: list[MarketCandle] = []
        after: str | None = None
        remaining = max(10, min(int(limit), 300))
        async with self._client() as client:
            while remaining > 0:
                batch_lim = min(100, remaining)
                params: dict[str, Any] = {"instId": clean_inst, "bar": bar, "limit": str(batch_lim)}
                if after:
                    params["after"] = after
                resp = await client.get(f"{self.BASE_URL}/market/candles", params=params)
                resp.raise_for_status()
                rows = (resp.json() or {}).get("data") or []
                if not rows:
                    break
                for row in rows:
                    if not isinstance(row, list) or len(row) < 6:
                        continue
                    ts = int(row[0])
                    o = _safe_float(row[1])
                    h = _safe_float(row[2])
                    l_val = _safe_float(row[3])
                    c_val = _safe_float(row[4])
                    v = _safe_float(row[5]) or 0.0
                    if ts > 0 and o and h and l_val and c_val:
                        candles.append(
                            MarketCandle(
                                timestamp_ms=ts,
                                timestamp_iso=_ms_to_iso(ts),
                                open=o,
                                high=h,
                                low=l_val,
                                close=c_val,
                                volume=v,
                            )
                        )
                after = str(rows[-1][0])
                remaining -= len(rows)
                if len(rows) < batch_lim:
                    break
        # Deduplicate & sort chronologically ascending
        dedup = {c.timestamp_ms: c for c in candles}
        return [dedup[k] for k in sorted(dedup.keys())]


class DexScreenerSmartMoneyAdapter:
    """Public read-only DEX Screener adapter for multi-chain token volume, liquidity & activity anomalies."""

    BASE_URL = "https://api.dexscreener.com"

    def __init__(
        self,
        timeout_seconds: float = 8.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.timeout_seconds = timeout_seconds
        self._transport = transport

    def capability_status(self, *, status: str = "AVAILABLE", note: str = "") -> ProviderCapabilityStatus:
        return ProviderCapabilityStatus(
            provider="dexscreener",
            display_name="DEX Screener Market & Liquidity Intelligence",
            access_tier="PUBLIC_READ_ONLY",
            status=status,
            configured=True,
            capabilities=[
                "multi_chain_liquidity_and_volume",
                "volume_to_liquidity_anomalies",
                "buy_sell_transaction_imbalance",
                "emerging_token_boost_resolution",
            ],
            restrictions=note or "Public read-only market/pair data only; wallet-level PnL attribution is not exposed by DEX Screener.",
            subscription_note="No API key required for public DEX Screener market endpoints.",
            env_var_required=None,
        )

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            timeout=self.timeout_seconds,
            headers={"User-Agent": DEFAULT_USER_AGENT},
            transport=self._transport,
        )

    async def fetch_market_anomalies(self, *, queries: tuple[str, ...] = ("SOL", "ETH", "BTC"), limit: int = 8) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        seen_pairs: set[str] = set()
        async with self._client() as client:
            for q in queries:
                try:
                    resp = await client.get(f"{self.BASE_URL}/latest/dex/search", params={"q": q})
                    resp.raise_for_status()
                    pairs = (resp.json() or {}).get("pairs") or []
                except Exception:
                    continue
                for p in pairs[:10]:
                    if not isinstance(p, dict):
                        continue
                    pair_addr = str(p.get("pairAddress") or "").strip()
                    if not pair_addr or pair_addr in seen_pairs:
                        continue
                    liq_usd = _safe_float((p.get("liquidity") or {}).get("usd")) or 0.0
                    vol_1h = _safe_float((p.get("volume") or {}).get("h1")) or 0.0
                    vol_24h = _safe_float((p.get("volume") or {}).get("h24")) or 0.0
                    price_usd = _safe_float(p.get("priceUsd"))
                    if liq_usd < 100_000 or not price_usd or price_usd <= 0:
                        continue
                    seen_pairs.add(pair_addr)
                    txns_1h = (p.get("txns") or {}).get("h1") or {}
                    buys_1h = int(txns_1h.get("buys") or 0)
                    sells_1h = int(txns_1h.get("sells") or 0)
                    total_tx = buys_1h + sells_1h
                    buy_ratio = (buys_1h / total_tx) if total_tx > 0 else 0.5
                    price_chg_1h = _safe_float((p.get("priceChange") or {}).get("h1")) or 0.0
                    price_chg_24h = _safe_float((p.get("priceChange") or {}).get("h24")) or 0.0
                    vol_to_liq = (vol_24h / liq_usd) if liq_usd > 0 else 0.0
                    base_sym = str((p.get("baseToken") or {}).get("symbol") or q).upper()[:16]
                    results.append(
                        {
                            "pair_address": pair_addr,
                            "chain_id": str(p.get("chainId") or "unknown"),
                            "dex_id": str(p.get("dexId") or "unknown"),
                            "symbol": base_sym,
                            "price_usd": price_usd,
                            "liquidity_usd": round(liq_usd, 2),
                            "volume_1h_usd": round(vol_1h, 2),
                            "volume_24h_usd": round(vol_24h, 2),
                            "vol_to_liq_ratio": round(vol_to_liq, 3),
                            "buys_1h": buys_1h,
                            "sells_1h": sells_1h,
                            "buy_ratio_1h": round(buy_ratio, 3),
                            "price_change_1h_pct": round(price_chg_1h, 2),
                            "price_change_24h_pct": round(price_chg_24h, 2),
                            "provider": "dexscreener",
                            "fetched_at": utc_now_iso(),
                        }
                    )
        results.sort(key=lambda r: (r["vol_to_liq_ratio"], r["volume_24h_usd"]), reverse=True)
        return results[:limit]


class NansenSmartMoneyAdapter:
    """Authorized read-only Nansen adapter. Reports explicit HTTP 402/subscription status when unconfigured."""

    BASE_URL = "https://api.nansen.ai/api/v1"

    def __init__(
        self,
        api_key: str | None = None,
        timeout_seconds: float = 10.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.api_key = (api_key if api_key is not None else os.environ.get("NANSEN_API_KEY", "")).strip()
        self.timeout_seconds = timeout_seconds
        self._transport = transport

    @property
    def configured(self) -> bool:
        return len(self.api_key) >= 12

    def capability_status(self, *, status_override: str | None = None, note: str = "") -> ProviderCapabilityStatus:
        if not self.configured:
            return ProviderCapabilityStatus(
                provider="nansen",
                display_name="Nansen Smart Money Labels",
                access_tier="SUBSCRIPTION_REQUIRED",
                status=status_override or "SUBSCRIPTION_REQUIRED",
                configured=False,
                capabilities=["smart_money_wallet_labels", "entity_netflows", "token_smart_money_holdings"],
                restrictions=note or "Nansen API returns HTTP 402 Payment Required without an authorized paid API key.",
                subscription_note="Configure server-side NANSEN_API_KEY (Nansen API paid tier) to enable labeled Smart Money wallet queries.",
                env_var_required="NANSEN_API_KEY",
            )
        return ProviderCapabilityStatus(
            provider="nansen",
            display_name="Nansen Smart Money Labels",
            access_tier="SUBSCRIPTION_REQUIRED",
            status=status_override or "AVAILABLE",
            configured=True,
            capabilities=["smart_money_wallet_labels", "entity_netflows", "token_smart_money_holdings"],
            restrictions=note or "Authorized read-only server-side API access active.",
            subscription_note="NANSEN_API_KEY configured server-side.",
            env_var_required="NANSEN_API_KEY",
        )

    async def lookup_address_label(self, eth_address: str) -> dict[str, Any]:
        addr = eth_address.strip()
        if not _ETH_ADDR_RE.match(addr):
            return {"available": False, "status": "INVALID_ADDRESS", "provider": "nansen"}
        if not self.configured:
            return {
                "available": False,
                "status": "SUBSCRIPTION_REQUIRED",
                "provider": "nansen",
                "reason": "NANSEN_API_KEY not configured (Nansen API requires a paid subscription; unauthenticated calls return HTTP 402).",
            }
        async with httpx.AsyncClient(
            timeout=self.timeout_seconds,
            headers={"User-Agent": DEFAULT_USER_AGENT, "apiKey": self.api_key},
            transport=self._transport,
        ) as client:
            resp = await client.post(
                f"{self.BASE_URL}/profiler/address/current-balance",
                json={"address": addr, "chain": "ethereum"},
            )
            if resp.status_code == 402:
                return {
                    "available": False,
                    "status": "SUBSCRIPTION_REQUIRED",
                    "provider": "nansen",
                    "reason": "Nansen returned HTTP 402 Payment Required for configured key.",
                }
            if resp.status_code in (401, 403):
                return {
                    "available": False,
                    "status": "API_KEY_INVALID",
                    "provider": "nansen",
                    "reason": f"Nansen rejected API credentials (HTTP {resp.status_code}).",
                }
            resp.raise_for_status()
            return {"available": True, "status": "AVAILABLE", "provider": "nansen", "data": resp.json()}


class ArkhamSmartMoneyAdapter:
    """Authorized read-only Arkham Intelligence adapter. Reports credential restrictions cleanly."""

    BASE_URL = "https://api.arkhamintelligence.com"

    def __init__(
        self,
        api_key: str | None = None,
        timeout_seconds: float = 10.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.api_key = (api_key if api_key is not None else os.environ.get("ARKHAM_API_KEY", "")).strip()
        self.timeout_seconds = timeout_seconds
        self._transport = transport

    @property
    def configured(self) -> bool:
        return len(self.api_key) >= 12

    def capability_status(self, *, status_override: str | None = None, note: str = "") -> ProviderCapabilityStatus:
        if not self.configured:
            return ProviderCapabilityStatus(
                provider="arkham",
                display_name="Arkham Intelligence Entity Tracking",
                access_tier="API_KEY_REQUIRED",
                status=status_override or "API_KEY_REQUIRED",
                configured=False,
                capabilities=["wallet_entity_attribution", "exchange_flow_tagging", "counterparty_clusters"],
                restrictions=note or "Arkham Intelligence API blocks/redirects unauthenticated requests and requires an authorized API-Key header.",
                subscription_note="Configure server-side ARKHAM_API_KEY (Arkham API access tier) to enable entity attribution.",
                env_var_required="ARKHAM_API_KEY",
            )
        return ProviderCapabilityStatus(
            provider="arkham",
            display_name="Arkham Intelligence Entity Tracking",
            access_tier="API_KEY_REQUIRED",
            status=status_override or "AVAILABLE",
            configured=True,
            capabilities=["wallet_entity_attribution", "exchange_flow_tagging", "counterparty_clusters"],
            restrictions=note or "Authorized read-only server-side API access active.",
            subscription_note="ARKHAM_API_KEY configured server-side.",
            env_var_required="ARKHAM_API_KEY",
        )

    async def lookup_address_entity(self, eth_address: str) -> dict[str, Any]:
        addr = eth_address.strip()
        if not _ETH_ADDR_RE.match(addr):
            return {"available": False, "status": "INVALID_ADDRESS", "provider": "arkham"}
        if not self.configured:
            return {
                "available": False,
                "status": "API_KEY_REQUIRED",
                "provider": "arkham",
                "reason": "ARKHAM_API_KEY not configured; Arkham entity intelligence requires an authorized API key.",
            }
        async with httpx.AsyncClient(
            timeout=self.timeout_seconds,
            headers={"User-Agent": DEFAULT_USER_AGENT, "API-Key": self.api_key},
            transport=self._transport,
        ) as client:
            resp = await client.get(f"{self.BASE_URL}/intelligence/address/{addr}")
            if resp.status_code in (401, 403, 307):
                return {
                    "available": False,
                    "status": "API_KEY_REQUIRED",
                    "provider": "arkham",
                    "reason": f"Arkham rejected or redirected request (HTTP {resp.status_code}).",
                }
            resp.raise_for_status()
            data = resp.json() or {}
            entity = (data.get("arkhamEntity") or {}).get("name") or (data.get("arkhamLabel") or {}).get("name")
            return {
                "available": True,
                "status": "AVAILABLE",
                "provider": "arkham",
                "entity_label": entity,
                "data": data,
            }


class SmartMoneyProviderHub:
    """Unified read-only facade over all 5 Smart Money intelligence providers."""

    def __init__(
        self,
        *,
        hyperliquid: HyperliquidSmartMoneyAdapter | None = None,
        okx: OkxSmartMoneyAdapter | None = None,
        dexscreener: DexScreenerSmartMoneyAdapter | None = None,
        nansen: NansenSmartMoneyAdapter | None = None,
        arkham: ArkhamSmartMoneyAdapter | None = None,
    ) -> None:
        self.hyperliquid = hyperliquid or HyperliquidSmartMoneyAdapter()
        self.okx = okx or OkxSmartMoneyAdapter()
        self.dexscreener = dexscreener or DexScreenerSmartMoneyAdapter()
        self.nansen = nansen or NansenSmartMoneyAdapter()
        self.arkham = arkham or ArkhamSmartMoneyAdapter()

    def get_provider_statuses(self) -> list[dict[str, Any]]:
        return [
            self.hyperliquid.capability_status().to_dict(),
            self.okx.capability_status().to_dict(),
            self.dexscreener.capability_status().to_dict(),
            self.nansen.capability_status().to_dict(),
            self.arkham.capability_status().to_dict(),
        ]

    async def fetch_market_candles(
        self, asset: str = "BTC", *, bar: str = "4H", limit: int = 180
    ) -> tuple[list[MarketCandle], str]:
        """Fetch real historical OHLCV candles from OKX (primary) with Hyperliquid fallback."""
        sym = asset.strip().upper().replace("-USDT", "")
        inst_id = f"{sym}-USDT"
        try:
            candles = await self.okx.fetch_candles(inst_id=inst_id, bar=bar, limit=limit)
            if len(candles) >= 30:
                return candles, "okx_public_candles"
        except Exception:
            pass
        try:
            hl_interval = bar.lower()
            candles = await self.hyperliquid.fetch_candles(
                coin=sym, interval=hl_interval, lookback_days=max(30, int(limit / 6) + 5)
            )
            if len(candles) >= 20:
                return candles, "hyperliquid_public_candles"
        except Exception:
            pass
        return [], "unavailable"
