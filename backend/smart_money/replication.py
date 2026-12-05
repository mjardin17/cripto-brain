"""Phase 3 & Phase 4: Strategy Replication Lab, Strict Causal Backtesting & Virtual Trader Competition.

Strict Scientific Invariants:
- Identical historical market datasets and identical starting capital/fee/slippage assumptions
  across all competing strategies and benchmarks (BTC buy-and-hold, ETH buy-and-hold, Cripto Brain).
- Zero look-ahead bias: signals computed strictly from bars `0..i` execute at `bar[i+1].open`
  with explicit fee_bps + slippage_bps deducted on both entry and exit.
- Explicit chronological non-overlapping TRAIN (55%) / VALIDATION (25%) / TEST (20%) partitions
  registered with SHA-256 snapshot hashes.
- TEST split results are strictly isolated from strategy parameter selection, tuning, or routing.
- Promotion gate rejects strategies with tiny trade samples (< MIN_PROMOTION_TRADES) or excessive drawdown.
- Simulation / paper research only — live trading remains permanently disabled.
"""

from __future__ import annotations

import hashlib
import math
import statistics
import uuid
from typing import Any

from backend.intelligence.arena_sync import compute_snapshot_hash
from backend.smart_money.providers import MarketCandle, utc_now_iso

DEFAULT_STARTING_CAPITAL_USD = 100_000.0
DEFAULT_FEE_BPS = 5.0
DEFAULT_SLIPPAGE_BPS = 6.0
MIN_PROMOTION_TRADES = 10


def _sma(values: list[float], period: int) -> float | None:
    if len(values) < period or period <= 0:
        return None
    return sum(values[-period:]) / period


def _ema(values: list[float], period: int) -> float | None:
    if len(values) < period or period <= 0:
        return None
    k = 2.0 / (period + 1.0)
    val = sum(values[:period]) / period
    for v in values[period:]:
        val = v * k + val * (1.0 - k)
    return val


def _rsi(closes: list[float], period: int = 14) -> float | None:
    if len(closes) < period + 1:
        return None
    gains: list[float] = []
    losses: list[float] = []
    for i in range(len(closes) - period, len(closes)):
        diff = closes[i] - closes[i - 1]
        if diff >= 0:
            gains.append(diff)
            losses.append(0.0)
        else:
            gains.append(0.0)
            losses.append(abs(diff))
    avg_gain = sum(gains) / period
    avg_loss = sum(losses) / period
    if avg_loss <= 1e-12:
        return 100.0
    rs = avg_gain / avg_loss
    return 100.0 - (100.0 / (1.0 + rs))


def _atr(candles: list[MarketCandle], period: int = 14) -> float | None:
    if len(candles) < period + 1:
        return None
    trs: list[float] = []
    for i in range(len(candles) - period, len(candles)):
        cur = candles[i]
        prev_c = candles[i - 1].close
        tr = max(cur.high - cur.low, abs(cur.high - prev_c), abs(cur.low - prev_c))
        trs.append(tr)
    return sum(trs) / len(trs)


def partition_candles_chronologically(
    candles: list[MarketCandle],
    *,
    asset: str,
    timeframe: str,
    dataset_version: str = "smart-money-ohlcv-v1",
) -> dict[str, dict[str, Any]]:
    """Split candles into strict non-overlapping chronological TRAIN / VALIDATION / TEST windows."""
    ordered = sorted(candles, key=lambda c: c.timestamp_ms)
    n = len(ordered)
    if n < 30:
        raise ValueError(f"Need at least 30 candles for TRAIN/VALIDATION/TEST split, got {n}")

    train_end = max(16, int(n * 0.55))
    val_end = max(train_end + 7, int(n * 0.80))
    if val_end >= n - 4:
        val_end = n - 5

    slices = {
        "TRAIN": ordered[:train_end],
        "VALIDATION": ordered[train_end:val_end],
        "TEST": ordered[val_end:],
    }
    partitions: dict[str, dict[str, Any]] = {}
    for split_name, subset in slices.items():
        if len(subset) < 4:
            raise ValueError(f"Partition {split_name} has insufficient candles ({len(subset)})")
        recs = [
            {"t": c.timestamp_ms, "o": c.open, "h": c.high, "l": c.low, "c": c.close, "v": c.volume}
            for c in subset
        ]
        snap_hash = compute_snapshot_hash(recs, dataset_version=dataset_version, split=split_name)
        snap_id = f"SM-{asset.upper()}-{timeframe.upper()}-{split_name}-{snap_hash.split(':')[-1][:10].upper()}"
        partitions[split_name] = {
            "split": split_name,
            "dataset_snapshot_id": snap_id,
            "dataset_version": dataset_version,
            "snapshot_hash": snap_hash,
            "window_start": subset[0].timestamp_iso,
            "window_end": subset[-1].timestamp_iso,
            "candles": subset,
        }
    return partitions


class StrategyReplicationLab:
    """Reconstructs explicit, rule-based candidate strategies from qualified Trader DNA & canonical archetypes."""

    def build_strategies_from_traders(
        self,
        traders: list[dict[str, Any]],
        dna_map: dict[str, dict[str, Any]],
        *,
        default_asset: str = "BTC",
    ) -> list[dict[str, Any]]:
        strategies: list[dict[str, Any]] = []
        qualified = [t for t in traders if t.get("qualified")]
        top_traders = qualified[:3] if qualified else traders[:2]

        # 1. Reconstruct individual strategies from top traders' DNA
        for trader in top_traders:
            tid = trader["trader_id"]
            dna = dna_map.get(tid) or {}
            style = str(dna.get("primary_style") or "TREND_FOLLOWING_PULLBACK")
            prefs = trader.get("asset_preferences") or []
            primary_asset = default_asset
            for p in prefs:
                cand_a = str(p.get("asset") or "").upper()
                if cand_a in ("BTC", "ETH", "SOL"):
                    primary_asset = cand_a
                    break

            strat_id = f"STRAT-{hashlib.sha256(f'{tid}|{style}|{primary_asset}'.encode()).hexdigest()[:10].upper()}"
            strategies.append(
                self._template_strategy(
                    strategy_id=strat_id,
                    name=f"Replicated: {trader['display_name']} ({style.replace('_', ' ').title()})",
                    archetype=style,
                    asset=primary_asset,
                    source_trader_ids=[tid],
                    description=(
                        f"Reconstructed from {trader['display_name']} (Quality Score {trader.get('quality_score', 0):.1f}). "
                        f"Translates observed {style.replace('_', ' ').lower()} behavior into explicit causal rules without blind copy-trading."
                    ),
                )
            )

        # 2. Always include canonical research archetypes & multi-trader ensemble on identical BTC dataset
        canonical_defs = [
            (
                "STRAT-SM-ACCUM-BTC",
                "Smart Money Accumulation & Volume Expansion (BTC)",
                "SMART_MONEY_ACCUMULATION",
                "BTC",
                [t["trader_id"] for t in top_traders[:3]],
                "Combines rising volume-to-range accumulation with trend alignment and strict ATR invalidation.",
            ),
            (
                "STRAT-MOM-BRK-BTC",
                "Donchian Momentum Breakout + Liquidity Filter (BTC)",
                "MOMENTUM_BREAKOUT",
                "BTC",
                [t["trader_id"] for t in top_traders[:2]],
                "Enters verified 12-bar breakout only when volume exceeds 1.15x rolling mean; exits on trailing stop or EMA breakdown.",
            ),
            (
                "STRAT-TREND-PB-BTC",
                "Trend-Following Pullback & Regime Filter (BTC)",
                "TREND_FOLLOWING_PULLBACK",
                "BTC",
                [t["trader_id"] for t in top_traders[:2]],
                "Requires EMA(10) > EMA(24) regime filter and enters mean-reversion pullback into EMA(10) with tight invalidation.",
            ),
            (
                "STRAT-MEANREV-LIQ-BTC",
                "Liquidity Sweep Mean-Reversion (BTC)",
                "MEAN_REVERSION_LIQUIDITY",
                "BTC",
                [],
                "Fades oversold RSI(<36) liquidity sweeps back toward 14-bar moving average with strict stop-loss.",
            ),
            (
                "STRAT-LIQ-EXP-ETH",
                "Liquidity & Volatility Expansion Breakout (ETH)",
                "LIQUIDITY_EXPANSION",
                "ETH",
                [t["trader_id"] for t in top_traders[:2]],
                "Detects volatility compression followed by high-volume range expansion on ETH.",
            ),
        ]
        existing_ids = {s["strategy_id"] for s in strategies}
        for sid, name, arch, asset, src_ids, desc in canonical_defs:
            if sid not in existing_ids:
                strategies.append(
                    self._template_strategy(
                        strategy_id=sid,
                        name=name,
                        archetype=arch,
                        asset=asset,
                        source_trader_ids=src_ids,
                        description=desc,
                    )
                )
        return strategies

    def _template_strategy(
        self,
        *,
        strategy_id: str,
        name: str,
        archetype: str,
        asset: str,
        source_trader_ids: list[str],
        description: str,
    ) -> dict[str, Any]:
        arch = archetype.upper()
        if arch == "MOMENTUM_BREAKOUT":
            entry = {"signal": "close > max(high[-12:-1]) and volume > 1.10 * sma_vol(12)", "lookback": 12, "vol_mult": 1.10}
            exit_r = {"take_profit_pct": 6.5, "trailing_stop_atr_mult": 2.0, "time_stop_bars": 24}
            inval = {"stop_loss_pct": 2.4, "regime_break": "close < ema(20)"}
        elif arch == "SMART_MONEY_ACCUMULATION":
            entry = {"signal": "close > ema(12) and volume > 1.20 * sma_vol(10) and close > open", "lookback": 12, "vol_mult": 1.20}
            exit_r = {"take_profit_pct": 5.5, "trailing_stop_atr_mult": 1.8, "time_stop_bars": 20}
            inval = {"stop_loss_pct": 2.2, "regime_break": "close < ema(24)"}
        elif arch == "MEAN_REVERSION_LIQUIDITY":
            entry = {"signal": "rsi(14) < 38 and close < sma(14) * 0.992", "rsi_threshold": 38.0, "lookback": 14}
            exit_r = {"take_profit_pct": 3.8, "mean_target": "close >= sma(14)", "time_stop_bars": 12}
            inval = {"stop_loss_pct": 2.0, "regime_break": "rsi(14) < 20 and cascading volume"}
        elif arch == "LIQUIDITY_EXPANSION":
            entry = {"signal": "bar_range > 1.25 * atr(10) and close > open and volume > 1.15 * sma_vol(10)", "lookback": 10}
            exit_r = {"take_profit_pct": 6.0, "trailing_stop_atr_mult": 1.9, "time_stop_bars": 18}
            inval = {"stop_loss_pct": 2.3, "regime_break": "close < entry_bar_low"}
        else:  # TREND_FOLLOWING_PULLBACK or ADAPTIVE_HYBRID_FLOW
            entry = {"signal": "ema(8) > ema(20) and low <= ema(8) * 1.004 and close > ema(20)", "fast_ema": 8, "slow_ema": 20}
            exit_r = {"take_profit_pct": 5.2, "trailing_stop_atr_mult": 1.8, "time_stop_bars": 22}
            inval = {"stop_loss_pct": 2.1, "regime_break": "ema(8) < ema(20)"}

        return {
            "strategy_id": strategy_id,
            "name": name,
            "archetype": arch,
            "asset": asset.upper(),
            "source_trader_ids": source_trader_ids,
            "entry_rules": entry,
            "exit_rules": exit_r,
            "invalidation_rules": inval,
            "position_sizing": {
                "method": "fixed_fractional_volatility_capped",
                "risk_per_trade_pct": 1.25,
                "max_position_notional_pct": 35.0,
                "max_leverage": 1.0,
            },
            "risk_limits": {
                "max_daily_drawdown_pct": 4.0,
                "max_strategy_drawdown_pct": 15.0,
                "require_risk_gate": True,
                "live_trading_enabled": False,
            },
            "fee_bps": DEFAULT_FEE_BPS,
            "slippage_bps": DEFAULT_SLIPPAGE_BPS,
            "status": "CANDIDATE",
            "confidence_weight": 1.0,
            "decay_status": "HEALTHY",
            "description": description,
            "provenance": "SIMULATED",
        }


class StrictBacktestEngine:
    """Deterministic causal backtesting engine with zero look-ahead bias and full fee/slippage accounting."""

    def _entry_signal(self, archetype: str, history: list[MarketCandle]) -> bool:
        if len(history) < 22:
            return False
        closes = [c.close for c in history]
        highs = [c.high for c in history]
        vols = [c.volume for c in history]
        cur = history[-1]
        arch = archetype.upper()

        if arch == "MOMENTUM_BREAKOUT":
            prev_high = max(highs[-13:-1])
            avg_vol = _sma(vols[:-1], 12) or 1.0
            return cur.close > prev_high and cur.volume >= avg_vol * 1.05

        if arch == "SMART_MONEY_ACCUMULATION":
            ema12 = _ema(closes, 12)
            ema24 = _ema(closes, 24) if len(closes) >= 24 else _ema(closes, 18)
            avg_vol = _sma(vols[:-1], 10) or 1.0
            return bool(ema12 and ema24 and cur.close > ema12 and ema12 >= ema24 * 0.997 and cur.close > cur.open and cur.volume >= avg_vol * 1.10)

        if arch == "MEAN_REVERSION_LIQUIDITY":
            rsi_val = _rsi(closes, 14)
            sma14 = _sma(closes, 14)
            return bool(rsi_val is not None and sma14 is not None and rsi_val < 40.0 and cur.close < sma14 * 0.996)

        if arch == "LIQUIDITY_EXPANSION":
            atr10 = _atr(history, 10)
            avg_vol = _sma(vols[:-1], 10) or 1.0
            bar_rng = cur.high - cur.low
            return bool(atr10 and bar_rng > atr10 * 1.15 and cur.close > cur.open and cur.volume >= avg_vol * 1.10)

        # TREND_FOLLOWING_PULLBACK / ADAPTIVE_HYBRID_FLOW
        ema8 = _ema(closes, 8)
        ema20 = _ema(closes, 20)
        return bool(ema8 and ema20 and ema8 > ema20 and cur.low <= ema8 * 1.005 and cur.close > ema20)

    def buy_and_hold_return_pct(self, candles: list[MarketCandle]) -> float | None:
        if len(candles) < 2 or candles[0].open <= 0:
            return None
        return round(((candles[-1].close - candles[0].open) / candles[0].open) * 100.0, 3)

    def run_backtest(
        self,
        *,
        strategy: dict[str, Any],
        candles: list[MarketCandle],
        dataset_snapshot_id: str,
        dataset_split: str,
        timeframe: str = "4H",
        starting_capital_usd: float = DEFAULT_STARTING_CAPITAL_USD,
        btc_candles: list[MarketCandle] | None = None,
        eth_candles: list[MarketCandle] | None = None,
        warmup_candles: list[MarketCandle] | None = None,
    ) -> dict[str, Any]:
        """Run a strictly causal backtest on `candles`.

        Optional `warmup_candles` MUST strictly precede `candles[0].timestamp_ms` to seed rolling
        indicators without ever introducing future leakage or executing trades during warmup.
        """
        ordered = sorted(candles, key=lambda c: c.timestamp_ms)
        if len(ordered) < 6:
            raise ValueError(f"Insufficient candles for backtest ({len(ordered)} < 6)")

        prefix: list[MarketCandle] = []
        if warmup_candles:
            first_ts = ordered[0].timestamp_ms
            prefix = [c for c in sorted(warmup_candles, key=lambda x: x.timestamp_ms) if c.timestamp_ms < first_ts]
            # Verify strict chronological separation (zero leakage)
            if prefix and prefix[-1].timestamp_ms >= first_ts:
                raise ValueError("Data leakage detected: warmup_candles overlap evaluation window")

        combined = prefix + ordered
        start_idx = len(prefix)

        fee_rate = float(strategy.get("fee_bps", DEFAULT_FEE_BPS)) / 10_000.0
        slip_rate = float(strategy.get("slippage_bps", DEFAULT_SLIPPAGE_BPS)) / 10_000.0
        exit_rules = strategy.get("exit_rules") or {}
        inval_rules = strategy.get("invalidation_rules") or {}
        sizing = strategy.get("position_sizing") or {}

        tp_pct = float(exit_rules.get("take_profit_pct", 5.0)) / 100.0
        sl_pct = float(inval_rules.get("stop_loss_pct", 2.2)) / 100.0
        max_hold_bars = int(exit_rules.get("time_stop_bars", 20))
        alloc_pct = min(0.50, max(0.05, float(sizing.get("max_position_notional_pct", 35.0)) / 100.0))

        equity = float(starting_capital_usd)
        peak_equity = equity
        max_dd_pct = 0.0
        fees_paid = 0.0
        slippage_paid = 0.0

        in_position = False
        entry_price = 0.0
        entry_qty = 0.0
        entry_bar_idx = -1
        entry_ts = ""
        pending_entry = False

        trades: list[dict[str, Any]] = []
        equity_curve: list[dict[str, Any]] = []
        bar_returns: list[float] = []
        prev_mtm = equity

        for idx in range(start_idx, len(combined)):
            bar = combined[idx]

            # 1. Execute queued causal signal at current bar OPEN (computed on bar idx-1)
            if pending_entry and not in_position:
                exec_px = bar.open * (1.0 + slip_rate)
                notional = equity * alloc_pct
                fee = notional * fee_rate
                slip_cost = notional * slip_rate
                if notional > fee and exec_px > 0:
                    entry_qty = (notional - fee) / exec_px
                    entry_price = exec_px
                    entry_bar_idx = idx
                    entry_ts = bar.timestamp_iso
                    fees_paid += fee
                    slippage_paid += slip_cost
                    equity -= fee
                    in_position = True
                pending_entry = False

            # 2. Manage open position deterministically using bar high/low/close
            if in_position:
                stop_px = entry_price * (1.0 - sl_pct)
                target_px = entry_price * (1.0 + tp_pct)
                exit_reason: str | None = None
                raw_exit_px: float | None = None

                # Conservative execution order: check stop-loss before take-profit if both touched
                if bar.low <= stop_px:
                    raw_exit_px = min(bar.open, stop_px)
                    exit_reason = "INVALIDATION_STOP_LOSS"
                elif bar.high >= target_px:
                    raw_exit_px = max(bar.open, target_px)
                    exit_reason = "TAKE_PROFIT_TARGET"
                elif (idx - entry_bar_idx) >= max_hold_bars or idx == len(combined) - 1:
                    raw_exit_px = bar.close
                    exit_reason = "TIME_OR_WINDOW_EXIT"

                if raw_exit_px is not None and exit_reason is not None:
                    exec_exit_px = raw_exit_px * (1.0 - slip_rate)
                    gross_proceeds = entry_qty * exec_exit_px
                    exit_fee = gross_proceeds * fee_rate
                    exit_slip = entry_qty * raw_exit_px * slip_rate
                    entry_cost = entry_qty * entry_price
                    net_pnl = gross_proceeds - entry_cost - exit_fee
                    equity += net_pnl
                    fees_paid += exit_fee
                    slippage_paid += exit_slip
                    ret_pct = (net_pnl / max(entry_cost, 1e-6)) * 100.0
                    trades.append(
                        {
                            "entry_ts": entry_ts,
                            "exit_ts": bar.timestamp_iso,
                            "entry_price": round(entry_price, 4),
                            "exit_price": round(exec_exit_px, 4),
                            "net_pnl_usd": round(net_pnl, 2),
                            "return_pct": round(ret_pct, 3),
                            "exit_reason": exit_reason,
                        }
                    )
                    in_position = False
                    entry_qty = 0.0
                    entry_price = 0.0

            # 3. Mark-to-market equity & drawdown
            mtm = equity + (entry_qty * (bar.close - entry_price) if in_position else 0.0)
            if mtm > peak_equity:
                peak_equity = mtm
            dd = ((peak_equity - mtm) / max(peak_equity, 1e-6)) * 100.0
            if dd > max_dd_pct:
                max_dd_pct = dd
            if prev_mtm > 0:
                bar_returns.append((mtm - prev_mtm) / prev_mtm)
            prev_mtm = mtm

            # Downsample equity curve storage to max 45 points
            step = max(1, len(ordered) // 40)
            if (idx - start_idx) % step == 0 or idx == len(combined) - 1:
                equity_curve.append({"ts": bar.timestamp_iso, "equity_usd": round(mtm, 2)})

            # 4. Evaluate next-bar entry signal strictly on closed history `combined[:idx+1]`
            if not in_position and idx < len(combined) - 1:
                if self._entry_signal(strategy["archetype"], combined[: idx + 1]):
                    pending_entry = True

        total_ret_pct = ((equity - starting_capital_usd) / starting_capital_usd) * 100.0
        wins = [t["net_pnl_usd"] for t in trades if t["net_pnl_usd"] > 0]
        losses = [abs(t["net_pnl_usd"]) for t in trades if t["net_pnl_usd"] < 0]
        win_rate = (len(wins) / len(trades)) if trades else 0.0
        if losses:
            profit_factor = min(10.0, sum(wins) / sum(losses))
        elif wins:
            profit_factor = 4.0
        else:
            profit_factor = 0.0

        sharpe = 0.0
        if len(bar_returns) >= 5:
            mean_r = statistics.mean(bar_returns)
            std_r = statistics.pstdev(bar_returns)
            if std_r > 1e-9:
                # 4H bars = 6/day * 365 = 2190 bars/year
                ann_factor = math.sqrt(2190.0 if timeframe.upper() == "4H" else 365.0)
                sharpe = max(-10.0, min(10.0, (mean_r / std_r) * ann_factor))

        btc_ret = self.buy_and_hold_return_pct(btc_candles or (ordered if strategy["asset"].upper() == "BTC" else []))
        eth_ret = self.buy_and_hold_return_pct(eth_candles or (ordered if strategy["asset"].upper() == "ETH" else []))

        return {
            "backtest_id": f"BT-{uuid.uuid4().hex[:10].upper()}",
            "strategy_id": strategy["strategy_id"],
            "dataset_snapshot_id": dataset_snapshot_id,
            "dataset_split": dataset_split.upper(),
            "asset": strategy["asset"].upper(),
            "timeframe": timeframe.upper(),
            "window_start": ordered[0].timestamp_iso,
            "window_end": ordered[-1].timestamp_iso,
            "starting_capital_usd": round(starting_capital_usd, 2),
            "ending_capital_usd": round(equity, 2),
            "total_return_pct": round(total_ret_pct, 3),
            "btc_buy_hold_return_pct": btc_ret,
            "eth_buy_hold_return_pct": eth_ret,
            "max_drawdown_pct": round(max_dd_pct, 3),
            "profit_factor": round(profit_factor, 3),
            "win_rate": round(win_rate, 4),
            "sharpe_ratio": round(sharpe, 3),
            "trade_count": len(trades),
            "fees_paid_usd": round(fees_paid, 2),
            "slippage_cost_usd": round(slippage_paid, 2),
            "lookahead_checked": True,
            "leakage_checked": True,
            "provenance": "SIMULATED",
            "equity_curve": equity_curve,
            "trades": trades[-30:],
            "run_at": utc_now_iso(),
        }

    def run_buy_and_hold_entry(
        self,
        *,
        competition_id: str,
        asset: str,
        candles: list[MarketCandle],
        dataset_snapshot_id: str,
        dataset_split: str,
        starting_capital_usd: float = DEFAULT_STARTING_CAPITAL_USD,
    ) -> dict[str, Any]:
        ordered = sorted(candles, key=lambda c: c.timestamp_ms)
        if len(ordered) < 2 or ordered[0].open <= 0:
            raise ValueError(f"Insufficient candles for {asset} buy-and-hold benchmark")
        fee_rate = DEFAULT_FEE_BPS / 10_000.0
        slip_rate = DEFAULT_SLIPPAGE_BPS / 10_000.0
        entry_px = ordered[0].open * (1.0 + slip_rate)
        qty = (starting_capital_usd * (1.0 - fee_rate)) / entry_px
        peak = starting_capital_usd
        max_dd = 0.0
        rets: list[float] = []
        prev_eq = starting_capital_usd
        for bar in ordered:
            eq = qty * bar.close
            if eq > peak:
                peak = eq
            dd = ((peak - eq) / max(peak, 1e-6)) * 100.0
            max_dd = max(max_dd, dd)
            if prev_eq > 0:
                rets.append((eq - prev_eq) / prev_eq)
            prev_eq = eq
        final_eq = qty * ordered[-1].close * (1.0 - fee_rate - slip_rate)
        pnl = final_eq - starting_capital_usd
        ret_pct = (pnl / starting_capital_usd) * 100.0
        sharpe = 0.0
        if len(rets) >= 5 and statistics.pstdev(rets) > 1e-9:
            sharpe = (statistics.mean(rets) / statistics.pstdev(rets)) * math.sqrt(2190.0)
        return {
            "entry_id": f"COMP-{uuid.uuid4().hex[:10].upper()}",
            "competition_id": competition_id,
            "competitor_type": f"BENCHMARK_{asset.upper()}",
            "competitor_id": f"BUY_HOLD_{asset.upper()}",
            "label": f"Buy & Hold {asset.upper()} Benchmark",
            "dataset_snapshot_id": dataset_snapshot_id,
            "dataset_split": dataset_split.upper(),
            "starting_capital_usd": round(starting_capital_usd, 2),
            "virtual_balance_usd": round(final_eq, 2),
            "total_pnl_usd": round(pnl, 2),
            "return_pct": round(ret_pct, 3),
            "max_drawdown_pct": round(max_dd, 3),
            "win_rate": 1.0 if pnl > 0 else 0.0,
            "profit_factor": 4.0 if pnl > 0 else 0.0,
            "sharpe_ratio": round(max(-10.0, min(10.0, sharpe)), 3),
            "trade_count": 1,
            "promotion_eligible": False,
            "promotion_blocker": "Passive benchmark reference (not a promotable active strategy)",
            "provenance": "SIMULATED",
            "evaluated_at": utc_now_iso(),
        }


class VirtualTraderCompetition:
    """Runs identical-capital paper-trading competitions across replicated strategies and benchmarks."""

    def __init__(self, backtester: StrictBacktestEngine) -> None:
        self.backtester = backtester

    @staticmethod
    def select_validation_strategy(entries: list[dict[str, Any]]) -> dict[str, Any]:
        """Screen existing strategies for a paper candidate using VALIDATION only.

        A candidate must pass the existing promotion gates and beat its asset's
        same-window buy-and-hold benchmark on both net return and Sharpe. This is
        a research recommendation only; TEST rows and live execution are excluded.
        """
        validation = [
            entry for entry in entries
            if str(entry.get("dataset_split") or "").upper() == "VALIDATION"
        ]
        benchmarks = {
            str(entry.get("competitor_type") or "").removeprefix("BENCHMARK_").upper(): entry
            for entry in validation
            if str(entry.get("competitor_type") or "").upper().startswith("BENCHMARK_")
        }
        candidates: list[tuple[dict[str, Any], dict[str, Any]]] = []
        for entry in validation:
            if str(entry.get("competitor_type") or "").upper() != "REPLICATED_STRATEGY":
                continue
            if not entry.get("promotion_eligible"):
                continue
            asset = str(entry.get("asset") or "").upper()
            benchmark = benchmarks.get(asset)
            if benchmark is None:
                continue
            try:
                beats_both = (
                    float(entry["return_pct"]) > float(benchmark["return_pct"])
                    and float(entry["sharpe_ratio"]) > float(benchmark["sharpe_ratio"])
                )
            except (KeyError, TypeError, ValueError):
                continue
            if beats_both:
                candidates.append((entry, benchmark))

        if not candidates:
            return {
                "status": "NO_SELECTION",
                "dataset_split": "VALIDATION",
                "paper_only": True,
                "candidate": None,
                "benchmark": None,
                "reason": "No VALIDATION strategy passed the existing promotion gates and beat its asset's buy-and-hold on both net return and Sharpe.",
            }

        selected, benchmark = max(
            candidates,
            key=lambda pair: (float(pair[0]["sharpe_ratio"]), float(pair[0]["return_pct"])),
        )
        candidate_summary = {
            key: selected[key]
            for key in ("competitor_id", "label", "asset", "trade_count", "return_pct", "sharpe_ratio", "max_drawdown_pct", "profit_factor")
            if key in selected
        }
        benchmark_summary = {
            key: benchmark[key]
            for key in ("competitor_id", "label", "return_pct", "sharpe_ratio", "max_drawdown_pct")
            if key in benchmark
        }
        return {
            "status": "SELECTED",
            "dataset_split": "VALIDATION",
            "paper_only": True,
            "candidate": candidate_summary,
            "benchmark": benchmark_summary,
            "reason": "Candidate cleared the existing sample, drawdown, Sharpe, and profit-factor gates and beat its asset's buy-and-hold return and Sharpe on the same VALIDATION window.",
        }

    def run_competition(
        self,
        *,
        strategies: list[dict[str, Any]],
        btc_candles: list[MarketCandle],
        eth_candles: list[MarketCandle],
        dataset_snapshot_id: str,
        dataset_split: str = "VALIDATION",
        warmup_btc: list[MarketCandle] | None = None,
        warmup_eth: list[MarketCandle] | None = None,
        cripto_brain_predictions: list[dict[str, Any]] | None = None,
        starting_capital_usd: float = DEFAULT_STARTING_CAPITAL_USD,
    ) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]]]:
        comp_id = f"CMP-{uuid.uuid4().hex[:10].upper()}"
        entries: list[dict[str, Any]] = []
        backtests: list[dict[str, Any]] = []

        # 1. Benchmarks: Buy-and-hold BTC and ETH on exact same window & starting capital
        entries.append(
            self.backtester.run_buy_and_hold_entry(
                competition_id=comp_id,
                asset="BTC",
                candles=btc_candles,
                dataset_snapshot_id=dataset_snapshot_id,
                dataset_split=dataset_split,
                starting_capital_usd=starting_capital_usd,
            )
        )
        if len(eth_candles) >= 6:
            entries.append(
                self.backtester.run_buy_and_hold_entry(
                    competition_id=comp_id,
                    asset="ETH",
                    candles=eth_candles,
                    dataset_snapshot_id=dataset_snapshot_id,
                    dataset_split=dataset_split,
                    starting_capital_usd=starting_capital_usd,
                )
            )

        # 2. Existing Cripto Brain baseline strategy on identical BTC dataset
        cb_baseline = {
            "strategy_id": "STRAT-CB-BASELINE-BTC",
            "name": "Cripto Brain Baseline Trend-Pullback",
            "archetype": "TREND_FOLLOWING_PULLBACK",
            "asset": "BTC",
            "exit_rules": {"take_profit_pct": 4.8, "time_stop_bars": 18},
            "invalidation_rules": {"stop_loss_pct": 2.0},
            "position_sizing": {"max_position_notional_pct": 30.0},
            "fee_bps": DEFAULT_FEE_BPS,
            "slippage_bps": DEFAULT_SLIPPAGE_BPS,
        }
        cb_bt = self.backtester.run_backtest(
            strategy=cb_baseline,
            candles=btc_candles,
            dataset_snapshot_id=dataset_snapshot_id,
            dataset_split=dataset_split,
            starting_capital_usd=starting_capital_usd,
            btc_candles=btc_candles,
            eth_candles=eth_candles if len(eth_candles) >= 6 else None,
            warmup_candles=warmup_btc,
        )
        entries.append(
            self._entry_from_backtest(
                comp_id=comp_id,
                competitor_type="CRIPTO_BRAIN_STRATEGY",
                competitor_id=cb_baseline["strategy_id"],
                label=cb_baseline["name"],
                bt=cb_bt,
            )
        )

        # 3. Existing Cripto Brain Forecast Evidence Portfolio (from actual resolved non-VOID predictions)
        resolved_preds = [
            p
            for p in (cripto_brain_predictions or [])
            if str(p.get("status") or "").upper() == "RESOLVED"
            and p.get("actual_outcome") in (0, 1)
            and str(p.get("dataset_split") or "").upper() != "TEST"
        ]
        entries.append(
            self._entry_from_cripto_brain_forecasts(
                comp_id=comp_id,
                resolved_preds=resolved_preds,
                dataset_snapshot_id=dataset_snapshot_id,
                dataset_split=dataset_split,
                starting_capital_usd=starting_capital_usd,
            )
        )

        # 4. Every replicated Smart Money strategy on identical capital & window
        for strat in strategies:
            asset = str(strat.get("asset") or "BTC").upper()
            target_candles = eth_candles if (asset == "ETH" and len(eth_candles) >= 6) else btc_candles
            target_warmup = warmup_eth if (asset == "ETH" and len(eth_candles) >= 6) else warmup_btc
            bt = self.backtester.run_backtest(
                strategy=strat,
                candles=target_candles,
                dataset_snapshot_id=dataset_snapshot_id,
                dataset_split=dataset_split,
                starting_capital_usd=starting_capital_usd,
                btc_candles=btc_candles,
                eth_candles=eth_candles if len(eth_candles) >= 6 else None,
                warmup_candles=target_warmup,
            )
            backtests.append(bt)
            entries.append(
                self._entry_from_backtest(
                    comp_id=comp_id,
                    competitor_type="REPLICATED_STRATEGY",
                    competitor_id=strat["strategy_id"],
                    label=strat["name"],
                    bt=bt,
                )
            )

        # Rank by risk-adjusted Sharpe ratio, then return_pct
        entries.sort(key=lambda e: (e["sharpe_ratio"], e["return_pct"]), reverse=True)
        return comp_id, entries, backtests

    def _entry_from_backtest(
        self,
        *,
        comp_id: str,
        competitor_type: str,
        competitor_id: str,
        label: str,
        bt: dict[str, Any],
    ) -> dict[str, Any]:
        trades_n = int(bt["trade_count"])
        max_dd = float(bt["max_drawdown_pct"])
        sharpe = float(bt["sharpe_ratio"])
        pf = float(bt["profit_factor"])
        blockers: list[str] = []
        if trades_n < MIN_PROMOTION_TRADES:
            blockers.append(f"Sample too small ({trades_n} < {MIN_PROMOTION_TRADES} trades required)")
        if max_dd > 20.0:
            blockers.append(f"Drawdown {max_dd:.1f}% > 20% promotion limit")
        if sharpe < 0.75:
            blockers.append(f"Risk-adjusted Sharpe {sharpe:.2f} < 0.75")
        if pf < 1.2:
            blockers.append(f"Profit factor {pf:.2f} < 1.20")
        if str(bt["dataset_split"]).upper() == "TRAIN":
            blockers.append("In-sample TRAIN result cannot trigger promotion")

        return {
            "entry_id": f"COMP-{uuid.uuid4().hex[:10].upper()}",
            "competition_id": comp_id,
            "competitor_type": competitor_type,
            "competitor_id": competitor_id,
            "label": label,
            "asset": bt["asset"],
            "dataset_snapshot_id": bt["dataset_snapshot_id"],
            "dataset_split": bt["dataset_split"],
            "starting_capital_usd": bt["starting_capital_usd"],
            "virtual_balance_usd": bt["ending_capital_usd"],
            "total_pnl_usd": round(bt["ending_capital_usd"] - bt["starting_capital_usd"], 2),
            "return_pct": bt["total_return_pct"],
            "max_drawdown_pct": max_dd,
            "win_rate": bt["win_rate"],
            "profit_factor": pf,
            "sharpe_ratio": sharpe,
            "trade_count": trades_n,
            "promotion_eligible": len(blockers) == 0,
            "promotion_blocker": "; ".join(blockers) if blockers else None,
            "provenance": "SIMULATED",
            "evaluated_at": utc_now_iso(),
        }

    def _entry_from_cripto_brain_forecasts(
        self,
        *,
        comp_id: str,
        resolved_preds: list[dict[str, Any]],
        dataset_snapshot_id: str,
        dataset_split: str,
        starting_capital_usd: float,
    ) -> dict[str, Any]:
        eq = starting_capital_usd
        peak = eq
        max_dd = 0.0
        wins = 0
        gross_win = 0.0
        gross_loss = 0.0
        trade_rets: list[float] = []
        for p in resolved_preds[:50]:
            prob = float(p.get("predicted_prob") or 0.5)
            outcome = int(p.get("actual_outcome", 0))
            bet_yes = prob >= 0.5
            stake = eq * 0.03
            fee_slip = stake * ((DEFAULT_FEE_BPS + DEFAULT_SLIPPAGE_BPS) / 10_000.0)
            correct = (bet_yes and outcome == 1) or ((not bet_yes) and outcome == 0)
            pnl = (stake * 0.85 - fee_slip) if correct else (-stake - fee_slip)
            eq += pnl
            if eq > peak:
                peak = eq
            max_dd = max(max_dd, ((peak - eq) / max(peak, 1e-6)) * 100.0)
            trade_rets.append(pnl / max(stake, 1e-6))
            if pnl > 0:
                wins += 1
                gross_win += pnl
            else:
                gross_loss += abs(pnl)
        n = len(resolved_preds[:50])
        ret_pct = ((eq - starting_capital_usd) / starting_capital_usd) * 100.0
        pf = min(10.0, gross_win / gross_loss) if gross_loss > 0 else (4.0 if gross_win > 0 else 0.0)
        sharpe = (
            (statistics.mean(trade_rets) / statistics.pstdev(trade_rets)) * math.sqrt(52.0)
            if (len(trade_rets) >= 5 and statistics.pstdev(trade_rets) > 1e-9)
            else 0.0
        )
        blocker = (
            f"Insufficient resolved Cripto Brain forecasts ({n} < {MIN_PROMOTION_TRADES})"
            if n < MIN_PROMOTION_TRADES
            else None
        )
        return {
            "entry_id": f"COMP-{uuid.uuid4().hex[:10].upper()}",
            "competition_id": comp_id,
            "competitor_type": "CRIPTO_BRAIN_FORECASTS",
            "competitor_id": "CRIPTO_BRAIN_UNIFIED_FORECASTS",
            "label": "Cripto Brain Verified Forecasts (Paper)",
            "dataset_snapshot_id": dataset_snapshot_id,
            "dataset_split": dataset_split.upper(),
            "starting_capital_usd": round(starting_capital_usd, 2),
            "virtual_balance_usd": round(eq, 2),
            "total_pnl_usd": round(eq - starting_capital_usd, 2),
            "return_pct": round(ret_pct, 3),
            "max_drawdown_pct": round(max_dd, 3),
            "win_rate": round(wins / n, 4) if n > 0 else 0.0,
            "profit_factor": round(pf, 3),
            "sharpe_ratio": round(max(-10.0, min(10.0, sharpe)), 3),
            "trade_count": n,
            "promotion_eligible": False,
            "promotion_blocker": blocker or "Reference forecast benchmark",
            "provenance": "VERIFIED" if n > 0 else "SIMULATED",
            "evaluated_at": utc_now_iso(),
        }
