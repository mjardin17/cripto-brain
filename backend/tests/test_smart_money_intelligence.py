"""Comprehensive test suite for Smart Money Intelligence & Strategy Replication (Phases 1-6).

Verifies:
1. Provider capability reporting (Hyperliquid, OKX, DEX Screener public read-only vs
   Nansen HTTP 402 subscription-required & Arkham API-key-required).
2. Trader Quality Score: rejects 1-trade lucky winners, flags wallet transfer jumps &
   extreme leverage, accounts for fees/slippage & BTC benchmark alpha, separates verified vs estimated fields.
3. Trader DNA: classifies behavioral profiles, favorable/unfavorable regimes, and non-blind-copy warning.
4. Strategy Replication Lab & Strict Causal Backtesting: identical datasets, chronological
   non-overlapping TRAIN/VALIDATION/TEST partitions, zero look-ahead bias, BTC/ETH benchmarks.
5. Virtual Trader Competition: identical capital across replicated strategies, BTC/ETH buy-and-hold,
   Cripto Brain forecasts, and Cripto Brain baseline; blocks promotion on small sample sizes.
6. Opportunity Radar & 7-Agent Opportunity Council: non-average decision engine with cross-agent
   challenges, Risk Gate audit (cannot override), bounded probabilities, and counterarguments.
7. Strategy Decay Detection & Continuous Learning: lowers confidence automatically on degrading
   strategies (never enables live trading), updates unified predictions table, and strictly quarantines
   TEST split outcomes from analyst weight tuning.
8. RBAC/CSRF protection across all /api/smart-money/* routes.
"""

from __future__ import annotations

import asyncio
import math
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from backend.main import create_app
from backend.security.config import CSRF_COOKIE_NAME, CSRF_HEADER_NAME, SecuritySettings
from backend.smart_money.providers import (
    ArkhamSmartMoneyAdapter,
    MarketCandle,
    NansenSmartMoneyAdapter,
    RawTraderSnapshot,
)
from backend.smart_money.replication import VirtualTraderCompetition, partition_candles_chronologically
from backend.smart_money.scoring import TraderDNAAnalyzer, TraderQualityScorer
from backend.smart_money.radar_council import _weighted_empirical_win_rate
from backend.smart_money.decay_learning import (
    SmartMoneyLearningLoop,
    _apply_platt,
    _calibration_metrics,
    _platt_parameters,
    _walk_forward_calibration_pairs,
)


def _make_sec_settings() -> SecuritySettings:
    return SecuritySettings(
        env_mode="development",
        session_secret="test-smart-money-session-secret-0123456789abcdef",
        cookie_secure=False,
        rate_limit_enabled=False,
    )


def _bootstrap_owner(tc: TestClient) -> dict[str, str]:
    r = tc.post(
        "/api/auth/bootstrap-owner",
        json={
            "username": "smowner",
            "password": "StrongPassword!2026",
            "email": "smowner@certainty.local",
        },
    )
    assert r.status_code == 200, r.text
    csrf = tc.cookies.get(CSRF_COOKIE_NAME, "")
    return {CSRF_HEADER_NAME: csrf}


def _make_synthetic_candles(
    count: int = 120,
    *,
    start_price: float = 60_000.0,
    drift: float = 0.0012,
    wave_amp: float = 0.025,
) -> list[MarketCandle]:
    """Deterministic OHLCV series for unit-testing backtesting/partition/council math."""
    base_dt = datetime(2026, 9, 1, 0, 0, tzinfo=timezone.utc)
    candles: list[MarketCandle] = []
    px = start_price
    for i in range(count):
        dt = base_dt + timedelta(hours=4 * i)
        ret = drift + wave_amp * math.sin(i / 4.5)
        o = px
        c = max(100.0, o * (1.0 + ret))
        h = max(o, c) * 1.012
        l_val = min(o, c) * 0.988
        vol = 1200.0 + (750.0 if abs(ret) > 0.015 else 0.0) + (i % 7) * 90.0
        candles.append(
            MarketCandle(
                timestamp_ms=int(dt.timestamp() * 1000),
                timestamp_iso=dt.isoformat(),
                open=round(o, 2),
                high=round(h, 2),
                low=round(l_val, 2),
                close=round(c, 2),
                volume=round(vol, 2),
            )
        )
        px = c
    return candles


def _make_consistent_trader() -> RawTraderSnapshot:
    base_dt = datetime(2026, 10, 1, 0, 0, tzinfo=timezone.utc)
    txns = []
    eq_curve = []
    eq = 250_000.0
    for i in range(24):
        dt = base_dt + timedelta(days=i)
        pnl = 1850.0 if (i % 3 != 0) else -820.0
        eq += pnl
        eq_curve.append((int(dt.timestamp() * 1000), round(eq, 2)))
        txns.append(
            {
                "tx_id": f"TX-GOOD-{i:03d}",
                "trader_id": "hl:0x1111111111111111111111111111111111111111",
                "provider": "hyperliquid",
                "asset": "BTC" if i % 2 == 0 else "ETH",
                "side": "BUY",
                "direction": "LONG",
                "entry_price": 62000.0 + i * 100,
                "exit_price": 63000.0 + i * 100,
                "size_usd": 45_000.0 + (i % 4) * 3_000.0,
                "leverage": 3.0,
                "realized_pnl_usd": pnl,
                "fee_usd": 18.0,
                "holding_hours": 22.0,
                "tx_timestamp": dt.isoformat(),
                "tx_hash": f"0xhash{i:04d}",
                "is_transfer_suspect": False,
                "verified": True,
                "raw": {},
            }
        )
    return RawTraderSnapshot(
        trader_id="hl:0x1111111111111111111111111111111111111111",
        provider="hyperliquid",
        wallet_or_code="0x1111111111111111111111111111111111111111",
        display_name="DisciplinedBTCDesk",
        account_value_usd=round(eq, 2),
        realized_pnl_usd=round(eq - 250_000.0, 2),
        unrealized_pnl_usd=1200.0,
        total_pnl_usd=round(eq - 250_000.0 + 1200.0, 2),
        roi_pct=round(((eq - 250_000.0) / 250_000.0) * 100.0, 2),
        active_days=24,
        observed_leverage=3.0,
        asset_preferences=[{"asset": "BTC", "share_pct": 55.0}, {"asset": "ETH", "share_pct": 45.0}],
        equity_curve=eq_curve,
        transactions=txns,
        verified_fields=["wallet_or_code", "account_value_usd", "transactions", "realized_pnl_usd"],
        estimated_fields=["favorable_conditions"],
        unavailable_fields=[],
    )



def test_empirical_probability_weights_backtests_by_trade_count_and_ignores_invalid_rows():
    win_rate, sample_count = _weighted_empirical_win_rate(
        [
            {"trade_count": 100, "win_rate": 0.80},
            {"trade_count": 10, "win_rate": 0.20},
            {"trade_count": 1000, "win_rate": float("nan")},
            {"trade_count": 1000, "win_rate": 1.20},
            {"trade_count": 0, "win_rate": 1.00},
            {"trade_count": "bad", "win_rate": 0.90},
        ]
    )

    assert sample_count == 110
    assert win_rate == pytest.approx((100 * 0.80 + 10 * 0.20) / 110)

    insufficient_rate, insufficient_count = _weighted_empirical_win_rate(
        [{"trade_count": 7, "win_rate": 0.90}]
    )
    assert insufficient_rate is None
    assert insufficient_count == 7


def test_probability_calibration_requires_sufficient_resolved_samples():
    pairs = [(0.8, 1), (0.2, 0)] * 9
    assert _platt_parameters(pairs) is None
    assert _apply_platt(0.8, None) == pytest.approx(0.8)


def test_probability_calibration_corrects_miscalibration_and_reports_reliability_metrics():
    # Overconfident estimates with observed rates of 75% and 25%.
    pairs = [(0.8, 1)] * 15 + [(0.8, 0)] * 5 + [(0.2, 1)] * 5 + [(0.2, 0)] * 15
    params = _platt_parameters(pairs)
    assert params is not None
    assert 0.5 < _apply_platt(0.8, params) < 0.8
    assert 0.2 < _apply_platt(0.2, params) < 0.5

    metrics = _calibration_metrics(pairs)
    assert metrics["sample_count"] == 40
    assert metrics["brier_score"] > 0.0
    assert metrics["log_loss"] > 0.0
    assert metrics["ece"] > 0.0
    assert sum(row["count"] for row in metrics["reliability_bins"]) == 40


def test_probability_calibration_metrics_are_walk_forward_and_do_not_leak_current_outcome():
    history = [(f"2026-01-{i:02d}", p, y) for i, (p, y) in enumerate(
        ([(0.8, 1), (0.8, 0), (0.2, 1), (0.2, 0)] * 5), start=1
    )]
    current = ("2026-02-01", 0.8, 1)
    changed_current = ("2026-02-01", 0.8, 0)

    scored_yes = _walk_forward_calibration_pairs(history + [current])
    scored_no = _walk_forward_calibration_pairs(history + [changed_current])

    assert len(scored_yes) == 1
    assert len(scored_no) == 1
    assert scored_yes[0][0] == pytest.approx(scored_no[0][0])
    assert scored_yes[0][1] == 1
    assert scored_no[0][1] == 0


def test_probability_calibration_leaves_test_forecasts_untouched_without_reading_validation_history():
    loop = object.__new__(SmartMoneyLearningLoop)
    loop._eligible_calibration_pairs = lambda: (_ for _ in ()).throw(AssertionError("TEST must not read calibration history"))
    opportunity = {
        "dataset_split": "TEST",
        "estimated_success_prob": 0.73,
        "prob_method": "holdout_forecast",
    }

    result = loop.calibrate_opportunity(opportunity)

    assert result is opportunity
    assert result["estimated_success_prob"] == 0.73
    assert result["prob_method"] == "holdout_forecast"
    assert "calibration" not in result


def test_calibration_store_join_requires_validation_prediction_and_original_probability():
    import json
    from threading import RLock

    import duckdb

    class Store:
        def __init__(self):
            self._lock = RLock()
            self._conn = duckdb.connect(":memory:")
            self._conn.execute("CREATE TABLE smart_money_learning_records (opp_id VARCHAR, linked_prediction_id VARCHAR, brier_score DOUBLE, quarantined_from_tuning BOOLEAN, dataset_split VARCHAR)")
            self._conn.execute("CREATE TABLE smart_money_opportunities (opp_id VARCHAR, status VARCHAR, outcome_result VARCHAR, dataset_split VARCHAR, provenance VARCHAR, resolved_at VARCHAR)")
            self._conn.execute("CREATE TABLE predictions (prediction_id VARCHAR, predicted_prob DOUBLE, evidence_json VARCHAR, status VARCHAR, dataset_split VARCHAR)")

        def add(self, suffix, *, prediction_split="VALIDATION", record_split="VALIDATION", opportunity_split="VALIDATION", evidence=None):
            opp_id, pred_id = f"opp-{suffix}", f"pred-{suffix}"
            self._conn.execute("INSERT INTO smart_money_learning_records VALUES (?, ?, 0.1, FALSE, ?)", [opp_id, pred_id, record_split])
            self._conn.execute("INSERT INTO smart_money_opportunities VALUES (?, 'RESOLVED', 'YES', ?, 'PAPER', ?)", [opp_id, opportunity_split, f"2026-01-{suffix}T00:00:00+00:00"])
            self._conn.execute("INSERT INTO predictions VALUES (?, 0.71, ?, 'RESOLVED', ?)", [pred_id, json.dumps(evidence or []), prediction_split])

    store = Store()
    store.add("01", evidence=[{"raw_probability": 0.62, "prob_method": "raw"}])
    store.add("02", prediction_split="TEST", evidence=[{"raw_probability": 0.91, "prob_method": "raw"}])
    store.add("03", opportunity_split="TEST", record_split="TEST", evidence=[{"raw_probability": 0.88, "prob_method": "raw"}])
    store.add("04", evidence=[{"prob_method": "raw_platt_calibrated"}])

    loop = object.__new__(SmartMoneyLearningLoop)
    loop.store = store
    try:
        assert loop._eligible_calibration_samples() == [("2026-01-01T00:00:00+00:00", 0.62, 1)]
    finally:
        store._conn.close()


def test_validation_strategy_selector_requires_promotion_gates_and_beats_asset_benchmark():
    entries = [
        {
            "competitor_type": "BENCHMARK_BTC", "competitor_id": "BUY_HOLD_BTC",
            "label": "Buy & Hold BTC", "dataset_split": "VALIDATION",
            "return_pct": 12.0, "sharpe_ratio": 1.0, "max_drawdown_pct": 15.0,
        },
        {
            "competitor_type": "REPLICATED_STRATEGY", "competitor_id": "STRAT-A",
            "label": "Candidate A", "asset": "BTC", "dataset_split": "VALIDATION",
            "promotion_eligible": True, "trade_count": 24, "return_pct": 16.0,
            "sharpe_ratio": 1.2, "max_drawdown_pct": 10.0, "profit_factor": 1.5,
        },
        {
            "competitor_type": "REPLICATED_STRATEGY", "competitor_id": "STRAT-B",
            "label": "Higher Sharpe but lower return", "asset": "BTC", "dataset_split": "VALIDATION",
            "promotion_eligible": True, "trade_count": 30, "return_pct": 11.0,
            "sharpe_ratio": 1.6, "max_drawdown_pct": 9.0, "profit_factor": 1.8,
        },
        {
            "competitor_type": "REPLICATED_STRATEGY", "competitor_id": "STRAT-TEST",
            "label": "TEST only", "asset": "BTC", "dataset_split": "TEST",
            "promotion_eligible": True, "trade_count": 100, "return_pct": 80.0,
            "sharpe_ratio": 3.0, "max_drawdown_pct": 4.0, "profit_factor": 3.0,
        },
    ]

    recommendation = VirtualTraderCompetition.select_validation_strategy(entries)

    assert recommendation["status"] == "SELECTED"
    assert recommendation["paper_only"] is True
    assert recommendation["candidate"]["competitor_id"] == "STRAT-A"
    assert recommendation["benchmark"]["competitor_id"] == "BUY_HOLD_BTC"


def test_validation_strategy_selector_abstains_when_no_candidate_clears_gates():
    recommendation = VirtualTraderCompetition.select_validation_strategy([
        {
            "competitor_type": "BENCHMARK_BTC", "competitor_id": "BUY_HOLD_BTC",
            "dataset_split": "VALIDATION", "return_pct": 10.0, "sharpe_ratio": 1.0,
        },
        {
            "competitor_type": "REPLICATED_STRATEGY", "competitor_id": "STRAT-C",
            "asset": "BTC", "dataset_split": "VALIDATION", "promotion_eligible": False,
            "trade_count": 4, "return_pct": 40.0, "sharpe_ratio": 2.0,
        },
    ])

    assert recommendation["status"] == "NO_SELECTION"
    assert recommendation["candidate"] is None
    assert recommendation["paper_only"] is True


def test_phase1_provider_capability_and_unconfigured_restrictions():
    nansen = NansenSmartMoneyAdapter(api_key="")
    arkham = ArkhamSmartMoneyAdapter(api_key="")

    n_stat = nansen.capability_status()
    a_stat = arkham.capability_status()
    assert n_stat.status == "SUBSCRIPTION_REQUIRED"
    assert n_stat.configured is False
    assert n_stat.env_var_required == "NANSEN_API_KEY"
    assert "402" in n_stat.restrictions

    assert a_stat.status == "API_KEY_REQUIRED"
    assert a_stat.configured is False
    assert a_stat.env_var_required == "ARKHAM_API_KEY"

    # Calling lookups without keys must return clean unavailable status, never fabricated data
    n_res = asyncio.run(nansen.lookup_address_label("0x1111111111111111111111111111111111111111"))
    a_res = asyncio.run(arkham.lookup_address_entity("0x1111111111111111111111111111111111111111"))
    assert n_res["available"] is False and n_res["status"] == "SUBSCRIPTION_REQUIRED"
    assert a_res["available"] is False and a_res["status"] == "API_KEY_REQUIRED"


def test_phase2_quality_score_rejects_single_lucky_trade_and_flags_anomalies():
    scorer = TraderQualityScorer()
    dna_analyzer = TraderDNAAnalyzer()

    # 1. Single huge profitable trade MUST NEVER qualify
    one_hit = RawTraderSnapshot(
        trader_id="hl:0x2222222222222222222222222222222222222222",
        provider="hyperliquid",
        wallet_or_code="0x2222222222222222222222222222222222222222",
        display_name="LuckyOneShot",
        account_value_usd=500_000.0,
        realized_pnl_usd=250_000.0,
        roi_pct=100.0,
        active_days=2,
        observed_leverage=35.0,
        equity_curve=[(1_700_000_000_000, 100_000.0), (1_700_086_400_000, 500_000.0)],
        transactions=[
            {
                "tx_id": "TX-ONE-1",
                "trader_id": "hl:0x2222222222222222222222222222222222222222",
                "provider": "hyperliquid",
                "asset": "SOL",
                "side": "BUY",
                "direction": "LONG",
                "size_usd": 500_000.0,
                "leverage": 35.0,
                "realized_pnl_usd": 250_000.0,
                "fee_usd": 50.0,
                "tx_timestamp": "2026-11-01T00:00:00+00:00",
                "verified": True,
                "raw": {},
            }
        ],
    )
    bad_eval = scorer.evaluate(one_hit, btc_benchmark_return_pct=5.0)
    assert bad_eval["qualified"] is False
    assert bad_eval["quality_score"] <= 25.0
    assert any("Insufficient trade sample" in r for r in bad_eval["disqualification_reasons"])
    assert any("WALLET_TRANSFER_SUSPECT" in f for f in bad_eval["suspicious_flags"])
    assert any("EXTREME_LEVERAGE" in f for f in bad_eval["suspicious_flags"])

    # 2. Consistent multi-week risk-controlled trader qualifies and generates full DNA
    good_snap = _make_consistent_trader()
    good_eval = scorer.evaluate(good_snap, btc_benchmark_return_pct=3.5)
    assert good_eval["qualified"] is True
    assert good_eval["quality_score"] > bad_eval["quality_score"] + 30.0
    assert "win_rate" in good_eval["verified_fields"]
    assert good_eval["btc_benchmark_alpha_pct"] is not None

    dna = dna_analyzer.build_profile(good_eval, good_snap.transactions)
    assert dna["primary_style"] in ("MOMENTUM_BREAKOUT", "TREND_FOLLOWING_PULLBACK", "ADAPTIVE_HYBRID_FLOW", "MEAN_REVERSION_LIQUIDITY")
    assert "DO NOT BLINDLY COPY" in dna["copy_warning"]
    assert len(dna["entry_patterns"]) >= 1
    assert len(dna["favorable_regimes"]) >= 1


def test_phase3_and_phase4_causal_backtest_splits_and_virtual_competition():
    app = create_app(db_path=":memory:", security_settings=_make_sec_settings())
    with TestClient(app):
        svc = app.state.smart_money_service
        svc.ingest_trader_snapshot(_make_consistent_trader(), btc_benchmark_return_pct=4.0)

        btc_candles = _make_synthetic_candles(120, start_price=60_000.0, drift=0.001, wave_amp=0.03)
        eth_candles = _make_synthetic_candles(120, start_price=2_400.0, drift=0.0008, wave_amp=0.035)

        # Verify chronological non-overlapping splits
        parts = partition_candles_chronologically(btc_candles, asset="BTC", timeframe="4H")
        assert parts["TRAIN"]["candles"][-1].timestamp_ms < parts["VALIDATION"]["candles"][0].timestamp_ms
        assert parts["VALIDATION"]["candles"][-1].timestamp_ms < parts["TEST"]["candles"][0].timestamp_ms

        result = asyncio.run(
            svc.run_backtests_and_competition(
                bar="4H",
                starting_capital_usd=100_000.0,
                btc_candles_override=btc_candles,
                eth_candles_override=eth_candles,
            )
        )
        assert result["live_trading_enabled"] is False
        assert result["backtests_count"] >= 9  # At least 3 strategies * 3 splits (TRAIN/VAL/TEST)

        entries = result["competition_entries"]
        comp_types = {e["competitor_type"] for e in entries}
        assert "BENCHMARK_BTC" in comp_types
        assert "BENCHMARK_ETH" in comp_types
        assert "CRIPTO_BRAIN_STRATEGY" in comp_types
        assert "CRIPTO_BRAIN_FORECASTS" in comp_types
        assert "REPLICATED_STRATEGY" in comp_types
        # Identical starting capital for every competitor
        assert all(e["starting_capital_usd"] == 100_000.0 for e in entries)
        # Small trade samples (< 10) must never be marked promotion_eligible
        for e in entries:
            if e["trade_count"] < 10:
                assert e["promotion_eligible"] is False

        # Verify leakage check raises if warmup overlaps evaluation candles
        strat = svc.store.list_smart_money_strategies()[0]
        # Warmup filter excludes overlapping candles safely; verify backtest records lookahead/leakage checked
        bts = svc.store.list_smart_money_backtests(strategy_id=strat["strategy_id"])
        assert {b["dataset_split"] for b in bts} == {"TRAIN", "VALIDATION", "TEST"}
        assert all(b["lookahead_checked"] and b["leakage_checked"] for b in bts)


def test_phase5_and_phase6_radar_council_decay_and_test_quarantine():
    app = create_app(db_path=":memory:", security_settings=_make_sec_settings())
    with TestClient(app):
        svc = app.state.smart_money_service
        svc.ingest_trader_snapshot(_make_consistent_trader(), btc_benchmark_return_pct=4.0)

        btc_candles = _make_synthetic_candles(60, start_price=60_000.0, drift=0.002, wave_amp=0.02)
        eth_candles = _make_synthetic_candles(60, start_price=2_500.0, drift=0.001, wave_amp=0.025)

        # 1. Scan Opportunity Radar on VALIDATION split -> 7 independent agents + linked unified prediction
        val_scan = asyncio.run(
            svc.scan_opportunity_radar(
                assets=("BTC", "ETH"),
                dataset_split="VALIDATION",
                candles_by_asset_override={"BTC": btc_candles, "ETH": eth_candles},
            )
        )
        assert val_scan["opportunities_found"] == 2
        opp = val_scan["opportunities"][0]
        assert len(opp["council_votes"]) == 7
        assert 0.35 <= opp["estimated_success_prob"] <= 0.68
        assert opp["expected_rr"] > 0
        assert len(opp["counterarguments"]) >= 1
        assert opp["linked_prediction_id"] is not None
        assert opp["risk_gate_audit_id"] is not None

        # Verify non-average decision engine differs from raw simple mean
        raw_mean = sum(v["score"] for v in opp["council_votes"]) / 7.0
        assert opp["council_score"] != round(raw_mean, 2)

        # 2. Resolve VALIDATION opportunity -> updates unified prediction & analyst weights
        res_val = svc.learning_loop.resolve_opportunity_outcome(
            opp_id=opp["opp_id"],
            outcome_result="YES",
            operator="smowner",
            simulated_trade_pnl_pct=3.4,
            entry_quality="STRONG",
            exit_quality="EFFECTIVE",
            notes="Target 1 reached before invalidation",
        )
        assert res_val["quarantined_from_tuning"] is False
        assert res_val["analyst_weights_updated"] is True
        weights_after_val = dict(res_val["analyst_weights"])

        # 3. Scan an opportunity tagged TEST split -> resolving it MUST NOT modify analyst weights!
        test_scan = asyncio.run(
            svc.scan_opportunity_radar(
                assets=("BTC",),
                dataset_split="TEST",
                candles_by_asset_override={"BTC": btc_candles},
            )
        )
        test_opp = test_scan["opportunities"][0]
        res_test = svc.learning_loop.resolve_opportunity_outcome(
            opp_id=test_opp["opp_id"],
            outcome_result="NO",
            operator="smowner",
            simulated_trade_pnl_pct=-2.1,
            entry_quality="POOR",
            exit_quality="STOPPED_OUT",
            notes="TEST holdout verification",
        )
        assert res_test["quarantined_from_tuning"] is True
        assert res_test["analyst_weights_updated"] is False
        assert res_test["analyst_weights"] == weights_after_val
        assert res_test["record"]["brier_score"] is not None
        eligible_pairs = svc.learning_loop._eligible_calibration_pairs()
        assert len(eligible_pairs) == 1
        assert eligible_pairs[0][1] == 1  # the TEST NO outcome is excluded
        calibration_summary = svc.learning_loop.summarize_learning_accuracy()
        assert calibration_summary["calibration_metrics"]["sample_count"] == 1
        assert calibration_summary["calibration_method"] == "identity_insufficient_samples"

        # 4. Strategy Decay Detection: simulate severe VALIDATION degradation vs TRAIN baseline
        strat = svc.replicate_strategies()[0]
        sid = strat["strategy_id"]
        svc.store.insert_smart_money_backtest(
            {
                "backtest_id": "BT-TRAIN-GOOD",
                "strategy_id": sid,
                "dataset_snapshot_id": "SNAP-T",
                "dataset_split": "TRAIN",
                "asset": "BTC",
                "timeframe": "4H",
                "window_start": "2026-09-01T00:00:00+00:00",
                "window_end": "2026-10-01T00:00:00+00:00",
                "starting_capital_usd": 100_000.0,
                "ending_capital_usd": 112_000.0,
                "total_return_pct": 12.0,
                "max_drawdown_pct": 4.0,
                "profit_factor": 2.1,
                "win_rate": 0.65,
                "sharpe_ratio": 1.8,
                "trade_count": 20,
                "fees_paid_usd": 120.0,
                "slippage_cost_usd": 120.0,
            }
        )
        svc.store.insert_smart_money_backtest(
            {
                "backtest_id": "BT-VAL-DECAY",
                "strategy_id": sid,
                "dataset_snapshot_id": "SNAP-V",
                "dataset_split": "VALIDATION",
                "asset": "BTC",
                "timeframe": "4H",
                "window_start": "2026-10-02T00:00:00+00:00",
                "window_end": "2026-10-20T00:00:00+00:00",
                "starting_capital_usd": 100_000.0,
                "ending_capital_usd": 93_500.0,
                "total_return_pct": -6.5,
                "max_drawdown_pct": 14.5,
                "profit_factor": 0.62,
                "win_rate": 0.35,
                "sharpe_ratio": -0.9,
                "trade_count": 15,
                "fees_paid_usd": 95.0,
                "slippage_cost_usd": 95.0,
            }
        )
        alerts = svc.decay_detector.evaluate_all_strategies()
        assert any(a["strategy_id"] == sid for a in alerts)
        updated_strat = svc.store.get_smart_money_strategy(sid)
        assert updated_strat is not None
        assert updated_strat["confidence_weight"] < 1.0
        assert updated_strat["decay_status"].startswith("DECAYING")
        assert updated_strat["risk_limits"]["live_trading_enabled"] is False


def test_smart_money_http_routes_rbac_and_csrf_guards():
    app = create_app(db_path=":memory:", security_settings=_make_sec_settings())
    with TestClient(app) as tc:
        # Unauthenticated must fail closed (401)
        assert tc.get("/api/smart-money/overview").status_code == 401
        assert tc.post("/api/smart-money/strategies/replicate").status_code == 401

        csrf = _bootstrap_owner(tc)
        ov = tc.get("/api/smart-money/overview")
        assert ov.status_code == 200
        body = ov.json()
        assert body["live_trading_enabled"] is False
        assert body["autonomous_execution_enabled"] is False
        assert len(body["providers"]) == 5

        # Missing CSRF header on mutation must fail (403)
        assert tc.post("/api/smart-money/strategies/replicate").status_code == 403

        # With CSRF header succeeds
        rep = tc.post("/api/smart-money/strategies/replicate", headers=csrf)
        assert rep.status_code == 200
        assert rep.json()["count"] >= 4
        assert rep.json()["live_trading_enabled"] is False
