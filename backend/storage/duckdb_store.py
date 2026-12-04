"""Thread-safe DuckDB analytical and audit persistence for The Certainty Stack."""

from __future__ import annotations

import json
import os
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

import duckdb


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class DuckDBStore:
    """Thread-safe DuckDB store for market snapshots, arbitrage opportunities, audit logs, and agent memory."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        resolved = db_path or os.environ.get(
            "CERTAINTY_DUCKDB_PATH", "data/certainty_stack.duckdb"
        )
        self.db_path = str(resolved)
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._in_transaction = False
        self._conn = duckdb.connect(self.db_path)
        self._init_schema()
        self._seed_initial_memory_if_empty()
        self._backfill_structured_memory_from_legacy()

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """Execute multi-step DuckDB mutations atomically with full rollback on any error."""
        with self._lock:
            if self._in_transaction:
                yield
                return
            self._conn.execute("BEGIN TRANSACTION")
            self._in_transaction = True
            try:
                yield
                self._conn.execute("COMMIT")
            except Exception:
                try:
                    self._conn.execute("ROLLBACK")
                except Exception:
                    pass
                raise
            finally:
                self._in_transaction = False

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS market_snapshots (
                    snapshot_id VARCHAR PRIMARY KEY,
                    scan_id VARCHAR NOT NULL,
                    market_id VARCHAR NOT NULL,
                    condition_id VARCHAR NOT NULL,
                    question VARCHAR NOT NULL,
                    slug VARCHAR NOT NULL,
                    yes_token_id VARCHAR NOT NULL,
                    no_token_id VARCHAR NOT NULL,
                    yes_best_ask DOUBLE,
                    no_best_ask DOUBLE,
                    yes_best_bid DOUBLE,
                    no_best_bid DOUBLE,
                    yes_ask_depth_shares DOUBLE NOT NULL,
                    no_ask_depth_shares DOUBLE NOT NULL,
                    fee_rate DOUBLE NOT NULL,
                    fees_enabled BOOLEAN NOT NULL,
                    neg_risk BOOLEAN NOT NULL,
                    clob_timestamp_ms BIGINT NOT NULL,
                    book_payload_json VARCHAR NOT NULL,
                    ingested_at VARCHAR NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS arbitrage_opportunities (
                    opp_id VARCHAR PRIMARY KEY,
                    scan_id VARCHAR NOT NULL,
                    market_id VARCHAR NOT NULL,
                    condition_id VARCHAR NOT NULL,
                    question VARCHAR NOT NULL,
                    slug VARCHAR NOT NULL,
                    venue VARCHAR NOT NULL,
                    target_shares DOUBLE NOT NULL,
                    yes_vwap DOUBLE,
                    no_vwap DOUBLE,
                    combined_raw_cost DOUBLE,
                    taker_fees_usd DOUBLE NOT NULL,
                    slippage_buffer_usd DOUBLE NOT NULL,
                    total_executable_cost DOUBLE,
                    guaranteed_payout DOUBLE NOT NULL,
                    gross_edge_pct DOUBLE,
                    net_edge_pct DOUBLE,
                    liquidity_participation_pct DOUBLE NOT NULL,
                    leg_imbalance_ratio DOUBLE NOT NULL,
                    executable BOOLEAN NOT NULL,
                    risk_gate_approved BOOLEAN NOT NULL,
                    risk_gate_reason VARCHAR NOT NULL,
                    data_age_ms BIGINT NOT NULL,
                    evaluated_at VARCHAR NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS risk_gate_audit (
                    audit_id VARCHAR PRIMARY KEY,
                    request_id VARCHAR NOT NULL,
                    venue VARCHAR NOT NULL,
                    strategy_tier VARCHAR NOT NULL,
                    execution_mode VARCHAR NOT NULL,
                    market_id VARCHAR NOT NULL,
                    requested_notional_usd DOUBLE NOT NULL,
                    net_edge_pct DOUBLE NOT NULL,
                    liquidity_participation_pct DOUBLE NOT NULL,
                    data_age_ms BIGINT NOT NULL,
                    decision VARCHAR NOT NULL,
                    failed_rules_json VARCHAR NOT NULL,
                    kill_switch_active BOOLEAN NOT NULL,
                    summary VARCHAR NOT NULL,
                    decided_at VARCHAR NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS agent_memory (
                    memory_id VARCHAR PRIMARY KEY,
                    category VARCHAR NOT NULL,
                    title VARCHAR NOT NULL,
                    summary VARCHAR NOT NULL,
                    evidence_json VARCHAR NOT NULL,
                    status VARCHAR NOT NULL,
                    created_at VARCHAR NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS system_state (
                    key VARCHAR PRIMARY KEY,
                    value_json VARCHAR NOT NULL,
                    updated_at VARCHAR NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS cross_venue_pairs (
                    pair_id VARCHAR PRIMARY KEY,
                    poly_market_id VARCHAR NOT NULL,
                    poly_question VARCHAR NOT NULL,
                    kalshi_ticker VARCHAR NOT NULL,
                    kalshi_title VARCHAR NOT NULL,
                    resolution_source_verified BOOLEAN NOT NULL,
                    predicate_verified BOOLEAN NOT NULL,
                    polarity_inverted BOOLEAN NOT NULL,
                    void_rules_compatible BOOLEAN NOT NULL,
                    allow_early_close_variance BOOLEAN NOT NULL,
                    identical_settlement_verified BOOLEAN NOT NULL,
                    settlement_status VARCHAR NOT NULL,
                    mismatch_reasons_json VARCHAR NOT NULL,
                    cutoff_delta_hours DOUBLE,
                    notes VARCHAR NOT NULL,
                    created_at VARCHAR NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS cross_venue_opportunities (
                    xopp_id VARCHAR PRIMARY KEY,
                    scan_id VARCHAR NOT NULL,
                    pair_id VARCHAR NOT NULL,
                    poly_market_id VARCHAR NOT NULL,
                    kalshi_ticker VARCHAR NOT NULL,
                    question VARCHAR NOT NULL,
                    direction VARCHAR NOT NULL,
                    leg1_venue VARCHAR NOT NULL,
                    leg1_outcome VARCHAR NOT NULL,
                    leg2_venue VARCHAR NOT NULL,
                    leg2_outcome VARCHAR NOT NULL,
                    target_shares DOUBLE NOT NULL,
                    leg1_vwap DOUBLE,
                    leg2_vwap DOUBLE,
                    combined_raw_cost DOUBLE,
                    total_fees_usd DOUBLE NOT NULL,
                    slippage_buffer_usd DOUBLE NOT NULL,
                    total_executable_cost DOUBLE,
                    gross_edge_pct DOUBLE,
                    net_edge_pct DOUBLE,
                    liquidity_participation_pct DOUBLE NOT NULL,
                    leg_imbalance_ratio DOUBLE NOT NULL,
                    executable BOOLEAN NOT NULL,
                    identical_settlement_verified BOOLEAN NOT NULL,
                    settlement_status VARCHAR NOT NULL,
                    risk_gate_approved BOOLEAN NOT NULL,
                    risk_gate_reason VARCHAR NOT NULL,
                    risk_audit_id VARCHAR NOT NULL,
                    data_age_ms BIGINT NOT NULL,
                    route_a_net_edge_pct DOUBLE,
                    route_b_net_edge_pct DOUBLE,
                    provenance VARCHAR NOT NULL,
                    evaluated_at VARCHAR NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS paper_orders (
                    order_id VARCHAR PRIMARY KEY,
                    execution_id VARCHAR NOT NULL,
                    pair_id VARCHAR NOT NULL,
                    audit_id VARCHAR NOT NULL,
                    leg_number INTEGER NOT NULL,
                    venue VARCHAR NOT NULL,
                    market_ref VARCHAR NOT NULL,
                    side VARCHAR NOT NULL,
                    outcome VARCHAR NOT NULL,
                    order_type VARCHAR NOT NULL,
                    requested_shares DOUBLE NOT NULL,
                    filled_shares DOUBLE NOT NULL,
                    limit_price DOUBLE NOT NULL,
                    avg_fill_price DOUBLE,
                    fees_usd DOUBLE NOT NULL,
                    latency_ms INTEGER NOT NULL,
                    status VARCHAR NOT NULL,
                    reason VARCHAR NOT NULL,
                    provenance VARCHAR NOT NULL,
                    created_at VARCHAR NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS paper_fills (
                    fill_id VARCHAR PRIMARY KEY,
                    execution_id VARCHAR NOT NULL,
                    order_id VARCHAR NOT NULL,
                    venue VARCHAR NOT NULL,
                    market_ref VARCHAR NOT NULL,
                    side VARCHAR NOT NULL,
                    outcome VARCHAR NOT NULL,
                    shares DOUBLE NOT NULL,
                    fill_price DOUBLE NOT NULL,
                    notional_usd DOUBLE NOT NULL,
                    fee_usd DOUBLE NOT NULL,
                    is_unwind BOOLEAN NOT NULL,
                    provenance VARCHAR NOT NULL,
                    filled_at VARCHAR NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS paper_positions (
                    position_id VARCHAR PRIMARY KEY,
                    execution_id VARCHAR NOT NULL,
                    pair_id VARCHAR NOT NULL,
                    venue VARCHAR NOT NULL,
                    market_ref VARCHAR NOT NULL,
                    outcome VARCHAR NOT NULL,
                    shares DOUBLE NOT NULL,
                    entry_price DOUBLE NOT NULL,
                    notional_usd DOUBLE NOT NULL,
                    locked_payout_usd DOUBLE NOT NULL,
                    status VARCHAR NOT NULL,
                    provenance VARCHAR NOT NULL,
                    updated_at VARCHAR NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS paper_pnl_ledger (
                    ledger_id VARCHAR PRIMARY KEY,
                    execution_id VARCHAR NOT NULL,
                    pair_id VARCHAR NOT NULL,
                    event_type VARCHAR NOT NULL,
                    outcome_status VARCHAR NOT NULL,
                    matched_shares DOUBLE NOT NULL,
                    unwound_shares DOUBLE NOT NULL,
                    gross_cost_usd DOUBLE NOT NULL,
                    fees_usd DOUBLE NOT NULL,
                    realized_pnl_usd DOUBLE NOT NULL,
                    locked_arb_edge_usd DOUBLE NOT NULL,
                    notes VARCHAR NOT NULL,
                    provenance VARCHAR NOT NULL,
                    recorded_at VARCHAR NOT NULL,
                    resolution_result VARCHAR DEFAULT 'PENDING',
                    resolution_notes VARCHAR DEFAULT '',
                    resolved_by VARCHAR,
                    resolved_at VARCHAR,
                    learning_cycle_id VARCHAR,
                    linked_prediction_id VARCHAR,
                    arena_model_id VARCHAR,
                    resolution_source VARCHAR DEFAULT '',
                    resolution_evidence_json VARCHAR DEFAULT '[]'
                )
                """
            )
            self._conn.execute(
                "ALTER TABLE paper_pnl_ledger ADD COLUMN IF NOT EXISTS resolution_result VARCHAR DEFAULT 'PENDING'"
            )
            self._conn.execute(
                "ALTER TABLE paper_pnl_ledger ADD COLUMN IF NOT EXISTS resolution_notes VARCHAR DEFAULT ''"
            )
            self._conn.execute(
                "ALTER TABLE paper_pnl_ledger ADD COLUMN IF NOT EXISTS resolved_by VARCHAR"
            )
            self._conn.execute(
                "ALTER TABLE paper_pnl_ledger ADD COLUMN IF NOT EXISTS resolved_at VARCHAR"
            )
            self._conn.execute(
                "ALTER TABLE paper_pnl_ledger ADD COLUMN IF NOT EXISTS learning_cycle_id VARCHAR"
            )
            self._conn.execute(
                "ALTER TABLE paper_pnl_ledger ADD COLUMN IF NOT EXISTS linked_prediction_id VARCHAR"
            )
            self._conn.execute(
                "ALTER TABLE paper_pnl_ledger ADD COLUMN IF NOT EXISTS arena_model_id VARCHAR"
            )
            self._conn.execute(
                "ALTER TABLE paper_pnl_ledger ADD COLUMN IF NOT EXISTS resolution_source VARCHAR DEFAULT ''"
            )
            self._conn.execute(
                "ALTER TABLE paper_pnl_ledger ADD COLUMN IF NOT EXISTS resolution_evidence_json VARCHAR DEFAULT '[]'"
            )
            # Phase 3 Stage 3B additive tables (preserve all Phase 1 & Phase 2 tables untouched)
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS memory_entries (
                    memory_id VARCHAR PRIMARY KEY,
                    memory_key VARCHAR NOT NULL,
                    memory_tier VARCHAR NOT NULL,
                    category VARCHAR NOT NULL,
                    title VARCHAR NOT NULL,
                    summary VARCHAR NOT NULL,
                    content_json VARCHAR NOT NULL,
                    evidence_json VARCHAR NOT NULL,
                    tags_json VARCHAR NOT NULL,
                    confidence DOUBLE NOT NULL,
                    source_agent VARCHAR NOT NULL,
                    status VARCHAR NOT NULL,
                    version INTEGER NOT NULL,
                    occurrence_count INTEGER NOT NULL,
                    contradicts_id VARCHAR,
                    supersedes_id VARCHAR,
                    retention_policy VARCHAR NOT NULL,
                    expires_at VARCHAR,
                    last_applied_at VARCHAR,
                    created_at VARCHAR NOT NULL,
                    updated_at VARCHAR NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS memory_versions (
                    version_id VARCHAR PRIMARY KEY,
                    memory_id VARCHAR NOT NULL,
                    version INTEGER NOT NULL,
                    title VARCHAR NOT NULL,
                    summary VARCHAR NOT NULL,
                    content_json VARCHAR NOT NULL,
                    evidence_json VARCHAR NOT NULL,
                    confidence DOUBLE NOT NULL,
                    status VARCHAR NOT NULL,
                    change_reason VARCHAR NOT NULL,
                    changed_by VARCHAR NOT NULL,
                    created_at VARCHAR NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS learning_cycles (
                    cycle_id VARCHAR PRIMARY KEY,
                    stage VARCHAR NOT NULL,
                    source_type VARCHAR NOT NULL,
                    source_ref_id VARCHAR NOT NULL,
                    agent_id VARCHAR NOT NULL,
                    subject_key VARCHAR NOT NULL,
                    hypothesis VARCHAR NOT NULL,
                    expected_outcome_json VARCHAR NOT NULL,
                    decision_summary VARCHAR NOT NULL,
                    actual_outcome_json VARCHAR NOT NULL,
                    outcome_matched BOOLEAN,
                    review_notes VARCHAR NOT NULL,
                    evidence_json VARCHAR NOT NULL,
                    candidate_memory_id VARCHAR,
                    promoted_memory_id VARCHAR,
                    regression_case_id VARCHAR,
                    applied_flag BOOLEAN NOT NULL,
                    created_at VARCHAR NOT NULL,
                    updated_at VARCHAR NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS generated_regression_cases (
                    case_id VARCHAR PRIMARY KEY,
                    source_memory_id VARCHAR,
                    source_cycle_id VARCHAR,
                    source_ref_id VARCHAR NOT NULL,
                    category VARCHAR NOT NULL,
                    title VARCHAR NOT NULL,
                    description VARCHAR NOT NULL,
                    input_fixture_json VARCHAR NOT NULL,
                    expected_invariant_json VARCHAR NOT NULL,
                    status VARCHAR NOT NULL,
                    last_run_status VARCHAR,
                    last_run_detail VARCHAR,
                    last_run_at VARCHAR,
                    created_at VARCHAR NOT NULL
                )
                """
            )
            # Phase 3 Stage 3C additive orchestration & recovery tables
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS agent_tasks (
                    task_id VARCHAR PRIMARY KEY,
                    dedup_key VARCHAR NOT NULL,
                    task_type VARCHAR NOT NULL,
                    assigned_agent VARCHAR NOT NULL,
                    status VARCHAR NOT NULL,
                    priority INTEGER NOT NULL,
                    payload_json VARCHAR NOT NULL,
                    result_json VARCHAR NOT NULL,
                    depends_on_json VARCHAR NOT NULL,
                    worker_id VARCHAR,
                    lease_token VARCHAR,
                    lease_expires_at VARCHAR,
                    last_heartbeat_at VARCHAR,
                    timeout_seconds DOUBLE NOT NULL,
                    started_at VARCHAR,
                    attempt_count INTEGER NOT NULL,
                    max_retries INTEGER NOT NULL,
                    recovery_attempts INTEGER NOT NULL,
                    max_recovery_attempts INTEGER NOT NULL,
                    last_blocker_id VARCHAR,
                    escalation_reason VARCHAR,
                    created_by VARCHAR NOT NULL,
                    created_at VARCHAR NOT NULL,
                    updated_at VARCHAR NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS worker_registry (
                    worker_id VARCHAR PRIMARY KEY,
                    agent_role VARCHAR NOT NULL,
                    status VARCHAR NOT NULL,
                    current_task_id VARCHAR,
                    permitted_actions_json VARCHAR NOT NULL,
                    last_heartbeat_at VARCHAR NOT NULL,
                    tasks_completed INTEGER NOT NULL,
                    tasks_failed INTEGER NOT NULL,
                    spawned_at VARCHAR NOT NULL,
                    updated_at VARCHAR NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS blocker_events (
                    blocker_id VARCHAR PRIMARY KEY,
                    task_id VARCHAR NOT NULL,
                    agent_id VARCHAR NOT NULL,
                    worker_id VARCHAR,
                    blocker_class VARCHAR NOT NULL,
                    error_message VARCHAR NOT NULL,
                    memory_hits_json VARCHAR NOT NULL,
                    candidate_strategies_json VARCHAR NOT NULL,
                    selected_strategy VARCHAR,
                    recovery_action VARCHAR,
                    verification_detail VARCHAR,
                    outcome VARCHAR NOT NULL,
                    learning_cycle_id VARCHAR,
                    regression_case_id VARCHAR,
                    created_at VARCHAR NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS agent_activity_log (
                    activity_id VARCHAR PRIMARY KEY,
                    actor VARCHAR NOT NULL,
                    agent_role VARCHAR NOT NULL,
                    task_id VARCHAR,
                    worker_id VARCHAR,
                    event_type VARCHAR NOT NULL,
                    summary VARCHAR NOT NULL,
                    detail_json VARCHAR NOT NULL,
                    created_at VARCHAR NOT NULL
                )
                """
            )
            # Phase 3 Stage 3D additive intelligence, calibration, routing & config tables
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS predictions (
                    prediction_id VARCHAR PRIMARY KEY,
                    agent_id VARCHAR NOT NULL,
                    market_id VARCHAR NOT NULL,
                    venue VARCHAR NOT NULL,
                    subject_key VARCHAR NOT NULL,
                    question VARCHAR NOT NULL,
                    predicted_prob DOUBLE NOT NULL,
                    market_implied_prob DOUBLE,
                    confidence DOUBLE NOT NULL,
                    rationale VARCHAR NOT NULL,
                    evidence_json VARCHAR NOT NULL,
                    provenance VARCHAR NOT NULL,
                    status VARCHAR NOT NULL,
                    actual_outcome INTEGER,
                    brier_score DOUBLE,
                    log_loss DOUBLE,
                    learning_cycle_id VARCHAR,
                    created_at VARCHAR NOT NULL,
                    resolved_at VARCHAR
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS config_versions (
                    config_version_id VARCHAR PRIMARY KEY,
                    config_domain VARCHAR NOT NULL,
                    version INTEGER NOT NULL,
                    config_json VARCHAR NOT NULL,
                    status VARCHAR NOT NULL,
                    proposed_by VARCHAR NOT NULL,
                    reviewed_by VARCHAR,
                    source_cycle_id VARCHAR,
                    regression_case_id VARCHAR,
                    regression_passed BOOLEAN NOT NULL,
                    change_reason VARCHAR NOT NULL,
                    created_at VARCHAR NOT NULL,
                    activated_at VARCHAR
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS model_routing_log (
                    routing_id VARCHAR PRIMARY KEY,
                    task_id VARCHAR,
                    agent_id VARCHAR NOT NULL,
                    task_category VARCHAR NOT NULL,
                    selected_tier VARCHAR NOT NULL,
                    provider VARCHAR NOT NULL,
                    model_name VARCHAR NOT NULL,
                    api_key_configured BOOLEAN NOT NULL,
                    estimated_cost_usd DOUBLE NOT NULL,
                    actual_cost_usd DOUBLE NOT NULL,
                    input_tokens INTEGER NOT NULL,
                    output_tokens INTEGER NOT NULL,
                    reason VARCHAR NOT NULL,
                    status VARCHAR NOT NULL,
                    created_at VARCHAR NOT NULL
                )
                """
            )
            # Phase 3 Stage 3E additive migration & Arena forecast ingestion columns on predictions
            self._conn.execute(
                "ALTER TABLE predictions ADD COLUMN IF NOT EXISTS market_category VARCHAR DEFAULT 'general'"
            )
            self._conn.execute(
                "ALTER TABLE predictions ADD COLUMN IF NOT EXISTS source_system VARCHAR DEFAULT 'INTERNAL'"
            )
            self._conn.execute(
                "ALTER TABLE predictions ADD COLUMN IF NOT EXISTS external_forecast_id VARCHAR"
            )
            self._conn.execute(
                "ALTER TABLE predictions ADD COLUMN IF NOT EXISTS model_id VARCHAR"
            )
            self._conn.execute(
                "ALTER TABLE predictions ADD COLUMN IF NOT EXISTS provider VARCHAR"
            )
            self._conn.execute(
                "ALTER TABLE predictions ADD COLUMN IF NOT EXISTS task_category VARCHAR DEFAULT 'general'"
            )
            self._conn.execute(
                "ALTER TABLE predictions ADD COLUMN IF NOT EXISTS prompt_version VARCHAR"
            )
            self._conn.execute(
                "ALTER TABLE predictions ADD COLUMN IF NOT EXISTS benchmark_version VARCHAR"
            )
            self._conn.execute(
                "ALTER TABLE predictions ADD COLUMN IF NOT EXISTS timeframe VARCHAR"
            )
            self._conn.execute(
                "ALTER TABLE predictions ADD COLUMN IF NOT EXISTS forecast_timestamp VARCHAR"
            )
            self._conn.execute(
                "ALTER TABLE predictions ADD COLUMN IF NOT EXISTS dataset_snapshot_id VARCHAR"
            )
            self._conn.execute(
                "ALTER TABLE predictions ADD COLUMN IF NOT EXISTS predicted_direction VARCHAR"
            )
            self._conn.execute(
                "ALTER TABLE predictions ADD COLUMN IF NOT EXISTS dataset_version VARCHAR"
            )
            self._conn.execute(
                "ALTER TABLE predictions ADD COLUMN IF NOT EXISTS snapshot_hash VARCHAR"
            )
            self._conn.execute(
                "ALTER TABLE predictions ADD COLUMN IF NOT EXISTS dataset_split VARCHAR"
            )
            self._conn.execute(
                "ALTER TABLE predictions ADD COLUMN IF NOT EXISTS dataset_window_start VARCHAR"
            )
            self._conn.execute(
                "ALTER TABLE predictions ADD COLUMN IF NOT EXISTS dataset_window_end VARCHAR"
            )
            self._conn.execute(
                "ALTER TABLE predictions ADD COLUMN IF NOT EXISTS arena_routing_score DOUBLE"
            )
            self._conn.execute(
                "ALTER TABLE predictions ADD COLUMN IF NOT EXISTS benchmark_run_id VARCHAR"
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS dataset_snapshots (
                    dataset_snapshot_id VARCHAR PRIMARY KEY,
                    dataset_version VARCHAR NOT NULL,
                    snapshot_hash VARCHAR NOT NULL,
                    split VARCHAR NOT NULL,
                    window_start VARCHAR NOT NULL,
                    window_end VARCHAR NOT NULL,
                    market_scope VARCHAR NOT NULL,
                    description VARCHAR NOT NULL,
                    created_by VARCHAR NOT NULL,
                    created_at VARCHAR NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS settlement_verification_queue (
                    queue_id VARCHAR PRIMARY KEY,
                    venue VARCHAR NOT NULL,
                    market_id VARCHAR NOT NULL,
                    linked_prediction_id VARCHAR,
                    linked_ledger_id VARCHAR,
                    source_name VARCHAR NOT NULL,
                    proposed_outcome VARCHAR NOT NULL,
                    verification_status VARCHAR NOT NULL,
                    settlement_timestamp VARCHAR,
                    evidence_json VARCHAR NOT NULL,
                    conflict_reasons_json VARCHAR NOT NULL,
                    fetched_by VARCHAR NOT NULL,
                    fetched_at VARCHAR NOT NULL,
                    reviewed_by VARCHAR,
                    reviewed_at VARCHAR,
                    review_notes VARCHAR NOT NULL,
                    resolution_cycle_id VARCHAR
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS soak_runs (
                    run_id VARCHAR PRIMARY KEY,
                    mode VARCHAR NOT NULL,
                    run_label VARCHAR NOT NULL,
                    status VARCHAR NOT NULL,
                    duration_target_seconds DOUBLE NOT NULL,
                    tick_interval_seconds DOUBLE NOT NULL,
                    started_at VARCHAR NOT NULL,
                    ends_at VARCHAR NOT NULL,
                    ended_at VARCHAR,
                    elapsed_seconds DOUBLE NOT NULL,
                    supervisor_uptime_seconds DOUBLE NOT NULL,
                    tasks_submitted INTEGER NOT NULL,
                    tasks_completed INTEGER NOT NULL,
                    tasks_failed INTEGER NOT NULL,
                    worker_failures INTEGER NOT NULL,
                    recovery_events INTEGER NOT NULL,
                    db_errors INTEGER NOT NULL,
                    memory_rss_mb DOUBLE,
                    api_spend_usd DOUBLE NOT NULL,
                    unexpected_shutdowns INTEGER NOT NULL,
                    kill_switch_events INTEGER NOT NULL,
                    failure_reason VARCHAR,
                    metrics_json VARCHAR NOT NULL,
                    created_at VARCHAR NOT NULL,
                    updated_at VARCHAR NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS concurrency_stress_runs (
                    stress_id VARCHAR PRIMARY KEY,
                    status VARCHAR NOT NULL,
                    config_json VARCHAR NOT NULL,
                    total_claims_attempted INTEGER NOT NULL,
                    successful_claims INTEGER NOT NULL,
                    rejected_duplicates INTEGER NOT NULL,
                    ownership_violations INTEGER NOT NULL,
                    recovery_successes INTEGER NOT NULL,
                    deadlocks_detected INTEGER NOT NULL,
                    starved_tasks INTEGER NOT NULL,
                    avg_queue_latency_ms DOUBLE NOT NULL,
                    throughput_tasks_per_sec DOUBLE NOT NULL,
                    kill_switch_halted BOOLEAN NOT NULL,
                    db_contention_retries INTEGER NOT NULL,
                    summary_json VARCHAR NOT NULL,
                    started_at VARCHAR NOT NULL,
                    ended_at VARCHAR NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS event_reactions (
                    reaction_id VARCHAR PRIMARY KEY,
                    domain VARCHAR NOT NULL,
                    event_type VARCHAR NOT NULL,
                    event_label VARCHAR NOT NULL,
                    occurred_at VARCHAR NOT NULL,
                    asset_label VARCHAR,
                    market_label VARCHAR,
                    reaction_direction VARCHAR NOT NULL,
                    reaction_magnitude_pct DOUBLE,
                    narrative VARCHAR NOT NULL,
                    sources_json VARCHAR NOT NULL,
                    keywords_json VARCHAR NOT NULL,
                    created_at VARCHAR NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS council_sessions (
                    session_id VARCHAR PRIMARY KEY,
                    domain VARCHAR NOT NULL,
                    topic VARCHAR,
                    verdict VARCHAR NOT NULL,
                    confidence DOUBLE NOT NULL,
                    member_stances_json VARCHAR NOT NULL,
                    verdict_detail_json VARCHAR NOT NULL,
                    key_metrics_json VARCHAR NOT NULL,
                    dissent VARCHAR,
                    convened_at VARCHAR NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS research_validations (
                    validation_id VARCHAR PRIMARY KEY,
                    agent_id VARCHAR NOT NULL,
                    source_identifier VARCHAR NOT NULL,
                    source_timestamp VARCHAR,
                    retrieval_timestamp VARCHAR NOT NULL,
                    evidence_summary VARCHAR NOT NULL,
                    verification_status VARCHAR NOT NULL,
                    freshness_ok BOOLEAN NOT NULL,
                    conflict_detected BOOLEAN NOT NULL,
                    duplicate_market_detected BOOLEAN NOT NULL,
                    injection_detected BOOLEAN NOT NULL,
                    contract_equivalence_ok BOOLEAN NOT NULL,
                    confidence DOUBLE NOT NULL,
                    payload_json VARCHAR NOT NULL,
                    findings_json VARCHAR NOT NULL,
                    created_at VARCHAR NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS adversarial_reviews (
                    review_id VARCHAR PRIMARY KEY,
                    subject_key VARCHAR NOT NULL,
                    conclusion_agent VARCHAR NOT NULL,
                    conclusion_summary VARCHAR NOT NULL,
                    proposer_evidence_json VARCHAR NOT NULL,
                    challenger_agent VARCHAR NOT NULL,
                    challenge_notes VARCHAR NOT NULL,
                    opposing_evidence_json VARCHAR NOT NULL,
                    arbiter_agent VARCHAR NOT NULL,
                    verdict VARCHAR NOT NULL,
                    checks_json VARCHAR NOT NULL,
                    learning_cycle_id VARCHAR,
                    created_at VARCHAR NOT NULL,
                    resolved_at VARCHAR NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS paper_stress_runs (
                    stress_id VARCHAR PRIMARY KEY,
                    scenario_name VARCHAR NOT NULL,
                    pair_id VARCHAR NOT NULL,
                    status VARCHAR NOT NULL,
                    proven_simulated BOOLEAN NOT NULL,
                    risk_gate_approved BOOLEAN NOT NULL,
                    expected_edge_pct DOUBLE,
                    realized_simulated_edge_pct DOUBLE,
                    simulated_pnl_usd DOUBLE NOT NULL,
                    fees_usd DOUBLE NOT NULL,
                    slippage_usd DOUBLE NOT NULL,
                    fill_rate_pct DOUBLE NOT NULL,
                    latency_ms DOUBLE NOT NULL,
                    unwind_loss_usd DOUBLE NOT NULL,
                    rejection_reason VARCHAR,
                    learning_cycle_id VARCHAR,
                    metrics_json VARCHAR NOT NULL,
                    created_at VARCHAR NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS system_events (
                    event_id VARCHAR PRIMARY KEY,
                    severity VARCHAR NOT NULL,
                    component VARCHAR NOT NULL,
                    event_type VARCHAR NOT NULL,
                    message VARCHAR NOT NULL,
                    detail_json VARCHAR NOT NULL,
                    acknowledged BOOLEAN NOT NULL,
                    created_at VARCHAR NOT NULL
                )
                """
            )
            # Stage 4A additive authentication, RBAC, session, rate limit & audit tables
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS users (
                    user_id VARCHAR PRIMARY KEY,
                    username VARCHAR UNIQUE NOT NULL,
                    email VARCHAR,
                    role VARCHAR NOT NULL,
                    password_hash VARCHAR NOT NULL,
                    is_active BOOLEAN NOT NULL,
                    must_rotate_password BOOLEAN NOT NULL,
                    failed_login_attempts INTEGER NOT NULL,
                    locked_until VARCHAR,
                    last_login_at VARCHAR,
                    created_at VARCHAR NOT NULL,
                    updated_at VARCHAR NOT NULL,
                    created_by VARCHAR NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    session_id VARCHAR PRIMARY KEY,
                    token_hash VARCHAR UNIQUE NOT NULL,
                    csrf_token_hash VARCHAR NOT NULL,
                    user_id VARCHAR NOT NULL,
                    username VARCHAR NOT NULL,
                    role_snapshot VARCHAR NOT NULL,
                    ip_address VARCHAR NOT NULL,
                    user_agent VARCHAR NOT NULL,
                    created_at VARCHAR NOT NULL,
                    expires_at VARCHAR NOT NULL,
                    last_seen_at VARCHAR NOT NULL,
                    revoked_at VARCHAR,
                    revoked_reason VARCHAR
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS password_reset_tokens (
                    reset_id VARCHAR PRIMARY KEY,
                    token_hash VARCHAR UNIQUE NOT NULL,
                    user_id VARCHAR NOT NULL,
                    created_by VARCHAR NOT NULL,
                    expires_at VARCHAR NOT NULL,
                    used_at VARCHAR,
                    created_at VARCHAR NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS security_audit_log (
                    audit_id VARCHAR PRIMARY KEY,
                    event_type VARCHAR NOT NULL,
                    outcome VARCHAR NOT NULL,
                    user_id VARCHAR,
                    username VARCHAR,
                    role VARCHAR,
                    ip_address VARCHAR NOT NULL,
                    endpoint VARCHAR NOT NULL,
                    method VARCHAR NOT NULL,
                    detail_json VARCHAR NOT NULL,
                    created_at VARCHAR NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS rate_limit_buckets (
                    bucket_key VARCHAR PRIMARY KEY,
                    bucket_class VARCHAR NOT NULL,
                    window_start_epoch DOUBLE NOT NULL,
                    request_count INTEGER NOT NULL,
                    blocked_count INTEGER NOT NULL,
                    updated_at VARCHAR NOT NULL
                )
                """
            )
            # Market Intelligence, Stocks/Crypto AI Councils & Movement Forecasts (additive)
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS market_driver_snapshots (
                    snapshot_id VARCHAR PRIMARY KEY,
                    provenance VARCHAR NOT NULL,
                    verified_clean BOOLEAN NOT NULL,
                    btc_price_usd DOUBLE,
                    eth_price_usd DOUBLE,
                    spy_price_usd DOUBLE,
                    qqq_price_usd DOUBLE,
                    ibit_price_usd DOUBLE,
                    fear_greed_value INTEGER,
                    btc_funding_rate DOUBLE,
                    asset_summary_json VARCHAR NOT NULL,
                    correlations_json VARCHAR NOT NULL,
                    derivatives_json VARCHAR NOT NULL,
                    sentiment_json VARCHAR NOT NULL,
                    macro_news_json VARCHAR NOT NULL,
                    why_drivers_json VARCHAR NOT NULL,
                    when_signals_json VARCHAR NOT NULL,
                    feed_health_json VARCHAR NOT NULL,
                    data_freshness_ms BIGINT NOT NULL,
                    created_at VARCHAR NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS council_deliberations (
                    deliberation_id VARCHAR PRIMARY KEY,
                    council_type VARCHAR NOT NULL,
                    snapshot_id VARCHAR NOT NULL,
                    provenance VARCHAR NOT NULL,
                    verified_clean BOOLEAN NOT NULL,
                    target_symbol VARCHAR NOT NULL,
                    horizon VARCHAR NOT NULL,
                    regime_verdict VARCHAR NOT NULL,
                    directional_bias VARCHAR NOT NULL,
                    significant_move_prob DOUBLE NOT NULL,
                    up_prob DOUBLE NOT NULL,
                    confidence DOUBLE NOT NULL,
                    why_explanation VARCHAR NOT NULL,
                    when_explanation VARCHAR NOT NULL,
                    agent_opinions_json VARCHAR NOT NULL,
                    challenges_json VARCHAR NOT NULL,
                    dissent_summary VARCHAR NOT NULL,
                    risk_warnings_json VARCHAR NOT NULL,
                    created_at VARCHAR NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS movement_forecasts (
                    forecast_id VARCHAR PRIMARY KEY,
                    deliberation_id VARCHAR NOT NULL,
                    council_type VARCHAR NOT NULL,
                    symbol VARCHAR NOT NULL,
                    horizon VARCHAR NOT NULL,
                    move_threshold_pct DOUBLE NOT NULL,
                    predicted_move_prob DOUBLE NOT NULL,
                    predicted_up_prob DOUBLE NOT NULL,
                    confidence DOUBLE NOT NULL,
                    baseline_price DOUBLE,
                    provenance VARCHAR NOT NULL,
                    verified_clean BOOLEAN NOT NULL,
                    status VARCHAR NOT NULL,
                    resolve_after VARCHAR NOT NULL,
                    actual_price DOUBLE,
                    actual_return_pct DOUBLE,
                    actual_outcome INTEGER,
                    brier_score DOUBLE,
                    log_loss DOUBLE,
                    learning_cycle_id VARCHAR,
                    rationale VARCHAR NOT NULL,
                    created_at VARCHAR NOT NULL,
                    resolved_at VARCHAR,
                    driver_signals_json VARCHAR DEFAULT '[]',
                    directional_brier_score DOUBLE,
                    directional_hit BOOLEAN
                )
                """
            )
            self._conn.execute(
                "ALTER TABLE movement_forecasts ADD COLUMN IF NOT EXISTS driver_signals_json VARCHAR DEFAULT '[]'"
            )
            self._conn.execute(
                "ALTER TABLE movement_forecasts ADD COLUMN IF NOT EXISTS directional_brier_score DOUBLE"
            )
            self._conn.execute(
                "ALTER TABLE movement_forecasts ADD COLUMN IF NOT EXISTS directional_hit BOOLEAN"
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS driver_learning_weights (
                    weight_key VARCHAR PRIMARY KEY,
                    council_type VARCHAR NOT NULL,
                    driver_id VARCHAR NOT NULL,
                    weight DOUBLE NOT NULL,
                    sample_count INTEGER NOT NULL,
                    hit_count INTEGER NOT NULL,
                    miss_count INTEGER NOT NULL,
                    cumulative_skill DOUBLE NOT NULL,
                    last_forecast_id VARCHAR,
                    last_learning_cycle_id VARCHAR,
                    updated_at VARCHAR NOT NULL
                )
                """
            )
            # Solana Memecoin Research Desk & Paper Ledger tables (additive, zero live execution)
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS solana_candidates (
                    mint VARCHAR PRIMARY KEY,
                    symbol VARCHAR NOT NULL,
                    pair_address VARCHAR,
                    dex_id VARCHAR,
                    source VARCHAR NOT NULL,
                    price_usd DOUBLE,
                    liquidity_usd DOUBLE,
                    volume_1h_usd DOUBLE,
                    status VARCHAR NOT NULL,
                    analyst_score DOUBLE,
                    analyst_rationale VARCHAR,
                    analyst_provider VARCHAR,
                    rejection_reasons_json VARCHAR NOT NULL,
                    evidence_json VARCHAR NOT NULL,
                    raw_evidence_json VARCHAR NOT NULL,
                    provenance VARCHAR NOT NULL,
                    discovered_at VARCHAR NOT NULL,
                    updated_at VARCHAR NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS solana_paper_positions (
                    position_id VARCHAR PRIMARY KEY,
                    mint VARCHAR NOT NULL,
                    symbol VARCHAR NOT NULL,
                    entry_price DOUBLE NOT NULL,
                    mark_price DOUBLE NOT NULL,
                    peak_price DOUBLE NOT NULL,
                    notional_usd DOUBLE NOT NULL,
                    trailing_active BOOLEAN NOT NULL,
                    status VARCHAR NOT NULL,
                    exit_reason VARCHAR,
                    realized_pnl_usd DOUBLE NOT NULL,
                    realized_pnl_pct DOUBLE NOT NULL,
                    provenance VARCHAR NOT NULL,
                    opened_at VARCHAR NOT NULL,
                    updated_at VARCHAR NOT NULL,
                    closed_at VARCHAR
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS solana_paper_events (
                    event_id VARCHAR PRIMARY KEY,
                    agent VARCHAR NOT NULL,
                    event VARCHAR NOT NULL,
                    mint VARCHAR,
                    details_json VARCHAR NOT NULL,
                    created_at VARCHAR NOT NULL
                )
                """
            )
            # ------------------------------------------------------------------
            # Smart Money Intelligence & Strategy Replication (Additive Migration)
            # ------------------------------------------------------------------
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS smart_money_traders (
                    trader_id VARCHAR PRIMARY KEY,
                    provider VARCHAR NOT NULL,
                    wallet_or_code VARCHAR NOT NULL,
                    display_name VARCHAR NOT NULL,
                    entity_label VARCHAR,
                    account_value_usd DOUBLE,
                    realized_pnl_usd DOUBLE,
                    unrealized_pnl_usd DOUBLE,
                    total_pnl_usd DOUBLE,
                    roi_pct DOUBLE,
                    win_rate DOUBLE,
                    profit_factor DOUBLE,
                    max_drawdown_pct DOUBLE,
                    return_consistency DOUBLE,
                    avg_holding_hours DOUBLE,
                    avg_position_size_usd DOUBLE,
                    observed_leverage DOUBLE,
                    trading_frequency_per_week DOUBLE,
                    sample_size INTEGER NOT NULL,
                    active_days INTEGER NOT NULL,
                    btc_benchmark_alpha_pct DOUBLE,
                    asset_preferences_json VARCHAR NOT NULL,
                    favorable_conditions_json VARCHAR NOT NULL,
                    quality_score DOUBLE NOT NULL,
                    qualified BOOLEAN NOT NULL,
                    disqualification_reasons_json VARCHAR NOT NULL,
                    suspicious_flags_json VARCHAR NOT NULL,
                    verified_fields_json VARCHAR NOT NULL,
                    estimated_fields_json VARCHAR NOT NULL,
                    unavailable_fields_json VARCHAR NOT NULL,
                    provenance VARCHAR NOT NULL,
                    raw_summary_json VARCHAR NOT NULL,
                    fetched_at VARCHAR NOT NULL,
                    updated_at VARCHAR NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS smart_money_transactions (
                    tx_id VARCHAR PRIMARY KEY,
                    trader_id VARCHAR NOT NULL,
                    provider VARCHAR NOT NULL,
                    asset VARCHAR NOT NULL,
                    side VARCHAR NOT NULL,
                    direction VARCHAR NOT NULL,
                    entry_price DOUBLE,
                    exit_price DOUBLE,
                    size_usd DOUBLE,
                    leverage DOUBLE,
                    realized_pnl_usd DOUBLE,
                    fee_usd DOUBLE,
                    holding_hours DOUBLE,
                    tx_timestamp VARCHAR NOT NULL,
                    tx_hash VARCHAR,
                    is_transfer_suspect BOOLEAN NOT NULL,
                    verified BOOLEAN NOT NULL,
                    raw_json VARCHAR NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS smart_money_dna_profiles (
                    trader_id VARCHAR PRIMARY KEY,
                    primary_style VARCHAR NOT NULL,
                    secondary_styles_json VARCHAR NOT NULL,
                    entry_patterns_json VARCHAR NOT NULL,
                    exit_patterns_json VARCHAR NOT NULL,
                    position_building_style VARCHAR NOT NULL,
                    profit_taking_style VARCHAR NOT NULL,
                    risk_management_profile VARCHAR NOT NULL,
                    momentum_vs_reversal_score DOUBLE NOT NULL,
                    favorable_regimes_json VARCHAR NOT NULL,
                    unfavorable_regimes_json VARCHAR NOT NULL,
                    operating_explanation VARCHAR NOT NULL,
                    copy_warning VARCHAR NOT NULL,
                    evidence_sample_size INTEGER NOT NULL,
                    analyzed_at VARCHAR NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS smart_money_strategies (
                    strategy_id VARCHAR PRIMARY KEY,
                    name VARCHAR NOT NULL,
                    archetype VARCHAR NOT NULL,
                    asset VARCHAR NOT NULL,
                    source_trader_ids_json VARCHAR NOT NULL,
                    entry_rules_json VARCHAR NOT NULL,
                    exit_rules_json VARCHAR NOT NULL,
                    invalidation_rules_json VARCHAR NOT NULL,
                    position_sizing_json VARCHAR NOT NULL,
                    risk_limits_json VARCHAR NOT NULL,
                    fee_bps DOUBLE NOT NULL,
                    slippage_bps DOUBLE NOT NULL,
                    status VARCHAR NOT NULL,
                    confidence_weight DOUBLE NOT NULL,
                    decay_status VARCHAR NOT NULL,
                    description VARCHAR NOT NULL,
                    provenance VARCHAR NOT NULL,
                    created_at VARCHAR NOT NULL,
                    updated_at VARCHAR NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS smart_money_backtests (
                    backtest_id VARCHAR PRIMARY KEY,
                    strategy_id VARCHAR NOT NULL,
                    dataset_snapshot_id VARCHAR NOT NULL,
                    dataset_split VARCHAR NOT NULL,
                    asset VARCHAR NOT NULL,
                    timeframe VARCHAR NOT NULL,
                    window_start VARCHAR NOT NULL,
                    window_end VARCHAR NOT NULL,
                    starting_capital_usd DOUBLE NOT NULL,
                    ending_capital_usd DOUBLE NOT NULL,
                    total_return_pct DOUBLE NOT NULL,
                    btc_buy_hold_return_pct DOUBLE,
                    eth_buy_hold_return_pct DOUBLE,
                    max_drawdown_pct DOUBLE NOT NULL,
                    profit_factor DOUBLE NOT NULL,
                    win_rate DOUBLE NOT NULL,
                    sharpe_ratio DOUBLE NOT NULL,
                    trade_count INTEGER NOT NULL,
                    fees_paid_usd DOUBLE NOT NULL,
                    slippage_cost_usd DOUBLE NOT NULL,
                    lookahead_checked BOOLEAN NOT NULL,
                    leakage_checked BOOLEAN NOT NULL,
                    provenance VARCHAR NOT NULL,
                    equity_curve_json VARCHAR NOT NULL,
                    trades_json VARCHAR NOT NULL,
                    run_at VARCHAR NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS smart_money_competition_entries (
                    entry_id VARCHAR PRIMARY KEY,
                    competition_id VARCHAR NOT NULL,
                    competitor_type VARCHAR NOT NULL,
                    competitor_id VARCHAR NOT NULL,
                    label VARCHAR NOT NULL,
                    dataset_snapshot_id VARCHAR NOT NULL,
                    dataset_split VARCHAR NOT NULL,
                    starting_capital_usd DOUBLE NOT NULL,
                    virtual_balance_usd DOUBLE NOT NULL,
                    total_pnl_usd DOUBLE NOT NULL,
                    return_pct DOUBLE NOT NULL,
                    max_drawdown_pct DOUBLE NOT NULL,
                    win_rate DOUBLE NOT NULL,
                    profit_factor DOUBLE NOT NULL,
                    sharpe_ratio DOUBLE NOT NULL,
                    trade_count INTEGER NOT NULL,
                    promotion_eligible BOOLEAN NOT NULL,
                    promotion_blocker VARCHAR,
                    provenance VARCHAR NOT NULL,
                    evaluated_at VARCHAR NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS smart_money_opportunities (
                    opp_id VARCHAR PRIMARY KEY,
                    asset VARCHAR NOT NULL,
                    direction VARCHAR NOT NULL,
                    entry_zone_low DOUBLE NOT NULL,
                    entry_zone_high DOUBLE NOT NULL,
                    invalidation_level DOUBLE NOT NULL,
                    exit_zones_json VARCHAR NOT NULL,
                    estimated_success_prob DOUBLE NOT NULL,
                    prob_method VARCHAR NOT NULL,
                    expected_rr DOUBLE NOT NULL,
                    confidence_level VARCHAR NOT NULL,
                    data_freshness_sec INTEGER NOT NULL,
                    signal_drivers_json VARCHAR NOT NULL,
                    trader_evidence_json VARCHAR NOT NULL,
                    counterarguments_json VARCHAR NOT NULL,
                    council_score DOUBLE NOT NULL,
                    council_decision VARCHAR NOT NULL,
                    council_disagreements_json VARCHAR NOT NULL,
                    council_explanation VARCHAR NOT NULL,
                    linked_prediction_id VARCHAR,
                    risk_gate_audit_id VARCHAR,
                    risk_gate_approved BOOLEAN NOT NULL,
                    dataset_split VARCHAR NOT NULL,
                    provenance VARCHAR NOT NULL,
                    status VARCHAR NOT NULL,
                    outcome_result VARCHAR,
                    discovered_at VARCHAR NOT NULL,
                    resolved_at VARCHAR
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS smart_money_council_votes (
                    vote_id VARCHAR PRIMARY KEY,
                    opp_id VARCHAR NOT NULL,
                    agent_role VARCHAR NOT NULL,
                    stance VARCHAR NOT NULL,
                    score DOUBLE NOT NULL,
                    confidence DOUBLE NOT NULL,
                    historical_accuracy_weight DOUBLE NOT NULL,
                    evidence_json VARCHAR NOT NULL,
                    challenges_json VARCHAR NOT NULL,
                    rationale VARCHAR NOT NULL,
                    created_at VARCHAR NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS smart_money_decay_alerts (
                    alert_id VARCHAR PRIMARY KEY,
                    strategy_id VARCHAR NOT NULL,
                    strategy_name VARCHAR NOT NULL,
                    severity VARCHAR NOT NULL,
                    decay_score DOUBLE NOT NULL,
                    metrics_delta_json VARCHAR NOT NULL,
                    previous_confidence DOUBLE NOT NULL,
                    updated_confidence DOUBLE NOT NULL,
                    reason VARCHAR NOT NULL,
                    detected_at VARCHAR NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS smart_money_learning_records (
                    record_id VARCHAR PRIMARY KEY,
                    opp_id VARCHAR NOT NULL,
                    strategy_id VARCHAR,
                    linked_prediction_id VARCHAR,
                    dataset_split VARCHAR NOT NULL,
                    quarantined_from_tuning BOOLEAN NOT NULL,
                    forecast_correct BOOLEAN,
                    simulated_trade_pnl_pct DOUBLE,
                    entry_quality VARCHAR NOT NULL,
                    exit_quality VARCHAR NOT NULL,
                    risk_assessment_accurate BOOLEAN NOT NULL,
                    useful_evidence_json VARCHAR NOT NULL,
                    analyst_evaluations_json VARCHAR NOT NULL,
                    brier_score DOUBLE,
                    notes VARCHAR NOT NULL,
                    evaluated_at VARCHAR NOT NULL
                )
                """
            )

    def _seed_initial_memory_if_empty(self) -> None:
        with self._lock:
            count_row = self._conn.execute("SELECT COUNT(*) FROM agent_memory").fetchone()
            if count_row and count_row[0] > 0:
                return
            initial_lessons = [
                (
                    "MEM-PHASE0-001",
                    "MARKET_DATA_ERROR",
                    "Polymarket CLOB V2 blocks default Python urllib User-Agent (HTTP 403)",
                    "Live Phase 0 probe showed clob.polymarket.com/book returns HTTP 403 to Python-urllib/3.10. Ingestion adapter uses httpx with explicit research User-Agent and bounded timeouts.",
                    json.dumps({"endpoint": "https://clob.polymarket.com/book", "status_code": 403, "mitigation": "httpx custom User-Agent"}),
                    "VERIFIED_LESSON",
                    utc_now_iso(),
                ),
                (
                    "MEM-PHASE0-002",
                    "MARKET_DATA_INVARIANT",
                    "Polymarket CLOB /book returns bids ascending and asks descending",
                    "Live CLOB V2 book arrays are ordered worst-price-first (bids from 0.001 upward, asks from 0.999 downward). Book normalizer explicitly sorts bids descending and asks ascending before VWAP calculation.",
                    json.dumps({"endpoint": "https://clob.polymarket.com/book", "invariant": "sort_bids_desc_asks_asc"}),
                    "VERIFIED_LESSON",
                    utc_now_iso(),
                ),
                (
                    "MEM-PHASE0-003",
                    "FEE_MODEL",
                    "Polymarket Gamma feeSchedule specifies dynamic taker-only curve",
                    "Verified live Gamma feeSchedule: rate * shares * p * (1 - p) for taker orders when feesEnabled=true; makers pay 0%.",
                    json.dumps({"formula": "shares * rate * p * (1 - p)", "takerOnly": True}),
                    "VERIFIED_LESSON",
                    utc_now_iso(),
                ),
            ]
            self._conn.executemany(
                "INSERT INTO agent_memory VALUES (?, ?, ?, ?, ?, ?, ?)",
                initial_lessons,
            )

    def _backfill_structured_memory_from_legacy(self) -> None:
        """Idempotently backfill existing agent_memory rows into memory_entries without inventing evidence."""
        tier_map = {
            "FEE_MODEL": ("SEMANTIC", "PERMANENT", 0.95),
            "MARKET_DATA_INVARIANT": ("SEMANTIC", "PERMANENT", 0.95),
            "MARKET_DATA_ERROR": ("PROCEDURAL", "PERMANENT", 0.90),
            "BLOCKER_ESCALATION": ("EPISODIC", "STANDARD_90D", 0.70),
            "RISK_GOVERNANCE": ("EPISODIC", "PERMANENT", 0.95),
            "CALIBRATION_NOTE": ("AGENT_PERF", "STANDARD_90D", 0.75),
        }
        with self._lock:
            legacy_rows = self._conn.execute(
                "SELECT memory_id, category, title, summary, evidence_json, status, created_at FROM agent_memory"
            ).fetchall()
            for memory_id, category, title, summary, evidence_json, status, created_at in legacy_rows:
                exists = self._conn.execute(
                    "SELECT 1 FROM memory_entries WHERE memory_id = ?",
                    [memory_id],
                ).fetchone()
                if exists:
                    continue

                try:
                    raw_ev = json.loads(evidence_json or "{}")
                except (TypeError, ValueError):
                    raw_ev = {}

                # Preserve exact legacy evidence without fabricating anything
                evidence_list: list[dict[str, Any]] = []
                if isinstance(raw_ev, list):
                    evidence_list = [e for e in raw_ev if isinstance(e, dict)]
                elif isinstance(raw_ev, dict) and raw_ev:
                    evidence_list = [
                        {
                            "source_type": "LEGACY_AGENT_MEMORY",
                            "source_ref_id": memory_id,
                            "detail": f"Preserved Phase 0/1 evidence for {category}",
                            "payload": raw_ev,
                        }
                    ]

                memory_tier, retention_policy, default_conf = tier_map.get(
                    category, ("EPISODIC", "STANDARD_90D", 0.65)
                )
                norm_status = status
                # Do not treat an empty-evidence legacy record as a verified lesson
                if status == "VERIFIED_LESSON" and not evidence_list:
                    norm_status = "CANDIDATE"

                slug = "".join(ch.lower() if ch.isalnum() else "-" for ch in str(title)).strip("-")
                while "--" in slug:
                    slug = slug.replace("--", "-")
                memory_key = f"{memory_tier.lower()}:{str(category).lower()}:{slug[:64]}"
                content_obj = {
                    "legacy_memory_id": memory_id,
                    "subject_key": memory_key,
                    "raw_evidence_present": bool(evidence_list),
                }
                tags_obj = [str(category).lower(), "backfilled"]
                if str(memory_id).startswith("MEM-PHASE0"):
                    tags_obj.append("phase0")

                content_str = json.dumps(content_obj)
                ev_str = json.dumps(evidence_list)
                tags_str = json.dumps(tags_obj)

                self._conn.execute(
                    """
                    INSERT INTO memory_entries VALUES (
                        ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                    )
                    """,
                    [
                        memory_id,
                        memory_key,
                        memory_tier,
                        category,
                        title,
                        summary,
                        content_str,
                        ev_str,
                        tags_str,
                        default_conf if evidence_list else 0.4,
                        "legacy_backfill",
                        norm_status,
                        1,
                        1,
                        None,
                        None,
                        retention_policy,
                        None,
                        None,
                        created_at,
                        created_at,
                    ],
                )
                self._conn.execute(
                    """
                    INSERT INTO memory_versions VALUES (
                        ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                    )
                    """,
                    [
                        f"MVER-{uuid.uuid4().hex[:10].upper()}",
                        memory_id,
                        1,
                        title,
                        summary,
                        content_str,
                        ev_str,
                        default_conf if evidence_list else 0.4,
                        norm_status,
                        "Initial backfill from legacy agent_memory preserving original evidence",
                        "legacy_backfill",
                        created_at,
                    ],
                )

    def get_state(self, key: str, default: Any = None) -> Any:
        with self._lock:
            row = self._conn.execute(
                "SELECT value_json FROM system_state WHERE key = ?", [key]
            ).fetchone()
            if not row:
                return default
            return json.loads(row[0])

    def set_state(self, key: str, value: Any) -> None:
        with self._lock:
            payload = json.dumps(value)
            now = utc_now_iso()
            self._conn.execute(
                """
                INSERT INTO system_state (key, value_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT (key) DO UPDATE SET
                    value_json = excluded.value_json,
                    updated_at = excluded.updated_at
                """,
                [key, payload, now],
            )

    def is_kill_switch_active(self) -> bool:
        val = self.get_state("kill_switch_active", {"active": False})
        if isinstance(val, dict):
            return bool(val.get("active", False))
        return bool(val)

    def set_kill_switch(self, active: bool, reason: str, actor: str = "operator") -> dict[str, Any]:
        payload = {
            "active": bool(active),
            "reason": reason,
            "actor": actor,
            "updated_at": utc_now_iso(),
        }
        self.set_state("kill_switch_active", payload)
        return payload

    def record_snapshot(self, snapshot: dict[str, Any]) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO market_snapshots VALUES (
                    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                )
                """,
                [
                    snapshot["snapshot_id"],
                    snapshot["scan_id"],
                    snapshot["market_id"],
                    snapshot["condition_id"],
                    snapshot["question"],
                    snapshot["slug"],
                    snapshot["yes_token_id"],
                    snapshot["no_token_id"],
                    snapshot.get("yes_best_ask"),
                    snapshot.get("no_best_ask"),
                    snapshot.get("yes_best_bid"),
                    snapshot.get("no_best_bid"),
                    float(snapshot["yes_ask_depth_shares"]),
                    float(snapshot["no_ask_depth_shares"]),
                    float(snapshot["fee_rate"]),
                    bool(snapshot["fees_enabled"]),
                    bool(snapshot["neg_risk"]),
                    int(snapshot["clob_timestamp_ms"]),
                    json.dumps(snapshot.get("book_payload", {})),
                    snapshot["ingested_at"],
                ],
            )

    def save_event_reaction(self, reaction: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO event_reactions VALUES (
                    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                )
                """,
                [
                    reaction["reaction_id"],
                    reaction["domain"],
                    reaction["event_type"],
                    reaction["event_label"],
                    reaction["occurred_at"],
                    reaction.get("asset_label"),
                    reaction.get("market_label"),
                    reaction["reaction_direction"],
                    reaction.get("reaction_magnitude_pct"),
                    reaction["narrative"],
                    json.dumps(list(reaction.get("sources", []))),
                    json.dumps(list(reaction.get("keywords", []))),
                    reaction["created_at"],
                ],
            )
        return reaction

    def list_event_reactions(
        self, *, domain: str | None = None, event_type: str | None = None, limit: int = 100
    ) -> list[dict[str, Any]]:
        with self._lock:
            sql = "SELECT * FROM event_reactions"
            conds: list[str] = []
            params: list[Any] = []
            if domain:
                conds.append("domain = ?")
                params.append(domain.strip().upper())
            if event_type:
                conds.append("event_type = ?")
                params.append(event_type.strip().upper())
            if conds:
                sql += " WHERE " + " AND ".join(conds)
            sql += " ORDER BY occurred_at DESC LIMIT ?"
            params.append(int(limit))
            rows = self._conn.execute(sql, params).fetchall()
            cols = [d[0] for d in self._conn.description]
            items: list[dict[str, Any]] = []
            for row in rows:
                item = dict(zip(cols, row))
                item["sources"] = json.loads(item.pop("sources_json") or "[]")
                item["keywords"] = json.loads(item.pop("keywords_json") or "[]")
                items.append(item)
            return items

    def delete_event_reactions_by_label_prefix(self, prefix: str) -> int:
        """Remove recorded analogs whose event_label starts with prefix (test-data cleanup)."""
        if not prefix:
            return 0
        with self._lock:
            rows = self._conn.execute(
                "SELECT COUNT(*) FROM event_reactions WHERE event_label LIKE ?",
                [str(prefix) + "%"],
            ).fetchone()
            count = int(rows[0] or 0)
            if count:
                self._conn.execute(
                    "DELETE FROM event_reactions WHERE event_label LIKE ?",
                    [str(prefix) + "%"],
                )
        return count

    def save_council_session(self, session: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO council_sessions VALUES (
                    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                )
                """,
                [
                    session["session_id"],
                    session["domain"],
                    session.get("topic"),
                    session["verdict"],
                    float(session["confidence"]),
                    json.dumps(list(session.get("member_stances", []))),
                    json.dumps(dict(session.get("verdict_detail", {}))),
                    json.dumps(dict(session.get("key_metrics", {}))),
                    session.get("dissent"),
                    session["convened_at"],
                ],
            )
        return session

    def list_council_sessions(
        self, *, domain: str | None = None, limit: int = 50
    ) -> list[dict[str, Any]]:
        with self._lock:
            if domain:
                rows = self._conn.execute(
                    """
                    SELECT * FROM council_sessions WHERE domain = ?
                    ORDER BY convened_at DESC LIMIT ?
                    """,
                    [domain.strip().upper(), int(limit)],
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT * FROM council_sessions ORDER BY convened_at DESC LIMIT ?",
                    [int(limit)],
                ).fetchall()
        items: list[dict[str, Any]] = []
        for row in rows:
            cols = [d[0] for d in self._conn.description]
            item = dict(zip(cols, row))
            item["member_stances"] = json.loads(item.pop("member_stances_json") or "[]")
            item["verdict_detail"] = json.loads(item.pop("verdict_detail_json") or "{}")
            item["key_metrics"] = json.loads(item.pop("key_metrics_json") or "{}")
            items.append(item)
        return items

    def record_opportunity(self, opp: dict[str, Any]) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO arbitrage_opportunities VALUES (
                    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                )
                """,
                [
                    opp["opp_id"],
                    opp["scan_id"],
                    opp["market_id"],
                    opp["condition_id"],
                    opp["question"],
                    opp["slug"],
                    opp["venue"],
                    float(opp["target_shares"]),
                    opp.get("yes_vwap"),
                    opp.get("no_vwap"),
                    opp.get("combined_raw_cost"),
                    float(opp["taker_fees_usd"]),
                    float(opp["slippage_buffer_usd"]),
                    opp.get("total_executable_cost"),
                    float(opp["guaranteed_payout"]),
                    opp.get("gross_edge_pct"),
                    opp.get("net_edge_pct"),
                    float(opp["liquidity_participation_pct"]),
                    float(opp["leg_imbalance_ratio"]),
                    bool(opp["executable"]),
                    bool(opp["risk_gate_approved"]),
                    opp["risk_gate_reason"],
                    int(opp["data_age_ms"]),
                    opp["evaluated_at"],
                ],
            )

    def record_risk_audit(self, entry: dict[str, Any]) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO risk_gate_audit VALUES (
                    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                )
                """,
                [
                    entry["audit_id"],
                    entry["request_id"],
                    entry["venue"],
                    entry["strategy_tier"],
                    entry["execution_mode"],
                    entry["market_id"],
                    float(entry["requested_notional_usd"]),
                    float(entry["net_edge_pct"]),
                    float(entry["liquidity_participation_pct"]),
                    int(entry["data_age_ms"]),
                    entry["decision"],
                    json.dumps(entry["failed_rules"]),
                    bool(entry["kill_switch_active"]),
                    entry["summary"],
                    entry["decided_at"],
                ],
            )

    def add_memory(
        self,
        category: str,
        title: str,
        summary: str,
        evidence: dict[str, Any] | None = None,
        status: str = "RECORDED",
    ) -> dict[str, Any]:
        memory_id = f"MEM-{uuid.uuid4().hex[:10].upper()}"
        created_at = utc_now_iso()
        evidence_obj = evidence or {}
        with self._lock:
            self._conn.execute(
                "INSERT INTO agent_memory VALUES (?, ?, ?, ?, ?, ?, ?)",
                [
                    memory_id,
                    category,
                    title,
                    summary,
                    json.dumps(evidence_obj),
                    status,
                    created_at,
                ],
            )
        return {
            "memory_id": memory_id,
            "category": category,
            "title": title,
            "summary": summary,
            "evidence": evidence_obj,
            "status": status,
            "created_at": created_at,
        }

    def list_opportunities(self, limit: int = 100, latest_scan_only: bool = False) -> list[dict[str, Any]]:
        with self._lock:
            if latest_scan_only:
                rows = self._conn.execute(
                    """
                    WITH latest AS (
                        SELECT scan_id FROM arbitrage_opportunities
                        ORDER BY evaluated_at DESC LIMIT 1
                    )
                    SELECT o.* FROM arbitrage_opportunities o
                    JOIN latest l ON o.scan_id = l.scan_id
                    ORDER BY COALESCE(o.net_edge_pct, -999.0) DESC
                    LIMIT ?
                    """,
                    [limit],
                ).fetchall()
            else:
                rows = self._conn.execute(
                    """
                    SELECT * FROM arbitrage_opportunities
                    ORDER BY evaluated_at DESC, COALESCE(net_edge_pct, -999.0) DESC
                    LIMIT ?
                    """,
                    [limit],
                ).fetchall()
            cols = [d[0] for d in self._conn.description]
            return [dict(zip(cols, r)) for r in rows]

    def get_latest_snapshot_for_market(self, market_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT * FROM market_snapshots
                WHERE market_id = ?
                ORDER BY ingested_at DESC
                LIMIT 1
                """,
                [market_id],
            ).fetchone()
            if not row:
                return None
            cols = [d[0] for d in self._conn.description]
            record = dict(zip(cols, row))
            record["book_payload"] = json.loads(record.pop("book_payload_json", "{}"))
            return record

    def list_risk_audit(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM risk_gate_audit ORDER BY decided_at DESC LIMIT ?",
                [limit],
            ).fetchall()
            cols = [d[0] for d in self._conn.description]
            result = []
            for r in rows:
                d = dict(zip(cols, r))
                d["failed_rules"] = json.loads(d.pop("failed_rules_json", "[]"))
                result.append(d)
            return result

    def list_memory(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM agent_memory ORDER BY created_at DESC LIMIT ?",
                [limit],
            ).fetchall()
            cols = [d[0] for d in self._conn.description]
            result = []
            for r in rows:
                d = dict(zip(cols, r))
                d["evidence"] = json.loads(d.pop("evidence_json", "{}"))
                result.append(d)
            return result

    def get_historical_edge_series(self, limit: int = 40) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT
                    scan_id,
                    MIN(evaluated_at) AS scan_time,
                    COUNT(*) AS markets_evaluated,
                    SUM(CASE WHEN risk_gate_approved THEN 1 ELSE 0 END) AS approved_count,
                    MAX(net_edge_pct) AS best_net_edge_pct,
                    AVG(net_edge_pct) AS avg_net_edge_pct
                FROM arbitrage_opportunities
                WHERE executable = TRUE AND net_edge_pct IS NOT NULL
                GROUP BY scan_id
                ORDER BY scan_time ASC
                LIMIT ?
                """,
                [limit],
            ).fetchall()
            cols = [d[0] for d in self._conn.description]
            return [dict(zip(cols, r)) for r in rows]

    def upsert_cross_venue_pair(self, pair: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO cross_venue_pairs VALUES (
                    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                )
                ON CONFLICT (pair_id) DO UPDATE SET
                    poly_market_id = excluded.poly_market_id,
                    poly_question = excluded.poly_question,
                    kalshi_ticker = excluded.kalshi_ticker,
                    kalshi_title = excluded.kalshi_title,
                    resolution_source_verified = excluded.resolution_source_verified,
                    predicate_verified = excluded.predicate_verified,
                    polarity_inverted = excluded.polarity_inverted,
                    void_rules_compatible = excluded.void_rules_compatible,
                    allow_early_close_variance = excluded.allow_early_close_variance,
                    identical_settlement_verified = excluded.identical_settlement_verified,
                    settlement_status = excluded.settlement_status,
                    mismatch_reasons_json = excluded.mismatch_reasons_json,
                    cutoff_delta_hours = excluded.cutoff_delta_hours,
                    notes = excluded.notes
                """,
                [
                    pair["pair_id"],
                    pair["poly_market_id"],
                    pair["poly_question"],
                    pair["kalshi_ticker"],
                    pair["kalshi_title"],
                    bool(pair["resolution_source_verified"]),
                    bool(pair["predicate_verified"]),
                    bool(pair["polarity_inverted"]),
                    bool(pair["void_rules_compatible"]),
                    bool(pair["allow_early_close_variance"]),
                    bool(pair["identical_settlement_verified"]),
                    pair["settlement_status"],
                    json.dumps(list(pair.get("mismatch_reasons", []))),
                    pair.get("cutoff_delta_hours"),
                    pair.get("notes", ""),
                    pair["created_at"],
                ],
            )
        return pair

    def list_cross_venue_pairs(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM cross_venue_pairs ORDER BY created_at DESC LIMIT ?",
                [limit],
            ).fetchall()
            cols = [d[0] for d in self._conn.description]
            out = []
            for r in rows:
                d = dict(zip(cols, r))
                d["mismatch_reasons"] = json.loads(d.pop("mismatch_reasons_json", "[]"))
                out.append(d)
            return out

    def find_cross_venue_pair(self, poly_market_id: str, kalshi_ticker: str) -> dict[str, Any] | None:
        """Look up a registered pair by its underlying venue market identifiers."""
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM cross_venue_pairs WHERE poly_market_id = ? AND kalshi_ticker = ? LIMIT 1",
                [poly_market_id, kalshi_ticker],
            ).fetchone()
            if not row:
                return None
            cols = [d[0] for d in self._conn.description]
            d = dict(zip(cols, row))
            d["mismatch_reasons"] = json.loads(d.pop("mismatch_reasons_json", "[]"))
            return d

    def get_cross_venue_pair(self, pair_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM cross_venue_pairs WHERE pair_id = ?", [pair_id]
            ).fetchone()
            if not row:
                return None
            cols = [d[0] for d in self._conn.description]
            d = dict(zip(cols, row))
            d["mismatch_reasons"] = json.loads(d.pop("mismatch_reasons_json", "[]"))
            return d

    def record_cross_venue_opportunity(self, opp: dict[str, Any]) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO cross_venue_opportunities VALUES (
                    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                )
                """,
                [
                    opp["xopp_id"],
                    opp["scan_id"],
                    opp["pair_id"],
                    opp["poly_market_id"],
                    opp["kalshi_ticker"],
                    opp["question"],
                    opp["direction"],
                    opp["leg1_venue"],
                    opp["leg1_outcome"],
                    opp["leg2_venue"],
                    opp["leg2_outcome"],
                    float(opp["target_shares"]),
                    opp.get("leg1_vwap"),
                    opp.get("leg2_vwap"),
                    opp.get("combined_raw_cost"),
                    float(opp["total_fees_usd"]),
                    float(opp["slippage_buffer_usd"]),
                    opp.get("total_executable_cost"),
                    opp.get("gross_edge_pct"),
                    opp.get("net_edge_pct"),
                    float(opp["liquidity_participation_pct"]),
                    float(opp["leg_imbalance_ratio"]),
                    bool(opp["executable"]),
                    bool(opp["identical_settlement_verified"]),
                    opp["settlement_status"],
                    bool(opp["risk_gate_approved"]),
                    opp["risk_gate_reason"],
                    opp["risk_audit_id"],
                    int(opp["data_age_ms"]),
                    opp.get("route_a_net_edge_pct"),
                    opp.get("route_b_net_edge_pct"),
                    opp.get("provenance", "LIVE"),
                    opp["evaluated_at"],
                ],
            )

    def list_cross_venue_opportunities(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM cross_venue_opportunities ORDER BY evaluated_at DESC LIMIT ?",
                [limit],
            ).fetchall()
            cols = [d[0] for d in self._conn.description]
            return [dict(zip(cols, r)) for r in rows]

    def record_paper_order(self, order: dict[str, Any]) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO paper_orders VALUES (
                    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                )
                """,
                [
                    order["order_id"],
                    order["execution_id"],
                    order["pair_id"],
                    order["audit_id"],
                    int(order["leg_number"]),
                    order["venue"],
                    order["market_ref"],
                    order["side"],
                    order["outcome"],
                    order["order_type"],
                    float(order["requested_shares"]),
                    float(order["filled_shares"]),
                    float(order["limit_price"]),
                    order.get("avg_fill_price"),
                    float(order["fees_usd"]),
                    int(order["latency_ms"]),
                    order["status"],
                    order["reason"],
                    "SIMULATED",
                    order["created_at"],
                ],
            )

    def record_paper_fill(self, fill: dict[str, Any]) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO paper_fills VALUES (
                    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                )
                """,
                [
                    fill["fill_id"],
                    fill["execution_id"],
                    fill["order_id"],
                    fill["venue"],
                    fill["market_ref"],
                    fill["side"],
                    fill["outcome"],
                    float(fill["shares"]),
                    float(fill["fill_price"]),
                    float(fill["notional_usd"]),
                    float(fill["fee_usd"]),
                    bool(fill["is_unwind"]),
                    "SIMULATED",
                    fill["filled_at"],
                ],
            )

    def record_paper_position(self, pos: dict[str, Any]) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO paper_positions VALUES (
                    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                )
                """,
                [
                    pos["position_id"],
                    pos["execution_id"],
                    pos["pair_id"],
                    pos["venue"],
                    pos["market_ref"],
                    pos["outcome"],
                    float(pos["shares"]),
                    float(pos["entry_price"]),
                    float(pos["notional_usd"]),
                    float(pos["locked_payout_usd"]),
                    pos["status"],
                    "SIMULATED",
                    pos["updated_at"],
                ],
            )

    def record_paper_pnl(self, entry: dict[str, Any]) -> None:
        resolution_result = str(entry.get("resolution_result") or "PENDING").strip().upper()
        res_ev = entry.get("resolution_evidence")
        res_ev_json = json.dumps(res_ev if isinstance(res_ev, list) else [])
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO paper_pnl_ledger (
                    ledger_id,
                    execution_id,
                    pair_id,
                    event_type,
                    outcome_status,
                    matched_shares,
                    unwound_shares,
                    gross_cost_usd,
                    fees_usd,
                    realized_pnl_usd,
                    locked_arb_edge_usd,
                    notes,
                    provenance,
                    recorded_at,
                    resolution_result,
                    resolution_notes,
                    resolved_by,
                    resolved_at,
                    learning_cycle_id,
                    linked_prediction_id,
                    arena_model_id,
                    resolution_source,
                    resolution_evidence_json
                ) VALUES (
                    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                )
                """,
                [
                    entry["ledger_id"],
                    entry["execution_id"],
                    entry["pair_id"],
                    entry["event_type"],
                    entry["outcome_status"],
                    float(entry["matched_shares"]),
                    float(entry["unwound_shares"]),
                    float(entry["gross_cost_usd"]),
                    float(entry["fees_usd"]),
                    float(entry["realized_pnl_usd"]),
                    float(entry["locked_arb_edge_usd"]),
                    entry["notes"],
                    "SIMULATED",
                    entry["recorded_at"],
                    resolution_result,
                    str(entry.get("resolution_notes") or ""),
                    entry.get("resolved_by"),
                    entry.get("resolved_at"),
                    entry.get("learning_cycle_id"),
                    entry.get("linked_prediction_id"),
                    entry.get("arena_model_id"),
                    str(entry.get("resolution_source") or ""),
                    res_ev_json,
                ],
            )

    def _normalize_paper_pnl_row(self, row_dict: dict[str, Any]) -> dict[str, Any]:
        row_dict["resolution_result"] = str(row_dict.get("resolution_result") or "PENDING").upper()
        row_dict["resolution_notes"] = str(row_dict.get("resolution_notes") or "")
        row_dict["resolution_source"] = str(row_dict.get("resolution_source") or "")
        raw_ev = row_dict.pop("resolution_evidence_json", "[]")
        try:
            parsed_ev = json.loads(raw_ev) if isinstance(raw_ev, str) else raw_ev
            row_dict["resolution_evidence"] = parsed_ev if isinstance(parsed_ev, list) else []
        except Exception:
            row_dict["resolution_evidence"] = []
        return row_dict

    def get_paper_pnl_entry(self, ledger_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM paper_pnl_ledger WHERE ledger_id = ?",
                [ledger_id],
            ).fetchone()
            if not row:
                return None
            cols = [d[0] for d in self._conn.description]
            return self._normalize_paper_pnl_row(dict(zip(cols, row)))

    def get_paper_pnl_by_linked_prediction(self, prediction_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM paper_pnl_ledger WHERE linked_prediction_id = ? LIMIT 1",
                [prediction_id],
            ).fetchone()
            if not row:
                return None
            cols = [d[0] for d in self._conn.description]
            return self._normalize_paper_pnl_row(dict(zip(cols, row)))

    def list_paper_market_refs_for_execution(self, execution_id: str, pair_id: str) -> set[str]:
        """Collect all authoritative market identifiers tied to a paper execution & its pair."""
        refs: set[str] = set()
        if pair_id and pair_id.strip():
            refs.add(pair_id.strip())
        with self._lock:
            pair = self.get_cross_venue_pair(pair_id)
            if pair:
                if pair.get("poly_market_id"):
                    refs.add(str(pair["poly_market_id"]).strip())
                if pair.get("kalshi_ticker"):
                    refs.add(str(pair["kalshi_ticker"]).strip())
            for tbl in ("paper_orders", "paper_positions"):
                rows = self._conn.execute(
                    f"SELECT DISTINCT market_ref FROM {tbl} WHERE execution_id = ?",
                    [execution_id],
                ).fetchall()
                for (mref,) in rows:
                    if mref and str(mref).strip():
                        refs.add(str(mref).strip())
        return refs

    def has_learning_cycle_for_source(self, source_type: str, source_ref_id: str) -> bool:
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) FROM learning_cycles WHERE source_type = ? AND source_ref_id = ?",
                [source_type.strip().upper(), source_ref_id.strip()],
            ).fetchone()
            return bool(row and int(row[0] or 0) > 0)

    def resolve_paper_pnl_entry(
        self,
        ledger_id: str,
        *,
        resolution_result: str,
        resolution_notes: str,
        resolved_by: str,
        resolved_at: str,
        learning_cycle_id: str | None = None,
        linked_prediction_id: str | None = None,
        arena_model_id: str | None = None,
        resolution_source: str = "",
        resolution_evidence: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        norm_result = resolution_result.strip().upper()
        if norm_result not in ("YES", "NO", "VOID"):
            raise ValueError("resolution_result must be one of YES, NO, or VOID")
        ev_json = json.dumps(resolution_evidence if isinstance(resolution_evidence, list) else [])
        with self._lock:
            existing = self.get_paper_pnl_entry(ledger_id)
            if not existing:
                raise ValueError(f"Unknown paper blotter ledger_id '{ledger_id}'")
            if existing["resolution_result"] != "PENDING":
                raise ValueError(
                    f"Paper blotter entry '{ledger_id}' is already resolved as '{existing['resolution_result']}'"
                )
            self._conn.execute(
                """
                UPDATE paper_pnl_ledger
                SET
                    resolution_result = ?,
                    resolution_notes = ?,
                    resolved_by = ?,
                    resolved_at = ?,
                    learning_cycle_id = ?,
                    linked_prediction_id = ?,
                    arena_model_id = ?,
                    resolution_source = ?,
                    resolution_evidence_json = ?
                WHERE ledger_id = ?
                """,
                [
                    norm_result,
                    resolution_notes.strip()[:600],
                    resolved_by.strip()[:64],
                    resolved_at,
                    learning_cycle_id,
                    linked_prediction_id,
                    arena_model_id,
                    resolution_source.strip()[:160],
                    ev_json,
                    ledger_id,
                ],
            )
            updated = self.get_paper_pnl_entry(ledger_id)
            assert updated is not None
            return updated

    def list_paper_orders(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM paper_orders ORDER BY created_at DESC LIMIT ?", [limit]
            ).fetchall()
            cols = [d[0] for d in self._conn.description]
            return [dict(zip(cols, r)) for r in rows]

    def list_paper_fills(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM paper_fills ORDER BY filled_at DESC LIMIT ?", [limit]
            ).fetchall()
            cols = [d[0] for d in self._conn.description]
            return [dict(zip(cols, r)) for r in rows]

    def list_paper_positions(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM paper_positions ORDER BY updated_at DESC LIMIT ?", [limit]
            ).fetchall()
            cols = [d[0] for d in self._conn.description]
            return [dict(zip(cols, r)) for r in rows]

    def list_paper_pnl(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM paper_pnl_ledger ORDER BY recorded_at DESC LIMIT ?", [limit]
            ).fetchall()
            cols = [d[0] for d in self._conn.description]
            return [self._normalize_paper_pnl_row(dict(zip(cols, r))) for r in rows]

    def get_paper_venue_exposures(self) -> dict[str, float]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT LOWER(venue) AS v, COALESCE(SUM(notional_usd), 0.0) AS exp
                FROM paper_positions
                WHERE status IN ('OPEN_HEDGED', 'OPEN_UNHEDGED')
                GROUP BY LOWER(venue)
                """
            ).fetchall()
            exposures = {"polymarket": 0.0, "kalshi": 0.0}
            for venue_name, exp in rows:
                exposures[str(venue_name)] = round(float(exp or 0.0), 4)
            return exposures

    def get_daily_tier1_simulated_pnl_usd(self) -> float:
        with self._lock:
            today_prefix = datetime.now(timezone.utc).date().isoformat()
            row = self._conn.execute(
                """
                SELECT COALESCE(SUM(realized_pnl_usd), 0.0)
                FROM paper_pnl_ledger
                WHERE SUBSTR(recorded_at, 1, 10) = ?
                """,
                [today_prefix],
            ).fetchone()
            return round(float(row[0] or 0.0), 4) if row else 0.0

    def get_daily_tier1_simulated_loss_usd(self) -> float:
        """Return positive loss magnitude today (>= 0.0) for Risk Gate daily loss limit enforcement."""
        pnl = self.get_daily_tier1_simulated_pnl_usd()
        return round(max(0.0, -pnl), 4)

    def get_paper_summary(self) -> dict[str, Any]:
        with self._lock:
            exposures = self.get_paper_venue_exposures()
            daily_realized = self.get_daily_tier1_simulated_pnl_usd()
            row = self._conn.execute(
                """
                SELECT
                    COUNT(*) AS executions,
                    COALESCE(SUM(realized_pnl_usd), 0.0) AS total_realized_pnl_usd,
                    COALESCE(SUM(locked_arb_edge_usd), 0.0) AS total_locked_arb_edge_usd,
                    COALESCE(SUM(fees_usd), 0.0) AS total_fees_usd,
                    COALESCE(SUM(matched_shares), 0.0) AS total_matched_shares,
                    COALESCE(SUM(unwound_shares), 0.0) AS total_unwound_shares,
                    COALESCE(SUM(CASE WHEN COALESCE(resolution_result, 'PENDING') != 'PENDING' THEN 1 ELSE 0 END), 0) AS resolved_entries_count,
                    COALESCE(SUM(CASE WHEN COALESCE(resolution_result, 'PENDING') = 'PENDING' THEN 1 ELSE 0 END), 0) AS pending_resolution_count
                FROM paper_pnl_ledger
                """
            ).fetchone()
            return {
                "provenance": "SIMULATED",
                "venue_exposures": exposures,
                "deployed_exposure_usd": round(sum(exposures.values()), 4),
                "daily_simulated_pnl_usd": daily_realized,
                "daily_simulated_loss_usd": round(max(0.0, -daily_realized), 4),
                "executions": int(row[0] or 0),
                "total_realized_pnl_usd": round(float(row[1] or 0.0), 4),
                "total_locked_arb_edge_usd": round(float(row[2] or 0.0), 4),
                "total_fees_usd": round(float(row[3] or 0.0), 4),
                "total_matched_shares": round(float(row[4] or 0.0), 4),
                "total_unwound_shares": round(float(row[5] or 0.0), 4),
                "resolved_entries_count": int(row[6] or 0),
                "pending_resolution_count": int(row[7] or 0),
            }

    def record_system_event(
        self,
        *,
        severity: str,
        component: str,
        event_type: str,
        message: str,
        detail: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        evt_id = f"EVT-{uuid.uuid4().hex[:10].upper()}"
        now_iso = utc_now_iso()
        sev = severity.strip().upper()
        with self._lock:
            self._conn.execute(
                "INSERT INTO system_events VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    evt_id,
                    sev,
                    component.strip(),
                    event_type.strip().upper(),
                    message.strip()[:500],
                    json.dumps(detail or {}),
                    False,
                    now_iso,
                ],
            )
        return {
            "event_id": evt_id,
            "severity": sev,
            "component": component.strip(),
            "event_type": event_type.strip().upper(),
            "message": message.strip()[:500],
            "detail": detail or {},
            "acknowledged": False,
            "created_at": now_iso,
        }

    def list_system_events(
        self, *, severity: str | None = None, limit: int = 80
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if severity:
            clauses.append("severity = ?")
            params.append(severity.strip().upper())
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM system_events {where_sql} ORDER BY created_at DESC LIMIT ?"
        params.append(limit)
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
            cols = [d[0] for d in self._conn.description]
            out: list[dict[str, Any]] = []
            for r in rows:
                d = dict(zip(cols, r))
                d["detail"] = json.loads(d.pop("detail_json", "{}"))
                out.append(d)
            return out

    def get_counts(self) -> dict[str, int]:
        with self._lock:
            snaps = self._conn.execute("SELECT COUNT(*) FROM market_snapshots").fetchone()[0]
            opps = self._conn.execute("SELECT COUNT(*) FROM arbitrage_opportunities").fetchone()[0]
            audits = self._conn.execute("SELECT COUNT(*) FROM risk_gate_audit").fetchone()[0]
            memories = self._conn.execute("SELECT COUNT(*) FROM agent_memory").fetchone()[0]
            xpairs = self._conn.execute("SELECT COUNT(*) FROM cross_venue_pairs").fetchone()[0]
            xopps = self._conn.execute("SELECT COUNT(*) FROM cross_venue_opportunities").fetchone()[0]
            porders = self._conn.execute("SELECT COUNT(*) FROM paper_orders").fetchone()[0]
            pfills = self._conn.execute("SELECT COUNT(*) FROM paper_fills").fetchone()[0]
            smem = self._conn.execute("SELECT COUNT(*) FROM memory_entries").fetchone()[0]
            lcycles = self._conn.execute("SELECT COUNT(*) FROM learning_cycles").fetchone()[0]
            regcases = self._conn.execute("SELECT COUNT(*) FROM generated_regression_cases").fetchone()[0]
            atasks = self._conn.execute("SELECT COUNT(*) FROM agent_tasks").fetchone()[0]
            workers = self._conn.execute(
                "SELECT COUNT(*) FROM worker_registry WHERE status != 'STOPPED'"
            ).fetchone()[0]
            blockers = self._conn.execute("SELECT COUNT(*) FROM blocker_events").fetchone()[0]
            preds = self._conn.execute("SELECT COUNT(*) FROM predictions").fetchone()[0]
            cfgvers = self._conn.execute("SELECT COUNT(*) FROM config_versions").fetchone()[0]
            routing = self._conn.execute("SELECT COUNT(*) FROM model_routing_log").fetchone()[0]
            soaks = self._conn.execute("SELECT COUNT(*) FROM soak_runs").fetchone()[0]
            cstress = self._conn.execute("SELECT COUNT(*) FROM concurrency_stress_runs").fetchone()[0]
            rvals = self._conn.execute("SELECT COUNT(*) FROM research_validations").fetchone()[0]
            advrevs = self._conn.execute("SELECT COUNT(*) FROM adversarial_reviews").fetchone()[0]
            pstress = self._conn.execute("SELECT COUNT(*) FROM paper_stress_runs").fetchone()[0]
            sysevts = self._conn.execute("SELECT COUNT(*) FROM system_events").fetchone()[0]
            users_cnt = self._conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
            active_sess = self._conn.execute(
                "SELECT COUNT(*) FROM sessions WHERE revoked_at IS NULL"
            ).fetchone()[0]
            sec_audits = self._conn.execute("SELECT COUNT(*) FROM security_audit_log").fetchone()[0]
            md_snaps = self._conn.execute("SELECT COUNT(*) FROM market_driver_snapshots").fetchone()[0]
            councils = self._conn.execute("SELECT COUNT(*) FROM council_deliberations").fetchone()[0]
            mforecasts = self._conn.execute("SELECT COUNT(*) FROM movement_forecasts").fetchone()[0]
            sol_cands = self._conn.execute("SELECT COUNT(*) FROM solana_candidates").fetchone()[0]
            sol_pos = self._conn.execute("SELECT COUNT(*) FROM solana_paper_positions").fetchone()[0]
            return {
                "snapshots": int(snaps),
                "opportunities": int(opps),
                "audits": int(audits),
                "memories": int(memories),
                "cross_venue_pairs": int(xpairs),
                "cross_venue_opportunities": int(xopps),
                "paper_orders": int(porders),
                "paper_fills": int(pfills),
                "structured_memories": int(smem),
                "learning_cycles": int(lcycles),
                "regression_cases": int(regcases),
                "agent_tasks": int(atasks),
                "active_workers": int(workers),
                "blocker_events": int(blockers),
                "predictions": int(preds),
                "config_versions": int(cfgvers),
                "routing_events": int(routing),
                "soak_runs": int(soaks),
                "concurrency_stress_runs": int(cstress),
                "research_validations": int(rvals),
                "adversarial_reviews": int(advrevs),
                "paper_stress_runs": int(pstress),
                "system_events": int(sysevts),
                "users": int(users_cnt),
                "active_sessions": int(active_sess),
                "security_audit_logs": int(sec_audits),
                "market_driver_snapshots": int(md_snaps),
                "council_deliberations": int(councils),
                "movement_forecasts": int(mforecasts),
                "solana_candidates": int(sol_cands),
                "solana_paper_positions": int(sol_pos),
            }

    # ------------------------------------------------------------------
    # Solana Research Desk & Simulated Paper Ledger Persistence
    # ------------------------------------------------------------------
    def get_solana_balance_usd(self, default_balance: float = 280.0) -> float:
        state = self.get_state("solana_paper_balance_usd")
        if isinstance(state, dict) and "balance_usd" in state:
            return round(float(state["balance_usd"]), 2)
        return round(float(default_balance), 2)

    def set_solana_balance_usd(self, balance_usd: float) -> float:
        val = round(max(0.0, float(balance_usd)), 2)
        self.set_state("solana_paper_balance_usd", {"balance_usd": val})
        return val

    def upsert_solana_candidate(self, record: dict[str, Any]) -> dict[str, Any]:
        now_iso = utc_now_iso()
        with self._lock:
            existing = self.get_solana_candidate(record["mint"])
            discovered_at = (
                record.get("discovered_at")
                or (existing.get("discovered_at") if existing else None)
                or now_iso
            )
            self._conn.execute(
                """
                INSERT OR REPLACE INTO solana_candidates VALUES (
                    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                )
                """,
                [
                    record["mint"],
                    record.get("symbol", "UNKNOWN"),
                    record.get("pair_address"),
                    record.get("dex_id"),
                    record.get("source", "unverified"),
                    record.get("price_usd"),
                    record.get("liquidity_usd"),
                    record.get("volume_1h_usd"),
                    record.get("status", "REJECTED"),
                    record.get("analyst_score"),
                    record.get("analyst_rationale"),
                    record.get("analyst_provider"),
                    json.dumps(record.get("rejection_reasons") or []),
                    json.dumps(record.get("evidence") or {}),
                    json.dumps(record.get("raw_evidence") or {}),
                    record.get("provenance", "UNAVAILABLE"),
                    discovered_at,
                    now_iso,
                ],
            )
            out = self.get_solana_candidate(record["mint"])
            assert out is not None
            return out

    def get_solana_candidate(self, mint: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM solana_candidates WHERE mint = ?", [mint]
            ).fetchone()
            if not row:
                return None
            cols = [d[0] for d in self._conn.description]
            d = dict(zip(cols, row))
            d["rejection_reasons"] = json.loads(d.pop("rejection_reasons_json", "[]"))
            d["evidence"] = json.loads(d.pop("evidence_json", "{}"))
            d["raw_evidence"] = json.loads(d.pop("raw_evidence_json", "{}"))
            return d

    def list_solana_candidates(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM solana_candidates ORDER BY updated_at DESC LIMIT ?",
                [limit],
            ).fetchall()
            cols = [d[0] for d in self._conn.description]
            out: list[dict[str, Any]] = []
            for r in rows:
                d = dict(zip(cols, r))
                d["rejection_reasons"] = json.loads(d.pop("rejection_reasons_json", "[]"))
                d["evidence"] = json.loads(d.pop("evidence_json", "{}"))
                d["raw_evidence"] = json.loads(d.pop("raw_evidence_json", "{}"))
                out.append(d)
            return out

    def upsert_solana_position(self, pos: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO solana_paper_positions VALUES (
                    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                )
                """,
                [
                    pos["position_id"],
                    pos["mint"],
                    pos["symbol"],
                    float(pos["entry_price"]),
                    float(pos["mark_price"]),
                    float(pos["peak_price"]),
                    float(pos["notional_usd"]),
                    bool(pos.get("trailing_active", False)),
                    pos["status"],
                    pos.get("exit_reason"),
                    float(pos.get("realized_pnl_usd", 0.0)),
                    float(pos.get("realized_pnl_pct", 0.0)),
                    pos.get("provenance", "SIMULATED"),
                    pos["opened_at"],
                    pos.get("updated_at") or utc_now_iso(),
                    pos.get("closed_at"),
                ],
            )
            row = self._conn.execute(
                "SELECT * FROM solana_paper_positions WHERE position_id = ?",
                [pos["position_id"]],
            ).fetchone()
            cols = [d[0] for d in self._conn.description]
            assert row is not None
            return dict(zip(cols, row))

    def list_solana_positions(
        self, *, status: str | None = None, limit: int = 100
    ) -> list[dict[str, Any]]:
        with self._lock:
            if status:
                rows = self._conn.execute(
                    "SELECT * FROM solana_paper_positions WHERE status = ? ORDER BY updated_at DESC LIMIT ?",
                    [status.upper(), limit],
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT * FROM solana_paper_positions ORDER BY updated_at DESC LIMIT ?",
                    [limit],
                ).fetchall()
            cols = [d[0] for d in self._conn.description]
            return [dict(zip(cols, r)) for r in rows]

    def add_solana_event(
        self, *, agent: str, event: str, mint: str | None = None, details: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        ev_id = f"SOLEV-{uuid.uuid4().hex[:10].upper()}"
        now_iso = utc_now_iso()
        with self._lock:
            self._conn.execute(
                "INSERT INTO solana_paper_events VALUES (?, ?, ?, ?, ?, ?)",
                [
                    ev_id,
                    agent.strip().upper(),
                    event.strip().upper(),
                    mint,
                    json.dumps(details or {}),
                    now_iso,
                ],
            )
        return {
            "event_id": ev_id,
            "agent": agent.strip().upper(),
            "event": event.strip().upper(),
            "mint": mint,
            "details": details or {},
            "created_at": now_iso,
        }

    def list_solana_events(self, limit: int = 80) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM solana_paper_events ORDER BY created_at DESC LIMIT ?",
                [limit],
            ).fetchall()
            cols = [d[0] for d in self._conn.description]
            out: list[dict[str, Any]] = []
            for r in rows:
                d = dict(zip(cols, r))
                d["details"] = json.loads(d.pop("details_json", "{}"))
                out.append(d)
            return out

    # ------------------------------------------------------------------
    # Dataset Snapshots & Split Enforcement Persistence
    # ------------------------------------------------------------------
    def get_dataset_snapshot(self, dataset_snapshot_id: str) -> dict[str, Any] | None:
        cleaned = (dataset_snapshot_id or "").strip()
        if not cleaned:
            return None
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM dataset_snapshots WHERE dataset_snapshot_id = ?",
                [cleaned],
            ).fetchone()
            if not row:
                return None
            cols = [d[0] for d in self._conn.description]
            return dict(zip(cols, row))

    def list_dataset_snapshots(
        self,
        *,
        dataset_version: str | None = None,
        split: str | None = None,
        market_scope: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if dataset_version:
            clauses.append("dataset_version = ?")
            params.append(dataset_version.strip())
        if split:
            clauses.append("split = ?")
            params.append(split.strip().upper())
        if market_scope:
            clauses.append("market_scope = ?")
            params.append(market_scope.strip().lower())
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM dataset_snapshots {where_sql} ORDER BY window_start ASC, created_at DESC LIMIT ?"
        params.append(limit)
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
            cols = [d[0] for d in self._conn.description]
            return [dict(zip(cols, r)) for r in rows]

    def insert_dataset_snapshot(self, snap: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO dataset_snapshots (
                    dataset_snapshot_id, dataset_version, snapshot_hash, split,
                    window_start, window_end, market_scope, description, created_by, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    snap["dataset_snapshot_id"],
                    snap["dataset_version"],
                    snap["snapshot_hash"],
                    snap["split"],
                    snap["window_start"],
                    snap["window_end"],
                    snap["market_scope"],
                    snap.get("description", ""),
                    snap.get("created_by", "system"),
                    snap.get("created_at") or utc_now_iso(),
                ],
            )
            created = self.get_dataset_snapshot(snap["dataset_snapshot_id"])
            assert created is not None
            return created

    # ------------------------------------------------------------------
    # Settlement Verification Queue Persistence
    # ------------------------------------------------------------------
    def _row_to_settlement_queue_item(self, cols: list[str], row: tuple[Any, ...]) -> dict[str, Any]:
        d = dict(zip(cols, row))
        d["evidence"] = json.loads(d.pop("evidence_json", "{}"))
        d["conflict_reasons"] = json.loads(d.pop("conflict_reasons_json", "[]"))
        return d

    def get_settlement_queue_item(self, queue_id: str) -> dict[str, Any] | None:
        cleaned = (queue_id or "").strip()
        if not cleaned:
            return None
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM settlement_verification_queue WHERE queue_id = ?",
                [cleaned],
            ).fetchone()
            if not row:
                return None
            cols = [d[0] for d in self._conn.description]
            return self._row_to_settlement_queue_item(cols, row)

    def insert_settlement_queue_item(self, item: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO settlement_verification_queue (
                    queue_id, venue, market_id, linked_prediction_id, linked_ledger_id,
                    source_name, proposed_outcome, verification_status, settlement_timestamp,
                    evidence_json, conflict_reasons_json, fetched_by, fetched_at,
                    reviewed_by, reviewed_at, review_notes, resolution_cycle_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    item["queue_id"],
                    item["venue"],
                    item["market_id"],
                    item.get("linked_prediction_id"),
                    item.get("linked_ledger_id"),
                    item["source_name"],
                    item["proposed_outcome"],
                    item["verification_status"],
                    item.get("settlement_timestamp"),
                    json.dumps(item.get("evidence") or {}),
                    json.dumps(item.get("conflict_reasons") or []),
                    item.get("fetched_by", "system"),
                    item.get("fetched_at") or utc_now_iso(),
                    item.get("reviewed_by"),
                    item.get("reviewed_at"),
                    item.get("review_notes", ""),
                    item.get("resolution_cycle_id"),
                ],
            )
            created = self.get_settlement_queue_item(item["queue_id"])
            assert created is not None
            return created

    def update_settlement_queue_review(
        self,
        queue_id: str,
        *,
        verification_status: str,
        reviewed_by: str,
        reviewed_at: str,
        review_notes: str = "",
        resolution_cycle_id: str | None = None,
        conflict_reasons: list[str] | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            if conflict_reasons is not None:
                self._conn.execute(
                    """
                    UPDATE settlement_verification_queue SET
                        verification_status = ?,
                        reviewed_by = ?,
                        reviewed_at = ?,
                        review_notes = ?,
                        resolution_cycle_id = ?,
                        conflict_reasons_json = ?
                    WHERE queue_id = ?
                    """,
                    [
                        verification_status,
                        reviewed_by,
                        reviewed_at,
                        review_notes,
                        resolution_cycle_id,
                        json.dumps(conflict_reasons),
                        queue_id,
                    ],
                )
            else:
                self._conn.execute(
                    """
                    UPDATE settlement_verification_queue SET
                        verification_status = ?,
                        reviewed_by = ?,
                        reviewed_at = ?,
                        review_notes = ?,
                        resolution_cycle_id = ?
                    WHERE queue_id = ?
                    """,
                    [
                        verification_status,
                        reviewed_by,
                        reviewed_at,
                        review_notes,
                        resolution_cycle_id,
                        queue_id,
                    ],
                )
            updated = self.get_settlement_queue_item(queue_id)
            assert updated is not None
            return updated

    def list_settlement_queue(
        self,
        *,
        verification_status: str | None = None,
        venue: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if verification_status:
            clauses.append("verification_status = ?")
            params.append(verification_status.strip().upper())
        if venue:
            clauses.append("venue = ?")
            params.append(venue.strip().lower())
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM settlement_verification_queue {where_sql} ORDER BY fetched_at DESC LIMIT ?"
        params.append(limit)
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
            cols = [d[0] for d in self._conn.description]
            return [self._row_to_settlement_queue_item(cols, r) for r in rows]

    # ------------------------------------------------------------------
    # Smart Money Intelligence & Strategy Replication Persistence
    # ------------------------------------------------------------------

    def upsert_smart_money_trader(self, rec: dict[str, Any]) -> dict[str, Any]:
        now = utc_now_iso()
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO smart_money_traders (
                    trader_id, provider, wallet_or_code, display_name, entity_label,
                    account_value_usd, realized_pnl_usd, unrealized_pnl_usd, total_pnl_usd,
                    roi_pct, win_rate, profit_factor, max_drawdown_pct, return_consistency,
                    avg_holding_hours, avg_position_size_usd, observed_leverage,
                    trading_frequency_per_week, sample_size, active_days,
                    btc_benchmark_alpha_pct, asset_preferences_json, favorable_conditions_json,
                    quality_score, qualified, disqualification_reasons_json,
                    suspicious_flags_json, verified_fields_json, estimated_fields_json,
                    unavailable_fields_json, provenance, raw_summary_json,
                    fetched_at, updated_at
                ) VALUES (
                    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                )
                """,
                [
                    rec["trader_id"],
                    rec["provider"],
                    rec["wallet_or_code"],
                    rec["display_name"],
                    rec.get("entity_label"),
                    rec.get("account_value_usd"),
                    rec.get("realized_pnl_usd"),
                    rec.get("unrealized_pnl_usd"),
                    rec.get("total_pnl_usd"),
                    rec.get("roi_pct"),
                    rec.get("win_rate"),
                    rec.get("profit_factor"),
                    rec.get("max_drawdown_pct"),
                    rec.get("return_consistency"),
                    rec.get("avg_holding_hours"),
                    rec.get("avg_position_size_usd"),
                    rec.get("observed_leverage"),
                    rec.get("trading_frequency_per_week"),
                    int(rec.get("sample_size", 0)),
                    int(rec.get("active_days", 0)),
                    rec.get("btc_benchmark_alpha_pct"),
                    json.dumps(rec.get("asset_preferences") or []),
                    json.dumps(rec.get("favorable_conditions") or []),
                    float(rec.get("quality_score", 0.0)),
                    bool(rec.get("qualified", False)),
                    json.dumps(rec.get("disqualification_reasons") or []),
                    json.dumps(rec.get("suspicious_flags") or []),
                    json.dumps(rec.get("verified_fields") or []),
                    json.dumps(rec.get("estimated_fields") or []),
                    json.dumps(rec.get("unavailable_fields") or []),
                    rec.get("provenance", "LIVE"),
                    json.dumps(rec.get("raw_summary") or {}),
                    rec.get("fetched_at") or now,
                    now,
                ],
            )
            return self.get_smart_money_trader(rec["trader_id"]) or rec

    def _row_to_smart_money_trader(self, cols: list[str], row: tuple[Any, ...]) -> dict[str, Any]:
        d = dict(zip(cols, row))
        for src_col, dst_key in (
            ("asset_preferences_json", "asset_preferences"),
            ("favorable_conditions_json", "favorable_conditions"),
            ("disqualification_reasons_json", "disqualification_reasons"),
            ("suspicious_flags_json", "suspicious_flags"),
            ("verified_fields_json", "verified_fields"),
            ("estimated_fields_json", "estimated_fields"),
            ("unavailable_fields_json", "unavailable_fields"),
            ("raw_summary_json", "raw_summary"),
        ):
            raw_val = d.pop(src_col, None)
            try:
                d[dst_key] = json.loads(raw_val) if raw_val else ([] if dst_key != "raw_summary" else {})
            except Exception:
                d[dst_key] = [] if dst_key != "raw_summary" else {}
        return d

    def get_smart_money_trader(self, trader_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM smart_money_traders WHERE trader_id = ?",
                [trader_id],
            ).fetchone()
            if not row:
                return None
            cols = [d[0] for d in self._conn.description]
            return self._row_to_smart_money_trader(cols, row)

    def list_smart_money_traders(
        self,
        *,
        provider: str | None = None,
        qualified_only: bool = False,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if provider:
            clauses.append("provider = ?")
            params.append(provider.strip().lower())
        if qualified_only:
            clauses.append("qualified = TRUE")
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM smart_money_traders {where_sql} ORDER BY qualified DESC, quality_score DESC, updated_at DESC LIMIT ?"
        params.append(limit)
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
            cols = [d[0] for d in self._conn.description]
            return [self._row_to_smart_money_trader(cols, r) for r in rows]

    def upsert_smart_money_transactions(self, txns: list[dict[str, Any]]) -> int:
        if not txns:
            return 0
        with self._lock:
            count = 0
            for tx in txns:
                self._conn.execute(
                    """
                    INSERT OR REPLACE INTO smart_money_transactions (
                        tx_id, trader_id, provider, asset, side, direction,
                        entry_price, exit_price, size_usd, leverage, realized_pnl_usd,
                        fee_usd, holding_hours, tx_timestamp, tx_hash,
                        is_transfer_suspect, verified, raw_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        tx["tx_id"],
                        tx["trader_id"],
                        tx["provider"],
                        tx["asset"],
                        tx["side"],
                        tx.get("direction", "UNKNOWN"),
                        tx.get("entry_price"),
                        tx.get("exit_price"),
                        tx.get("size_usd"),
                        tx.get("leverage"),
                        tx.get("realized_pnl_usd"),
                        tx.get("fee_usd"),
                        tx.get("holding_hours"),
                        tx["tx_timestamp"],
                        tx.get("tx_hash"),
                        bool(tx.get("is_transfer_suspect", False)),
                        bool(tx.get("verified", True)),
                        json.dumps(tx.get("raw") or {}),
                    ],
                )
                count += 1
            return count

    def list_smart_money_transactions(
        self, *, trader_id: str | None = None, limit: int = 200
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if trader_id:
            clauses.append("trader_id = ?")
            params.append(trader_id)
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM smart_money_transactions {where_sql} ORDER BY tx_timestamp DESC LIMIT ?"
        params.append(limit)
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
            cols = [d[0] for d in self._conn.description]
            out: list[dict[str, Any]] = []
            for r in rows:
                d = dict(zip(cols, r))
                raw_s = d.pop("raw_json", "{}")
                try:
                    d["raw"] = json.loads(raw_s) if raw_s else {}
                except Exception:
                    d["raw"] = {}
                out.append(d)
            return out

    def upsert_smart_money_dna(self, profile: dict[str, Any]) -> dict[str, Any]:
        now = utc_now_iso()
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO smart_money_dna_profiles (
                    trader_id, primary_style, secondary_styles_json, entry_patterns_json,
                    exit_patterns_json, position_building_style, profit_taking_style,
                    risk_management_profile, momentum_vs_reversal_score,
                    favorable_regimes_json, unfavorable_regimes_json,
                    operating_explanation, copy_warning, evidence_sample_size, analyzed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    profile["trader_id"],
                    profile["primary_style"],
                    json.dumps(profile.get("secondary_styles") or []),
                    json.dumps(profile.get("entry_patterns") or []),
                    json.dumps(profile.get("exit_patterns") or []),
                    profile["position_building_style"],
                    profile["profit_taking_style"],
                    profile["risk_management_profile"],
                    float(profile.get("momentum_vs_reversal_score", 0.0)),
                    json.dumps(profile.get("favorable_regimes") or []),
                    json.dumps(profile.get("unfavorable_regimes") or []),
                    profile["operating_explanation"],
                    profile["copy_warning"],
                    int(profile.get("evidence_sample_size", 0)),
                    profile.get("analyzed_at") or now,
                ],
            )
            return self.get_smart_money_dna(profile["trader_id"]) or profile

    def _row_to_dna(self, cols: list[str], row: tuple[Any, ...]) -> dict[str, Any]:
        d = dict(zip(cols, row))
        for src_col, dst_key in (
            ("secondary_styles_json", "secondary_styles"),
            ("entry_patterns_json", "entry_patterns"),
            ("exit_patterns_json", "exit_patterns"),
            ("favorable_regimes_json", "favorable_regimes"),
            ("unfavorable_regimes_json", "unfavorable_regimes"),
        ):
            raw_v = d.pop(src_col, "[]")
            try:
                d[dst_key] = json.loads(raw_v) if raw_v else []
            except Exception:
                d[dst_key] = []
        return d

    def get_smart_money_dna(self, trader_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM smart_money_dna_profiles WHERE trader_id = ?",
                [trader_id],
            ).fetchone()
            if not row:
                return None
            cols = [d[0] for d in self._conn.description]
            return self._row_to_dna(cols, row)

    def list_smart_money_dna_profiles(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM smart_money_dna_profiles ORDER BY analyzed_at DESC LIMIT ?",
                [limit],
            ).fetchall()
            cols = [d[0] for d in self._conn.description]
            return [self._row_to_dna(cols, r) for r in rows]

    def upsert_smart_money_strategy(self, strat: dict[str, Any]) -> dict[str, Any]:
        now = utc_now_iso()
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO smart_money_strategies (
                    strategy_id, name, archetype, asset, source_trader_ids_json,
                    entry_rules_json, exit_rules_json, invalidation_rules_json,
                    position_sizing_json, risk_limits_json, fee_bps, slippage_bps,
                    status, confidence_weight, decay_status, description,
                    provenance, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    strat["strategy_id"],
                    strat["name"],
                    strat["archetype"],
                    strat["asset"],
                    json.dumps(strat.get("source_trader_ids") or []),
                    json.dumps(strat.get("entry_rules") or {}),
                    json.dumps(strat.get("exit_rules") or {}),
                    json.dumps(strat.get("invalidation_rules") or {}),
                    json.dumps(strat.get("position_sizing") or {}),
                    json.dumps(strat.get("risk_limits") or {}),
                    float(strat.get("fee_bps", 5.0)),
                    float(strat.get("slippage_bps", 5.0)),
                    strat.get("status", "CANDIDATE"),
                    float(strat.get("confidence_weight", 1.0)),
                    strat.get("decay_status", "HEALTHY"),
                    strat.get("description", ""),
                    strat.get("provenance", "SIMULATED"),
                    strat.get("created_at") or now,
                    now,
                ],
            )
            return self.get_smart_money_strategy(strat["strategy_id"]) or strat

    def _row_to_strategy(self, cols: list[str], row: tuple[Any, ...]) -> dict[str, Any]:
        d = dict(zip(cols, row))
        for src_col, dst_key, default_val in (
            ("source_trader_ids_json", "source_trader_ids", []),
            ("entry_rules_json", "entry_rules", {}),
            ("exit_rules_json", "exit_rules", {}),
            ("invalidation_rules_json", "invalidation_rules", {}),
            ("position_sizing_json", "position_sizing", {}),
            ("risk_limits_json", "risk_limits", {}),
        ):
            raw_v = d.pop(src_col, None)
            try:
                d[dst_key] = json.loads(raw_v) if raw_v else default_val
            except Exception:
                d[dst_key] = default_val
        return d

    def get_smart_money_strategy(self, strategy_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM smart_money_strategies WHERE strategy_id = ?",
                [strategy_id],
            ).fetchone()
            if not row:
                return None
            cols = [d[0] for d in self._conn.description]
            return self._row_to_strategy(cols, row)

    def list_smart_money_strategies(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM smart_money_strategies ORDER BY confidence_weight DESC, updated_at DESC LIMIT ?",
                [limit],
            ).fetchall()
            cols = [d[0] for d in self._conn.description]
            return [self._row_to_strategy(cols, r) for r in rows]

    def update_smart_money_strategy_confidence(
        self, strategy_id: str, *, confidence_weight: float, decay_status: str
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                UPDATE smart_money_strategies
                SET confidence_weight = ?, decay_status = ?, updated_at = ?
                WHERE strategy_id = ?
                """,
                [float(confidence_weight), decay_status, utc_now_iso(), strategy_id],
            )

    def insert_smart_money_backtest(self, bt: dict[str, Any]) -> dict[str, Any]:
        now = utc_now_iso()
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO smart_money_backtests (
                    backtest_id, strategy_id, dataset_snapshot_id, dataset_split,
                    asset, timeframe, window_start, window_end,
                    starting_capital_usd, ending_capital_usd, total_return_pct,
                    btc_buy_hold_return_pct, eth_buy_hold_return_pct,
                    max_drawdown_pct, profit_factor, win_rate, sharpe_ratio,
                    trade_count, fees_paid_usd, slippage_cost_usd,
                    lookahead_checked, leakage_checked, provenance,
                    equity_curve_json, trades_json, run_at
                ) VALUES (
                    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                )
                """,
                [
                    bt["backtest_id"],
                    bt["strategy_id"],
                    bt["dataset_snapshot_id"],
                    bt["dataset_split"],
                    bt["asset"],
                    bt["timeframe"],
                    bt["window_start"],
                    bt["window_end"],
                    float(bt["starting_capital_usd"]),
                    float(bt["ending_capital_usd"]),
                    float(bt["total_return_pct"]),
                    bt.get("btc_buy_hold_return_pct"),
                    bt.get("eth_buy_hold_return_pct"),
                    float(bt["max_drawdown_pct"]),
                    float(bt["profit_factor"]),
                    float(bt["win_rate"]),
                    float(bt["sharpe_ratio"]),
                    int(bt["trade_count"]),
                    float(bt["fees_paid_usd"]),
                    float(bt["slippage_cost_usd"]),
                    bool(bt.get("lookahead_checked", True)),
                    bool(bt.get("leakage_checked", True)),
                    bt.get("provenance", "SIMULATED"),
                    json.dumps(bt.get("equity_curve") or []),
                    json.dumps(bt.get("trades") or []),
                    bt.get("run_at") or now,
                ],
            )
            return bt

    def list_smart_money_backtests(
        self,
        *,
        strategy_id: str | None = None,
        dataset_split: str | None = None,
        limit: int = 150,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if strategy_id:
            clauses.append("strategy_id = ?")
            params.append(strategy_id)
        if dataset_split:
            clauses.append("dataset_split = ?")
            params.append(dataset_split.strip().upper())
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM smart_money_backtests {where_sql} ORDER BY run_at DESC LIMIT ?"
        params.append(limit)
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
            cols = [d[0] for d in self._conn.description]
            out: list[dict[str, Any]] = []
            for r in rows:
                d = dict(zip(cols, r))
                for src, dst in (("equity_curve_json", "equity_curve"), ("trades_json", "trades")):
                    raw_v = d.pop(src, "[]")
                    try:
                        d[dst] = json.loads(raw_v) if raw_v else []
                    except Exception:
                        d[dst] = []
                out.append(d)
            return out

    def insert_smart_money_competition_entry(self, entry: dict[str, Any]) -> dict[str, Any]:
        now = utc_now_iso()
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO smart_money_competition_entries (
                    entry_id, competition_id, competitor_type, competitor_id, label,
                    dataset_snapshot_id, dataset_split, starting_capital_usd,
                    virtual_balance_usd, total_pnl_usd, return_pct, max_drawdown_pct,
                    win_rate, profit_factor, sharpe_ratio, trade_count,
                    promotion_eligible, promotion_blocker, provenance, evaluated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    entry["entry_id"],
                    entry["competition_id"],
                    entry["competitor_type"],
                    entry["competitor_id"],
                    entry["label"],
                    entry["dataset_snapshot_id"],
                    entry["dataset_split"],
                    float(entry["starting_capital_usd"]),
                    float(entry["virtual_balance_usd"]),
                    float(entry["total_pnl_usd"]),
                    float(entry["return_pct"]),
                    float(entry["max_drawdown_pct"]),
                    float(entry["win_rate"]),
                    float(entry["profit_factor"]),
                    float(entry["sharpe_ratio"]),
                    int(entry["trade_count"]),
                    bool(entry.get("promotion_eligible", False)),
                    entry.get("promotion_blocker"),
                    entry.get("provenance", "SIMULATED"),
                    entry.get("evaluated_at") or now,
                ],
            )
            return entry

    def list_smart_money_competition_entries(
        self, *, competition_id: str | None = None, limit: int = 100
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if competition_id:
            clauses.append("competition_id = ?")
            params.append(competition_id)
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM smart_money_competition_entries {where_sql} ORDER BY evaluated_at DESC, sharpe_ratio DESC, return_pct DESC LIMIT ?"
        params.append(limit)
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
            cols = [d[0] for d in self._conn.description]
            return [dict(zip(cols, r)) for r in rows]

    def insert_smart_money_opportunity(
        self, opp: dict[str, Any], votes: list[dict[str, Any]]
    ) -> dict[str, Any]:
        now = utc_now_iso()
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO smart_money_opportunities (
                    opp_id, asset, direction, entry_zone_low, entry_zone_high,
                    invalidation_level, exit_zones_json, estimated_success_prob,
                    prob_method, expected_rr, confidence_level, data_freshness_sec,
                    signal_drivers_json, trader_evidence_json, counterarguments_json,
                    council_score, council_decision, council_disagreements_json,
                    council_explanation, linked_prediction_id, risk_gate_audit_id,
                    risk_gate_approved, dataset_split, provenance, status,
                    outcome_result, discovered_at, resolved_at
                ) VALUES (
                    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                )
                """,
                [
                    opp["opp_id"],
                    opp["asset"],
                    opp["direction"],
                    float(opp["entry_zone_low"]),
                    float(opp["entry_zone_high"]),
                    float(opp["invalidation_level"]),
                    json.dumps(opp.get("exit_zones") or []),
                    float(opp["estimated_success_prob"]),
                    opp["prob_method"],
                    float(opp["expected_rr"]),
                    opp["confidence_level"],
                    int(opp.get("data_freshness_sec", 0)),
                    json.dumps(opp.get("signal_drivers") or []),
                    json.dumps(opp.get("trader_evidence") or []),
                    json.dumps(opp.get("counterarguments") or []),
                    float(opp["council_score"]),
                    opp["council_decision"],
                    json.dumps(opp.get("council_disagreements") or []),
                    opp.get("council_explanation", ""),
                    opp.get("linked_prediction_id"),
                    opp.get("risk_gate_audit_id"),
                    bool(opp.get("risk_gate_approved", False)),
                    opp.get("dataset_split", "VALIDATION"),
                    opp.get("provenance", "LIVE"),
                    opp.get("status", "OPEN"),
                    opp.get("outcome_result"),
                    opp.get("discovered_at") or now,
                    opp.get("resolved_at"),
                ],
            )
            for v in votes:
                self._conn.execute(
                    """
                    INSERT OR REPLACE INTO smart_money_council_votes (
                        vote_id, opp_id, agent_role, stance, score, confidence,
                        historical_accuracy_weight, evidence_json, challenges_json,
                        rationale, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        v["vote_id"],
                        opp["opp_id"],
                        v["agent_role"],
                        v["stance"],
                        float(v["score"]),
                        float(v["confidence"]),
                        float(v.get("historical_accuracy_weight", 1.0)),
                        json.dumps(v.get("evidence") or []),
                        json.dumps(v.get("challenges") or []),
                        v["rationale"],
                        v.get("created_at") or now,
                    ],
                )
            return self.get_smart_money_opportunity(opp["opp_id"]) or opp

    def _row_to_opportunity(self, cols: list[str], row: tuple[Any, ...]) -> dict[str, Any]:
        d = dict(zip(cols, row))
        for src, dst in (
            ("exit_zones_json", "exit_zones"),
            ("signal_drivers_json", "signal_drivers"),
            ("trader_evidence_json", "trader_evidence"),
            ("counterarguments_json", "counterarguments"),
            ("council_disagreements_json", "council_disagreements"),
        ):
            raw_v = d.pop(src, "[]")
            try:
                d[dst] = json.loads(raw_v) if raw_v else []
            except Exception:
                d[dst] = []
        return d

    def get_smart_money_opportunity(self, opp_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM smart_money_opportunities WHERE opp_id = ?",
                [opp_id],
            ).fetchone()
            if not row:
                return None
            cols = [d[0] for d in self._conn.description]
            opp = self._row_to_opportunity(cols, row)
            v_rows = self._conn.execute(
                "SELECT * FROM smart_money_council_votes WHERE opp_id = ? ORDER BY agent_role ASC",
                [opp_id],
            ).fetchall()
            v_cols = [d[0] for d in self._conn.description]
            votes: list[dict[str, Any]] = []
            for vr in v_rows:
                vd = dict(zip(v_cols, vr))
                for src, dst in (("evidence_json", "evidence"), ("challenges_json", "challenges")):
                    raw_v = vd.pop(src, "[]")
                    try:
                        vd[dst] = json.loads(raw_v) if raw_v else []
                    except Exception:
                        vd[dst] = []
                votes.append(vd)
            opp["council_votes"] = votes
            return opp

    def list_smart_money_opportunities(
        self, *, status: str | None = None, limit: int = 60
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if status:
            clauses.append("status = ?")
            params.append(status.strip().upper())
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM smart_money_opportunities {where_sql} ORDER BY discovered_at DESC LIMIT ?"
        params.append(limit)
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
            cols = [d[0] for d in self._conn.description]
            out: list[dict[str, Any]] = []
            for r in rows:
                opp = self._row_to_opportunity(cols, r)
                v_rows = self._conn.execute(
                    "SELECT * FROM smart_money_council_votes WHERE opp_id = ? ORDER BY agent_role ASC",
                    [opp["opp_id"]],
                ).fetchall()
                v_cols = [d[0] for d in self._conn.description]
                votes: list[dict[str, Any]] = []
                for vr in v_rows:
                    vd = dict(zip(v_cols, vr))
                    for src, dst in (("evidence_json", "evidence"), ("challenges_json", "challenges")):
                        raw_v = vd.pop(src, "[]")
                        try:
                            vd[dst] = json.loads(raw_v) if raw_v else []
                        except Exception:
                            vd[dst] = []
                    votes.append(vd)
                opp["council_votes"] = votes
                out.append(opp)
            return out

    def update_smart_money_opportunity_outcome(
        self, opp_id: str, *, status: str, outcome_result: str, resolved_at: str
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                UPDATE smart_money_opportunities
                SET status = ?, outcome_result = ?, resolved_at = ?
                WHERE opp_id = ?
                """,
                [status, outcome_result, resolved_at, opp_id],
            )

    def insert_smart_money_decay_alert(self, alert: dict[str, Any]) -> dict[str, Any]:
        now = utc_now_iso()
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO smart_money_decay_alerts (
                    alert_id, strategy_id, strategy_name, severity, decay_score,
                    metrics_delta_json, previous_confidence, updated_confidence,
                    reason, detected_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    alert["alert_id"],
                    alert["strategy_id"],
                    alert["strategy_name"],
                    alert["severity"],
                    float(alert["decay_score"]),
                    json.dumps(alert.get("metrics_delta") or {}),
                    float(alert["previous_confidence"]),
                    float(alert["updated_confidence"]),
                    alert["reason"],
                    alert.get("detected_at") or now,
                ],
            )
            return alert

    def list_smart_money_decay_alerts(self, limit: int = 80) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM smart_money_decay_alerts ORDER BY detected_at DESC LIMIT ?",
                [limit],
            ).fetchall()
            cols = [d[0] for d in self._conn.description]
            out: list[dict[str, Any]] = []
            for r in rows:
                d = dict(zip(cols, r))
                raw_v = d.pop("metrics_delta_json", "{}")
                try:
                    d["metrics_delta"] = json.loads(raw_v) if raw_v else {}
                except Exception:
                    d["metrics_delta"] = {}
                out.append(d)
            return out

    def insert_smart_money_learning_record(self, rec: dict[str, Any]) -> dict[str, Any]:
        now = utc_now_iso()
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO smart_money_learning_records (
                    record_id, opp_id, strategy_id, linked_prediction_id,
                    dataset_split, quarantined_from_tuning, forecast_correct,
                    simulated_trade_pnl_pct, entry_quality, exit_quality,
                    risk_assessment_accurate, useful_evidence_json,
                    analyst_evaluations_json, brier_score, notes, evaluated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    rec["record_id"],
                    rec["opp_id"],
                    rec.get("strategy_id"),
                    rec.get("linked_prediction_id"),
                    rec["dataset_split"],
                    bool(rec.get("quarantined_from_tuning", False)),
                    rec.get("forecast_correct"),
                    rec.get("simulated_trade_pnl_pct"),
                    rec["entry_quality"],
                    rec["exit_quality"],
                    bool(rec.get("risk_assessment_accurate", True)),
                    json.dumps(rec.get("useful_evidence") or []),
                    json.dumps(rec.get("analyst_evaluations") or []),
                    rec.get("brier_score"),
                    rec.get("notes", ""),
                    rec.get("evaluated_at") or now,
                ],
            )
            return rec

    def list_smart_money_learning_records(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM smart_money_learning_records ORDER BY evaluated_at DESC LIMIT ?",
                [limit],
            ).fetchall()
            cols = [d[0] for d in self._conn.description]
            out: list[dict[str, Any]] = []
            for r in rows:
                d = dict(zip(cols, r))
                for src, dst in (
                    ("useful_evidence_json", "useful_evidence"),
                    ("analyst_evaluations_json", "analyst_evaluations"),
                ):
                    raw_v = d.pop(src, "[]")
                    try:
                        d[dst] = json.loads(raw_v) if raw_v else []
                    except Exception:
                        d[dst] = []
                out.append(d)
            return out

    def close(self) -> None:
        with self._lock:
            self._conn.close()
