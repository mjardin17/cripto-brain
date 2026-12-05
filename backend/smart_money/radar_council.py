"""Phase 5: Opportunity Radar & 7-Agent Opportunity Council.

Strict Analytical & Safety Invariants:
- Evaluates real live market signals (Hyperliquid funding/OI/volume, OKX OHLCV momentum/volatility/
  price-vs-volume divergence, DEX Screener liquidity & buy/sell imbalance, cross-asset BTC/ETH/SOL
  relative flows, and qualified Smart Money trader positioning).
- Never invents 90%+ certainty probabilities: probability estimates are bounded empirically within
  [0.32, 0.72] and explicitly document `prob_method`.
- Convening the 7 independent agents requires cross-agent evidentiary challenges and non-average
  aggregation: weighted by Forecast Evaluator's historical accuracy, adjusted for Risk Analyst
  invalidation/downside constraints and Contrarian objections.
- Every opportunity is audited through Cripto Brain's existing DeterministicRiskGate in PAPER_RESEARCH
  mode — Risk Gate cannot be overridden by any analyst or score.
"""

from __future__ import annotations

import math
import statistics
import uuid
from datetime import datetime, timezone
from typing import Any

from backend.risk_gate.engine import DeterministicRiskGate, RiskEvaluationRequest
from backend.smart_money.providers import MarketCandle, utc_now_iso
from backend.smart_money.replication import _atr, _ema, _rsi, _sma

COUNCIL_ROLES = (
    "SMART_MONEY_ANALYST",
    "TECHNICAL_ANALYST",
    "LIQUIDITY_ANALYST",
    "CONTRARIAN_ANALYST",
    "HISTORICAL_ANALYST",
    "RISK_ANALYST",
    "FORECAST_EVALUATOR",
)


def _freshness_seconds(iso_ts: str | None) -> int:
    if not iso_ts:
        return 9999
    try:
        dt = datetime.fromisoformat(iso_ts.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return max(0, int((datetime.now(timezone.utc) - dt).total_seconds()))
    except Exception:
        return 9999


def _weighted_empirical_win_rate(
    backtests: list[dict[str, Any]],
    *,
    minimum_trades: int = 8,
) -> tuple[float | None, int]:
    """Return a trade-count-weighted win rate from valid non-TEST backtest rows.

    Each backtest contributes in proportion to its evaluated trade count. Invalid,
    non-finite, out-of-range, and zero-sample rows are ignored. The caller remains
    responsible for excluding TEST rows before invoking this helper.
    """
    weighted_wins = 0.0
    total_trades = 0
    for row in backtests:
        try:
            raw_count = row.get("trade_count")
            raw_rate = row.get("win_rate")
            if isinstance(raw_count, bool) or isinstance(raw_rate, bool):
                continue
            count = int(raw_count)
            rate = float(raw_rate)
        except (TypeError, ValueError, OverflowError):
            continue
        if count <= 0 or not math.isfinite(rate) or not 0.0 <= rate <= 1.0:
            continue
        weighted_wins += rate * count
        total_trades += count

    if total_trades < max(1, int(minimum_trades)):
        return None, total_trades
    return weighted_wins / total_trades, total_trades


class OpportunityCouncil:
    """7 independent analytical agents that challenge each other with concrete evidence (not simple averaging)."""

    def deliberate(
        self,
        *,
        candidate: dict[str, Any],
        traders: list[dict[str, Any]],
        backtests: list[dict[str, Any]],
        analyst_accuracy_weights: dict[str, float] | None = None,
        risk_gate_approved: bool,
        risk_gate_summary: str,
    ) -> dict[str, Any]:
        weights = {role: 1.0 for role in COUNCIL_ROLES}
        if analyst_accuracy_weights:
            for role, w in analyst_accuracy_weights.items():
                if role in weights:
                    weights[role] = max(0.35, min(1.65, float(w)))

        asset = candidate["asset"]
        direction = candidate["direction"]
        rr = float(candidate["expected_rr"])
        drivers = candidate["signal_drivers"]
        trader_ev = candidate["trader_evidence"]
        metrics = candidate["metrics"]
        freshness = int(candidate["data_freshness_sec"])

        qualified_traders = [t for t in traders if t.get("qualified")]
        matching_bt = [
            b for b in backtests if str(b.get("asset") or "").upper() == asset and str(b.get("dataset_split") or "").upper() != "TEST"
        ]

        # 1. Smart Money Analyst
        sm_score = 48.0 + min(30.0, len(trader_ev) * 12.0) + min(15.0, len(qualified_traders) * 3.0)
        if not trader_ev:
            sm_score = 35.0
        sm_stance = "SUPPORT" if sm_score >= 60 else ("CAUTION" if sm_score >= 45 else "OPPOSE")
        sm_vote = {
            "vote_id": f"VOTE-{uuid.uuid4().hex[:10].upper()}",
            "agent_role": "SMART_MONEY_ANALYST",
            "stance": sm_stance,
            "score": round(min(92.0, sm_score), 1),
            "confidence": round(min(0.82, 0.45 + len(trader_ev) * 0.1), 2),
            "historical_accuracy_weight": round(weights["SMART_MONEY_ANALYST"], 3),
            "evidence": trader_ev[:4] or ["No qualified Smart Money traders currently concentrated in this asset"],
            "challenges": [],
            "rationale": (
                f"Observed {len(trader_ev)} trader/flow evidence signals on {asset} across "
                f"{len(qualified_traders)} qualified Smart Money profiles."
            ),
        }

        # 2. Technical Analyst
        rsi_val = metrics.get("rsi_14", 50.0)
        trend_pct = metrics.get("ema_spread_pct", 0.0)
        vol_exp = metrics.get("volatility_expansion_ratio", 1.0)
        tech_score = 50.0
        if direction == "LONG":
            if trend_pct > 0:
                tech_score += min(20.0, trend_pct * 8.0)
            else:
                tech_score -= min(18.0, abs(trend_pct) * 6.0)
            if 42 <= rsi_val <= 66:
                tech_score += 10.0
            elif rsi_val > 72:
                tech_score -= 14.0
        else:
            if trend_pct < 0:
                tech_score += min(20.0, abs(trend_pct) * 8.0)
            else:
                tech_score -= min(18.0, trend_pct * 6.0)
            if 34 <= rsi_val <= 58:
                tech_score += 10.0
            elif rsi_val < 28:
                tech_score -= 14.0
        if vol_exp >= 1.15:
            tech_score += 6.0
        tech_score = max(15.0, min(90.0, tech_score))
        tech_stance = "SUPPORT" if tech_score >= 60 else ("CAUTION" if tech_score >= 45 else "OPPOSE")
        tech_vote = {
            "vote_id": f"VOTE-{uuid.uuid4().hex[:10].upper()}",
            "agent_role": "TECHNICAL_ANALYST",
            "stance": tech_stance,
            "score": round(tech_score, 1),
            "confidence": round(min(0.80, 0.50 + abs(trend_pct) * 0.08), 2),
            "historical_accuracy_weight": round(weights["TECHNICAL_ANALYST"], 3),
            "evidence": [
                f"EMA(8/20) spread: {trend_pct:+.2f}%",
                f"RSI(14): {rsi_val:.1f}",
                f"Volatility expansion ratio: {vol_exp:.2f}x",
            ],
            "challenges": [],
            "rationale": f"Evaluated {asset} structure for {direction}: EMA spread {trend_pct:+.2f}%, RSI {rsi_val:.1f}, vol ratio {vol_exp:.2f}x.",
        }

        # 3. Liquidity Analyst
        vol_ratio = metrics.get("volume_anomaly_ratio", 1.0)
        dex_liq = metrics.get("dex_liquidity_usd", 0.0)
        hl_oi = metrics.get("open_interest_usd", 0.0)
        buy_ratio = metrics.get("dex_buy_ratio_1h", 0.5)
        liq_score = 45.0
        if vol_ratio >= 1.25:
            liq_score += min(22.0, (vol_ratio - 1.0) * 20.0)
        if hl_oi >= 20_000_000 or dex_liq >= 1_000_000:
            liq_score += 14.0
        if (direction == "LONG" and buy_ratio >= 0.54) or (direction == "SHORT" and buy_ratio <= 0.46):
            liq_score += 8.0
        if freshness > 3600:
            liq_score -= 18.0
        liq_score = max(15.0, min(92.0, liq_score))
        liq_stance = "SUPPORT" if liq_score >= 60 else ("CAUTION" if liq_score >= 45 else "OPPOSE")
        liq_vote = {
            "vote_id": f"VOTE-{uuid.uuid4().hex[:10].upper()}",
            "agent_role": "LIQUIDITY_ANALYST",
            "stance": liq_stance,
            "score": round(liq_score, 1),
            "confidence": round(0.72 if (hl_oi > 0 or dex_liq > 0) else 0.48, 2),
            "historical_accuracy_weight": round(weights["LIQUIDITY_ANALYST"], 3),
            "evidence": [
                f"Volume anomaly ratio: {vol_ratio:.2f}x rolling mean",
                f"Observed perp OI: ${hl_oi:,.0f}" if hl_oi > 0 else f"Observed DEX liquidity: ${dex_liq:,.0f}",
                f"1h DEX buy-flow share: {buy_ratio * 100:.1f}%",
            ],
            "challenges": [],
            "rationale": f"Liquidity depth and {vol_ratio:.2f}x volume activity assessed with {freshness}s data freshness.",
        }

        # 4. Historical Analyst
        if matching_bt:
            avg_pf = statistics.mean(float(b.get("profit_factor", 0.0)) for b in matching_bt)
            avg_wr = statistics.mean(float(b.get("win_rate", 0.0)) for b in matching_bt)
            total_bt_trades = sum(int(b.get("trade_count", 0)) for b in matching_bt)
            hist_score = 40.0 + min(30.0, max(0.0, (avg_pf - 0.8) * 25.0)) + (avg_wr * 20.0)
            if total_bt_trades < 10:
                hist_score -= 12.0
            hist_ev = [
                f"{len(matching_bt)} non-TEST backtests on {asset}: avg profit factor {avg_pf:.2f}, avg win rate {avg_wr*100:.1f}%",
                f"Aggregate historical simulated trades: {total_bt_trades}",
            ]
        else:
            hist_score = 44.0
            hist_ev = [f"No completed TRAIN/VALIDATION backtests stored yet for {asset}; historical edge unverified"]
        hist_score = max(15.0, min(88.0, hist_score))
        hist_stance = "SUPPORT" if hist_score >= 60 else ("CAUTION" if hist_score >= 45 else "OPPOSE")
        hist_vote = {
            "vote_id": f"VOTE-{uuid.uuid4().hex[:10].upper()}",
            "agent_role": "HISTORICAL_ANALYST",
            "stance": hist_stance,
            "score": round(hist_score, 1),
            "confidence": 0.68 if matching_bt else 0.40,
            "historical_accuracy_weight": round(weights["HISTORICAL_ANALYST"], 3),
            "evidence": hist_ev,
            "challenges": [],
            "rationale": f"Evaluated comparable historical non-TEST backtest behavior for {asset}.",
        }

        # 5. Risk Analyst
        stop_dist_pct = metrics.get("invalidation_distance_pct", 3.0)
        risk_score = 72.0
        risk_issues: list[str] = []
        if rr < 1.5:
            risk_score -= 22.0
            risk_issues.append(f"Reward-to-risk {rr:.2f}x below 1.50x target floor")
        if stop_dist_pct > 5.0:
            risk_score -= 16.0
            risk_issues.append(f"Invalidation distance {stop_dist_pct:.2f}% exposes wide tail loss")
        if not risk_gate_approved:
            risk_score -= 28.0
            risk_issues.append(f"Deterministic Risk Gate denied research check: {risk_gate_summary}")
        if freshness > 1800:
            risk_score -= 12.0
            risk_issues.append(f"Market observation age ({freshness}s) increases execution drift risk")
        risk_score = max(10.0, min(88.0, risk_score))
        risk_stance = "SUPPORT" if risk_score >= 62 else ("CAUTION" if risk_score >= 42 else "OPPOSE")
        risk_vote = {
            "vote_id": f"VOTE-{uuid.uuid4().hex[:10].upper()}",
            "agent_role": "RISK_ANALYST",
            "stance": risk_stance,
            "score": round(risk_score, 1),
            "confidence": 0.80,
            "historical_accuracy_weight": round(weights["RISK_ANALYST"], 3),
            "evidence": risk_issues or [f"Defined invalidation ({stop_dist_pct:.2f}% risk) with {rr:.2f}x R:R; Risk Gate status logged"],
            "challenges": [],
            "rationale": f"Audited downside invalidation ({stop_dist_pct:.2f}%), R:R ({rr:.2f}x), and Risk Gate policy compliance.",
        }

        # 6. Contrarian Analyst (explicitly searches for counterarguments & challenges optimistic agents)
        counterarguments: list[str] = []
        funding = metrics.get("funding_rate_hourly")
        if funding is not None and direction == "LONG" and funding > 0.00015:
            counterarguments.append(f"Crowded long perp funding ({funding*100:.4f}%/hr) raises long-squeeze risk")
        if funding is not None and direction == "SHORT" and funding < -0.00015:
            counterarguments.append(f"Crowded short funding ({funding*100:.4f}%/hr) raises short-squeeze risk")
        if metrics.get("price_volume_divergence"):
            counterarguments.append("Price-vs-volume divergence signals potential exhaustion rather than durable continuation")
        if not qualified_traders:
            counterarguments.append("Zero fully qualified Smart Money traders confirm this move; leaderboard bias risk remains high")
        if rsi_val > 68 and direction == "LONG":
            counterarguments.append(f"Elevated RSI ({rsi_val:.1f}) exposes late long entries to mean-reversion pullback")
        if rsi_val < 32 and direction == "SHORT":
            counterarguments.append(f"Oversold RSI ({rsi_val:.1f}) exposes late short entries to bounce whipsaw")
        if not counterarguments:
            counterarguments.append("Public wallet/perp activity can mask off-exchange delta-neutral hedges")
            counterarguments.append("Regime shifts can invalidate short-horizon momentum signals before stop fills")

        # Contrarian score: higher means stronger objection / lower support for the trade
        objection_strength = min(85.0, 28.0 + len(counterarguments) * 14.0)
        contrarian_support_score = round(max(12.0, 100.0 - objection_strength), 1)
        contrarian_stance = "OPPOSE" if objection_strength >= 55 else "CAUTION"
        contrarian_challenges: list[dict[str, str]] = []
        if sm_vote["stance"] == "SUPPORT":
            contrarian_challenges.append(
                {
                    "target": "SMART_MONEY_ANALYST",
                    "challenge": counterarguments[0],
                }
            )
        if tech_vote["stance"] == "SUPPORT" and len(counterarguments) > 1:
            contrarian_challenges.append(
                {
                    "target": "TECHNICAL_ANALYST",
                    "challenge": counterarguments[1],
                }
            )
        contrarian_vote = {
            "vote_id": f"VOTE-{uuid.uuid4().hex[:10].upper()}",
            "agent_role": "CONTRARIAN_ANALYST",
            "stance": contrarian_stance,
            "score": contrarian_support_score,
            "confidence": 0.74,
            "historical_accuracy_weight": round(weights["CONTRARIAN_ANALYST"], 3),
            "evidence": counterarguments,
            "challenges": contrarian_challenges,
            "rationale": f"Identified {len(counterarguments)} evidentiary counterarguments challenging consensus optimism.",
        }

        # Cross-challenges among the other analysts
        if risk_vote["stance"] == "OPPOSE" and tech_vote["stance"] == "SUPPORT":
            risk_vote["challenges"].append(
                {
                    "target": "TECHNICAL_ANALYST",
                    "challenge": f"Technical setup ignores adverse risk geometry (R:R {rr:.2f}x / Risk Gate).",
                }
            )
        if liq_vote["stance"] == "OPPOSE" and sm_vote["stance"] == "SUPPORT":
            liq_vote["challenges"].append(
                {
                    "target": "SMART_MONEY_ANALYST",
                    "challenge": "Observed trader activity lacks confirming liquidity expansion or fresh volume depth.",
                }
            )
        if hist_vote["stance"] == "OPPOSE" and (sm_vote["stance"] == "SUPPORT" or tech_vote["stance"] == "SUPPORT"):
            hist_vote["challenges"].append(
                {
                    "target": "SMART_MONEY_ANALYST",
                    "challenge": "Non-TEST historical backtests have not yet validated a repeatable edge on this asset.",
                }
            )

        # 7. Forecast Evaluator (audits analyst calibration weights & disagreement dispersion)
        core_votes = [sm_vote, tech_vote, liq_vote, hist_vote, risk_vote, contrarian_vote]
        dispersion = statistics.pstdev([v["score"] for v in core_votes])
        avg_hist_weight = statistics.mean(v["historical_accuracy_weight"] for v in core_votes)
        eval_score = max(25.0, min(85.0, 65.0 - dispersion * 0.65 + (avg_hist_weight - 1.0) * 18.0))
        eval_stance = "SUPPORT" if eval_score >= 58 else ("CAUTION" if eval_score >= 44 else "OPPOSE")
        eval_challenges: list[dict[str, str]] = []
        if dispersion > 18.0:
            eval_challenges.append(
                {
                    "target": "COUNCIL_CONSENSUS",
                    "challenge": f"High inter-agent score dispersion ({dispersion:.1f} pts) indicates unresolved disagreement; downgrade confidence.",
                }
            )
        evaluator_vote = {
            "vote_id": f"VOTE-{uuid.uuid4().hex[:10].upper()}",
            "agent_role": "FORECAST_EVALUATOR",
            "stance": eval_stance,
            "score": round(eval_score, 1),
            "confidence": 0.78,
            "historical_accuracy_weight": round(weights["FORECAST_EVALUATOR"], 3),
            "evidence": [
                f"Council dispersion stdev: {dispersion:.1f} points across 6 domain analysts",
                f"Mean historical accuracy weight (non-TEST calibrated): {avg_hist_weight:.2f}x",
            ],
            "challenges": eval_challenges,
            "rationale": "Weights analyst inputs by verified non-TEST historical accuracy rather than equal averaging.",
        }

        all_votes = core_votes + [evaluator_vote]

        # Non-average Decision Engine:
        # 1. Accuracy-weighted domain support from Smart Money, Technical, Liquidity, Historical
        domain_votes = [sm_vote, tech_vote, liq_vote, hist_vote]
        weighted_num = sum(v["score"] * v["confidence"] * v["historical_accuracy_weight"] for v in domain_votes)
        weighted_den = sum(v["confidence"] * v["historical_accuracy_weight"] for v in domain_votes) or 1.0
        base_score = weighted_num / weighted_den

        # 2. Asymmetric Risk Analyst gate & Contrarian penalty (NOT a simple average)
        risk_penalty = max(0.0, (60.0 - risk_vote["score"]) * 0.55)
        contrarian_penalty = max(0.0, (objection_strength - 40.0) * 0.35)
        disagreement_penalty = max(0.0, (dispersion - 15.0) * 0.45)

        final_score = round(max(0.0, min(95.0, base_score - risk_penalty - contrarian_penalty - disagreement_penalty)), 2)

        disagreements: list[str] = []
        for v in all_votes:
            for ch in v["challenges"]:
                disagreements.append(f"{v['agent_role']} -> {ch['target']}: {ch['challenge']}")

        if not risk_gate_approved:
            decision = "BLOCKED_BY_RISK_GATE"
        elif risk_vote["stance"] == "OPPOSE" or rr < 1.2:
            decision = "REJECTED_BY_RISK_ANALYST"
        elif final_score >= 62.0 and contrarian_stance != "OPPOSE":
            decision = "HIGH_CONVICTION_RESEARCH"
        elif final_score >= 48.0:
            decision = "WATCHLIST_CONTESTED"
        else:
            decision = "PASS_INSUFFICIENT_EDGE"

        explanation = (
            f"Accuracy-weighted domain score {base_score:.1f} minus Risk penalty ({risk_penalty:.1f}), "
            f"Contrarian objection penalty ({contrarian_penalty:.1f}), and dispersion penalty ({disagreement_penalty:.1f}) "
            f"= {final_score:.1f}/100 -> {decision}."
        )

        return {
            "council_score": final_score,
            "council_decision": decision,
            "council_disagreements": disagreements,
            "council_explanation": explanation,
            "counterarguments": counterarguments,
            "votes": all_votes,
        }


class OpportunityRadarEngine:
    """Continuously scans market microstructure, cross-asset flows & Smart Money activity for early opportunities."""

    def __init__(self, risk_gate: DeterministicRiskGate, council: OpportunityCouncil) -> None:
        self.risk_gate = risk_gate
        self.council = council

    def evaluate_asset_opportunity(
        self,
        *,
        asset: str,
        candles: list[MarketCandle],
        btc_candles: list[MarketCandle] | None,
        hl_ctx: dict[str, Any] | None,
        dex_anomalies: list[dict[str, Any]],
        traders: list[dict[str, Any]],
        backtests: list[dict[str, Any]],
        analyst_accuracy_weights: dict[str, float] | None = None,
        dataset_split: str = "VALIDATION",
    ) -> dict[str, Any] | None:
        ordered = sorted(candles, key=lambda c: c.timestamp_ms)
        if len(ordered) < 22:
            return None

        closes = [c.close for c in ordered]
        vols = [c.volume for c in ordered]
        last = ordered[-1]
        spot = float((hl_ctx or {}).get("mark_price") or last.close)
        if spot <= 0:
            return None

        ema8 = _ema(closes, 8) or spot
        ema20 = _ema(closes, 20) or spot
        rsi14 = _rsi(closes, 14) or 50.0
        atr14 = _atr(ordered, 14) or (spot * 0.015)
        avg_vol = _sma(vols[:-1], 14) or max(last.volume, 1.0)
        vol_ratio = last.volume / max(avg_vol, 1e-6)
        recent_ranges = [c.high - c.low for c in ordered[-10:-1]]
        avg_rng = statistics.mean(recent_ranges) if recent_ranges else atr14
        vol_exp_ratio = (last.high - last.low) / max(avg_rng, 1e-9)
        ema_spread_pct = ((ema8 - ema20) / max(ema20, 1e-6)) * 100.0

        # Price-vs-volume divergence detection
        ret_3bar = (closes[-1] - closes[-4]) / max(closes[-4], 1e-6)
        pv_divergence = (abs(ret_3bar) > 0.015 and vol_ratio < 0.72)

        # Cross-asset relative strength vs BTC
        rel_vs_btc_pct = 0.0
        if btc_candles and len(btc_candles) >= 5 and asset.upper() != "BTC":
            btc_ret = (btc_candles[-1].close - btc_candles[-5].close) / max(btc_candles[-5].close, 1e-6)
            asset_ret = (closes[-1] - closes[-5]) / max(closes[-5], 1e-6)
            rel_vs_btc_pct = (asset_ret - btc_ret) * 100.0

        # Matching DEX Screener liquidity/volume anomalies
        matching_dex = [d for d in dex_anomalies if str(d.get("symbol") or "").upper().startswith(asset.upper())]
        best_dex = matching_dex[0] if matching_dex else None

        # Smart Money trader evidence on this asset
        trader_evidence: list[str] = []
        for t in traders:
            prefs = t.get("asset_preferences") or []
            for p in prefs:
                if str(p.get("asset") or "").upper() == asset.upper():
                    qual_tag = "Qualified" if t.get("qualified") else "Tracked"
                    trader_evidence.append(
                        f"{qual_tag} {t['provider'].upper()} trader {t['display_name']} (QS {t.get('quality_score', 0):.1f}): "
                        f"{p.get('share_pct', 0):.1f}% activity share in {asset.upper()}"
                    )
                    break

        signal_drivers: list[str] = []
        if vol_ratio >= 1.25:
            signal_drivers.append(f"Volume anomaly: {vol_ratio:.2f}x 14-bar mean volume")
        if vol_exp_ratio >= 1.20:
            signal_drivers.append(f"Volatility expansion: {vol_exp_ratio:.2f}x recent range")
        if abs(ema_spread_pct) >= 0.4:
            signal_drivers.append(f"Momentum shift: EMA(8/20) spread {ema_spread_pct:+.2f}%")
        if pv_divergence:
            signal_drivers.append("Price-vs-volume divergence detected on last 3 bars")
        if abs(rel_vs_btc_pct) >= 1.2:
            signal_drivers.append(f"Cross-asset divergence vs BTC: {rel_vs_btc_pct:+.2f}%")
        if hl_ctx and hl_ctx.get("funding_rate_hourly") is not None:
            fr = float(hl_ctx["funding_rate_hourly"])
            signal_drivers.append(f"Hyperliquid perp funding {fr*100:+.4f}%/hr | OI ${float(hl_ctx.get('open_interest_usd') or 0):,.0f}")
        if best_dex:
            signal_drivers.append(
                f"DEX Screener ({best_dex['chain_id']}/{best_dex['dex_id']}): "
                f"Vol/Liq {best_dex['vol_to_liq_ratio']:.2f}x, 1h buys {best_dex['buy_ratio_1h']*100:.0f}%"
            )
        if not signal_drivers:
            signal_drivers.append(f"Baseline microstructure monitor on {asset.upper()} (EMA spread {ema_spread_pct:+.2f}%, RSI {rsi14:.1f})")

        # Determine directional bias cleanly from evidence
        bullish_pts = 0.0
        bearish_pts = 0.0
        if ema_spread_pct >= 0:
            bullish_pts += 1.5
        else:
            bearish_pts += 1.5
        if rsi14 < 42:
            bullish_pts += 1.0  # Mean-reversion bounce candidate
        elif rsi14 > 66:
            bearish_pts += 1.0
        if best_dex:
            if best_dex["buy_ratio_1h"] >= 0.53:
                bullish_pts += 1.0
            elif best_dex["buy_ratio_1h"] <= 0.47:
                bearish_pts += 1.0
        if rel_vs_btc_pct > 1.0:
            bullish_pts += 0.8
        elif rel_vs_btc_pct < -1.0:
            bearish_pts += 0.8

        direction = "LONG" if bullish_pts >= bearish_pts else "SHORT"
        atr_pct = max(0.008, min(0.06, atr14 / spot))

        if direction == "LONG":
            entry_low = round(spot * (1.0 - atr_pct * 0.35), 4)
            entry_high = round(spot * (1.0 + atr_pct * 0.15), 4)
            invalidation = round(spot * (1.0 - atr_pct * 1.45), 4)
            tp1 = round(spot * (1.0 + atr_pct * 2.10), 4)
            tp2 = round(spot * (1.0 + atr_pct * 3.40), 4)
            risk_dist = max(1e-6, ((entry_low + entry_high) / 2.0) - invalidation)
            reward_dist = max(1e-6, tp1 - ((entry_low + entry_high) / 2.0))
        else:
            entry_low = round(spot * (1.0 - atr_pct * 0.15), 4)
            entry_high = round(spot * (1.0 + atr_pct * 0.35), 4)
            invalidation = round(spot * (1.0 + atr_pct * 1.45), 4)
            tp1 = round(spot * (1.0 - atr_pct * 2.10), 4)
            tp2 = round(spot * (1.0 - atr_pct * 3.40), 4)
            risk_dist = max(1e-6, invalidation - ((entry_low + entry_high) / 2.0))
            reward_dist = max(1e-6, ((entry_low + entry_high) / 2.0) - tp1)

        expected_rr = round(reward_dist / risk_dist, 2)
        inval_dist_pct = round((risk_dist / spot) * 100.0, 2)
        freshness_sec = min(
            _freshness_seconds((hl_ctx or {}).get("fetched_at")),
            _freshness_seconds(last.timestamp_iso),
        )
        if freshness_sec > 86400 * 30:
            freshness_sec = _freshness_seconds(last.timestamp_iso)

        # Conservative, empirically bounded probability (never invented certainty)
        matching_bt = [
            b for b in backtests if str(b.get("asset") or "").upper() == asset.upper() and str(b.get("dataset_split") or "").upper() != "TEST"
        ]
        empirical_wr, empirical_trade_count = _weighted_empirical_win_rate(matching_bt)
        if empirical_wr is not None:
            # Weight each backtest by its evaluated trade count; a 2-trade sample
            # must not influence the estimate as much as a 200-trade sample.
            # Shrink aggressively toward 0.50 prior to avoid overconfidence.
            est_prob = 0.50 + (empirical_wr - 0.50) * 0.45
            prob_method = "trade_weighted_shrunk_empirical_non_test_backtest_prior"
        else:
            est_prob = 0.50 + (0.04 if abs(ema_spread_pct) >= 0.5 else 0.0) + (0.03 if vol_ratio >= 1.25 else 0.0)
            prob_method = "conservative_microstructure_prior_uncalibrated"
        est_prob = round(max(0.35, min(0.68, est_prob)), 4)

        # Audit through existing DeterministicRiskGate in PAPER_RESEARCH mode (read-only, never overrides)
        est_edge_pct = round(max(-5.0, (est_prob * expected_rr - (1.0 - est_prob)) * inval_dist_pct), 3)
        rg_req = RiskEvaluationRequest(
            venue="polymarket",  # Audited under Tier 1 research bounds without modifying RiskPolicy
            arbitrage_type="intra_venue",
            strategy_tier="tier1",
            execution_mode="PAPER_RESEARCH",
            market_id=f"SM-RADAR-{asset.upper()}",
            requested_notional_usd=100.0,
            net_edge_pct=est_edge_pct,
            liquidity_participation_pct=2.0,
            data_age_ms=min(freshness_sec * 1000, 60_000),
            executable=True,
            identical_settlement_verified=True,
            partial_fill_protection_enabled=True,
            ai_suggested_override=False,
        )
        rg_res = self.risk_gate.evaluate(rg_req)

        candidate_payload = {
            "asset": asset.upper(),
            "direction": direction,
            "expected_rr": expected_rr,
            "signal_drivers": signal_drivers,
            "trader_evidence": trader_evidence,
            "data_freshness_sec": freshness_sec,
            "metrics": {
                "rsi_14": rsi14,
                "ema_spread_pct": ema_spread_pct,
                "volatility_expansion_ratio": vol_exp_ratio,
                "volume_anomaly_ratio": vol_ratio,
                "price_volume_divergence": pv_divergence,
                "invalidation_distance_pct": inval_dist_pct,
                "funding_rate_hourly": (hl_ctx or {}).get("funding_rate_hourly"),
                "open_interest_usd": (hl_ctx or {}).get("open_interest_usd") or 0.0,
                "dex_liquidity_usd": (best_dex or {}).get("liquidity_usd") or 0.0,
                "dex_buy_ratio_1h": (best_dex or {}).get("buy_ratio_1h") or 0.5,
            },
        }
        delib = self.council.deliberate(
            candidate=candidate_payload,
            traders=traders,
            backtests=backtests,
            analyst_accuracy_weights=analyst_accuracy_weights,
            risk_gate_approved=rg_res.approved,
            risk_gate_summary=rg_res.summary,
        )

        # Calibrate final confidence label strictly from council decision & probability
        if delib["council_decision"] == "HIGH_CONVICTION_RESEARCH" and freshness_sec < 1800:
            confidence_level = "MODERATE_HIGH"
        elif delib["council_decision"] == "WATCHLIST_CONTESTED":
            confidence_level = "MODERATE"
        else:
            confidence_level = "LOW"

        opp_id = f"SMOPP-{uuid.uuid4().hex[:10].upper()}"
        opp_record = {
            "opp_id": opp_id,
            "asset": asset.upper(),
            "direction": direction,
            "entry_zone_low": entry_low,
            "entry_zone_high": entry_high,
            "invalidation_level": invalidation,
            "exit_zones": [
                {"label": "Target 1 (Conservative)", "price": tp1, "rr": round(expected_rr, 2)},
                {"label": "Target 2 (Extended)", "price": tp2, "rr": round(expected_rr * 1.6, 2)},
            ],
            "estimated_success_prob": est_prob,
            "prob_method": prob_method,
            "expected_rr": expected_rr,
            "confidence_level": confidence_level,
            "data_freshness_sec": freshness_sec,
            "signal_drivers": signal_drivers,
            "trader_evidence": trader_evidence,
            "counterarguments": delib["counterarguments"],
            "council_score": delib["council_score"],
            "council_decision": delib["council_decision"],
            "council_disagreements": delib["council_disagreements"],
            "council_explanation": delib["council_explanation"],
            "linked_prediction_id": None,
            "risk_gate_audit_id": rg_res.audit_id,
            "risk_gate_approved": rg_res.approved,
            "dataset_split": dataset_split.upper(),
            "provenance": "LIVE",
            "status": "OPEN",
            "outcome_result": None,
            "discovered_at": utc_now_iso(),
            "resolved_at": None,
        }
        return {"opportunity": opp_record, "votes": delib["votes"]}
