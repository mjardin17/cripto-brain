Warning: truncated output (original token count: 16448)
Total output lines: 2393

export type DataProvenance =
  | 'LIVE'
  | 'SIMULATED'
  | 'HISTORICAL'
  | 'SHORT_VALIDATION'
  | 'SOAK_TEST'
  | 'UNAVAILABLE'
  | 'LIVE_SNAPSHOT';

export interface VenueExposure {
  venue: string;
  mode: string;
  provenance: DataProvenance;
  current_exposure_usd: number;
  max_cap_usd: number;
  daily_loss_limit_usd: number;
}

export interface RiskPolicyConfig {
  min_intra_venue_edge_pct: number;
  min_cross_venue_edge_pct: number;
  max_liquidity_participation_pct: number;
  max_venue_exposure_usd: Record<string, number>;
  daily_loss_limits_usd: Record<string, number>;
  max_data_age_ms: number;
  max_leg_imbalance_ratio: number;
  live_trading_enabled: boolean;
  enabled_tiers: string[];
  enabled_venues: string[];
}

export interface KillSwitchState {
  active: boolean;
  reason?: string;
  actor?: string;
  updated_at?: string;
}

export interface ModuleRegistryItem {
  module_id: string;
  name: string;
  tier: string;
  phase: string;
  status: string;
  execution_capability: string;
  provenance: DataProvenance;
  description: string;
  metrics: Record<string, number>;
}

export interface ArbitrageOpportunity {
  opp_id: string;
  scan_id: string;
  market_id: string;
  condition_id: string;
  question: string;
  slug: string;
  venue: string;
  target_shares: number;
  yes_vwap: number | null;
  no_vwap: number | null;
  combined_raw_cost: number | null;
  taker_fees_usd: number;
  slippage_buffer_usd: number;
  total_executable_cost: number | null;
  guaranteed_payout: number;
  gross_edge_pct: number | null;
  net_edge_pct: number | null;
  liquidity_participation_pct: number;
  leg_imbalance_ratio: number;
  executable: boolean;
  risk_gate_approved: boolean;
  risk_gate_reason: string;
  data_age_ms: number;
  evaluated_at: string;
}

export interface RiskAuditEntry {
  audit_id: string;
  request_id: string;
  venue: string;
  strategy_tier: string;
  execution_mode: string;
  market_id: string;
  requested_notional_usd: number;
  net_edge_pct: number;
  liquidity_participation_pct: number;
  data_age_ms: number;
  decision: 'APPROVED' | 'DENIED';
  failed_rules: string[];
  kill_switch_active: boolean;
  summary: string;
  decided_at: string;
}

export interface AgentMemoryEntry {
  memory_id: string;
  category: string;
  title: string;
  summary: string;
  evidence: Record<string, unknown>;
  status: string;
  created_at: string;
}

export interface HistoricalEdgePoint {
  scan_id: string;
  scan_time: string;
  markets_evaluated: number;
  approved_count: number;
  best_net_edge_pct: number | null;
  avg_net_edge_pct: number | null;
}

export interface DashboardPayload {
  phase: string;
  live_trading_enabled: boolean;
  portfolio: {
    provenance: DataProvenance;
    paper_capital_allocated_usd: number;
    deployed_exposure_usd: number;
    daily_simulated_pnl_usd: number;
    daily_simulated_loss_usd?: number;
    total_realized_pnl_usd?: number;
    total_locked_arb_edge_usd?: number;
    paper_executions_count?: number;
    paper_execution_status: string;
    venue_exposures: VenueExposure[];
  };
  risk_gate: {
    fail_closed: boolean;
    policy: RiskPolicyConfig;
    kill_switch: KillSwitchState;
    total_audits: number;
  };
  modules: ModuleRegistryItem[];
  latest_opportunities: ArbitrageOpportunity[];
  historical_opportunities_count: number;
  historical_snapshots_count: number;
  historical_edge_series: HistoricalEdgePoint[];
  recent_audits: RiskAuditEntry[];
  recent_memories: AgentMemoryEntry[];
  recent_all_opportunities: ArbitrageOpportunity[];
  paper_summary?: PaperSummary;
  generated_at: string;
}

export interface HealthPayload {
  service: string;
  phase: string;
  status: string;
  live_trading_enabled: boolean;
  duckdb: {
    connected: boolean;
    path: string;
    counts: Record<string, number>;
  };
  risk_gate: {
    fail_closed: boolean;
    kill_switch: KillSwitchState;
  };
  venues: {
    polymarket: {
      mode: string;
      gamma_reachable: boolean | null;
      clob_reachable: boolean | null;
      clob_server_time?: string | null;
      gamma_error?: string | null;
      clob_error?: string | null;
      probe_latency_ms?: number;
    };
    kalshi: {
      venue_id: string;
      name: string;
      phase: string;
      mode?: string;
      status: string;
      provenance: DataProvenance;
      reachable?: boolean | null;
      exchange_active?: boolean | null;
      trading_active?: boolean | null;
      error?: string | null;
      probe_latency_ms?: number;
      live_execution: boolean;
      notes?: string;
    };
  };
  checked_at: string;
}

export interface OrderBookLevel {
  price: number;
  size: number;
}

export interface MarketBookSnapshotResponse {
  provenance: DataProvenance;
  snapshot: {
    snapshot_id: string;
    scan_id: string;
    market_id: string;
    condition_id: string;
    question: string;
    slug: string;
    yes_token_id: string;
    no_token_id: string;
    yes_best_ask: number | null;
    no_best_ask: number | null;
    yes_best_bid: number | null;
    no_best_bid: number | null;
    yes_ask_depth_shares: number;
    no_ask_depth_shares: number;
    fee_rate: number;
    fees_enabled: boolean;
    neg_risk: boolean;
    clob_timestamp_ms: number;
    ingested_at: string;
    book_payload: {
      yes: {
        bids: OrderBookLevel[];
        asks: OrderBookLevel[];
        min_order_size: number;
        tick_size: number;
        timestamp_ms: number;
      };
      no: {
        bids: OrderBookLevel[];
        asks: OrderBookLevel[];
        min_order_size: number;
        tick_size: number;
        timestamp_ms: number;
      };
      evaluation: {
        target_shares: number;
        yes_vwap: number | null;
        no_vwap: number | null;
        combined_raw_cost: number | null;
        yes_taker_fee_usd: number;
        no_taker_fee_usd: number;
        taker_fees_usd: number;
        slippage_buffer_usd: number;
        total_executable_cost_per_pair: number | null;
        gross_edge_pct: number | null;
        net_edge_pct: number | null;
        fee_rate: number;
        fees_enabled: boolean;
        fee_type: string;
        clob_age_ms: number;
        fetch_age_ms: number;
      };
    };
  };
}

export interface ScanResponse {
  scan_id: string;
  status: 'COMPLETED' | 'ERROR';
  error?: string;
  started_at?: string;
  duration_ms: number;
  markets_discovered?: number;
  markets_scanned: number;
  approved_count?: number;
  opportunities: ArbitrageOpportunity[];
}

export interface RiskEvalRuleCheck {
  rule_id: string;
  passed: boolean;
  detail: string;
}

export interface RiskEvalResponse {
  audit_id: string;
  request_id: string;
  approved: boolean;
  decision: 'APPROVED' | 'DENIED';
  failed_rules: string[];
  checks: RiskEvalRuleCheck[];
  kill_switch_active: boolean;
  summary: string;
  decided_at: string;
}

export interface KalshiMarketSummary {
  ticker: string;
  event_ticker: string;
  series_ticker: string;
  title: string;
  subtitle: string;
  yes_sub_title: string;
  no_sub_title: string;
  open_time?: string;
  close_time: string;
  expiration_time: string;
  updated_time?: string;
  can_close_early?: boolean;
  market_type?: 'binary';
  status?: 'active' | 'open' | 'closed' | 'settled';
  yes_bid_dollars: number | null;
  yes_ask_dollars: number | null;
  no_bid_dollars: number | null;
  no_ask_dollars: number | null;
  volume_24h: number;
  open_interest: number;
  rules_primary: string;
  rules_secondary?: string;
}

export interface KalshiMarketsListResponse {
  provenance: DataProvenance;
  mode: string;
  count: number;
  markets: KalshiMarketSummary[];
}

export type KalshiRawOrderLevel = [string | number, string | number];

export interface KalshiOrderBookRawPayload {
  orderbook_fp?: {
    yes_dollars?: KalshiRawOrderLevel[];
    no_dollars?: KalshiRawOrderLevel[];
  };
  orderbook?: {
    yes?: KalshiRawOrderLevel[];
    no?: KalshiRawOrderLevel[];
    yes_dollars?: KalshiRawOrderLevel[];
    no_dollars?: KalshiRawOrderLevel[];
  };
}

export interface KalshiOutcomeOrderBook {
  best_bid: number | null;
  best_ask: number | null;
  spread?: number | null;
  bids: OrderBookLevel[];
  asks: OrderBookLevel[];
  total_ask_shares: number;
  total_bid_shares?: number;
}

export interface KalshiBookSnapshotResponse {
  provenance: DataProvenance;
  mode: string;
  ticker: string;
  timestamp_ms: number;
  fetched_at_ms: number;
  yes: KalshiOutcomeOrderBook;
  no: KalshiOutcomeOrderBook;
}

export type SettlementMatchStatus = 'VERIFIED' | 'UNVERIFIED_FAIL_CLOSED' | 'MISMATCH_BLOCKED';

export interface KalshiSettlementSpec {
  ticker: string;
  yes_sub_title: string;
  no_sub_title: string;
  rules_primary: string;
  rules_secondary?: string;
  close_time: string;
  expiration_time: string;
  can_close_early: boolean;
  resolution_source_verified: boolean;
  predicate_verified: boolean;
  void_rules_compatible: boolean;
  polarity_inverted: boolean;
  identical_settlement_verified: boolean;
  settlement_status: SettlementMatchStatus;
  settlement_value?: 'yes' | 'no' | 'void' | null;
  settled_at?: string | null;
}

export interface SettlementCheckItem {
  check_id: string;
  passed: boolean;
  detail: string;
}

export interface CrossVenueSettlementAssessment {
  identical_settlement_verified: boolean;
  status: SettlementMatchStatus;
  cutoff_delta_hours: number | null;
  mismatch_reasons: string[];
  checks: SettlementCheckItem[];
}

export interface CrossVenuePairRecord {
  pair_id: string;
  poly_market_id: string;
  poly_question: string;
  kalshi_ticker: string;
  kalshi_title: string;
  resolution_source_verified: boolean;
  predicate_verified: boolean;
  polarity_inverted: boolean;
  void_rules_compatible: boolean;
  allow_early_close_variance: boolean;
  identical_settlement_verified: boolean;
  settlement_status: SettlementMatchStatus;
  mismatch_reasons: string[];
  cutoff_delta_hours: number | null;
  notes: string;
  created_at: string;
  review_state?: PairReviewState;
}

export interface CouncilMemberDef {
  member_id: string;
  name: string;
  role: string;
  description: string;
}

export interface CouncilDefinition {
  domain: 'STOCKS' | 'CRYPTO';
  label: string;
  keywords: string[];
  members: CouncilMemberDef[];
  min_approved_net_edge_pct: number;
  advisory_only: boolean;
  live_trading_enabled: boolean;
}

export interface CouncilMemberStance {
  member_id: string;
  name: string;
  role: string;
  stance: 'GO' | 'HOLD' | 'NO' | 'ABSTAIN';
  rationale: string;
  key_metrics: Record<string, unknown>;
}

export interface CouncilSession {
  session_id: string;
  domain: 'STOCKS' | 'CRYPTO';
  topic: string | null;
  verdict: 'GO' | 'HOLD';
  confidence: number;
  member_stances: CouncilMemberStance[];
  verdict_detail: {
    verdict: string;
    confidence: number;
    go_votes: number;
    no_votes: number;
    abstain_votes: number;
    rationale: string;
  };
  key_metrics: Record<string, unknown>;
  dissent: string | null;
  convened_at: string;
  advisory_only: boolean;
  live_trading_enabled: boolean;
}

export interface EventReactionRecord {
  reaction_id: string;
  domain: 'STOCKS' | 'CRYPTO';
  event_type: string;
  event_label: string;
  occurred_at: string;
  asset_label: string | null;
  market_label: string | null;
  reaction_direction: 'UP' | 'DOWN' | 'FLAT';
  reaction_magnitude_pct: number | null;
  narrative: string;
  sources: string[];
  keywords: string[];
}

export interface PatternAnalysis {
  domain: string;
  event_type: string;
  analog_count: number;
  predictable: boolean;
  dominant_direction?: 'UP' | 'DOWN' | 'FLAT';
  base_rate?: number;
  up_count?: number;
  down_count?: number;
  flat_count?: number;
  median_magnitude_pct?: number | null;
  analog_probability?: number;
  confidence?: number;
  insufficient_sample?: boolean;
  reason?: string;
  analogs?: EventReactionRecord[];
}

export interface PatternPrediction extends PatternAnalysis {
  advisory_only: boolean;
  live_trading_enabled: boolean;
  description: string | null;
  prediction?: {
    direction: 'UP' | 'DOWN' | 'FLAT';
    probability: number;
    expected_magnitude_pct?: number | null;
    confidence: number;
    note: string;
  };
  recorded_prediction_id?: string;
  recorded_prediction_error?: string;
}

export interface FluctuationDriver {
  event_type: string;
  analog_count: number;
  dominant_direction: 'UP' | 'DOWN';
  base_rate: number;
  median_magnitude_pct: number | null;
  total_impact_pct: number;
  impact_share: number;
  last_occurred_at: string;
}

export interface FluctuationAnalysis {
  domain: string;
  recorded_reactions: number;
  top_driver?: string;
  drivers: FluctuationDriver[];
  volatility_note?: string;
  reason?: string;
  advisory_only: boolean;
}

export interface FluctuationForecast {
  event_type: string;
  analog_count: number;
  insufficient_history: boolean;
  reason?: string;
  median_interval_days?: number;
  interval_consistency?: number;
  last_occurred_at?: string;
  next_expected_at?: string;
  days_until_expected?: number;
  expected_direction?: 'UP' | 'DOWN';
  expected_magnitude_pct?: number | null;
  direction_base_rate?: number;
  probability_within_horizon?: number;
  confidence?: number;
}

export interface FluctuationForecastResponse {
  domain: string;
  horizon_days: number;
  forecasts: FluctuationForecast[];
  reason?: string;
  advisory_only: boolean;
  live_trading_enabled: boolean;
}

export type PairReviewState = 'PENDING_REVIEW' | 'CONFIRMED' | 'REJECTED';

export interface PairReviewPolymarketSide {
  market_id: string;
  question: string;
  rules_text: string;
  resolution_source: string;
  end_date: string;
  neg_risk: boolean;
  neg_risk_other: boolean;
  url: string | null;
}

export interface PairReviewKalshiSide {
  ticker: string;
  title: string;
  event_title: string;
  yes_sub_title: string;
  rules_primary: string;
  rules_secondary: string;
  early_close_condition: string;
  can_close_early: boolean;
  close_time: string;
  expiration_time: string;
  expected_expiration_time: string;
  settlement_timer_seconds: number | null;
  settlement_sources: { name: string; url: string }[];
  contract_url: string | null;
  url: string | null;
}

export interface PairReviewResponse {
  provenance: 'LIVE';
  pair: CrossVenuePairRecord;
  review_state: PairReviewState;
  polymarket: PairReviewPolymarketSide | null;
  kalshi: PairReviewKalshiSide | null;
  assessment: CrossVenueSettlementAssessment | null;
  errors: string[];
}

export interface PairDiscoveryCandidate {
  poly_market_id: string;
  poly_question: string;
  kalshi_ticker: string;
  kalshi_title: string;
  similarity: number;
  cutoff_delta_hours: number | null;
  settlement_status: string;
  registered: boolean;
  pair_id: string | null;
  skip_reason: string | null;
}

export interface PairDiscoveryResponse {
  provenance: 'LIVE';
  mode: 'REGISTER' | 'DRY_RUN';
  polymarket_markets_scanned: number;
  kalshi_markets_scanned: number;
  candidates_found: number;
  registered_count: number;
  verified_count: number;
  warnings: string[];
  note: string;
  candidates: PairDiscoveryCandidate[];
}

export interface CrossVenuePairRegisterResponse {
  pair: CrossVenuePairRecord;
  title_similarity: number;
  assessment: CrossVenueSettlementAssessment;
}

export interface CrossVenueOpportunityRecord {
  xopp_id: string;
  scan_id: string;
  pair_id: string;
  poly_market_id: string;
  kalshi_ticker: string;
  question: string;
  direction: 'POLY_YES_KALSHI_NO' | 'KALSHI_YES_POLY_NO';
  leg1_venue: string;
  leg1_outcome: 'YES' | 'NO';
  leg2_venue: string;
  leg2_outcome: 'YES' | 'NO';
  target_shares: number;
  leg1_vwap: number | null;
  leg2_vwap: number | null;
  combined_raw_cost: number | null;
  total_fees_usd: number;
  slippage_buffer_usd: number;
  total_executable_cost: number | null;
  gross_edge_pct: number | null;
  net_edge_pct: number | null;
  liquidity_participation_pct: number;
  leg_imbalance_ratio: number;
  executable: boolean;
  identical_settlement_verified: boolean;
  settlement_status: string;
  risk_gate_approved: boolean;
  risk_gate_reason: string;
  risk_audit_id: string;
  data_age_ms: number;
  route_a_net_edge_pct: number | null;
  route_b_net_edge_pct: number | null;
  provenance: DataProvenance;
  evaluated_at: string;
}

export interface CrossVenueScanResponse {
  provenance: DataProvenance;
  count: number;
  results: CrossVenueOpportunityRecord[];
  errors: Array<{ pair_id: string; error: string }>;
  message?: string;
}

export type PaperExecutionScenario =
  | 'LIVE_BOOKS'
  | 'PARTIAL_FILL_LEG1'
  | 'SECOND_LEG_PRICE_DRIFT_UNWIND'
  | 'LEG2_REJECTED_UNWIND';

export interface PaperOrderRecord {
  order_id: string;
  execution_id: string;
  pair_id: string;
  audit_id: string;
  leg_number: number;
  venue: string;
  market_ref: string;
  side: string;
  outcome: string;
  order_type: string;
  requested_shares: number;
  filled_shares: number;
  limit_price: number;
  avg_fill_price: number | null;
  fees_usd: number;
  latency_ms: number;
  status: string;
  reason: string;
  provenance: DataProvenance;
  created_at: string;
}

export interface PaperFillRecord {
  fill_id: string;
  execution_id: string;
  order_id: string;
  venue: string;
  market_ref: string;
  side: string;
  outcome: string;
  shares: number;
  fill_price: number;
  notional_usd: number;
  fee_usd: number;
  is_unwind: boolean;
  provenance: DataProvenance;
  filled_at: string;
}

export interface PaperPositionRecord {
  position_id: string;
  execution_id: string;
  pair_id: string;
  venue: string;
  market_ref: string;
  outcome: string;
  shares: number;
  entry_price: number;
  notional_usd: number;
  locked_payout_usd: number;
  status: string;
  provenance: DataProvenance;
  updated_at: string;
}

export type PaperResolutionResult = 'PENDING' | 'YES' | 'NO' | 'VOID';

export interface PaperPnlLedgerRecord {
  ledger_id: string;
  execution_id: string;
  pair_id: string;
  event_type: string;
  outcome_status: string;
  matched_shares: number;
  unwound_shares: number;
  gross_cost_usd: number;
  fees_usd: number;
  realized_pnl_usd: number;
  locked_arb_edge_usd: number;
  notes: string;
  provenance: DataProvenance;
  recorded_at: string;
  resolution_result?: PaperResolutionResult;
  resolution_notes?: string;
  resolved_by?: string | null;
  resolved_at?: string | null;
  learning_cycle_id?: string | null;
  linked_prediction_id?: string | null;
  arena_model_id?: string | null;
  resolution_source?: string;
  resolution_evidence?: Array<Record<string, unknown>>;
}

export interface PaperSummary {
  provenance: DataProvenance;
  venue_exposures: Record<string, number>;
  deployed_exposure_usd: number;
  daily_simulated_pnl_usd: number;
  daily_simulated_loss_usd: number;
  executions: number;
  total_realized_pnl_usd: number;
  total_locked_arb_edge_usd: number;
  total_fees_usd: number;
  total_matched_shares: number;
  total_unwound_shares: number;
  resolved_entries_count?: number;
  pending_resolution_count?: number;
}

export interface PaperBlotterResponse {
  provenance: DataProvenance;
  live_trading_enabled: boolean;
  summary: PaperS…6448 tokens truncated…id: string;
  username: string;
  reset_token: string;
  expires_at: string;
}

// ----------------------------------------------------------------------
// Multi-Factor Market Drivers, Stocks & Crypto AI Councils, Movement Forecasts
// ----------------------------------------------------------------------

export interface MarketAssetDriver {
  symbol: string;
  source: string;
  status: 'LIVE' | 'UNAVAILABLE';
  latency_ms?: number;
  price_usd?: number | null;
  change_24h_pct?: number | null;
  change_5d_pct?: number | null;
  change_7d_pct?: number | null;
  volume_24h_usd?: number | null;
  volume_usd?: number | null;
  volume_surge_ratio?: number | null;
  intraday_range_pct?: number | null;
  avg_range_20d_pct?: number | null;
  compression_ratio?: number | null;
  realized_vol_20d_pct?: number | null;
  error?: string;
}

export interface CrossAssetCorrelation {
  correlation: number | null;
  sample_days: number;
  regime: string;
}

export interface DerivativesDriver {
  symbol: string;
  source: string;
  status: 'LIVE' | 'UNAVAILABLE';
  funding_rate?: number | null;
  funding_annualized_pct?: number | null;
  open_interest_usd?: number | null;
  long_short_account_ratio?: number | null;
  crowding_regime?: string;
  liquidation_risk_score?: number;
  error?: string;
}

export interface WhyDriverItem {
  driver_id: string;
  category: string;
  impact_score: number;
  magnitude: number;
  explanation: string;
}

export interface NewsCatalystItem {
  source: string;
  title: string;
  summary: string;
  published_at: string;
  categories: string[];
  sentiment_polarity: number;
}

export interface MarketDriverSnapshot {
  snapshot_id: string;
  provenance: DataProvenance;
  verified_clean: boolean;
  btc_price_usd: number | null;
  eth_price_usd: number | null;
  spy_price_usd: number | null;
  qqq_price_usd: number | null;
  ibit_price_usd: number | null;
  fear_greed_value: number | null;
  btc_funding_rate: number | null;
  assets: Record<string, MarketAssetDriver>;
  correlations: Record<string, CrossAssetCorrelation>;
  derivatives: Record<string, DerivativesDriver>;
  sentiment: {
    source?: string;
    status?: string;
    value?: number;
    classification?: string;
    delta_7d?: number;
  };
  macro_news: {
    total_items: number;
    fed_policy_count: number;
    macro_economic_count: number;
    geopolitical_risk_count: number;
    avg_news_polarity: number;
    blocked_injection_count: number;
    etf_flow_proxy: {
      regime: string;
      score: number;
      signals: string[];
    };
    top_headlines: NewsCatalystItem[];
  };
  why_drivers: WhyDriverItem[];
  when_signals: {
    movement_regime: string;
    expected_window: string;
    movement_urgency_score: number;
    avg_compression_ratio: number | null;
    trigger_reasons: string[];
    historical_analogs_count: number;
    historical_analogs: Array<Record<string, unknown>>;
  };
  feed_health: {
    feeds: Record<string, string>;
    live_count: number;
    total_count: number;
  };
  data_freshness_ms: number;
  created_at: string;
}

export interface CouncilAgentOpinion {
  role: string;
  agent_id: string;
  stance: string;
  significant_move_prob: number;
  up_prob: number;
  confidence: number;
  key_metrics: Record<string, unknown>;
  rationale: string;
}

export interface CouncilChallengeItem {
  challenger: string;
  target: string;
  claim_challenged: string;
  challenge: string;
  resolution: string;
}

export interface CouncilDeliberationRecord {
  deliberation_id: string;
  council_type: 'CRYPTO' | 'STOCKS';
  snapshot_id: string;
  provenance: DataProvenance;
  verified_clean: boolean;
  target_symbol: string;
  horizon: string;
  regime_verdict: string;
  directional_bias: string;
  significant_move_prob: number;
  up_prob: number;
  confidence: number;
  why_explanation: string;
  when_explanation: string;
  agent_opinions: CouncilAgentOpinion[];
  challenges: CouncilChallengeItem[];
  dissent_summary: string;
  risk_warnings: string[];
  created_at: string;
}

export interface DriverSignalAttribution {
  driver_id: string;
  category: string;
  impact_score: number;
  magnitude: number;
  applied_weight: number;
}

export interface DriverLearningWeightRecord {
  weight_key: string;
  council_type: 'CRYPTO' | 'STOCKS';
  driver_id: string;
  weight: number;
  sample_count: number;
  hit_count: number;
  miss_count: number;
  cumulative_skill: number;
  last_forecast_id: string | null;
  last_learning_cycle_id: string | null;
  updated_at: string;
}

export interface MarketSchedulerState {
  enabled: boolean;
  cadence_seconds: number;
  running_cycle: boolean;
  cycles_completed: number;
  total_auto_resolved: number;
  total_auto_convened: number;
  last_run_at: string | null;
  last_status: string;
  last_snapshot_id: string | null;
  last_error: string | null;
}

export interface MovementForecastRecord {
  forecast_id: string;
  deliberation_id: string;
  council_type: 'CRYPTO' | 'STOCKS';
  symbol: string;
  horizon: string;
  move_threshold_pct: number;
  predicted_move_prob: number;
  predicted_up_prob: number;
  confidence: number;
  baseline_price: number | null;
  provenance: string;
  verified_clean: boolean;
  status: 'OPEN' | 'RESOLVED' | 'VOIDED';
  resolve_after: string;
  actual_price: number | null;
  actual_return_pct: number | null;
  actual_outcome: number | null;
  brier_score: number | null;
  directional_brier_score?: number | null;
  directional_hit?: boolean | null;
  log_loss: number | null;
  learning_cycle_id: string | null;
  driver_signals?: DriverSignalAttribution[];
  rationale: string;
  created_at: string;
  resolved_at: string | null;
}

export interface CleanCalibrationMetrics {
  isolation_mode: string;
  resolved_count: number;
  open_count: number;
  voided_count: number;
  excluded_non_live_or_unverified_count: number;
  mean_brier_score: number | null;
  mean_directional_brier_score?: number | null;
  mean_log_loss: number | null;
  move_accuracy_pct?: number | null;
  directional_accuracy_pct: number | null;
  expected_calibration_error: number | null;
}

export interface MarketIntelligenceOverview {
  provenance: DataProvenance;
  live_trading_enabled: boolean;
  horizon: string;
  latest_snapshot: MarketDriverSnapshot | null;
  crypto_council: CouncilDeliberationRecord | null;
  stocks_council: CouncilDeliberationRecord | null;
  recent_deliberations: CouncilDeliberationRecord[];
  forecasts: MovementForecastRecord[];
  driver_weights?: DriverLearningWeightRecord[];
  scheduler_state?: MarketSchedulerState;
  calibration_live_only: CleanCalibrationMetrics;
  crypto_calibration: CleanCalibrationMetrics;
  stocks_calibration: CleanCalibrationMetrics;
  generated_at: string;
}

export interface SolanaConfigRecord {
  starting_balance_usd: number;
  max_position_fraction: number;
  hard_stop_fraction: number;
  trailing_activation_fraction: number;
  trailing_drawdown_fraction: number;
  min_lp_locked_pct: number;
  max_top10_holders_pct: number;
  min_volume_1h_usd: number;
  min_analyst_score: number;
}

export interface SolanaCandidateEvidence {
  volume_1h_usd: number | null;
  mint_authority_revoked: boolean | null;
  freeze_authority_revoked: boolean | null;
  lp_locked_pct: number | null;
  top10_holders_pct: number | null;
  dev_wallet_clear: boolean | null;
  sell_simulation_passed: boolean | null;
  evidence_sources?: string[];
  collected_at?: string;
}

export interface SolanaCandidateRecord {
  mint: string;
  symbol: string;
  pair_address: string | null;
  dex_id: string | null;
  source: string;
  price_usd: number | null;
  liquidity_usd: number | null;
  volume_1h_usd: number | null;
  status: 'DISCOVERED' | 'REJECTED' | 'NO_TRADE' | 'PAPER_QUOTE_REQUIRED' | 'PAPER_ENTERED' | string;
  analyst_score: number | null;
  analyst_rationale: string | null;
  analyst_provider: string | null;
  rejection_reasons: string[];
  evidence: SolanaCandidateEvidence;
  raw_evidence: Record<string, unknown>;
  provenance: DataProvenance;
  discovered_at: string;
  updated_at: string;
}

export interface SolanaPositionRecord {
  position_id: string;
  mint: string;
  symbol: string;
  entry_price: number;
  mark_price: number;
  peak_price: number;
  notional_usd: number;
  trailing_active: boolean;
  status: 'OPEN' | 'CLOSED' | string;
  exit_reason: string | null;
  realized_pnl_usd: number;
  realized_pnl_pct: number;
  provenance: DataProvenance;
  opened_at: string;
  updated_at: string;
  closed_at: string | null;
}

export interface SolanaEventRecord {
  event_id: string;
  agent: 'SCOUT' | 'FILTER' | 'ANALYST' | 'EXECUTOR' | 'RISK' | 'LOGGER' | string;
  event_type: string;
  mint: string | null;
  details: Record<string, unknown>;
  created_at: string;
}

export interface SolanaLedgerSummary {
  provenance: DataProvenance;
  starting_balance_usd: number;
  cash_balance_usd: number;
  open_positions_value_usd: number;
  total_equity_usd: number;
  max_next_notional_usd: number;
  unrealized_pnl_usd: number;
  realized_pnl_usd: number;
  open_count: number;
  closed_count: number;
  win_rate_pct: number;
  avg_realized_pnl_pct: number;
  hard_stop_exits: number;
  trailing_stop_exits: number;
}

export interface SolanaOverviewResponse {
  provenance: DataProvenance;
  live_trading_enabled: boolean;
  kill_switch_active: boolean;
  config: SolanaConfigRecord;
  ledger: SolanaLedgerSummary;
  candidates: SolanaCandidateRecord[];
  positions: SolanaPositionRecord[];
  events: SolanaEventRecord[];
}

export interface SolanaDiscoverResponse {
  provenance: DataProvenance;
  live_trading_enabled: boolean;
  count: number;
  checked_at: string;
  items: SolanaCandidateRecord[];
}

export interface SolanaEvaluateResponse {
  status: string;
  agent?: string;
  reason?: string;
  reasons?: string[];
  score?: number;
  analyst_provider?: string;
  max_notional_usd?: number;
  candidate?: SolanaCandidateRecord | null;
  live_trading_enabled: boolean;
}

export interface SolanaPaperOpenResponse {
  position: SolanaPositionRecord;
  balance_usd: number;
  provenance: DataProvenance;
  live_trading_enabled: boolean;
}

export interface SolanaPaperMarkResponse {
  provenance: DataProvenance;
  live_trading_enabled: boolean;
  balance_usd: number;
  updated_positions: SolanaPositionRecord[];
  closed_positions: SolanaPositionRecord[];
}

// ---------------------------------------------------------------------------
// Smart Money Intelligence & Strategy Replication Types
// ---------------------------------------------------------------------------

export interface SmartMoneyProviderStatus {
  provider: string;
  display_name: string;
  access_tier: 'PUBLIC_READ_ONLY' | 'API_KEY_REQUIRED' | 'SUBSCRIPTION_REQUIRED' | string;
  status: 'AVAILABLE' | 'API_KEY_REQUIRED' | 'SUBSCRIPTION_REQUIRED' | 'DEGRADED' | 'ERROR' | string;
  configured: boolean;
  read_only: boolean;
  capabilities: string[];
  restrictions: string;
  subscription_note: string;
  env_var_required: string | null;
  last_checked_at: string;
}

export interface SmartMoneyTraderRecord {
  trader_id: string;
  provider: string;
  wallet_or_code: string;
  display_name: string;
  entity_label: string | null;
  account_value_usd: number | null;
  realized_pnl_usd: number | null;
  unrealized_pnl_usd: number | null;
  total_pnl_usd: number | null;
  roi_pct: number | null;
  win_rate: number | null;
  profit_factor: number | null;
  max_drawdown_pct: number | null;
  return_consistency: number | null;
  avg_holding_hours: number | null;
  avg_position_size_usd: number | null;
  observed_leverage: number | null;
  trading_frequency_per_week: number | null;
  sample_size: number;
  active_days: number;
  btc_benchmark_alpha_pct: number | null;
  asset_preferences: Array<{ asset: string; share_pct: number; notional_usd?: number }>;
  favorable_conditions: string[];
  quality_score: number;
  qualified: boolean;
  disqualification_reasons: string[];
  suspicious_flags: string[];
  verified_fields: string[];
  estimated_fields: string[];
  unavailable_fields: string[];
  provenance: string;
  raw_summary: Record<string, unknown>;
  fetched_at: string;
  updated_at: string;
}

export interface SmartMoneyTransactionRecord {
  tx_id: string;
  trader_id: string;
  provider: string;
  asset: string;
  side: string;
  direction: string;
  entry_price: number | null;
  exit_price: number | null;
  size_usd: number | null;
  leverage: number | null;
  realized_pnl_usd: number | null;
  fee_usd: number | null;
  holding_hours: number | null;
  tx_timestamp: string;
  tx_hash: string | null;
  is_transfer_suspect: boolean;
  verified: boolean;
}

export interface SmartMoneyDnaProfile {
  trader_id: string;
  primary_style: string;
  secondary_styles: string[];
  entry_patterns: string[];
  exit_patterns: string[];
  position_building_style: string;
  profit_taking_style: string;
  risk_management_profile: string;
  momentum_vs_reversal_score: number;
  favorable_regimes: string[];
  unfavorable_regimes: string[];
  operating_explanation: string;
  copy_warning: string;
  evidence_sample_size: number;
  analyzed_at: string;
}

export interface SmartMoneyStrategyRecord {
  strategy_id: string;
  name: string;
  archetype: string;
  asset: string;
  source_trader_ids: string[];
  entry_rules: Record<string, unknown>;
  exit_rules: Record<string, unknown>;
  invalidation_rules: Record<string, unknown>;
  position_sizing: Record<string, unknown>;
  risk_limits: Record<string, unknown>;
  fee_bps: number;
  slippage_bps: number;
  status: string;
  confidence_weight: number;
  decay_status: string;
  description: string;
  provenance: string;
  created_at: string;
  updated_at: string;
}

export interface SmartMoneyBacktestRecord {
  backtest_id: string;
  strategy_id: string;
  dataset_snapshot_id: string;
  dataset_split: DatasetSplit;
  asset: string;
  timeframe: string;
  window_start: string;
  window_end: string;
  starting_capital_usd: number;
  ending_capital_usd: number;
  total_return_pct: number;
  btc_buy_hold_return_pct: number | null;
  eth_buy_hold_return_pct: number | null;
  max_drawdown_pct: number;
  profit_factor: number;
  win_rate: number;
  sharpe_ratio: number;
  trade_count: number;
  fees_paid_usd: number;
  slippage_cost_usd: number;
  lookahead_checked: boolean;
  leakage_checked: boolean;
  provenance: string;
  run_at: string;
}

export interface SmartMoneyCompetitionEntry {
  entry_id: string;
  competition_id: string;
  competitor_type: string;
  competitor_id: string;
  label: string;
  dataset_snapshot_id: string;
  dataset_split: DatasetSplit;
  starting_capital_usd: number;
  virtual_balance_usd: number;
  total_pnl_usd: number;
  return_pct: number;
  max_drawdown_pct: number;
  win_rate: number;
  profit_factor: number;
  sharpe_ratio: number;
  trade_count: number;
  promotion_eligible: boolean;
  promotion_blocker: string | null;
  provenance: string;
  evaluated_at: string;
}

export interface SmartMoneyCouncilVote {
  vote_id: string;
  opp_id: string;
  agent_role: string;
  stance: 'SUPPORT' | 'CAUTION' | 'OPPOSE' | string;
  score: number;
  confidence: number;
  historical_accuracy_weight: number;
  evidence: string[];
  challenges: Array<{ target: string; challenge: string }>;
  rationale: string;
  created_at: string;
}

export interface SmartMoneyOpportunityRecord {
  opp_id: string;
  asset: string;
  direction: 'LONG' | 'SHORT' | string;
  entry_zone_low: number;
  entry_zone_high: number;
  invalidation_level: number;
  exit_zones: Array<{ label: string; price: number; rr: number }>;
  estimated_success_prob: number;
  prob_method: string;
  expected_rr: number;
  confidence_level: string;
  data_freshness_sec: number;
  signal_drivers: string[];
  trader_evidence: string[];
  counterarguments: string[];
  council_score: number;
  council_decision: string;
  council_disagreements: string[];
  council_explanation: string;
  linked_prediction_id: string | null;
  risk_gate_audit_id: string | null;
  risk_gate_approved: boolean;
  dataset_split: DatasetSplit;
  provenance: string;
  status: 'OPEN' | 'RESOLVED' | 'VOIDED' | string;
  outcome_result: string | null;
  discovered_at: string;
  resolved_at: string | null;
  council_votes: SmartMoneyCouncilVote[];
}

export interface SmartMoneyDecayAlertRecord {
  alert_id: string;
  strategy_id: string;
  strategy_name: string;
  severity: 'CRITICAL' | 'WARNING' | string;
  decay_score: number;
  metrics_delta: Record<string, unknown>;
  previous_confidence: number;
  updated_confidence: number;
  reason: string;
  detected_at: string;
}

export interface SmartMoneyLearningRecord {
  record_id: string;
  opp_id: string;
  strategy_id: string | null;
  linked_prediction_id: string | null;
  dataset_split: DatasetSplit;
  quarantined_from_tuning: boolean;
  forecast_correct: boolean | null;
  simulated_trade_pnl_pct: number | null;
  entry_quality: string;
  exit_quality: string;
  risk_assessment_accurate: boolean;
  useful_evidence: string[];
  analyst_evaluations: Array<{
    agent_role: string;
    stance: string;
    score: number;
    aligned_with_outcome: boolean | null;
  }>;
  brier_score: number | null;
  notes: string;
  evaluated_at: string;
}

export interface SmartMoneyLearningSummary {
  total_records: number;
  resolved_count: number;
  quarantined_test_count: number;
  accuracy_pct: number | null;
  mean_brier_score: number | null;
  calibration_method: string;
  calibration_min_samples: number;
  calibration_metrics: {
    sample_count: number;
    brier_score: number | null;
    log_loss: number | null;
    ece: number | null;
    reliability_bins: Array<{
      lower: number;
      upper: number;
      count: number;
      mean_probability: number;
      observed_rate: number;
    }>;
  };
  avg_simulated_pnl_pct: number | null;
  analyst_scorecard: Array<{
    agent_role: string;
    accuracy_pct: number | null;
    sample_size: number;
    current_weight: number;
  }>;
  analyst_weights: Record<string, number>;
}

export interface SmartMoneyOverviewResponse {
  status: string;
  live_trading_enabled: boolean;
  autonomous_execution_enabled: boolean;
  providers: SmartMoneyProviderStatus[];
  summary: {
    total_traders_tracked: number;
    qualified_traders: number;
    dna_profiles_count: number;
    replicated_strategies_count: number;
    backtests_count: number;
    competition_entries_count: number;
    open_opportunities_count: number;
    active_decay_alerts_count: number;
  };
  traders: SmartMoneyTraderRecord[];
  dna_profiles: SmartMoneyDnaProfile[];
  recent_transactions: SmartMoneyTransactionRecord[];
  dex_anomalies: Array<Record<string, unknown>>;
  perp_contexts: Array<Record<string, unknown>>;
  strategies: SmartMoneyStrategyRecord[];
  backtests: SmartMoneyBacktestRecord[];
  competition_entries: SmartMoneyCompetitionEntry[];
  opportunities: SmartMoneyOpportunityRecord[];
  decay_alerts: SmartMoneyDecayAlertRecord[];
  learning_summary: SmartMoneyLearningSummary;
  learning_records: SmartMoneyLearningRecord[];
  generated_at: string;
}

export interface SmartMoneyTraderDetailResponse {
  trader: SmartMoneyTraderRecord;
  dna: SmartMoneyDnaProfile | null;
  transactions: SmartMoneyTransactionRecord[];
}





