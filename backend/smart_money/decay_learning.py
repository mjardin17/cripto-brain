"""Phase 6: Strategy Decay Detection & Continuous Learning Loop.

Strict Governance & Isolation Invariants:
- Strategy Decay Detection monitors declining win rates, increasing drawdowns, falling profit
  factors, reduced predictive accuracy, and regime shift degradation.
- Automatically lowers `confidence_weight` on deteriorating strategies while NEVER modifying
  live trading permissions or executing orders.
- Continuous Learning integrates directly with Cripto Brain's existing `ProbabilityIntelligenceEngine`
  and `LearningEngine` (unified `predictions` table, NO parallel prediction DB).
- Strict TRAIN / VALIDATION / TEST isolation: TEST outcomes are scored for audit visibility
  (`brier_score`), marked `quarantined_from_tuning = True`, and NEVER update analyst weights,
  strategy selection, or routing.
"""

from __future__ import annotations

import statistics
import uuid
import math
import json
from typing import Any

from backend.intelligence.probability import ProbabilityIntelligenceEngine, compute_brier_score
from backend.smart_money.providers import utc_now_iso
from backend.storage.duckdb_store import DuckDBStore

ANALYST_WEIGHTS_STATE_KEY = "smart_money_analyst_accuracy_weights"
CALIBRATION_MIN_SAMPLES = 20


def _logit(probability: float) -> float:
    p = min(1.0 - 1e-6, max(1e-6, float(probability)))
    return math.log(p / (1.0 - p))


def _platt_parameters(pairs: list[tuple[float, int]], min_samples: int = CALIBRATION_MIN_SAMPLES) -> tuple[float, float] | None:
    """Fit regularized logistic recalibration; return (slope, intercept) or None."""
    if len(pairs) < min_samples or len({y for _, y in pairs}) < 2:
        return None
    slope, intercept = 1.0, 0.0
    xs = [_logit(p) for p, _ in pairs]
    ys = [int(y) for _, y in pairs]
    penalty = 0.05  # shrink toward identity calibration
    for _ in range(100):
        g0 = penalty * intercept
        g1 = penalty * (slope - 1.0)
        h00, h01, h11 = penalty, 0.0, penalty
        for x, y in zip(xs, ys):
            z = max(-30.0, min(30.0, slope * x + intercept))
            q = 1.0 / (1.0 + math.exp(-z))
            w = max(1e-8, q * (1.0 - q))
            error = q - y
            g0 += error
            g1 += error * x
            h00 += w
            h01 += w * x
            h11 += w * x * x
        det = h00 * h11 - h01 * h01
        if det <= 1e-12:
            return None
        d0 = (g0 * h11 - g1 * h01) / det
        d1 = (g1 * h00 - g0 * h01) / det
        intercept -= d0
        # Calibration may flatten the ranking but must not reverse it.
        slope = min(5.0, max(0.05, slope - d1))
        if max(abs(d0), abs(d1)) < 1e-7:
            break
    return slope, intercept


def _calibration_metrics(pairs: list[tuple[float, int]], bins: int = 10) -> dict[str, Any]:
    if not pairs:
        return {"sample_count": 0, "brier_score": None, "log_loss": None, "ece": None, "reliability_bins": []}
    groups: list[list[tuple[float, int]]] = [[] for _ in range(bins)]
    for p, y in pairs:
        groups[min(bins - 1, int(min(1.0, max(0.0, p)) * bins))].append((p, y))
    reliability = []
    ece = 0.0
    for i, group in enumerate(groups):
        if not group:
            continue
        mean_p = statistics.mean(p for p, _ in group)
        rate = statistics.mean(y for _, y in group)
        ece += len(group) / len(pairs) * abs(mean_p - rate)
        reliability.append({"lower": i / bins, "upper": (i + 1) / bins, "count": len(group), "mean_probability": round(mean_p, 4), "observed_rate": round(rate, 4)})
    return {
        "sample_count": len(pairs),
        "brier_score": round(statistics.mean((p - y) ** 2 for p, y in pairs), 6),
        "log_loss": round(statistics.mean(-math.log(max(1e-6, p if y else 1 - p)) for p, y in pairs), 6),
        "ece": round(ece, 6),
        "reliability_bins": reliability,
    }


def _walk_forward_calibration_pairs(
    samples: list[tuple[str, float, int]],
    min_samples: int = CALIBRATION_MIN_SAMPLES,
) -> list[tuple[float, int]]:
    """Calibrate each outcome using only earlier eligible outcomes."""
    scored: list[tuple[float, int]] = []
    history: list[tuple[float, int]] = []
    for _, probability, outcome in sorted(samples, key=lambda item: item[0]):
        params = _platt_parameters(history, min_samples=min_samples)
        if params is not None:
            scored.append((_apply_platt(probability, params), outcome))
        history.append((probability, outcome))
    return scored


def _apply_platt(probability: float, params: tuple[float, float] | None) -> float:
    if params is None:
        return min(1.0, max(0.0, float(probability)))
    slope, intercept = params
    z = max(-30.0, min(30.0, slope * _logit(probability) + intercept))
    return min(0.95, max(0.05, 1.0 / (1.0 + math.exp(-z))))


class StrategyDecayDetector:
    """Monitors strategy degradation between baseline (TRAIN) and out-of-sample (VALIDATION / recent) runs."""

    def __init__(self, store: DuckDBStore) -> None:
        self.store = store

    def evaluate_all_strategies(self) -> list[dict[str, Any]]:
        strategies = self.store.list_smart_money_strategies(limit=100)
        alerts: list[dict[str, Any]] = []

        for strat in strategies:
            sid = strat["strategy_id"]
            all_bts = self.store.list_smart_money_backtests(strategy_id=sid, limit=30)
            # Strictly exclude TEST split from triggering automated tuning/confidence adjustments
            non_test = [b for b in all_bts if str(b.get("dataset_split") or "").upper() != "TEST"]
            train_bts = [b for b in non_test if str(b.get("dataset_split") or "").upper() == "TRAIN"]
            val_bts = [b for b in non_test if str(b.get("dataset_split") or "").upper() == "VALIDATION"]

            if not train_bts or not val_bts:
                continue

            base_bt = train_bts[0]
            recent_bt = val_bts[0]

            wr_delta = float(recent_bt["win_rate"]) - float(base_bt["win_rate"])
            dd_delta = float(recent_bt["max_drawdown_pct"]) - float(base_bt["max_drawdown_pct"])
            pf_delta = float(recent_bt["profit_factor"]) - float(base_bt["profit_factor"])
            ret_delta = float(recent_bt["total_return_pct"]) - float(base_bt["total_return_pct"])

            reasons: list[str] = []
            decay_score = 0.0

            base_trades = int(base_bt.get("trade_count") or 0)
            recent_trades = int(recent_bt.get("trade_count") or 0)

            if base_trades > 0 and recent_trades > 0 and wr_delta <= -0.10:
                decay_score += min(30.0, abs(wr_delta) * 120.0)
                reasons.append(f"Win rate dropped {wr_delta*100:+.1f}pp ({base_bt['win_rate']*100:.1f}% -> {recent_bt['win_rate']*100:.1f}%)")
            if recent_trades > 0 and dd_delta >= 3.0:
                decay_score += min(30.0, dd_delta * 3.0)
                reasons.append(f"Max drawdown increased +{dd_delta:.1f}pp ({base_bt['max_drawdown_pct']:.1f}% -> {recent_bt['max_drawdown_pct']:.1f}%)")
            if recent_trades > 0 and base_trades > 0 and pf_delta <= -0.25:
                decay_score += 25.0
                reasons.append(f"Profit factor deteriorated ({base_bt['profit_factor']:.2f} -> {recent_bt['profit_factor']:.2f})")
            elif recent_trades > 0 and float(recent_bt["profit_factor"]) < 1.0 and float(recent_bt["total_return_pct"]) < 0:
                decay_score += 25.0
                reasons.append(
                    f"Out-of-sample VALIDATION profit factor below 1.00 ({recent_bt['profit_factor']:.2f} across {recent_trades} trade(s))"
                )
            if recent_trades > 0 and ret_delta <= -3.0 and float(recent_bt["total_return_pct"]) < 0:
                decay_score += 18.0
                reasons.append(f"Out-of-sample VALIDATION return turned negative ({recent_bt['total_return_pct']:+.2f}%)")

            decay_score = round(min(100.0, decay_score), 2)
            prev_conf = float(strat.get("confidence_weight", 1.0))

            if decay_score >= 55.0:
                severity = "CRITICAL"
                new_conf = round(max(0.15, prev_conf * 0.55), 3)
                decay_status = "DECAYING_CRITICAL"
            elif decay_score >= 25.0:
                severity = "WARNING"
                new_conf = round(max(0.30, prev_conf * 0.78), 3)
                decay_status = "DECAYING_WARNING"
            else:
                # Healthy — do not raise an alert; maintain status
                self.store.update_smart_money_strategy_confidence(
                    sid, confidence_weight=prev_conf, decay_status="HEALTHY"
                )
                continue

            self.store.update_smart_money_strategy_confidence(
                sid, confidence_weight=new_conf, decay_status=decay_status
            )
            alert = self.store.insert_smart_money_decay_alert(
                {
                    "alert_id": f"DECAY-{uuid.uuid4().hex[:10].upper()}",
                    "strategy_id": sid,
                    "strategy_name": strat["name"],
                    "severity": severity,
                    "decay_score": decay_score,
                    "metrics_delta": {
                        "win_rate_delta": round(wr_delta, 4),
                        "drawdown_delta_pct": round(dd_delta, 3),
                        "profit_factor_delta": round(pf_delta, 3),
                        "return_delta_pct": round(ret_delta, 3),
                        "baseline_split": "TRAIN",
                        "comparison_split": "VALIDATION",
                    },
                    "previous_confidence": prev_conf,
                    "updated_confidence": new_conf,
                    "reason": "; ".join(reasons) + " (confidence lowered automatically; live trading remains disabled)",
                    "detected_at": utc_now_iso(),
                }
            )
            alerts.append(alert)

        return alerts


class SmartMoneyLearningLoop:
    """Connects Smart Money opportunities to Cripto Brain's unified ProbabilityIntelligenceEngine with TEST quarantine."""

    def __init__(self, store: DuckDBStore, prob_engine: ProbabilityIntelligenceEngine) -> None:
        self.store = store
        self.prob_engine = prob_engine

    def get_analyst_accuracy_weights(self) -> dict[str, float]:
        saved = self.store.get_state(ANALYST_WEIGHTS_STATE_KEY)
        if isinstance(saved, dict) and isinstance(saved.get("weights"), dict):
            return {str(k): float(v) for k, v in saved["weights"].items()}
        return {}

    def _eligible_calibration_samples(self) -> list[tuple[str, float, int]]:
        """Read resolved VALIDATION/live-paper outcomes with their original forecast."""
        with self.store._lock:
            rows = self.store._conn.execute(
                """
                SELECT p.predicted_prob, p.evidence_json, o.resolved_at,
                       CASE o.outcome_result WHEN 'YES' THEN 1 ELSE 0 END
                FROM smart_money_learning_records r
                JOIN smart_money_opportunities o ON o.opp_id = r.opp_id
                JOIN predictions p ON p.prediction_id = r.linked_prediction_id
                WHERE r.brier_score IS NOT NULL
                  AND r.quarantined_from_tuning = FALSE
                  AND UPPER(r.dataset_split) = 'VALIDATION'
                  AND UPPER(o.dataset_split) = 'VALIDATION'
                  AND UPPER(o.status) = 'RESOLVED'
                  AND UPPER(o.outcome_result) IN ('YES', 'NO')
                  AND UPPER(COALESCE(o.provenance, '')) IN ('LIVE', 'PAPER', 'LIVE_PAPER')
                  AND UPPER(p.status) = 'RESOLVED'
                ORDER BY o.resolved_at ASC
                """
            ).fetchall()
        samples: list[tuple[str, float, int]] = []
        for predicted, evidence_json, resolved_at, outcome in rows:
            try:
                evidence = json.loads(evidence_json or "[]")
                first = evidence[0] if isinstance(evidence, list) and evidence else {}
                if not isinstance(first, dict):
                    first = {}
                # Forecasts calibrated by the prior implementation lack an original
                # probability and cannot safely be used to fit another calibrator.
                has_raw_probability = "raw_probability" in first
                if not has_raw_probability and "platt_calibrated" in str(first.get("prob_method") or ""):
                    continue
                raw_probability = float(first["raw_probability"] if has_raw_probability else predicted)
                probability = float(raw_probability)
                timestamp = str(resolved_at or "")
                label = int(outcome)
            except (TypeError, ValueError, json.JSONDecodeError):
                continue
            if timestamp and math.isfinite(probability) and 0.0 <= probability <= 1.0:
                samples.append((timestamp, probability, label))
        return samples

    def _eligible_calibration_pairs(self) -> list[tuple[float, int]]:
        """Compatibility helper returning raw probabilities for eligible rows."""
        return [(probability, outcome) for _, probability, outcome in self._eligible_calibration_samples()]

    def calibrate_opportunity(self, opp: dict[str, Any]) -> dict[str, Any]:
        """Calibrate a new forecast using resolved history only; never refits on its outcome."""
        pairs = self._eligible_calibration_pairs()
        params = _platt_parameters(pairs)
        if params is None:
            opp["prob_method"] = f"{opp['prob_method']}_calibration_insufficient_samples"
            return opp
        raw_p = float(opp["estimated_success_prob"])
        opp["raw_estimated_success_prob"] = raw_p
        calibrated = _apply_platt(raw_p, params)
        opp["estimated_success_prob"] = round(calibrated, 4)
        opp["prob_method"] = f"{opp['prob_method']}_platt_calibrated"
        opp["calibration"] = {"method": "regularized_platt", "sample_count": len(pairs)}
        return opp

    def register_opportunity_prediction(self, opp: dict[str, Any]) -> str:
        """Persist the opportunity as an OPEN prediction inside Cripto Brain's unified predictions table."""
        self.calibrate_opportunity(opp)
        pred = self.prob_engine.record_prediction(
            agent_id="smart_money_opportunity_council",
            market_id=f"SM:{opp['asset']}:{opp['opp_id']}",
            venue="smart_money_radar",
            subject_key=f"smart_money:{opp['asset']}:{opp['direction']}",
            question=f"Will {opp['asset']} {opp['direction']} opportunity ({opp['entry_zone_low']}–{opp['entry_zone_high']}) reach target before invalidation ({opp['invalidation_level']})?",
            predicted_prob=float(opp["estimated_success_prob"]),
            market_implied_prob=0.50,
            confidence=0.65 if opp["confidence_level"] == "MODERATE_HIGH" else 0.50,
            rationale=opp["council_explanation"],
            evidence=[
                {
                    "source": "smart_money_radar",
                    "opp_id": opp["opp_id"],
                    "dataset_split": opp["dataset_split"],
                    "prob_method": opp["prob_method"],
                    "raw_probability": opp.get("raw_estimated_success_prob", opp["estimated_success_prob"]),
                    "council_decision": opp["council_decision"],
                }
            ],
            provenance="LIVE",
            market_category="smart_money_crypto",
        )
        # Stamp dataset_split directly onto the unified prediction record so existing TEST quarantine holds everywhere
        with self.store._lock:
            self.store._conn.execute(
                "UPDATE predictions SET dataset_split = ? WHERE prediction_id = ?",
                [str(opp["dataset_split"]).upper(), pred["prediction_id"]],
            )
        return pred["prediction_id"]

    def resolve_opportunity_outcome(
        self,
        *,
        opp_id: str,
        outcome_result: str,  # YES | NO | VOID
        operator: str,
        simulated_trade_pnl_pct: float | None = None,
        entry_quality: str = "REASONABLE",
        exit_quality: str = "EFFECTIVE",
        notes: str = "",
    ) -> dict[str, Any]:
        opp = self.store.get_smart_money_opportunity(opp_id)
        if not opp:
            raise ValueError(f"Smart Money opportunity '{opp_id}' not found")
        if str(opp.get("status") or "").upper() != "OPEN":
            raise ValueError(f"Opportunity '{opp_id}' is already resolved ({opp.get('status')})")

        norm_outcome = outcome_result.strip().upper()
        if norm_outcome not in ("YES", "NO", "VOID"):
            raise ValueError("outcome_result must be YES, NO, or VOID")

        split = str(opp.get("dataset_split") or "VALIDATION").upper()
        is_test = split == "TEST"
        now = utc_now_iso()

        brier: float | None = None
        forecast_correct: bool | None = None
        linked_pred_id = opp.get("linked_prediction_id")

        if norm_outcome == "VOID":
            if linked_pred_id:
                self.prob_engine.resolve_prediction(
                    linked_pred_id,
                    outcome="VOID",
                    resolution_source=f"operator_smart_money:{operator}",
                    reviewer_id=operator,
                    notes=notes or f"Operator {operator} voided Smart Money opportunity {opp_id}",
                )
        else:
            actual_int = 1 if norm_outcome == "YES" else 0
            est_p = float(opp["estimated_success_prob"])
            brier = compute_brier_score(est_p, actual_int)
            forecast_correct = (est_p >= 0.5 and actual_int == 1) or (est_p < 0.5 and actual_int == 0)
            if linked_pred_id:
                self.prob_engine.resolve_prediction(
                    linked_pred_id,
                    outcome=actual_int,
                    resolution_source=f"operator_smart_money:{operator}",
                    reviewer_id=operator,
                    notes=f"opp={opp_id} split={split} sim_pnl_pct={simulated_trade_pnl_pct} {notes}".strip(),
                )

        # Evaluate each of the 7 council analysts against verified reality
        votes = opp.get("council_votes") or []
        analyst_evals: list[dict[str, Any]] = []
        weights = self.get_analyst_accuracy_weights()
        for v in votes:
            role = v["agent_role"]
            stance = str(v["stance"]).upper()
            if norm_outcome == "VOID":
                correct_flag = None
            elif role == "CONTRARIAN_ANALYST":
                # Contrarian was right if they opposed and outcome was NO
                correct_flag = (stance == "OPPOSE" and norm_outcome == "NO") or (stance != "OPPOSE" and norm_outcome == "YES")
            else:
                correct_flag = (stance == "SUPPORT" and norm_outcome == "YES") or (stance == "OPPOSE" and norm_outcome == "NO")

            analyst_evals.append(
                {
                    "agent_role": role,
                    "stance": stance,
                    "score": v["score"],
                    "aligned_with_outcome": correct_flag,
                }
            )
            # STRICT TEST QUARANTINE: Only update analyst historical accuracy weights from TRAIN/VALIDATION!
            if (not is_test) and (correct_flag is not None):
                cur_w = float(weights.get(role, 1.0))
                delta = 0.06 if correct_flag else -0.07
                weights[role] = round(max(0.40, min(1.60, cur_w + delta)), 3)

        if (not is_test) and norm_outcome != "VOID":
            self.store.set_state(
                ANALYST_WEIGHTS_STATE_KEY,
                {"weights": weights, "updated_at": now, "last_opp_id": opp_id},
            )

        # Assess risk accuracy
        risk_accurate = True
        if norm_outcome == "NO" and opp.get("council_decision") == "HIGH_CONVICTION_RESEARCH":
            risk_accurate = False

        useful_evidence: list[str] = []
        if norm_outcome == "YES":
            useful_evidence.extend(opp.get("trader_evidence")[:2] or [])
            useful_evidence.extend(opp.get("signal_drivers")[:2] or [])
        elif norm_outcome == "NO":
            useful_evidence.extend(opp.get("counterarguments")[:2] or [])

        self.store.update_smart_money_opportunity_outcome(
            opp_id,
            status="VOIDED" if norm_outcome == "VOID" else "RESOLVED",
            outcome_result=norm_outcome,
            resolved_at=now,
        )

        record = self.store.insert_smart_money_learning_record(
            {
                "record_id": f"SMLRN-{uuid.uuid4().hex[:10].upper()}",
                "opp_id": opp_id,
                "strategy_id": None,
                "linked_prediction_id": linked_pred_id,
                "dataset_split": split,
                "quarantined_from_tuning": is_test,
                "forecast_correct": forecast_correct,
                "simulated_trade_pnl_pct": simulated_trade_pnl_pct,
                "entry_quality": entry_quality.strip().upper(),
                "exit_quality": exit_quality.strip().upper(),
                "risk_assessment_accurate": risk_accurate,
                "useful_evidence": useful_evidence,
                "analyst_evaluations": analyst_evals,
                "brier_score": brier,
                "notes": (
                    f"[TEST SPLIT QUARANTINED — audit only, zero tuning applied] {notes}".strip()
                    if is_test
                    else (notes or f"Resolved as {norm_outcome} by {operator}")
                ),
                "evaluated_at": now,
            }
        )
        return {
            "record": record,
            "analyst_weights_updated": (not is_test) and (norm_outcome != "VOID"),
            "quarantined_from_tuning": is_test,
            "analyst_weights": weights,
        }

    def summarize_learning_accuracy(self) -> dict[str, Any]:
        records = self.store.list_smart_money_learning_records(limit=200)
        eligible_samples = self._eligible_calibration_samples()
        eligible_pairs = _walk_forward_calibration_pairs(eligible_samples)
        resolved = [
            r for r in records
            if r.get("brier_score") is not None
            and not r.get("quarantined_from_tuning")
            and str(r.get("dataset_split") or "").upper() == "VALIDATION"
        ]
        briers = [float(r["brier_score"]) for r in resolved]
        correct_cnt = sum(1 for r in resolved if r.get("forecast_correct") is True)
        pnl_vals = [float(r["simulated_trade_pnl_pct"]) for r in resolved if isinstance(r.get("simulated_trade_pnl_pct"), (int, float))]

        canonical_roles = (
            "SMART_MONEY_ANALYST",
            "TECHNICAL_ANALYST",
            "LIQUIDITY_ANALYST",
            "CONTRARIAN_ANALYST",
            "HISTORICAL_ANALYST",
            "RISK_ANALYST",
            "FORECAST_EVALUATOR",
        )
        analyst_stats: dict[str, dict[str, Any]] = {
            role: {"correct": 0, "total": 0} for role in canonical_roles
        }
        for rec in resolved:
            for ae in rec.get("analyst_evaluations") or []:
                role = str(ae.get("agent_role") or "")
                aligned = ae.get("aligned_with_outcome")
                if not role or aligned is None:
                    continue
                st = analyst_stats.setdefault(role, {"correct": 0, "total": 0})
                st["total"] += 1
                if aligned:
                    st["correct"] += 1

        weights = self.get_analyst_accuracy_weights()
        analyst_board = [
            {
                "agent_role": role,
                "accuracy_pct": round((st["correct"] / st["total"]) * 100.0, 1) if st["total"] > 0 else None,
                "sample_size": st["total"],
                "current_weight": weights.get(role, 1.0),
            }
            for role, st in sorted(analyst_stats.items())
        ]

        return {
            "total_records": len(records),
            "resolved_count": len(resolved),
            "quarantined_test_count": sum(1 for r in records if r.get("quarantined_from_tuning")),
            "accuracy_pct": round((correct_cnt / len(resolved)) * 100.0, 2) if resolved else None,
            "mean_brier_score": round(statistics.mean(briers), 4) if briers else None,
            "calibration_metrics": _calibration_metrics(eligible_pairs),
            "calibration_method": "regularized_platt" if _platt_parameters(self._eligible_calibration_pairs()) else "identity_insufficient_samples",
            "calibration_min_samples": CALIBRATION_MIN_SAMPLES,
            "avg_simulated_pnl_pct": round(statistics.mean(pnl_vals), 3) if pnl_vals else None,
            "analyst_scorecard": analyst_board,
            "analyst_weights": weights,
        }
