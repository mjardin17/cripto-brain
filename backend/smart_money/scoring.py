"""Phase 2: Trader Performance Ranking (Trader Quality Score) & Trader DNA Profiler.

Key invariants:
- Never classifies an address as a qualified trader from one profitable trade.
- Ranks traders using risk-adjusted, fee/slippage-aware metrics benchmarked against BTC buy-and-hold.
- Explicitly flags suspicious performance, incomplete histories, possible wallet transfers,
  high leverage, and survivorship bias.
- Clearly separates verified fields from estimated or unavailable fields.
- Trader DNA explains HOW the trader operates and WHEN their strategy works — and explicitly
  warns against blind copy-trading.
"""

from __future__ import annotations

import math
import statistics
from typing import Any

from backend.smart_money.providers import RawTraderSnapshot, utc_now_iso

MIN_QUALIFIED_SAMPLE_SIZE = 10
MIN_QUALIFIED_ACTIVE_DAYS = 7
DEFAULT_ESTIMATED_FEE_SLIPPAGE_BPS = 10.0  # 5 bps fee + 5 bps slippage per side


def _compute_max_drawdown_from_equity(equity_curve: list[tuple[int, float]]) -> tuple[float | None, bool]:
    """Compute max drawdown % and detect abrupt transfer-like equity jumps (>85% single-step jump)."""
    if len(equity_curve) < 2:
        return None, False
    pts = sorted(equity_curve, key=lambda x: x[0])
    peak = max(pts[0][1], 1e-6)
    max_dd = 0.0
    transfer_suspect = False
    prev_val = pts[0][1]
    for _, val in pts[1:]:
        if prev_val > 100.0 and abs(val - prev_val) / prev_val > 0.85:
            transfer_suspect = True
        if val > peak:
            peak = val
        elif peak > 0:
            dd = ((peak - val) / peak) * 100.0
            if dd > max_dd:
                max_dd = dd
        prev_val = val
    return round(min(100.0, max_dd), 2), transfer_suspect


def _compute_max_drawdown_from_pnl_ratios(pnl_ratios: list[tuple[int, float]]) -> float | None:
    if len(pnl_ratios) < 2:
        return None
    pts = sorted(pnl_ratios, key=lambda x: x[0])
    peak = 1.0 + pts[0][1]
    max_dd = 0.0
    for _, ratio in pts[1:]:
        nav = max(0.05, 1.0 + ratio)
        if nav > peak:
            peak = nav
        else:
            dd = ((peak - nav) / peak) * 100.0
            if dd > max_dd:
                max_dd = dd
    return round(min(100.0, max_dd), 2)


class TraderQualityScorer:
    """Computes a risk-adjusted, anti-survivorship-bias Trader Quality Score (0–100)."""

    def evaluate(
        self,
        snap: RawTraderSnapshot,
        *,
        btc_benchmark_return_pct: float | None = None,
    ) -> dict[str, Any]:
        txns = snap.transactions or []
        closed_pnls: list[float] = []
        net_closed_pnls: list[float] = []
        sizes: list[float] = []
        holding_hours_list: list[float] = []
        leverages: list[float] = []

        for tx in txns:
            sz = tx.get("size_usd")
            if isinstance(sz, (int, float)) and sz > 0:
                sizes.append(float(sz))
            lev = tx.get("leverage")
            if isinstance(lev, (int, float)) and lev > 0:
                leverages.append(float(lev))
            hh = tx.get("holding_hours")
            if isinstance(hh, (int, float)) and hh >= 0:
                holding_hours_list.append(float(hh))
            pnl = tx.get("realized_pnl_usd")
            if isinstance(pnl, (int, float)) and pnl != 0:
                gross = float(pnl)
                fee = float(tx.get("fee_usd") or 0.0)
                est_slip = (float(sz or 0.0) * (DEFAULT_ESTIMATED_FEE_SLIPPAGE_BPS / 10_000.0)) if fee == 0 else (float(sz or 0.0) * (5.0 / 10_000.0))
                closed_pnls.append(gross)
                net_closed_pnls.append(gross - abs(fee) - est_slip)

        sample_size = len(closed_pnls) if closed_pnls else len(txns)
        verified_fields = list(dict.fromkeys(snap.verified_fields))
        estimated_fields = list(dict.fromkeys(snap.estimated_fields))
        unavailable_fields = list(dict.fromkeys(snap.unavailable_fields))

        # Win rate
        if closed_pnls:
            wins = sum(1 for p in net_closed_pnls if p > 0)
            win_rate = round(wins / len(net_closed_pnls), 4)
            if "win_rate" not in verified_fields:
                verified_fields.append("win_rate")
        elif snap.reported_win_rate is not None:
            win_rate = round(max(0.0, min(1.0, float(snap.reported_win_rate))), 4)
        else:
            win_rate = None
            if "win_rate" not in unavailable_fields:
                unavailable_fields.append("win_rate")

        # Profit factor (fee & slippage adjusted)
        profit_factor: float | None = None
        if net_closed_pnls:
            gross_win = sum(p for p in net_closed_pnls if p > 0)
            gross_loss = abs(sum(p for p in net_closed_pnls if p < 0))
            if gross_loss > 1e-6:
                profit_factor = round(min(10.0, gross_win / gross_loss), 3)
            elif gross_win > 0:
                profit_factor = 4.0  # Capped when zero observed losses (flagged for caution)
            else:
                profit_factor = 0.0
            if "profit_factor" not in verified_fields:
                verified_fields.append("profit_factor")
        else:
            if "profit_factor" not in unavailable_fields:
                unavailable_fields.append("profit_factor")

        # Max drawdown & transfer jump detection
        transfer_suspect = False
        max_dd, transfer_suspect = _compute_max_drawdown_from_equity(snap.equity_curve)
        if max_dd is None:
            max_dd = _compute_max_drawdown_from_pnl_ratios(snap.pnl_ratio_series)
            if max_dd is not None and "max_drawdown_pct" not in estimated_fields:
                estimated_fields.append("max_drawdown_pct")
        if max_dd is None and net_closed_pnls:
            # Estimate drawdown from cumulative trade PnL relative to account value or peak notional
            base_cap = max(
                float(snap.account_value_usd or 0.0),
                (statistics.mean(sizes) * 3.0) if sizes else 10_000.0,
                1_000.0,
            )
            eq = base_cap
            peak = base_cap
            dd_est = 0.0
            for p in net_closed_pnls:
                eq += p
                if eq > peak:
                    peak = eq
                elif peak > 0:
                    dd_est = max(dd_est, ((peak - eq) / peak) * 100.0)
            max_dd = round(min(100.0, dd_est), 2)
            if "max_drawdown_pct" not in estimated_fields:
                estimated_fields.append("max_drawdown_pct")

        # Return consistency (0..1; penalizes single outlier trade dominating total PnL)
        return_consistency: float | None = None
        single_trade_dominance = False
        if len(net_closed_pnls) >= 3:
            total_abs = sum(abs(p) for p in net_closed_pnls) or 1.0
            max_single_share = max(abs(p) for p in net_closed_pnls) / total_abs
            if max_single_share > 0.65:
                single_trade_dominance = True
            mean_p = statistics.mean(net_closed_pnls)
            stdev_p = statistics.pstdev(net_closed_pnls) or 1.0
            ir = mean_p / stdev_p
            # Map IR & dispersion cleanly into [0, 1]
            raw_cons = 0.5 + 0.35 * math.tanh(ir)
            if single_trade_dominance:
                raw_cons *= 0.65
            return_consistency = round(max(0.0, min(1.0, raw_cons)), 3)
        elif len(snap.pnl_ratio_series) >= 3:
            diffs = [
                snap.pnl_ratio_series[i][1] - snap.pnl_ratio_series[i - 1][1]
                for i in range(1, len(snap.pnl_ratio_series))
            ]
            pos_days = sum(1 for d in diffs if d > 0)
            return_consistency = round(pos_days / len(diffs), 3)
            if "return_consistency" not in estimated_fields:
                estimated_fields.append("return_consistency")

        avg_holding_hours = round(statistics.mean(holding_hours_list), 2) if holding_hours_list else None
        avg_position_size = round(statistics.mean(sizes), 2) if sizes else None
        observed_leverage = snap.observed_leverage or (round(max(leverages), 2) if leverages else None)
        trading_freq_week = (
            round((sample_size / max(1, snap.active_days)) * 7.0, 2)
            if sample_size > 0
            else 0.0
        )

        # Estimate ROI if missing
        roi_pct = snap.roi_pct
        if roi_pct is None and snap.realized_pnl_usd is not None and snap.account_value_usd and snap.account_value_usd > 0:
            roi_pct = round((snap.realized_pnl_usd / snap.account_value_usd) * 100.0, 2)
            if "roi_pct" not in estimated_fields:
                estimated_fields.append("roi_pct")

        btc_alpha = (
            round(roi_pct - btc_benchmark_return_pct, 2)
            if (roi_pct is not None and btc_benchmark_return_pct is not None)
            else None
        )

        # Suspicious & survivorship flags
        suspicious_flags: list[str] = []
        disqualification_reasons: list[str] = []

        if sample_size < MIN_QUALIFIED_SAMPLE_SIZE:
            disqualification_reasons.append(
                f"Insufficient trade sample ({sample_size} < {MIN_QUALIFIED_SAMPLE_SIZE} minimum verified trades)"
            )
        if snap.active_days < MIN_QUALIFIED_ACTIVE_DAYS:
            disqualification_reasons.append(
                f"Insufficient history span ({snap.active_days}d < {MIN_QUALIFIED_ACTIVE_DAYS}d minimum across market conditions)"
            )
        if single_trade_dominance:
            suspicious_flags.append("OUTLIER_CONCENTRATION: >65% of absolute P&L stems from a single trade")
            disqualification_reasons.append("Performance dominated by a single outlier trade")
        if transfer_suspect:
            suspicious_flags.append("WALLET_TRANSFER_SUSPECT: Abrupt >85% single-interval account equity jump detected")
        if win_rate is not None and win_rate >= 0.95 and sample_size < 25:
            suspicious_flags.append("SMALL_SAMPLE_PERFECT_WIN_RATE: Near-100% win rate on limited sample (high survivorship/martingale risk)")
        if observed_leverage is not None and observed_leverage > 20.0:
            suspicious_flags.append(f"EXTREME_LEVERAGE: Observed leverage {observed_leverage:.1f}x carries severe liquidation tail risk")
        if max_dd is not None and max_dd > 45.0:
            suspicious_flags.append(f"SEVERE_DRAWDOWN: Observed drawdown {max_dd:.1f}% exceeds prudent risk tolerance")
            disqualification_reasons.append(f"Maximum drawdown {max_dd:.1f}% exceeds 45% qualification ceiling")
        if profit_factor is not None and profit_factor < 1.05:
            disqualification_reasons.append(f"Net profit factor {profit_factor:.2f} below 1.05 after fees/slippage")
        if snap.provider in ("hyperliquid", "okx"):
            suspicious_flags.append("LEADERBOARD_SURVIVORSHIP_NOTE: Public leaderboards over-represent survivors; verify out-of-sample replication before trusting")
        if not txns:
            suspicious_flags.append("INCOMPLETE_HISTORY: No individual verified transactions returned by provider")
            disqualification_reasons.append("No verified individual trade history available")

        # Composite Risk-Adjusted Trader Quality Score (0 - 100)
        # 1. Sample size reliability (0 - 18 pts)
        sample_pts = 18.0 * min(1.0, math.log1p(sample_size) / math.log1p(50))
        # 2. Multi-cycle / duration maturity (0 - 12 pts)
        cycle_pts = 12.0 * min(1.0, snap.active_days / 30.0)
        # 3. Net Profit Factor after fees & slippage (0 - 22 pts)
        if profit_factor is not None:
            pf_pts = 22.0 * min(1.0, max(0.0, (profit_factor - 0.8) / 2.0))
        else:
            pf_pts = 5.0
        # 4. Drawdown discipline (0 - 18 pts)
        if max_dd is not None:
            dd_pts = 18.0 * max(0.0, 1.0 - (max_dd / 50.0))
        else:
            dd_pts = 6.0
        # 5. Return consistency (0 - 15 pts)
        cons_pts = 15.0 * (return_consistency if return_consistency is not None else 0.35)
        # 6. Benchmark alpha vs BTC buy-and-hold (0 - 10 pts)
        if btc_alpha is not None:
            alpha_pts = 5.0 + 5.0 * math.tanh(btc_alpha / 25.0)
        elif roi_pct is not None:
            alpha_pts = 4.0 + 4.0 * math.tanh(roi_pct / 40.0)
        else:
            alpha_pts = 3.0
        # 7. Leverage discipline (0 - 5 pts)
        if observed_leverage is None:
            lev_pts = 3.0
        elif observed_leverage <= 5.0:
            lev_pts = 5.0
        elif observed_leverage <= 12.0:
            lev_pts = 3.0
        elif observed_leverage <= 20.0:
            lev_pts = 1.5
        else:
            lev_pts = 0.0

        raw_score = sample_pts + cycle_pts + pf_pts + dd_pts + cons_pts + alpha_pts + lev_pts
        # Apply penalties for red flags
        if single_trade_dominance:
            raw_score -= 18.0
        if transfer_suspect:
            raw_score -= 12.0
        if sample_size <= 2:
            raw_score = min(raw_score, 25.0)  # Hard ceiling so 1-2 lucky trades never score high

        quality_score = round(max(0.0, min(100.0, raw_score)), 2)
        qualified = (len(disqualification_reasons) == 0) and (quality_score >= 52.0)

        favorable_conditions: list[str] = []
        if avg_holding_hours is not None and avg_holding_hours < 6.0:
            favorable_conditions.append("Intraday volatility expansion & high-liquidity perp sessions")
        elif avg_holding_hours is not None and avg_holding_hours >= 24.0:
            favorable_conditions.append("Multi-day directional trend continuation regimes")
        else:
            favorable_conditions.append("Moderate volatility trending/rotational sessions")
        if observed_leverage is not None and observed_leverage <= 5.0:
            favorable_conditions.append("Survives choppy pullbacks without liquidation pressure")

        return {
            "trader_id": snap.trader_id,
            "provider": snap.provider,
            "wallet_or_code": snap.wallet_or_code,
            "display_name": snap.display_name,
            "entity_label": snap.entity_label,
            "account_value_usd": snap.account_value_usd,
            "realized_pnl_usd": snap.realized_pnl_usd,
            "unrealized_pnl_usd": snap.unrealized_pnl_usd,
            "total_pnl_usd": snap.total_pnl_usd,
            "roi_pct": roi_pct,
            "win_rate": win_rate,
            "profit_factor": profit_factor,
            "max_drawdown_pct": max_dd,
            "return_consistency": return_consistency,
            "avg_holding_hours": avg_holding_hours,
            "avg_position_size_usd": avg_position_size,
            "observed_leverage": observed_leverage,
            "trading_frequency_per_week": trading_freq_week,
            "sample_size": sample_size,
            "active_days": snap.active_days,
            "btc_benchmark_alpha_pct": btc_alpha,
            "asset_preferences": snap.asset_preferences,
            "favorable_conditions": favorable_conditions,
            "quality_score": quality_score,
            "qualified": qualified,
            "disqualification_reasons": disqualification_reasons,
            "suspicious_flags": suspicious_flags,
            "verified_fields": verified_fields,
            "estimated_fields": estimated_fields,
            "unavailable_fields": unavailable_fields,
            "provenance": snap.provenance,
            "raw_summary": {
                **snap.raw_summary,
                "score_breakdown": {
                    "sample_pts": round(sample_pts, 2),
                    "cycle_pts": round(cycle_pts, 2),
                    "profit_factor_pts": round(pf_pts, 2),
                    "drawdown_pts": round(dd_pts, 2),
                    "consistency_pts": round(cons_pts, 2),
                    "btc_alpha_pts": round(alpha_pts, 2),
                    "leverage_pts": round(lev_pts, 2),
                },
                "btc_benchmark_return_pct": btc_benchmark_return_pct,
            },
            "fetched_at": snap.fetched_at,
        }


class TraderDNAAnalyzer:
    """Extracts behavioral Trader DNA from verified trade history and performance structure."""

    def build_profile(
        self,
        trader: dict[str, Any],
        transactions: list[dict[str, Any]],
    ) -> dict[str, Any]:
        txns = transactions or []
        sample_size = len(txns)

        # Analyze directionality, scaling, profit-taking vs stop-loss symmetry, and holding style
        long_cnt = sum(1 for t in txns if str(t.get("direction") or "").upper() == "LONG")
        short_cnt = sum(1 for t in txns if str(t.get("direction") or "").upper() == "SHORT")
        wins = [float(t["realized_pnl_usd"]) for t in txns if isinstance(t.get("realized_pnl_usd"), (int, float)) and t["realized_pnl_usd"] > 0]
        losses = [abs(float(t["realized_pnl_usd"])) for t in txns if isinstance(t.get("realized_pnl_usd"), (int, float)) and t["realized_pnl_usd"] < 0]
        sizes = [float(t["size_usd"]) for t in txns if isinstance(t.get("size_usd"), (int, float)) and t["size_usd"] > 0]
        holds = [float(t["holding_hours"]) for t in txns if isinstance(t.get("holding_hours"), (int, float)) and t["holding_hours"] >= 0]

        avg_win = statistics.mean(wins) if wins else 0.0
        avg_loss = statistics.mean(losses) if losses else 0.0
        payoff_ratio = (avg_win / avg_loss) if avg_loss > 1e-6 else (1.8 if avg_win > 0 else 1.0)
        win_rate = trader.get("win_rate")
        if win_rate is None and (wins or losses):
            win_rate = len(wins) / max(1, len(wins) + len(losses))
        win_rate_f = float(win_rate) if win_rate is not None else 0.5
        avg_hold = statistics.mean(holds) if holds else (trader.get("avg_holding_hours") or 8.0)

        # Detect scaling / laddering vs single-clip execution via size dispersion
        size_cv = (statistics.pstdev(sizes) / statistics.mean(sizes)) if (len(sizes) >= 4 and statistics.mean(sizes) > 0) else 0.3
        if size_cv > 0.75:
            position_building = "Staggered scaling / laddered accumulation across multiple fills"
        elif size_cv < 0.30:
            position_building = "Fixed-clip systematic sizing with disciplined notional caps"
        else:
            position_building = "Adaptive core position with selective add-ons"

        # Momentum vs Reversal score (-1.0 = pure mean-reversion, +1.0 = pure momentum/breakout)
        # Asymmetric payoff (big wins > losses) + moderate win rate -> trend/momentum breakout
        # High win rate + smaller average wins -> mean-reversion / liquidity provision
        mom_rev = 0.0
        if payoff_ratio >= 1.35:
            mom_rev += 0.45
        elif payoff_ratio <= 0.85:
            mom_rev -= 0.40
        if win_rate_f >= 0.62 and payoff_ratio < 1.2:
            mom_rev -= 0.30
        elif win_rate_f <= 0.52 and payoff_ratio >= 1.2:
            mom_rev += 0.30
        if avg_hold >= 18.0:
            mom_rev += 0.20
        elif avg_hold <= 3.0:
            mom_rev -= 0.15
        mom_rev = round(max(-1.0, min(1.0, mom_rev)), 3)

        # Primary and secondary strategy archetype classification
        if mom_rev >= 0.35:
            primary_style = "MOMENTUM_BREAKOUT" if avg_hold < 24 else "TREND_FOLLOWING_PULLBACK"
            secondary_styles = ["LIQUIDITY_EXPANSION", "SMART_MONEY_ACCUMULATION"]
        elif mom_rev <= -0.25:
            primary_style = "MEAN_REVERSION_LIQUIDITY"
            secondary_styles = ["LIQUIDITY_SWEEP_REVERSAL", "RANGE_ROTATION"]
        else:
            primary_style = "ADAPTIVE_HYBRID_FLOW"
            secondary_styles = ["TREND_FOLLOWING_PULLBACK", "MEAN_REVERSION_LIQUIDITY"]

        entry_patterns: list[str] = []
        if mom_rev >= 0.25:
            entry_patterns.append("Enters on directional momentum continuation & breakout confirmation")
            entry_patterns.append("Adds into strength when volume expands across primary perp markets")
        elif mom_rev <= -0.20:
            entry_patterns.append("Fades short-term overextensions into liquidity sweeps and range edges")
            entry_patterns.append("Builds entries near VWAP / intraday mean-reversion zones")
        else:
            entry_patterns.append("Pullback entries aligned with higher-timeframe trend direction")
        if long_cnt > short_cnt * 1.5 and sample_size >= 5:
            entry_patterns.append(f"Structurally long-biased ({long_cnt} long vs {short_cnt} short observed fills)")
        elif short_cnt > long_cnt * 1.5 and sample_size >= 5:
            entry_patterns.append(f"Active short-side hedger/seller ({short_cnt} short vs {long_cnt} long observed fills)")

        exit_patterns: list[str] = []
        if payoff_ratio >= 1.4:
            profit_taking = "Trailing winners to capture right-tail expansion (avg win > avg loss)"
            exit_patterns.append("Holds winning legs for extended moves while cutting failed entries earlier")
        elif win_rate_f >= 0.60:
            profit_taking = "Systematic partial/full profit-taking into mean-reversion targets"
            exit_patterns.append("Harvests frequent moderate targets before momentum stalls")
        else:
            profit_taking = "Balanced target-based exits around volatility bands"
            exit_patterns.append("Exits near structured resistance/support or time-decay stops")

        obs_lev = trader.get("observed_leverage")
        max_dd = trader.get("max_drawdown_pct")
        if losses and avg_win > 0 and avg_loss <= avg_win * 0.85:
            risk_mgmt = f"Tight observable loss containment (avg loss {avg_loss/max(avg_win,1e-6):.2f}x avg win)"
        elif obs_lev and obs_lev > 15:
            risk_mgmt = f"Elevated leverage profile ({obs_lev:.1f}x observed) — tail-risk sensitive if stops slip"
        elif max_dd is not None and max_dd <= 15.0:
            risk_mgmt = f"Controlled historical drawdown ({max_dd:.1f}%) consistent with disciplined stop-losses"
        else:
            risk_mgmt = "Stop-loss placement partially inferred from realized loss distribution; direct resting stop orders are not publicly observable"

        favorable_regimes = (
            ["Trending directional markets", "Volatility expansion with rising perp volume"]
            if mom_rev >= 0.2
            else ["Range-bound mean-reverting sessions", "Post-liquidation liquidity sweeps"]
        )
        unfavorable_regimes = (
            ["Sideways choppy range-bound chop", "Whiplash news-driven fakeouts"]
            if mom_rev >= 0.2
            else ["Runaway one-way parabolic trends", "Cascading macro liquidation regimes"]
        )

        top_assets = ", ".join(p.get("asset", "") for p in (trader.get("asset_preferences") or [])[:3] if p.get("asset")) or "major crypto perps"
        explanation = (
            f"{trader.get('display_name', trader['trader_id'])} operates primarily as a "
            f"{primary_style.replace('_', ' ').lower()} trader focused on {top_assets}. "
            f"Based on {sample_size} observed transactions, they favor {position_building.lower()} and "
            f"{profit_taking.lower()}. Historically strongest during {favorable_regimes[0].lower()}, "
            f"and vulnerable during {unfavorable_regimes[0].lower()}."
        )
        copy_warning = (
            "DO NOT BLINDLY COPY POSITIONS: Wallet activity may represent cross-exchange hedges, "
            "stale entries, or regime-specific positioning. Replicate and out-of-sample validate the underlying rules first."
        )

        return {
            "trader_id": trader["trader_id"],
            "primary_style": primary_style,
            "secondary_styles": secondary_styles,
            "entry_patterns": entry_patterns,
            "exit_patterns": exit_patterns,
            "position_building_style": position_building,
            "profit_taking_style": profit_taking,
            "risk_management_profile": risk_mgmt,
            "momentum_vs_reversal_score": mom_rev,
            "favorable_regimes": favorable_regimes,
            "unfavorable_regimes": unfavorable_regimes,
            "operating_explanation": explanation,
            "copy_warning": copy_warning,
            "evidence_sample_size": sample_size,
            "analyzed_at": utc_now_iso(),
        }
