"""Unified Smart Money Intelligence & Strategy Replication Orchestrator Service.

Coordinates Phases 1–6 cleanly inside Cripto Brain without duplicating databases,
learning loops, or bypassing the Deterministic Risk Gate (`live_trading_enabled = False`).
"""

from __future__ import annotations

import asyncio
from typing import Any

from backend.intelligence.probability import ProbabilityIntelligenceEngine
from backend.risk_gate.engine import DeterministicRiskGate
from backend.smart_money.decay_learning import SmartMoneyLearningLoop, StrategyDecayDetector
from backend.smart_money.providers import (
    MarketCandle,
    RawTraderSnapshot,
    SmartMoneyProviderHub,
    utc_now_iso,
)
from backend.smart_money.radar_council import OpportunityCouncil, OpportunityRadarEngine
from backend.smart_money.replication import (
    DEFAULT_STARTING_CAPITAL_USD,
    StrategyReplicationLab,
    StrictBacktestEngine,
    VirtualTraderCompetition,
    partition_candles_chronologically,
)
from backend.smart_money.scoring import TraderDNAAnalyzer, TraderQualityScorer
from backend.storage.duckdb_store import DuckDBStore


class SmartMoneyIntelligenceService:
    """High-level service facade mounted at `app.state.smart_money_service`."""

    def __init__(
        self,
        *,
        store: DuckDBStore,
        risk_gate: DeterministicRiskGate,
        prob_engine: ProbabilityIntelligenceEngine,
        provider_hub: SmartMoneyProviderHub | None = None,
    ) -> None:
        self.store = store
        self.risk_gate = risk_gate
        self.prob_engine = prob_engine
        self.providers = provider_hub or SmartMoneyProviderHub()
        self.scorer = TraderQualityScorer()
        self.dna_analyzer = TraderDNAAnalyzer()
        self.replication_lab = StrategyReplicationLab()
        self.backtester = StrictBacktestEngine()
        self.competition = VirtualTraderCompetition(self.backtester)
        self.council = OpportunityCouncil()
        self.radar = OpportunityRadarEngine(risk_gate=risk_gate, council=self.council)
        self.decay_detector = StrategyDecayDetector(store=store)
        self.learning_loop = SmartMoneyLearningLoop(store=store, prob_engine=prob_engine)
        self._last_dex_anomalies: list[dict[str, Any]] = []
        self._last_hl_contexts: list[dict[str, Any]] = []

    def get_provider_statuses(self) -> list[dict[str, Any]]:
        return self.providers.get_provider_statuses()

    async def discover_smart_money(
        self,
        *,
        hl_limit: int = 4,
        okx_limit: int = 4,
        include_dex_anomalies: bool = True,
    ) -> dict[str, Any]:
        """Phase 1 + Phase 2: Discover live traders across authorized public APIs, score them, and build DNA."""
        errors: list[dict[str, str]] = []
        raw_snapshots: list[RawTraderSnapshot] = []

        # Fetch BTC benchmark 30-day return for Trader Quality Score alpha calculation
        btc_benchmark_ret: float | None = None
        try:
            btc_candles, _ = await self.providers.fetch_market_candles("BTC", bar="4H", limit=180)
            if len(btc_candles) >= 2:
                btc_benchmark_ret = self.backtester.buy_and_hold_return_pct(btc_candles)
        except Exception as exc:
            errors.append({"provider": "btc_benchmark", "error": str(exc)})

        # 1. Hyperliquid public leaderboard + fills + portfolio
        if hl_limit > 0:
            try:
                lb_rows = await self.providers.hyperliquid.discover_leaderboard_rows(limit=hl_limit)
                for row in lb_rows:
                    addr = str(row.get("ethAddress") or "")
                    if not addr:
                        continue
                    try:
                        snap = await self.providers.hyperliquid.fetch_trader_snapshot(
                            addr, leaderboard_row=row, max_fills=80
                        )
                        # Enrich entity label if Arkham is configured
                        if self.providers.arkham.configured:
                            ark = await self.providers.arkham.lookup_address_entity(addr)
                            if ark.get("available") and ark.get("entity_label"):
                                snap.entity_label = str(ark["entity_label"])
                                snap.verified_fields.append("entity_label")
                        raw_snapshots.append(snap)
                    except Exception as inner_exc:
                        errors.append({"provider": "hyperliquid", "error": f"{addr[:10]}: {inner_exc}"})
            except Exception as exc:
                errors.append({"provider": "hyperliquid", "error": str(exc)})

        # 2. OKX public lead traders + closed history + stats
        if okx_limit > 0:
            try:
                okx_snaps = await self.providers.okx.discover_lead_traders(limit=okx_limit)
                raw_snapshots.extend(okx_snaps)
            except Exception as exc:
                errors.append({"provider": "okx", "error": str(exc)})

        # 3. DEX Screener market anomalies & Hyperliquid perp contexts
        if include_dex_anomalies:
            try:
                self._last_dex_anomalies = await self.providers.dexscreener.fetch_market_anomalies(limit=8)
            except Exception as exc:
                errors.append({"provider": "dexscreener", "error": str(exc)})
            try:
                self._last_hl_contexts = await self.providers.hyperliquid.fetch_market_contexts(coins=("BTC", "ETH", "SOL"))
            except Exception as exc:
                errors.append({"provider": "hyperliquid_ctx", "error": str(exc)})

        persisted_traders: list[dict[str, Any]] = []
        persisted_dna: list[dict[str, Any]] = []
        total_txns = 0
        for snap in raw_snapshots:
            evaluated = self.scorer.evaluate(snap, btc_benchmark_return_pct=btc_benchmark_ret)
            saved_t = self.store.upsert_smart_money_trader(evaluated)
            tx_cnt = self.store.upsert_smart_money_transactions(snap.transactions)
            total_txns += tx_cnt
            dna = self.dna_analyzer.build_profile(saved_t, snap.transactions)
            saved_dna = self.store.upsert_smart_money_dna(dna)
            persisted_traders.append(saved_t)
            persisted_dna.append(saved_dna)

        return {
            "discovered_count": len(persisted_traders),
            "qualified_count": sum(1 for t in persisted_traders if t.get("qualified")),
            "transactions_ingested": total_txns,
            "btc_benchmark_return_pct": btc_benchmark_ret,
            "provider_statuses": self.get_provider_statuses(),
            "dex_anomalies": self._last_dex_anomalies,
            "perp_contexts": self._last_hl_contexts,
            "traders": persisted_traders,
            "errors": errors,
            "completed_at": utc_now_iso(),
        }

    def ingest_trader_snapshot(
        self,
        snap: RawTraderSnapshot,
        *,
        btc_benchmark_return_pct: float | None = None,
    ) -> dict[str, Any]:
        """Deterministic synchronous ingestion helper (used by tests & authorized webhook/adapters)."""
        evaluated = self.scorer.evaluate(snap, btc_benchmark_return_pct=btc_benchmark_return_pct)
        saved_t = self.store.upsert_smart_money_trader(evaluated)
        self.store.upsert_smart_money_transactions(snap.transactions)
        dna = self.dna_analyzer.build_profile(saved_t, snap.transactions)
        saved_dna = self.store.upsert_smart_money_dna(dna)
        return {"trader": saved_t, "dna": saved_dna}

    def replicate_strategies(self) -> list[dict[str, Any]]:
        """Phase 3: Build explicit rule-based candidate strategies from tracked/qualified Trader DNA."""
        traders = self.store.list_smart_money_traders(limit=50)
        dna_list = self.store.list_smart_money_dna_profiles(limit=50)
        dna_map = {d["trader_id"]: d for d in dna_list}
        built = self.replication_lab.build_strategies_from_traders(traders, dna_map)
        saved: list[dict[str, Any]] = []
        for s in built:
            saved.append(self.store.upsert_smart_money_strategy(s))
        return saved

    async def run_backtests_and_competition(
        self,
        *,
        bar: str = "4H",
        candle_limit: int = 180,
        starting_capital_usd: float = DEFAULT_STARTING_CAPITAL_USD,
        btc_candles_override: list[MarketCandle] | None = None,
        eth_candles_override: list[MarketCandle] | None = None,
    ) -> dict[str, Any]:
        """Phases 3 & 4: Run identical-dataset TRAIN/VALIDATION/TEST backtests & Virtual Trader Competition."""
        strategies = self.store.list_smart_money_strategies(limit=30)
        if not strategies:
            strategies = self.replicate_strategies()

        if btc_candles_override is not None:
            btc_candles = btc_candles_override
            btc_source = "injected_verified_candles"
        else:
            btc_candles, btc_source = await self.providers.fetch_market_candles("BTC", bar=bar, limit=candle_limit)

        if eth_candles_override is not None:
            eth_candles = eth_candles_override
            eth_source = "injected_verified_candles"
        else:
            eth_candles, eth_source = await self.providers.fetch_market_candles("ETH", bar=bar, limit=candle_limit)

        if len(btc_candles) < 30:
            raise ValueError(
                f"Real historical BTC candles unavailable or insufficient ({len(btc_candles)} < 30); refusing to fabricate market history"
            )

        btc_parts = partition_candles_chronologically(btc_candles, asset="BTC", timeframe=bar)
        eth_parts = (
            partition_candles_chronologically(eth_candles, asset="ETH", timeframe=bar)
            if len(eth_candles) >= 30
            else None
        )

        # Register dataset snapshots inside Cripto Brain's existing dataset_snapshots table
        for split_name in ("TRAIN", "VALIDATION", "TEST"):
            p = btc_parts[split_name]
            existing = self.store.get_dataset_snapshot(p["dataset_snapshot_id"])
            if not existing:
                try:
                    self.prob_engine.register_dataset_snapshot(
                        dataset_snapshot_id=p["dataset_snapshot_id"],
                        dataset_version=p["dataset_version"],
                        snapshot_hash=p["snapshot_hash"],
                        split=split_name,
                        window_start=p["window_start"],
                        window_end=p["window_end"],
                        market_scope="smart_money_btc_ohlcv",
                        description=f"Smart Money {split_name} partition ({len(p['candles'])} candles)",
                        created_by="smart_money_replication_lab",
                    )
                except ValueError:
                    # Overlap with an older versioned snapshot is safely skipped without weakening split enforcement
                    pass

        all_backtests: list[dict[str, Any]] = []
        for strat in strategies:
            asset = str(strat.get("asset") or "BTC").upper()
            use_eth = asset == "ETH" and eth_parts is not None
            parts = eth_parts if use_eth else btc_parts
            assert parts is not None

            # TRAIN (no prior warmup)
            bt_train = self.backtester.run_backtest(
                strategy=strat,
                candles=parts["TRAIN"]["candles"],
                dataset_snapshot_id=parts["TRAIN"]["dataset_snapshot_id"],
                dataset_split="TRAIN",
                timeframe=bar,
                starting_capital_usd=starting_capital_usd,
                btc_candles=btc_parts["TRAIN"]["candles"],
                eth_candles=eth_parts["TRAIN"]["candles"] if eth_parts else None,
            )
            all_backtests.append(self.store.insert_smart_money_backtest(bt_train))

            # VALIDATION (strictly causal warmup from TRAIN only)
            bt_val = self.backtester.run_backtest(
                strategy=strat,
                candles=parts["VALIDATION"]["candles"],
                dataset_snapshot_id=parts["VALIDATION"]["dataset_snapshot_id"],
                dataset_split="VALIDATION",
                timeframe=bar,
                starting_capital_usd=starting_capital_usd,
                btc_candles=btc_parts["VALIDATION"]["candles"],
                eth_candles=eth_parts["VALIDATION"]["candles"] if eth_parts else None,
                warmup_candles=parts["TRAIN"]["candles"][-25:],
            )
            all_backtests.append(self.store.insert_smart_money_backtest(bt_val))

            # TEST (strictly quarantined out-of-sample holdout; never used for tuning/decay/selection)
            bt_test = self.backtester.run_backtest(
                strategy=strat,
                candles=parts["TEST"]["candles"],
                dataset_snapshot_id=parts["TEST"]["dataset_snapshot_id"],
                dataset_split="TEST",
                timeframe=bar,
                starting_capital_usd=starting_capital_usd,
                btc_candles=btc_parts["TEST"]["candles"],
                eth_candles=eth_parts["TEST"]["candles"] if eth_parts else None,
                warmup_candles=parts["VALIDATION"]["candles"][-25:],
            )
            all_backtests.append(self.store.insert_smart_money_backtest(bt_test))

        # Phase 4: Virtual Trader Competition on identical VALIDATION out-of-sample window
        preds = self.prob_engine.list_predictions(limit=100)
        comp_id, entries, _ = self.competition.run_competition(
            strategies=strategies,
            btc_candles=btc_parts["VALIDATION"]["candles"],
            eth_candles=eth_parts["VALIDATION"]["candles"] if eth_parts else [],
            dataset_snapshot_id=btc_parts["VALIDATION"]["dataset_snapshot_id"],
            dataset_split="VALIDATION",
            warmup_btc=btc_parts["TRAIN"]["candles"][-25:],
            warmup_eth=eth_parts["TRAIN"]["candles"][-25:] if eth_parts else None,
            cripto_brain_predictions=preds,
            starting_capital_usd=starting_capital_usd,
        )
        strategy_recommendation = self.competition.select_validation_strategy(entries)
        saved_entries = [self.store.insert_smart_money_competition_entry(e) for e in entries]

        # Phase 6: Automatically run Strategy Decay Detection after fresh TRAIN vs VALIDATION backtests
        decay_alerts = self.decay_detector.evaluate_all_strategies()

        return {
            "competition_id": comp_id,
            "data_sources": {"BTC": btc_source, "ETH": eth_source},
            "partitions": {
                k: {
                    "dataset_snapshot_id": v["dataset_snapshot_id"],
                    "snapshot_hash": v["snapshot_hash"],
                    "window_start": v["window_start"],
                    "window_end": v["window_end"],
                    "candle_count": len(v["candles"]),
                }
                for k, v in btc_parts.items()
            },
            "backtests_count": len(all_backtests),
            "competition_entries": saved_entries,
            "strategy_recommendation": strategy_recommendation,
            "decay_alerts_triggered": len(decay_alerts),
            "live_trading_enabled": False,
        }

    async def scan_opportunity_radar(
        self,
        *,
        assets: tuple[str, ...] = ("BTC", "ETH", "SOL"),
        dataset_split: str = "VALIDATION",
        candles_by_asset_override: dict[str, list[MarketCandle]] | None = None,
    ) -> dict[str, Any]:
        """Phase 5: Scan live Opportunity Radar, convene 7-agent Opportunity Council, and register predictions."""
        traders = self.store.list_smart_money_traders(limit=50)
        backtests = self.store.list_smart_money_backtests(limit=100)
        analyst_weights = self.learning_loop.get_analyst_accuracy_weights()

        hl_ctx_map: dict[str, dict[str, Any]] = {}
        try:
            ctxs = await self.providers.hyperliquid.fetch_market_contexts(coins=assets)
            self._last_hl_contexts = ctxs
            hl_ctx_map = {str(c["asset"]).upper(): c for c in ctxs}
        except Exception:
            hl_ctx_map = {str(c["asset"]).upper(): c for c in self._last_hl_contexts}

        if not self._last_dex_anomalies:
            try:
                self._last_dex_anomalies = await self.providers.dexscreener.fetch_market_anomalies(limit=8)
            except Exception:
                pass

        candles_map: dict[str, list[MarketCandle]] = {}
        if candles_by_asset_override is not None:
            candles_map = {k.upper(): v for k, v in candles_by_asset_override.items()}
        else:
            for asset in assets:
                try:
                    cands, _ = await self.providers.fetch_market_candles(asset, bar="4H", limit=80)
                    if cands:
                        candles_map[asset.upper()] = cands
                except Exception:
                    continue

        btc_candles = candles_map.get("BTC")
        created_opps: list[dict[str, Any]] = []
        for asset in assets:
            sym = asset.upper()
            cands = candles_map.get(sym) or []
            if len(cands) < 22:
                continue
            res = self.radar.evaluate_asset_opportunity(
                asset=sym,
                candles=cands,
                btc_candles=btc_candles,
                hl_ctx=hl_ctx_map.get(sym),
                dex_anomalies=self._last_dex_anomalies,
                traders=traders,
                backtests=backtests,
                analyst_accuracy_weights=analyst_weights,
                dataset_split=dataset_split,
            )
            if not res:
                continue
            opp = res["opportunity"]
            votes = res["votes"]
            # Link into Cripto Brain's unified ProbabilityIntelligenceEngine
            pred_id = self.learning_loop.register_opportunity_prediction(opp)
            opp["linked_prediction_id"] = pred_id
            saved = self.store.insert_smart_money_opportunity(opp, votes)
            created_opps.append(saved)

        return {
            "opportunities_found": len(created_opps),
            "opportunities": created_opps,
            "dex_anomalies": self._last_dex_anomalies,
            "perp_contexts": list(hl_ctx_map.values()),
            "scanned_at": utc_now_iso(),
        }

    def get_overview(self) -> dict[str, Any]:
        traders = self.store.list_smart_money_traders(limit=50)
        dna_profiles = self.store.list_smart_money_dna_profiles(limit=50)
        strategies = self.store.list_smart_money_strategies(limit=50)
        backtests = self.store.list_smart_money_backtests(limit=120)
        competition = self.store.list_smart_money_competition_entries(limit=50)
        latest_competition_id = competition[0].get("competition_id") if competition else None
        strategy_assets = {
            str(strategy.get("strategy_id")): str(strategy.get("asset") or "").upper()
            for strategy in strategies
        }
        latest_competition_entries = [
            {
                **entry,
                "asset": strategy_assets.get(str(entry.get("competitor_id") or ""), ""),
            }
            for entry in competition
            if entry.get("competition_id") == latest_competition_id
        ]
        strategy_recommendation = (
            self.competition.select_validation_strategy(latest_competition_entries)
            if latest_competition_entries
            else None
        )
        opportunities = self.store.list_smart_money_opportunities(limit=30)
        decay_alerts = self.store.list_smart_money_decay_alerts(limit=40)
        learning_records = self.store.list_smart_money_learning_records(limit=50)
        learning_summary = self.learning_loop.summarize_learning_accuracy()
        recent_txns = self.store.list_smart_money_transactions(limit=60)

        return {
            "status": "NOMINAL",
            "live_trading_enabled": False,
            "autonomous_execution_enabled": False,
            "providers": self.get_provider_statuses(),
            "summary": {
                "total_traders_tracked": len(traders),
                "qualified_traders": sum(1 for t in traders if t.get("qualified")),
                "dna_profiles_count": len(dna_profiles),
                "replicated_strategies_count": len(strategies),
                "backtests_count": len(backtests),
                "competition_entries_count": len(competition),
                "open_opportunities_count": sum(1 for o in opportunities if o.get("status") == "OPEN"),
                "active_decay_alerts_count": len(decay_alerts),
            },
            "traders": traders,
            "dna_profiles": dna_profiles,
            "recent_transactions": recent_txns,
            "dex_anomalies": self._last_dex_anomalies,
            "perp_contexts": self._last_hl_contexts,
            "strategies": strategies,
            "backtests": backtests,
            "competition_entries": competition,
            "strategy_recommendation": strategy_recommendation,
            "opportunities": opportunities,
            "decay_alerts": decay_alerts,
            "learning_summary": learning_summary,
            "learning_records": learning_records,
            "generated_at": utc_now_iso(),
        }

    def get_trader_detail(self, trader_id: str) -> dict[str, Any] | None:
        trader = self.store.get_smart_money_trader(trader_id)
        if not trader:
            return None
        return {
            "trader": trader,
            "dna": self.store.get_smart_money_dna(trader_id),
            "transactions": self.store.list_smart_money_transactions(trader_id=trader_id, limit=100),
        }
