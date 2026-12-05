import { useEffect, useState } from 'react';
import {
  AlertTriangle,
  BarChart3,
  Brain,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Compass,
  FlaskConical,
  Radar,
  RefreshCw,
  ShieldAlert,
  TrendingDown,
  Users,
} from 'lucide-react';
import { certaintyApi } from '../api/client';
import type {
  DatasetSplit,
  SmartMoneyOpportunityRecord,
  SmartMoneyOverviewResponse,
  SmartMoneyTraderDetailResponse,
  UserPermissions,
} from '../types/certainty';
import { formatTimestampShort, formatUsd } from '../utils/formatters';
import {
  formatCompactUsd,
  formatCouncilDecision,
  formatDecaySeverity,
  formatMomentumLabel,
  formatProvenanceMode,
  formatProviderAccessStatus,
  formatQualityTier,
  formatSignedPct,
} from '../utils/smartMoneyFormatters';

type SmartMoneySubTab = 'traders' | 'lab' | 'radar' | 'learning';

interface SmartMoneyViewProps {
  data: SmartMoneyOverviewResponse | null;
  loading: boolean;
  permissions?: UserPermissions;
  onRefresh: () => Promise<void>;
}

function formatRuleSummary(rules: Record<string, unknown> | undefined): string {
  if (!rules || Object.keys(rules).length === 0) return '—';
  return Object.entries(rules)
    .slice(0, 4)
    .map(([k, v]) => `${k.replace(/_/g, ' ')}: ${typeof v === 'object' ? JSON.stringify(v) : String(v)}`)
    .join(' · ');
}

function formatPriceAdaptive(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '—';
  if (value >= 1000) return `$${value.toLocaleString('en-US', { maximumFractionDigits: 2 })}`;
  if (value >= 1) return `$${value.toFixed(2)}`;
  if (value >= 0.01) return `$${value.toFixed(4)}`;
  return `$${value.toFixed(6)}`;
}

export function SmartMoneyView({
  data,
  loading,
  permissions,
  onRefresh,
}: SmartMoneyViewProps) {
  const canResearch = permissions?.can_submit_research ?? false;
  const canResolve = permissions?.can_execute_paper_trades ?? false;

  const [subTab, setSubTab] = useState<SmartMoneySubTab>('traders');
  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const [selectedTraderId, setSelectedTraderId] = useState<string | null>(null);
  const [traderDetail, setTraderDetail] = useState<SmartMoneyTraderDetailResponse | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);

  const [radarSplit, setRadarSplit] = useState<DatasetSplit>('VALIDATION');
  const [expandedOppId, setExpandedOppId] = useState<string | null>(null);
  const [resolvingOppId, setResolvingOppId] = useState<string | null>(null);
  const [resolveOutcome, setResolveOutcome] = useState<'YES' | 'NO' | 'VOID'>('YES');
  const [resolvePnlPct, setResolvePnlPct] = useState<string>('2.5');
  const [resolveEntryQuality, setResolveEntryQuality] = useState<'STRONG' | 'REASONABLE' | 'POOR'>('STRONG');
  const [resolveExitQuality, setResolveExitQuality] = useState<'EFFECTIVE' | 'SUBOPTIMAL' | 'STOPPED_OUT'>('EFFECTIVE');
  const [resolveNotes, setResolveNotes] = useState<string>('');

  const traders = data?.traders ?? [];
  const dnaProfiles = data?.dna_profiles ?? [];
  const strategies = data?.strategies ?? [];
  const backtests = data?.backtests ?? [];
  const competitionEntries = data?.competition_entries ?? [];
  const opportunities = data?.opportunities ?? [];
  const decayAlerts = data?.decay_alerts ?? [];
  const learningRecords = data?.learning_records ?? [];

  useEffect(() => {
    if (!selectedTraderId && traders.length > 0) {
      const preferred = traders.find((t) => t.qualified) ?? traders[0];
      setSelectedTraderId(preferred.trader_id);
    }
  }, [selectedTraderId, traders]);

  useEffect(() => {
    if (!selectedTraderId) {
      setTraderDetail(null);
      return;
    }
    let cancelled = false;
    setDetailLoading(true);
    certaintyApi
      .getSmartMoneyTraderDetail(selectedTraderId)
      .then((res) => {
        if (!cancelled) setTraderDetail(res);
      })
      .catch(() => {
        if (!cancelled) setTraderDetail(null);
      })
      .finally(() => {
        if (!cancelled) setDetailLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [selectedTraderId, data?.generated_at]);

  const runAction = async (key: string, fn: () => Promise<string>) => {
    setBusyAction(key);
    setActionError(null);
    setNotice(null);
    try {
      const msg = await fn();
      setNotice(msg);
      await onRefresh();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : 'Smart Money action failed');
    } finally {
      setBusyAction(null);
    }
  };

  const handleDiscover = () =>
    void runAction('discover', async () => {
      const res = await certaintyApi.discoverSmartMoney({
        hl_limit: 4,
        okx_limit: 4,
        include_dex_anomalies: true,
      });
      const discovered = Number(res.discovered_count ?? 0);
      const qualified = Number(res.qualified_count ?? 0);
      const txCount = Number(res.transactions_ingested ?? res.transactions_recorded ?? 0);
      return `Live Smart Money discovery completed: ${discovered} traders evaluated (${qualified} qualified by quality scorer), ${txCount} verified fills/positions stored.`;
    });

  const handleReplicate = () =>
    void runAction('replicate', async () => {
      const res = await certaintyApi.replicateSmartMoneyStrategies();
      const count = Number(
        res.strategies_count ??
          res.strategies_created ??
          (Array.isArray(res.strategies) ? res.strategies.length : 0)
      );
      return `Strategy Replication Lab synthesized ${count} structured rules-based strategies from qualified Trader DNA profiles.`;
    });

  const handleBacktests = () =>
    void runAction('backtest', async () => {
      const res = await certaintyApi.runSmartMoneyBacktests({
        bar: '4H',
        candle_limit: 160,
        starting_capital_usd: 100000,
      });
      const btCount = Number(res.backtests_count ?? res.backtests_run ?? 0);
      const compCount = Number(
        res.competition_entries_created ??
          (Array.isArray(res.competition_entries) ? res.competition_entries.length : 0)
      );
      const decayCount = Number(res.decay_alerts_triggered ?? 0);
      return `Out-of-sample causal backtests finished: ${btCount} TRAIN/VALIDATION/TEST runs, ${compCount} $100k Virtual Competition entries, ${decayCount} decay alerts evaluated.`;
    });

  const handleScanRadar = () =>
    void runAction('radar', async () => {
      const res = await certaintyApi.scanSmartMoneyRadar({
        assets: ['BTC', 'ETH', 'SOL'],
        dataset_split: radarSplit,
      });
      const oppCount = Number(
        res.opportunities_found ??
          res.opportunities_created ??
          (Array.isArray(res.opportunities) ? res.opportunities.length : 0)
      );
      return `Opportunity Radar & 7-Agent Council scan finished (${radarSplit} split): ${oppCount} opportunities scored and audited through the Deterministic Risk Gate.`;
    });

  const handleDecayCheck = () =>
    void runAction('decay', async () => {
      const res = await certaintyApi.checkSmartMoneyDecay();
      const count = Number(
        res.alerts_count ??
          res.alerts_created ??
          (Array.isArray(res.alerts) ? res.alerts.length : 0)
      );
      return `Strategy Decay Detector completed: ${count} decay alert(s) recorded. Strategy confidence updated without modifying live trading permissions.`;
    });

  const handleResolveSubmit = (opp: SmartMoneyOpportunityRecord) => {
    void runAction(`resolve-${opp.opp_id}`, async () => {
      const parsedPnl =
        resolveOutcome === 'VOID' || resolvePnlPct.trim() === ''
          ? null
          : Number(resolvePnlPct);
      if (parsedPnl !== null && !Number.isFinite(parsedPnl)) {
        throw new Error('Simulated trade PnL % must be a valid number.');
      }
      await certaintyApi.resolveSmartMoneyOpportunity(opp.opp_id, {
        outcome_result: resolveOutcome,
        simulated_trade_pnl_pct: parsedPnl,
        entry_quality: resolveEntryQuality,
        exit_quality: resolveExitQuality,
        notes: resolveNotes.trim(),
      });
      setResolvingOppId(null);
      setResolveNotes('');
      return `Opportunity ${opp.opp_id} (${opp.asset}) resolved as ${resolveOutcome}. Linked prediction & learning records updated${
        opp.dataset_split === 'TEST' ? ' (TEST split quarantined from analyst weight tuning)' : ''
      }.`;
    });
  };

  if (loading && !data) {
    return (
      <div className="space-y-4">
        <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
          {[1, 2, 3, 4].map((idx) => (
            <div
              key={idx}
              className="h-24 rounded-xl bg-[#111827] border border-slate-800 animate-pulse"
            />
          ))}
        </div>
        <div className="h-80 rounded-xl bg-[#111827] border border-slate-800 animate-pulse" />
      </div>
    );
  }

  if (!data) {
    return (
      <div className="border border-slate-800 bg-[#111827] rounded-xl p-6 text-sm text-slate-300 space-y-3">
        <div>Smart Money Intelligence &amp; Strategy Replication state is currently unavailable.</div>
        <button
          type="button"
          onClick={() => void onRefresh()}
          className="px-3.5 py-2 text-xs font-semibold bg-sky-600 hover:bg-sky-500 text-white rounded-lg"
        >
          Load Smart Money Intelligence
        </button>
      </div>
    );
  }

  const selectedTrader =
    traderDetail?.trader ?? traders.find((t) => t.trader_id === selectedTraderId) ?? null;
  const selectedDna =
    traderDetail?.dna ??
    (selectedTrader ? dnaProfiles.find((d) => d.trader_id === selectedTrader.trader_id) ?? null : null);
  const selectedTxns =
    traderDetail?.transactions ??
    (selectedTrader
      ? data.recent_transactions.filter((tx) => tx.trader_id === selectedTrader.trader_id)
      : data.recent_transactions);

  const summary = data.summary;

  return (
    <div className="space-y-5" data-testid="smart-money-view">
      {/* Header & Safety Posture Strip */}
      <section className="rounded-xl border border-slate-800 bg-[#111827] p-5 space-y-4">
        <div className="space-y-3.5">
          <div className="space-y-1">
            <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1 text-xs font-mono text-slate-400">
              <span className="text-emerald-400">Live Trading: Disabled</span>
              <span>·</span>
              <span className="text-sky-400">Autonomous Execution: Disabled</span>
              <span>·</span>
              <span className="text-slate-300">Read-Only Intelligence &amp; Paper Replication</span>
            </div>
            <h1 className="text-lg font-semibold tracking-tight text-slate-50">
              Smart Money Intelligence, Strategy Replication &amp; Opportunity Council
            </h1>
            <p className="text-xs text-slate-400 max-w-4xl leading-relaxed">
              Discovers public Hyperliquid, OKX, and DEX Screener flow, scores risk-adjusted trader quality, extracts Trader DNA without blind copying, backtests strictly causal TRAIN/VALIDATION/TEST strategies on real candles, and evaluates live setups via a 7-agent council audited by the Deterministic Risk Gate.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={!canResearch || busyAction !== null}
              onClick={handleDiscover}
              title={canResearch ? 'Discover live traders from Hyperliquid, OKX, and DEX Screener' : 'Requires ANALYST role or higher'}
              className="px-3 py-2 text-xs font-semibold text-white bg-sky-600 hover:bg-sky-500 disabled:opacity-50 disabled:cursor-not-allowed rounded-lg transition-colors inline-flex items-center gap-1.5"
            >
              <Compass className="w-3.5 h-3.5" />
              {busyAction === 'discover' ? 'Discovering...' : 'Discover Live Smart Money'}
            </button>

            <button
              type="button"
              disabled={!canResearch || busyAction !== null}
              onClick={handleReplicate}
              className="px-3 py-2 text-xs font-medium text-slate-200 bg-slate-800 hover:bg-slate-700 disabled:opacity-50 disabled:cursor-not-allowed border border-slate-700 rounded-lg transition-colors inline-flex items-center gap-1.5"
            >
              <FlaskConical className="w-3.5 h-3.5 text-sky-400" />
              {busyAction === 'replicate' ? 'Replicating...' : 'Replicate Strategies'}
            </button>

            <button
              type="button"
              disabled={!canResearch || busyAction !== null}
              onClick={handleBacktests}
              className="px-3 py-2 text-xs font-medium text-slate-200 bg-slate-800 hover:bg-slate-700 disabled:opacity-50 disabled:cursor-not-allowed border border-slate-700 rounded-lg transition-colors inline-flex items-center gap-1.5"
            >
              <BarChart3 className="w-3.5 h-3.5 text-indigo-400" />
              {busyAction === 'backtest' ? 'Running Backtests...' : 'Run Backtests & Competition'}
            </button>

            <div className="inline-flex items-center rounded-lg border border-slate-700 bg-[#0B111B] overflow-hidden">
              <select
                aria-label="Radar dataset split"
                value={radarSplit}
                onChange={(e) => setRadarSplit(e.target.value as DatasetSplit)}
                className="bg-transparent text-xs font-mono text-slate-300 px-2 py-2 focus:outline-none"
              >
                <option value="VALIDATION" className="bg-[#0B111B]">VAL</option>
                <option value="TRAIN" className="bg-[#0B111B]">TRAIN</option>
                <option value="TEST" className="bg-[#0B111B]">TEST</option>
              </select>
              <button
                type="button"
                disabled={!canResearch || busyAction !== null}
                onClick={handleScanRadar}
                className="px-3 py-2 text-xs font-medium text-slate-100 bg-slate-800 hover:bg-slate-700 disabled:opacity-50 disabled:cursor-not-allowed border-l border-slate-700 transition-colors inline-flex items-center gap-1.5"
              >
                <Radar className="w-3.5 h-3.5 text-emerald-400" />
                {busyAction === 'radar' ? 'Scanning Radar...' : 'Scan Radar & Council'}
              </button>
            </div>

            <button
              type="button"
              disabled={!canResearch || busyAction !== null}
              onClick={handleDecayCheck}
              className="px-3 py-2 text-xs font-medium text-slate-300 bg-slate-800/70 hover:bg-slate-800 disabled:opacity-50 disabled:cursor-not-allowed border border-slate-700 rounded-lg transition-colors inline-flex items-center gap-1.5"
            >
              <TrendingDown className="w-3.5 h-3.5 text-amber-400" />
              {busyAction === 'decay' ? 'Checking...' : 'Check Decay'}
            </button>

            <button
              type="button"
              onClick={() => void onRefresh()}
              aria-label="Refresh Smart Money Intelligence"
              className="p-2 text-slate-400 hover:text-slate-100 bg-slate-800/60 hover:bg-slate-800 border border-slate-700 rounded-lg transition-colors"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
            </button>
          </div>
        </div>

        {/* Provenance Legend */}
        <div className="pt-3 border-t border-slate-800/80 flex flex-wrap items-center justify-between gap-2 text-[11px] font-mono text-slate-400">
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
            <span>
              <strong className="text-emerald-400 font-semibold">Live Observation</strong> — Public API fills, positions, OI/funding &amp; DEX liquidity
            </span>
            <span>
              <strong className="text-indigo-300 font-semibold">Historical Research</strong> — Causal TRAIN/VAL/TEST candle backtests
            </span>
            <span>
              <strong className="text-amber-300 font-semibold">Paper Simulation</strong> — $100k Virtual Trader Competition
            </span>
            <span>
              <strong className="text-sky-400 font-semibold">Verified Outcome</strong> — Operator-confirmed prediction resolutions
            </span>
          </div>
          <span>Updated {formatTimestampShort(data.generated_at)}</span>
        </div>
      </section>

      {notice ? (
        <div
          role="status"
          className="px-4 py-3 rounded-lg border border-emerald-800/70 bg-emerald-950/25 text-xs text-emerald-200 flex items-center justify-between gap-3"
        >
          <span>{notice}</span>
          <button
            type="button"
            onClick={() => setNotice(null)}
            className="text-emerald-300 hover:text-white shrink-0"
          >
            Dismiss
          </button>
        </div>
      ) : null}

      {actionError ? (
        <div
          role="alert"
          className="px-4 py-3 rounded-lg border border-rose-800/70 bg-rose-950/30 text-xs text-rose-200 flex items-center justify-between gap-3"
        >
          <span>{actionError}</span>
          <button
            type="button"
            onClick={() => setActionError(null)}
            className="text-rose-300 hover:text-white shrink-0"
          >
            Dismiss
          </button>
        </div>
      ) : null}

      {/* Top KPI Grid */}
      <section className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
        <div className="rounded-xl border border-slate-800 bg-[#111827] p-4 space-y-1.5">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>Qualified Smart Money</span>
            <span className="font-mono text-[11px] text-emerald-400">Live Observation</span>
          </div>
          <div className="text-2xl font-mono font-semibold tabular-nums text-slate-50">
            {summary.qualified_traders}
            <span className="text-sm font-normal text-slate-400"> / {summary.total_traders_tracked}</span>
          </div>
          <div className="text-xs text-slate-400 font-mono tabular-nums">
            {summary.dna_profiles_count} Trader DNA profiles extracted
          </div>
        </div>

        <div className="rounded-xl border border-slate-800 bg-[#111827] p-4 space-y-1.5">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>Replicated Strategies</span>
            <span className="font-mono text-[11px] text-indigo-300">Historical Research</span>
          </div>
          <div className="text-2xl font-mono font-semibold tabular-nums text-slate-50">
            {summary.replicated_strategies_count}
          </div>
          <div className="text-xs text-slate-400 font-mono tabular-nums">
            {summary.backtests_count} causal TRAIN/VAL/TEST backtests
          </div>
        </div>

        <div className="rounded-xl border border-slate-800 bg-[#111827] p-4 space-y-1.5">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>Virtual Competition</span>
            <span className="font-mono text-[11px] text-amber-300">Paper Simulation</span>
          </div>
          <div className="text-2xl font-mono font-semibold tabular-nums text-slate-50">
            {summary.competition_entries_count}
          </div>
          <div className="text-xs text-slate-400 font-mono tabular-nums">
            $100,000 paper baseline vs BTC/ETH hold
          </div>
        </div>

        <div className="rounded-xl border border-slate-800 bg-[#111827] p-4 space-y-1.5">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>Radar &amp; Decay Watch</span>
            <span className="font-mono text-[11px] text-sky-400">Verified Loop</span>
          </div>
          <div className="text-2xl font-mono font-semibold tabular-nums text-slate-50">
            {summary.open_opportunities_count}
            <span className="text-sm font-normal text-slate-400"> open</span>
          </div>
          <div className="text-xs font-mono tabular-nums text-slate-400">
            <span className={summary.active_decay_alerts_count > 0 ? 'text-amber-400' : 'text-emerald-400'}>
              {summary.active_decay_alerts_count} decay alert(s)
            </span>
            <span> · </span>
            <span>{data.learning_summary.resolved_count} resolved</span>
          </div>
        </div>
      </section>

      {/* Sub-Navigation Bar */}
      <nav
        aria-label="Smart Money Intelligence sections"
        className="flex flex-wrap items-center gap-2 border-b border-slate-800 pb-3"
      >
        {(
          [
            { id: 'traders', label: 'Traders, Providers & DNA', Icon: Users, count: traders.length },
            { id: 'lab', label: 'Strategy Lab & Competition', Icon: FlaskConical, count: strategies.length },
            { id: 'radar', label: 'Opportunity Radar & 7-Agent Council', Icon: Radar, count: opportunities.length },
            { id: 'learning', label: 'Decay & Continuous Learning', Icon: Brain, count: decayAlerts.length + learningRecords.length },
          ] as const
        ).map(({ id, label, Icon, count }) => {
          const active = subTab === id;
          return (
            <button
              key={id}
              type="button"
              onClick={() => setSubTab(id)}
              aria-current={active ? 'page' : undefined}
              className={`px-3.5 py-2 text-xs font-medium rounded-lg border transition-colors inline-flex items-center gap-2 ${
                active
                  ? 'bg-slate-800 text-slate-50 border-slate-700'
                  : 'bg-transparent text-slate-400 border-transparent hover:text-slate-200 hover:bg-slate-800/40'
              }`}
            >
              <Icon className={`w-3.5 h-3.5 ${active ? 'text-sky-400' : 'text-slate-500'}`} />
              <span>{label}</span>
              <span className="font-mono tabular-nums text-[11px] text-slate-500">{count}</span>
            </button>
          );
        })}
      </nav>

      {/* TAB 1: TRADERS, PROVIDERS & DNA */}
      {subTab === 'traders' ? (
        <div className="space-y-5">
          {/* Provider Access Matrix */}
          <section className="rounded-xl border border-slate-800 bg-[#111827] overflow-hidden">
            <div className="px-5 py-3.5 border-b border-slate-800 flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="text-sm font-semibold text-slate-100">
                  Read-Only Provider Adapters &amp; API Restriction Matrix
                </h2>
                <p className="text-xs text-slate-400">
                  Live public feeds run without keys; paid/restricted providers explicitly report subscription or API key requirements.
                </p>
              </div>
              <span className="text-xs font-mono text-emerald-400">Live Observation</span>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="bg-[#0E1522] text-slate-400 border-b border-slate-800">
                  <tr>
                    <th className="px-4 py-2.5 font-medium">Provider</th>
                    <th className="px-4 py-2.5 font-medium">Status</th>
                    <th className="px-4 py-2.5 font-medium">Capabilities</th>
                    <th className="px-4 py-2.5 font-medium">Restrictions &amp; Subscription Requirements</th>
                    <th className="px-4 py-2.5 font-medium">Auth Env</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/70">
                  {data.providers.map((prov) => {
                    const st = formatProviderAccessStatus(prov.status);
                    return (
                      <tr key={prov.provider} className="hover:bg-slate-800/30">
                        <td className="px-4 py-2.5 font-medium text-slate-100 whitespace-nowrap">
                          {prov.display_name}
                        </td>
                        <td className="px-4 py-2.5 whitespace-nowrap">
                          <span className={`font-mono font-medium ${st.toneClass}`}>{st.label}</span>
                        </td>
                        <td className="px-4 py-2.5 text-slate-300 max-w-xs">
                          {prov.capabilities.join(' · ')}
                        </td>
                        <td className="px-4 py-2.5 text-slate-400 max-w-md">
                          <div>{prov.restrictions}</div>
                          {prov.subscription_note ? (
                            <div className="text-[11px] text-amber-300/90 mt-0.5">{prov.subscription_note}</div>
                          ) : null}
                        </td>
                        <td className="px-4 py-2.5 font-mono text-slate-400 whitespace-nowrap">
                          {prov.env_var_required ?? 'Public (None)'}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </section>

          {/* Discovered Traders Table + DNA Inspector */}
          <div className="grid grid-cols-1 xl:grid-cols-12 gap-5 items-start">
            <section className="xl:col-span-7 rounded-xl border border-slate-800 bg-[#111827] overflow-hidden">
              <div className="px-5 py-3.5 border-b border-slate-800 flex items-center justify-between gap-2">
                <div>
                  <h2 className="text-sm font-semibold text-slate-100">
                    Top Qualified &amp; Audited Smart Money Traders
                  </h2>
                  <p className="text-xs text-slate-400">
                    Ranked by risk-adjusted Trader Quality Score (sample size, drawdown, profit factor, consistency, BTC alpha). Click a row to inspect DNA.
                  </p>
                </div>
                <span className="text-xs font-mono tabular-nums text-slate-400">
                  {traders.length} tracked
                </span>
              </div>

              {traders.length === 0 ? (
                <div className="p-6 text-xs text-slate-400 space-y-2">
                  <div>No Smart Money traders ingested yet.</div>
                  <div>
                    Click <strong className="text-slate-200">Discover Live Smart Money</strong> above to query live public Hyperliquid, OKX, and DEX Screener feeds.
                  </div>
                </div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead className="bg-[#0E1522] text-slate-400 border-b border-slate-800">
                      <tr>
                        <th className="px-4 py-2.5 font-medium">Trader / Venue</th>
                        <th className="px-3 py-2.5 font-medium text-right">Quality</th>
                        <th className="px-3 py-2.5 font-medium text-right">Win Rate</th>
                        <th className="px-3 py-2.5 font-medium text-right">PF</th>
                        <th className="px-3 py-2.5 font-medium text-right">Max DD</th>
                        <th className="px-3 py-2.5 font-medium text-right">BTC Alpha</th>
                        <th className="px-3 py-2.5 font-medium text-right">Samples</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-800/70">
                      {traders.map((t) => {
                        const selected = selectedTrader?.trader_id === t.trader_id;
                        const tier = formatQualityTier(t.quality_score, t.qualified);
                        return (
                          <tr
                            key={t.trader_id}
                            onClick={() => setSelectedTraderId(t.trader_id)}
                            className={`cursor-pointer transition-colors ${
                              selected ? 'bg-slate-800/80' : 'hover:bg-slate-800/35'
                            }`}
                          >
                            <td className="px-4 py-2.5">
                              <div className="font-medium text-slate-100 truncate max-w-[190px]">
                                {t.display_name}
                              </div>
                              <div className="text-[11px] font-mono text-slate-400">
                                {t.provider.toUpperCase()} · <span className={tier.toneClass}>{tier.label}</span>
                              </div>
                            </td>
                            <td className="px-3 py-2.5 text-right font-mono tabular-nums font-semibold text-slate-100">
                              {t.quality_score.toFixed(1)}
                            </td>
                            <td className="px-3 py-2.5 text-right font-mono tabular-nums text-slate-200">
                              {t.win_rate !== null ? `${(t.win_rate * 100).toFixed(1)}%` : '—'}
                            </td>
                            <td className="px-3 py-2.5 text-right font-mono tabular-nums text-slate-200">
                              {t.profit_factor !== null ? t.profit_factor.toFixed(2) : '—'}
                            </td>
                            <td className="px-3 py-2.5 text-right font-mono tabular-nums text-rose-300">
                              {t.max_drawdown_pct !== null ? `${t.max_drawdown_pct.toFixed(1)}%` : '—'}
                            </td>
                            <td
                              className={`px-3 py-2.5 text-right font-mono tabular-nums ${
                                (t.btc_benchmark_alpha_pct ?? 0) >= 0 ? 'text-emerald-400' : 'text-rose-400'
                              }`}
                            >
                              {formatSignedPct(t.btc_benchmark_alpha_pct, 1)}
                            </td>
                            <td className="px-3 py-2.5 text-right font-mono tabular-nums text-slate-300">
                              {t.sample_size}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </section>

            {/* Trader DNA & Verification Inspector */}
            <section className="xl:col-span-5 rounded-xl border border-slate-800 bg-[#111827] p-5 space-y-4">
              {!selectedTrader ? (
                <div className="text-xs text-slate-400">
                  Select a discovered trader to inspect verified vs. estimated metrics, suspicious flags, and Trader DNA.
                </div>
              ) : (
                <>
                  <div className="flex items-start justify-between gap-3 border-b border-slate-800 pb-3">
                    <div className="min-w-0">
                      <div className="text-sm font-semibold text-slate-50 truncate">
                        {selectedTrader.display_name}
                      </div>
                      <div className="text-[11px] font-mono text-slate-400 truncate">
                        {selectedTrader.provider.toUpperCase()} · {selectedTrader.wallet_or_code}
                      </div>
                    </div>
                    <div className="text-right shrink-0">
                      <div className="text-lg font-mono font-semibold tabular-nums text-slate-50">
                        QS {selectedTrader.quality_score.toFixed(1)}
                      </div>
                      <div
                        className={`text-[11px] font-mono ${
                          formatQualityTier(selectedTrader.quality_score, selectedTrader.qualified).toneClass
                        }`}
                      >
                        {formatQualityTier(selectedTrader.quality_score, selectedTrader.qualified).label}
                      </div>
                    </div>
                  </div>

                  {/* Key Trader Telemetry */}
                  <div className="grid grid-cols-2 sm:grid-cols-3 gap-3 text-xs">
                    <div className="p-2.5 rounded-lg bg-[#0B111B] border border-slate-800">
                      <div className="text-slate-500">Account Value</div>
                      <div className="font-mono tabular-nums text-slate-100 mt-0.5">
                        {formatCompactUsd(selectedTrader.account_value_usd)}
                      </div>
                    </div>
                    <div className="p-2.5 rounded-lg bg-[#0B111B] border border-slate-800">
                      <div className="text-slate-500">Total / Realized PnL</div>
                      <div
                        className={`font-mono tabular-nums mt-0.5 ${
                          (selectedTrader.total_pnl_usd ?? selectedTrader.realized_pnl_usd ?? 0) >= 0
                            ? 'text-emerald-400'
                            : 'text-rose-400'
                        }`}
                      >
                        {formatCompactUsd(selectedTrader.total_pnl_usd ?? selectedTrader.realized_pnl_usd)}
                      </div>
                    </div>
                    <div className="p-2.5 rounded-lg bg-[#0B111B] border border-slate-800">
                      <div className="text-slate-500">Leverage / Hold</div>
                      <div className="font-mono tabular-nums text-slate-100 mt-0.5">
                        {selectedTrader.observed_leverage !== null
                          ? `${selectedTrader.observed_leverage.toFixed(1)}x`
                          : '—'}{' '}
                        ·{' '}
                        {selectedTrader.avg_holding_hours !== null
                          ? `${selectedTrader.avg_holding_hours.toFixed(1)}h`
                          : '—'}
                      </div>
                    </div>
                  </div>

                  {/* Disqualification / Suspicious Flags */}
                  {selectedTrader.disqualification_reasons.length > 0 ||
                  selectedTrader.suspicious_flags.length > 0 ? (
                    <div className="p-3 rounded-lg bg-rose-950/25 border border-rose-900/60 space-y-1.5 text-xs">
                      <div className="font-semibold text-rose-300 flex items-center gap-1.5">
                        <AlertTriangle className="w-3.5 h-3.5" />
                        Audit Warnings &amp; Disqualification Filters
                      </div>
                      <ul className="list-disc pl-4 space-y-0.5 text-rose-200/90">
                        {selectedTrader.disqualification_reasons.map((r, i) => (
                          <li key={`dq-${i}`}>{r}</li>
                        ))}
                        {selectedTrader.suspicious_flags.map((f, i) => (
                          <li key={`sf-${i}`}>{f}</li>
                        ))}
                      </ul>
                    </div>
                  ) : null}

                  {/* Verified vs Estimated vs Unavailable Field Separation */}
                  <div className="p-3 rounded-lg bg-[#0B111B] border border-slate-800 space-y-1.5 text-[11px]">
                    <div className="font-medium text-slate-300">Data Verification Breakdown</div>
                    <div className="text-emerald-400">
                      <span className="text-slate-500">Verified: </span>
                      {selectedTrader.verified_fields.join(', ') || 'None'}
                    </div>
                    <div className="text-amber-300">
                      <span className="text-slate-500">Estimated: </span>
                      {selectedTrader.estimated_fields.join(', ') || 'None'}
                    </div>
                    <div className="text-slate-400">
                      <span className="text-slate-500">Unavailable: </span>
                      {selectedTrader.unavailable_fields.join(', ') || 'None'}
                    </div>
                  </div>

                  {/* Trader DNA Profile */}
                  {selectedDna ? (
                    <div className="space-y-2.5 border-t border-slate-800 pt-3 text-xs">
                      <div className="flex items-center justify-between">
                        <h3 className="font-semibold text-slate-100">Trader DNA Profile</h3>
                        <span className="font-mono text-[11px] text-sky-400">
                          {selectedDna.primary_style}
                        </span>
                      </div>
                      <p className="text-slate-300 leading-relaxed">{selectedDna.operating_explanation}</p>
                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 text-[11px]">
                        <div className="p-2.5 rounded-lg bg-[#0B111B] border border-slate-800">
                          <div className="text-slate-500">Style Bias</div>
                          <div className="text-slate-200 mt-0.5">
                            {formatMomentumLabel(selectedDna.momentum_vs_reversal_score)}
                          </div>
                        </div>
                        <div className="p-2.5 rounded-lg bg-[#0B111B] border border-slate-800">
                          <div className="text-slate-500">Position Building</div>
                          <div className="text-slate-200 mt-0.5">{selectedDna.position_building_style}</div>
                        </div>
                        <div className="p-2.5 rounded-lg bg-[#0B111B] border border-slate-800">
                          <div className="text-slate-500">Profit Taking</div>
                          <div className="text-slate-200 mt-0.5">{selectedDna.profit_taking_style}</div>
                        </div>
                        <div className="p-2.5 rounded-lg bg-[#0B111B] border border-slate-800">
                          <div className="text-slate-500">Risk Management</div>
                          <div className="text-slate-200 mt-0.5">{selectedDna.risk_management_profile}</div>
                        </div>
                      </div>
                      <div className="text-[11px] text-slate-400 space-y-1">
                        <div>
                          <strong className="text-slate-300">Entry Patterns:</strong>{' '}
                          {selectedDna.entry_patterns.join(' · ') || '—'}
                        </div>
                        <div>
                          <strong className="text-slate-300">Favorable Regimes:</strong>{' '}
                          {selectedDna.favorable_regimes.join(' · ') || '—'}
                        </div>
                        <div>
                          <strong className="text-slate-300">Unfavorable Regimes:</strong>{' '}
                          {selectedDna.unfavorable_regimes.join(' · ') || '—'}
                        </div>
                      </div>
                      <div className="p-2.5 rounded-lg bg-amber-950/25 border border-amber-800/50 text-[11px] text-amber-200">
                        {selectedDna.copy_warning}
                      </div>
                    </div>
                  ) : null}

                  {/* Recent Verified Transactions */}
                  <div className="border-t border-slate-800 pt-3 space-y-2">
                    <div className="flex items-center justify-between text-xs">
                      <span className="font-semibold text-slate-200">Verified Fill / Position History</span>
                      <span className="font-mono text-[11px] text-slate-400">
                        {detailLoading ? 'Loading...' : `${selectedTxns.length} shown`}
                      </span>
                    </div>
                    {selectedTxns.length === 0 ? (
                      <div className="text-xs text-slate-500">No individual fills exposed by provider for this account.</div>
                    ) : (
                      <div className="max-h-48 overflow-y-auto divide-y divide-slate-800/70 text-[11px] font-mono">
                        {selectedTxns.slice(0, 12).map((tx) => (
                          <div key={tx.tx_id} className="py-1.5 flex items-center justify-between gap-2">
                            <div className="truncate">
                              <span className="text-slate-100 font-semibold">{tx.asset}</span>{' '}
                              <span className="text-slate-400">{tx.side}</span>
                              {tx.is_transfer_suspect ? (
                                <span className="ml-1.5 text-rose-400">TRANSFER_SUSPECT</span>
                              ) : null}
                            </div>
                            <div className="shrink-0 tabular-nums text-right">
                              <span className="text-slate-400">{formatCompactUsd(tx.size_usd)}</span>
                              {tx.realized_pnl_usd !== null ? (
                                <span
                                  className={`ml-2 ${
                                    tx.realized_pnl_usd >= 0 ? 'text-emerald-400' : 'text-rose-400'
                                  }`}
                                >
                                  {formatCompactUsd(tx.realized_pnl_usd)}
                                </span>
                              ) : null}
                            </div>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                </>
              )}
            </section>
          </div>

          {/* Live Market Contexts (Hyperliquid Perps + DEX Screener Anomalies) */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
            <section className="rounded-xl border border-slate-800 bg-[#111827] p-4 space-y-3">
              <div className="flex items-center justify-between">
                <h3 className="text-xs font-semibold text-slate-100">
                  Hyperliquid Live Perp Contexts (OI, Funding &amp; Volume)
                </h3>
                <span className="text-[11px] font-mono text-emerald-400">Live Observation</span>
              </div>
              {data.perp_contexts.length === 0 ? (
                <div className="text-xs text-slate-500">
                  Run Discovery or Opportunity Radar to populate live Hyperliquid perpetual contexts.
                </div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs font-mono tabular-nums">
                    <thead className="text-slate-500 border-b border-slate-800">
                      <tr>
                        <th className="py-1.5 pr-2">Asset</th>
                        <th className="py-1.5 px-2 text-right">Mark</th>
                        <th className="py-1.5 px-2 text-right">24h Vol</th>
                        <th className="py-1.5 px-2 text-right">Open Interest</th>
                        <th className="py-1.5 pl-2 text-right">Funding</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-800/60">
                      {data.perp_contexts.slice(0, 8).map((ctx, idx) => {
                        const hourlyRate = Number(ctx.funding_rate_hourly ?? NaN);
                        const fundingPct = Number.isFinite(hourlyRate)
                          ? hourlyRate * 100
                          : Number(ctx.funding_rate_pct ?? NaN);
                        return (
                          <tr key={String(ctx.asset ?? idx)}>
                            <td className="py-1.5 pr-2 text-slate-100 font-semibold">{String(ctx.asset ?? '—')}</td>
                            <td className="py-1.5 px-2 text-right text-slate-200">
                              {formatPriceAdaptive(Number(ctx.mark_price ?? NaN))}
                            </td>
                            <td className="py-1.5 px-2 text-right text-slate-300">
                              {formatCompactUsd(Number(ctx.volume_24h_usd ?? NaN))}
                            </td>
                            <td className="py-1.5 px-2 text-right text-slate-300">
                              {formatCompactUsd(Number(ctx.open_interest_usd ?? NaN))}
                            </td>
                            <td
                              className={`py-1.5 pl-2 text-right ${
                                (Number.isFinite(fundingPct) ? fundingPct : 0) >= 0
                                  ? 'text-emerald-400'
                                  : 'text-rose-400'
                              }`}
                            >
                              {formatSignedPct(fundingPct, 4)}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </section>

            <section className="rounded-xl border border-slate-800 bg-[#111827] p-4 space-y-3">
              <div className="flex items-center justify-between">
                <h3 className="text-xs font-semibold text-slate-100">
                  DEX Screener Liquidity &amp; Volume Anomalies
                </h3>
                <span className="text-[11px] font-mono text-emerald-400">Live Observation</span>
              </div>
              {data.dex_anomalies.length === 0 ? (
                <div className="text-xs text-slate-500">
                  Run Discovery to scan DEX Screener token liquidity and buy/sell imbalances.
                </div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs font-mono tabular-nums">
                    <thead className="text-slate-500 border-b border-slate-800">
                      <tr>
                        <th className="py-1.5 pr-2">Token / Chain</th>
                        <th className="py-1.5 px-2 text-right">Liquidity</th>
                        <th className="py-1.5 px-2 text-right">24h Vol</th>
                        <th className="py-1.5 px-2 text-right">Vol/Liq</th>
                        <th className="py-1.5 pl-2 text-right">24h Δ</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-800/60">
                      {data.dex_anomalies.slice(0, 8).map((item, idx) => (
                        <tr key={String(item.pair_address ?? idx)}>
                          <td className="py-1.5 pr-2 text-slate-100">
                            <span className="font-semibold">
                              {String(item.symbol ?? item.base_symbol ?? '—')}
                            </span>
                            <span className="text-slate-500"> · {String(item.chain_id ?? '')}</span>
                          </td>
                          <td className="py-1.5 px-2 text-right text-slate-300">
                            {formatCompactUsd(Number(item.liquidity_usd ?? NaN))}
                          </td>
                          <td className="py-1.5 px-2 text-right text-slate-300">
                            {formatCompactUsd(Number(item.volume_24h_usd ?? NaN))}
                          </td>
                          <td className="py-1.5 px-2 text-right text-sky-300">
                            {Number.isFinite(Number(item.vol_to_liq_ratio))
                              ? `${Number(item.vol_to_liq_ratio).toFixed(2)}x`
                              : '—'}
                          </td>
                          <td
                            className={`py-1.5 pl-2 text-right ${
                              Number(item.price_change_24h_pct ?? 0) >= 0 ? 'text-emerald-400' : 'text-rose-400'
                            }`}
                          >
                            {formatSignedPct(Number(item.price_change_24h_pct ?? NaN), 1)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>
          </div>
        </div>
      ) : null}

      {/* TAB 2: STRATEGY LAB & VIRTUAL COMPETITION */}
      {subTab === 'lab' ? (
        <div className="space-y-5">
          {data?.strategy_recommendation && (
            <section className="rounded-xl border border-slate-800 bg-[#111827] px-5 py-4">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <h2 className="text-sm font-semibold text-slate-100">Validation Strategy Screen</h2>
                  <p className="mt-1 text-xs text-slate-400">Paper research only · TEST remains held out · no trade is placed</p>
                </div>
                <span className={`rounded-full border px-2.5 py-1 text-[11px] font-mono ${
                  data.strategy_recommendation.status === 'SELECTED'
                    ? 'border-emerald-900/70 bg-emerald-950/30 text-emerald-300'
                    : 'border-amber-900/70 bg-amber-950/30 text-amber-300'
                }`}>
                  {data.strategy_recommendation.status === 'SELECTED' ? 'PAPER CANDIDATE' : 'NO SELECTION'}
                </span>
              </div>
              {data.strategy_recommendation.candidate && data.strategy_recommendation.benchmark ? (
                <div className="mt-3 flex flex-wrap gap-x-5 gap-y-2 text-xs font-mono tabular-nums text-slate-300">
                  <span className="font-semibold text-slate-100">{data.strategy_recommendation.candidate.label} · {data.strategy_recommendation.candidate.asset}</span>
                  <span>Net return {formatSignedPct(data.strategy_recommendation.candidate.return_pct, 2)} vs {formatSignedPct(data.strategy_recommendation.benchmark.return_pct, 2)} buy &amp; hold</span>
                  <span>Sharpe {data.strategy_recommendation.candidate.sharpe_ratio.toFixed(2)} vs {data.strategy_recommendation.benchmark.sharpe_ratio.toFixed(2)}</span>
                  <span>{data.strategy_recommendation.candidate.trade_count} validation trades</span>
                </div>
              ) : (
                <p className="mt-3 text-xs text-slate-300">{data.strategy_recommendation.reason}</p>
              )}
              {data.strategy_recommendation.candidate && (
                <p className="mt-2 text-[11px] text-slate-500">{data.strategy_recommendation.reason}</p>
              )}
            </section>
          )}
          {/* Virtual Trader Competition */}
          <section className="rounded-xl border border-slate-800 bg-[#111827] overflow-hidden">
            <div className="px-5 py-3.5 border-b border-slate-800 flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="text-sm font-semibold text-slate-100">
                  Virtual Trader Competition Leaderboard ($100,000 Identical Paper Capital)
                </h2>
                <p className="text-xs text-slate-400">
                  Replicated strategies compete against Buy-and-Hold BTC, Buy-and-Hold ETH, Cripto Brain Baseline, and Verified Forecasts under identical fees &amp; slippage. Promotion blocks small sample sizes.
                </p>
              </div>
              <span className="text-xs font-mono text-amber-300">Paper Simulation</span>
            </div>

            {competitionEntries.length === 0 ? (
              <div className="p-6 text-xs text-slate-400">
                No competition runs yet. Click <strong className="text-slate-200">Replicate Strategies</strong> and then{' '}
                <strong className="text-slate-200">Run Backtests &amp; Competition</strong> above.
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="bg-[#0E1522] text-slate-400 border-b border-slate-800">
                    <tr>
                      <th className="px-4 py-2.5 font-medium">Competitor</th>
                      <th className="px-3 py-2.5 font-medium">Split</th>
                      <th className="px-3 py-2.5 font-medium text-right">Virtual Balance</th>
                      <th className="px-3 py-2.5 font-medium text-right">Return</th>
                      <th className="px-3 py-2.5 font-medium text-right">Max DD</th>
                      <th className="px-3 py-2.5 font-medium text-right">Sharpe</th>
                      <th className="px-3 py-2.5 font-medium text-right">Trades</th>
                      <th className="px-4 py-2.5 font-medium">Promotion Gate</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/70">
                    {competitionEntries.map((entry) => (
                      <tr key={entry.entry_id} className="hover:bg-slate-800/30">
                        <td className="px-4 py-2.5">
                          <div className="font-medium text-slate-100">{entry.label}</div>
                          <div className="text-[11px] font-mono text-slate-500">
                            {entry.competitor_type} · {entry.dataset_snapshot_id}
                          </div>
                        </td>
                        <td className="px-3 py-2.5 font-mono text-slate-300">{entry.dataset_split}</td>
                        <td className="px-3 py-2.5 text-right font-mono tabular-nums text-slate-100">
                          {formatUsd(entry.virtual_balance_usd, 2)}
                        </td>
                        <td
                          className={`px-3 py-2.5 text-right font-mono tabular-nums font-medium ${
                            entry.return_pct >= 0 ? 'text-emerald-400' : 'text-rose-400'
                          }`}
                        >
                          {formatSignedPct(entry.return_pct, 2)}
                        </td>
                        <td className="px-3 py-2.5 text-right font-mono tabular-nums text-rose-300">
                          {entry.max_drawdown_pct.toFixed(2)}%
                        </td>
                        <td className="px-3 py-2.5 text-right font-mono tabular-nums text-slate-200">
                          {entry.sharpe_ratio.toFixed(2)}
                        </td>
                        <td className="px-3 py-2.5 text-right font-mono tabular-nums text-slate-300">
                          {entry.trade_count}
                        </td>
                        <td className="px-4 py-2.5 text-[11px]">
                          {entry.promotion_eligible ? (
                            <span className="font-mono text-emerald-400">ELIGIBLE FOR PAPER CANDIDATE</span>
                          ) : (
                            <span className="text-amber-300">
                              Blocked: {entry.promotion_blocker ?? 'Insufficient sample / drawdown'}
                            </span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          {/* Replicated Strategies */}
          <section className="rounded-xl border border-slate-800 bg-[#111827] overflow-hidden">
            <div className="px-5 py-3.5 border-b border-slate-800 flex items-center justify-between">
              <div>
                <h2 className="text-sm font-semibold text-slate-100">
                  Replicated Rules-Based Strategies (Synthesized from Trader DNA)
                </h2>
                <p className="text-xs text-slate-400">
                  Explicit entry, exit, invalidation, sizing, risk limits, and fee/slippage assumptions — never blind wallet mirroring.
                </p>
              </div>
              <span className="text-xs font-mono text-indigo-300">Historical Research</span>
            </div>
            {strategies.length === 0 ? (
              <div className="p-6 text-xs text-slate-400">
                No replicated strategies yet. Click <strong className="text-slate-200">Replicate Strategies</strong> after discovering qualified traders.
              </div>
            ) : (
              <div className="divide-y divide-slate-800/70">
                {strategies.map((strat) => {
                  const decay = formatDecaySeverity(strat.decay_status);
                  return (
                    <div key={strat.strategy_id} className="p-4 space-y-2.5">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div>
                          <div className="text-sm font-semibold text-slate-100">{strat.name}</div>
                          <div className="text-[11px] font-mono text-slate-400">
                            {strat.strategy_id} · {strat.archetype} · Asset: {strat.asset} · Fees {strat.fee_bps} bps · Slippage {strat.slippage_bps} bps
                          </div>
                        </div>
                        <div className="flex items-center gap-3 text-xs font-mono tabular-nums">
                          <span className="text-slate-300">
                            Confidence {(strat.confidence_weight * 100).toFixed(0)}%
                          </span>
                          <span className={decay.toneClass}>{decay.label}</span>
                        </div>
                      </div>
                      <p className="text-xs text-slate-400">{strat.description}</p>
                      <div className="grid grid-cols-1 md:grid-cols-2 gap-2 text-[11px] font-mono">
                        <div className="p-2.5 rounded-lg bg-[#0B111B] border border-slate-800 text-slate-300">
                          <span className="text-slate-500">Entry: </span>
                          {formatRuleSummary(strat.entry_rules)}
                        </div>
                        <div className="p-2.5 rounded-lg bg-[#0B111B] border border-slate-800 text-slate-300">
                          <span className="text-slate-500">Exit / Invalidation: </span>
                          {formatRuleSummary(strat.exit_rules)} · {formatRuleSummary(strat.invalidation_rules)}
                        </div>
                        <div className="p-2.5 rounded-lg bg-[#0B111B] border border-slate-800 text-slate-300">
                          <span className="text-slate-500">Sizing: </span>
                          {formatRuleSummary(strat.position_sizing)}
                        </div>
                        <div className="p-2.5 rounded-lg bg-[#0B111B] border border-slate-800 text-slate-300">
                          <span className="text-slate-500">Risk Limits: </span>
                          {formatRuleSummary(strat.risk_limits)}
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </section>

          {/* Out-of-Sample Backtest Matrix */}
          <section className="rounded-xl border border-slate-800 bg-[#111827] overflow-hidden">
            <div className="px-5 py-3.5 border-b border-slate-800 flex items-center justify-between">
              <div>
                <h2 className="text-sm font-semibold text-slate-100">
                  Causal Out-of-Sample Backtest Ledger (TRAIN / VALIDATION / TEST)
                </h2>
                <p className="text-xs text-slate-400">
                  Strict bar-by-bar evaluation on identical real OHLCV partitions with look-ahead and leakage verification.
                </p>
              </div>
              <span className="text-xs font-mono text-indigo-300">Historical Research</span>
            </div>

            {backtests.length === 0 ? (
              <div className="p-6 text-xs text-slate-400">No backtests recorded yet.</div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs font-mono tabular-nums">
                  <thead className="bg-[#0E1522] text-slate-400 border-b border-slate-800 font-sans">
                    <tr>
                      <th className="px-4 py-2.5 font-medium">Strategy / Asset</th>
                      <th className="px-3 py-2.5 font-medium">Split</th>
                      <th className="px-3 py-2.5 font-medium text-right">Return</th>
                      <th className="px-3 py-2.5 font-medium text-right">BTC B&amp;H</th>
                      <th className="px-3 py-2.5 font-medium text-right">Max DD</th>
                      <th className="px-3 py-2.5 font-medium text-right">PF</th>
                      <th className="px-3 py-2.5 font-medium text-right">Win Rate</th>
                      <th className="px-3 py-2.5 font-medium text-right">Trades</th>
                      <th className="px-3 py-2.5 font-medium text-right">Fees+Slip</th>
                      <th className="px-4 py-2.5 font-medium">Integrity</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/70">
                    {backtests.slice(0, 30).map((bt) => (
                      <tr key={bt.backtest_id} className="hover:bg-slate-800/30">
                        <td className="px-4 py-2.5 font-sans">
                          <div className="text-slate-100 font-medium">{bt.strategy_id}</div>
                          <div className="text-[11px] font-mono text-slate-500">
                            {bt.asset} · {bt.timeframe}
                          </div>
                        </td>
                        <td className="px-3 py-2.5 text-slate-300">{bt.dataset_split}</td>
                        <td
                          className={`px-3 py-2.5 text-right ${
                            bt.total_return_pct >= 0 ? 'text-emerald-400' : 'text-rose-400'
                          }`}
                        >
                          {formatSignedPct(bt.total_return_pct, 2)}
                        </td>
                        <td className="px-3 py-2.5 text-right text-slate-400">
                          {formatSignedPct(bt.btc_buy_hold_return_pct, 2)}
                        </td>
                        <td className="px-3 py-2.5 text-right text-rose-300">
                          {bt.max_drawdown_pct.toFixed(2)}%
                        </td>
                        <td className="px-3 py-2.5 text-right text-slate-200">
                          {bt.profit_factor.toFixed(2)}
                        </td>
                        <td className="px-3 py-2.5 text-right text-slate-200">
                          {(bt.win_rate * 100).toFixed(1)}%
                        </td>
                        <td className="px-3 py-2.5 text-right text-slate-300">{bt.trade_count}</td>
                        <td className="px-3 py-2.5 text-right text-slate-400">
                          {formatUsd(bt.fees_paid_usd + bt.slippage_cost_usd, 0)}
                        </td>
                        <td className="px-4 py-2.5 text-[11px]">
                          {bt.lookahead_checked && bt.leakage_checked ? (
                            <span className="text-emerald-400">CAUSAL OK</span>
                          ) : (
                            <span className="text-rose-400">UNVERIFIED</span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </div>
      ) : null}

      {/* TAB 3: OPPORTUNITY RADAR & 7-AGENT COUNCIL */}
      {subTab === 'radar' ? (
        <div className="space-y-4">
          {opportunities.length === 0 ? (
            <div className="rounded-xl border border-slate-800 bg-[#111827] p-6 text-xs text-slate-400 space-y-2">
              <div>No live Opportunity Radar setups evaluated yet.</div>
              <div>
                Click <strong className="text-slate-200">Scan Radar &amp; Council</strong> above to evaluate live BTC, ETH, and SOL anomalies through the 7-Agent Opportunity Council and Deterministic Risk Gate.
              </div>
            </div>
          ) : (
            opportunities.map((opp) => {
              const decision = formatCouncilDecision(opp.council_decision);
              const prov = formatProvenanceMode(opp.provenance);
              const expanded = expandedOppId === opp.opp_id;
              const isResolving = resolvingOppId === opp.opp_id;

              return (
                <article
                  key={opp.opp_id}
                  className="rounded-xl border border-slate-800 bg-[#111827] p-5 space-y-4"
                >
                  <div className="flex flex-col lg:flex-row lg:items-start justify-between gap-4">
                    <div className="space-y-1.5">
                      <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1 text-xs font-mono">
                        <span className="text-base font-semibold text-slate-50">{opp.asset}</span>
                        <span
                          className={
                            opp.direction === 'LONG' ? 'text-emerald-400 font-semibold' : 'text-rose-400 font-semibold'
                          }
                        >
                          {opp.direction}
                        </span>
                        <span className="text-slate-600">·</span>
                        <span className={decision.toneClass}>{decision.label}</span>
                        <span className="text-slate-600">·</span>
                        <span className={prov.toneClass}>{prov.label}</span>
                        <span className="text-slate-600">·</span>
                        <span className="text-slate-400">Split: {opp.dataset_split}</span>
                        <span className="text-slate-600">·</span>
                        <span className={opp.risk_gate_approved ? 'text-emerald-400' : 'text-rose-400'}>
                          Risk Gate: {opp.risk_gate_approved ? 'APPROVED' : 'DENIED'}
                        </span>
                      </div>

                      <div className="text-[11px] font-mono text-slate-400 flex flex-wrap gap-x-3 gap-y-1">
                        <span>ID: {opp.opp_id}</span>
                        {opp.linked_prediction_id ? <span>Prediction: {opp.linked_prediction_id}</span> : null}
                        {opp.risk_gate_audit_id ? <span>Audit: {opp.risk_gate_audit_id}</span> : null}
                        <span>Freshness: {opp.data_freshness_sec.toFixed(0)}s</span>
                        <span>Status: {opp.status}{opp.outcome_result ? ` (${opp.outcome_result})` : ''}</span>
                      </div>
                    </div>

                    <div className="flex flex-wrap items-center gap-4 text-xs font-mono tabular-nums shrink-0">
                      <div>
                        <div className="text-[11px] text-slate-500">Council Score</div>
                        <div className="text-base font-semibold text-slate-100">
                          {opp.council_score.toFixed(1)}/100
                        </div>
                      </div>
                      <div>
                        <div className="text-[11px] text-slate-500">Success Prob</div>
                        <div className="text-base font-semibold text-sky-300">
                          {(opp.estimated_success_prob * 100).toFixed(1)}%
                        </div>
                      </div>
                      <div>
                        <div className="text-[11px] text-slate-500">Expected R:R</div>
                        <div className="text-base font-semibold text-slate-100">
                          {opp.expected_rr.toFixed(2)}x
                        </div>
                      </div>
                    </div>
                  </div>

                  {/* Trade Levels Grid */}
                  <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 text-xs font-mono tabular-nums">
                    <div className="p-2.5 rounded-lg bg-[#0B111B] border border-slate-800">
                      <div className="text-slate-500 font-sans">Entry Zone</div>
                      <div className="text-slate-100 mt-0.5">
                        {formatPriceAdaptive(opp.entry_zone_low)} – {formatPriceAdaptive(opp.entry_zone_high)}
                      </div>
                    </div>
                    <div className="p-2.5 rounded-lg bg-[#0B111B] border border-slate-800">
                      <div className="text-slate-500 font-sans">Invalidation Level</div>
                      <div className="text-rose-300 mt-0.5">
                        {formatPriceAdaptive(opp.invalidation_level)}
                      </div>
                    </div>
                    <div className="p-2.5 rounded-lg bg-[#0B111B] border border-slate-800">
                      <div className="text-slate-500 font-sans">Exit Zones</div>
                      <div className="text-emerald-300 mt-0.5">
                        {opp.exit_zones
                          .map((z) => `${z.label} ${formatPriceAdaptive(z.price)} (${z.rr.toFixed(1)}R)`)
                          .join(' · ') || '—'}
                      </div>
                    </div>
                    <div className="p-2.5 rounded-lg bg-[#0B111B] border border-slate-800">
                      <div className="text-slate-500 font-sans">Probability Method</div>
                      <div className="text-slate-300 mt-0.5 truncate" title={opp.prob_method}>
                        {opp.prob_method} ({opp.confidence_level})
                      </div>
                    </div>
                  </div>

                  {/* Drivers, Counterarguments & Council Summary */}
                  <div className="grid grid-cols-1 lg:grid-cols-2 gap-3 text-xs">
                    <div className="p-3 rounded-lg bg-[#0B111B] border border-slate-800 space-y-1.5">
                      <div className="font-semibold text-slate-200">Signal Drivers &amp; Smart Money Evidence</div>
                      <ul className="list-disc pl-4 space-y-0.5 text-slate-300">
                        {opp.signal_drivers.map((d, i) => (
                          <li key={`drv-${i}`}>{d}</li>
                        ))}
                        {opp.trader_evidence.map((e, i) => (
                          <li key={`trd-${i}`} className="text-sky-300/90">{e}</li>
                        ))}
                      </ul>
                    </div>
                    <div className="p-3 rounded-lg bg-[#0B111B] border border-slate-800 space-y-1.5">
                      <div className="font-semibold text-amber-300">Counterarguments &amp; Council Disagreements</div>
                      <ul className="list-disc pl-4 space-y-0.5 text-slate-300">
                        {opp.counterarguments.map((c, i) => (
                          <li key={`cnt-${i}`}>{c}</li>
                        ))}
                        {opp.council_disagreements.map((d, i) => (
                          <li key={`dis-${i}`} className="text-amber-200/90">{d}</li>
                        ))}
                      </ul>
                    </div>
                  </div>

                  <p className="text-xs text-slate-400 leading-relaxed">{opp.council_explanation}</p>

                  {/* Action Footer */}
                  <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-slate-800/80">
                    <button
                      type="button"
                      onClick={() => setExpandedOppId(expanded ? null : opp.opp_id)}
                      className="text-xs font-medium text-sky-400 hover:text-sky-300 inline-flex items-center gap-1"
                    >
                      {expanded ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
                      {expanded
                        ? 'Hide 7-Agent Opportunity Council Votes'
                        : `Inspect 7-Agent Council Votes & Challenges (${opp.council_votes.length})`}
                    </button>

                    {opp.status === 'OPEN' ? (
                      <button
                        type="button"
                        disabled={!canResolve || busyAction !== null}
                        title={canResolve ? 'Confirm actual market outcome to update Learning Loop' : 'Requires OPERATOR or OWNER role'}
                        onClick={() => setResolvingOppId(isResolving ? null : opp.opp_id)}
                        className="px-3 py-1.5 text-xs font-medium text-slate-100 bg-slate-800 hover:bg-slate-700 disabled:opacity-50 disabled:cursor-not-allowed border border-slate-700 rounded-lg inline-flex items-center gap-1.5"
                      >
                        <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400" />
                        {isResolving ? 'Cancel Resolution' : 'Confirm Verified Outcome'}
                      </button>
                    ) : (
                      <span className="text-xs font-mono text-sky-400">
                        Verified Outcome: {opp.outcome_result} · {formatTimestampShort(opp.resolved_at)}
                      </span>
                    )}
                  </div>

                  {/* Operator Resolution Panel */}
                  {isResolving ? (
                    <div className="p-4 rounded-lg bg-[#0B111B] border border-slate-700 space-y-3 text-xs">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="font-semibold text-slate-100">
                          Operator Outcome Confirmation → Unified Predictions &amp; Learning Loop
                        </span>
                        {opp.dataset_split === 'TEST' ? (
                          <span className="font-mono text-amber-300">
                            TEST SPLIT: Quarantined from analyst weight tuning
                          </span>
                        ) : null}
                      </div>
                      <div className="grid grid-cols-1 sm:grid-cols-4 gap-3">
                        <label className="space-y-1 block">
                          <span className="text-slate-400">Outcome</span>
                          <select
                            value={resolveOutcome}
                            onChange={(e) => setResolveOutcome(e.target.value as 'YES' | 'NO' | 'VOID')}
                            className="w-full px-2.5 py-1.5 bg-[#111827] border border-slate-700 rounded-lg text-slate-100"
                          >
                            <option value="YES">YES (Setup Played Out)</option>
                            <option value="NO">NO (Invalidated / Failed)</option>
                            <option value="VOID">VOID (No Binary Score)</option>
                          </select>
                        </label>
                        <label className="space-y-1 block">
                          <span className="text-slate-400">Simulated PnL %</span>
                          <input
                            type="number"
                            step="0.1"
                            disabled={resolveOutcome === 'VOID'}
                            value={resolvePnlPct}
                            onChange={(e) => setResolvePnlPct(e.target.value)}
                            className="w-full px-2.5 py-1.5 bg-[#111827] border border-slate-700 rounded-lg text-slate-100 font-mono"
                          />
                        </label>
                        <label className="space-y-1 block">
                          <span className="text-slate-400">Entry Quality</span>
                          <select
                            value={resolveEntryQuality}
                            onChange={(e) =>
                              setResolveEntryQuality(e.target.value as 'STRONG' | 'REASONABLE' | 'POOR')
                            }
                            className="w-full px-2.5 py-1.5 bg-[#111827] border border-slate-700 rounded-lg text-slate-100"
                          >
                            <option value="STRONG">STRONG</option>
                            <option value="REASONABLE">REASONABLE</option>
                            <option value="POOR">POOR</option>
                          </select>
                        </label>
                        <label className="space-y-1 block">
                          <span className="text-slate-400">Exit Quality</span>
                          <select
                            value={resolveExitQuality}
                            onChange={(e) =>
                              setResolveExitQuality(
                                e.target.value as 'EFFECTIVE' | 'SUBOPTIMAL' | 'STOPPED_OUT'
                              )
                            }
                            className="w-full px-2.5 py-1.5 bg-[#111827] border border-slate-700 rounded-lg text-slate-100"
                          >
                            <option value="EFFECTIVE">EFFECTIVE</option>
                            <option value="SUBOPTIMAL">SUBOPTIMAL</option>
                            <option value="STOPPED_OUT">STOPPED_OUT</option>
                          </select>
                        </label>
                      </div>
                      <div className="flex flex-col sm:flex-row gap-2">
                        <input
                          type="text"
                          placeholder="Settlement evidence / operator notes..."
                          value={resolveNotes}
                          onChange={(e) => setResolveNotes(e.target.value)}
                          className="flex-1 px-3 py-1.5 bg-[#111827] border border-slate-700 rounded-lg text-slate-100"
                        />
                        <button
                          type="button"
                          disabled={busyAction !== null}
                          onClick={() => handleResolveSubmit(opp)}
                          className="px-4 py-1.5 font-semibold text-white bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 rounded-lg shrink-0"
                        >
                          {busyAction === `resolve-${opp.opp_id}` ? 'Confirming...' : 'Record Verified Outcome'}
                        </button>
                      </div>
                    </div>
                  ) : null}

                  {/* Expandable 7-Agent Council Table */}
                  {expanded ? (
                    <div className="overflow-x-auto border border-slate-800 rounded-lg">
                      <table className="w-full text-left text-xs">
                        <thead className="bg-[#0E1522] text-slate-400 border-b border-slate-800">
                          <tr>
                            <th className="px-3 py-2 font-medium">Council Agent</th>
                            <th className="px-3 py-2 font-medium">Stance</th>
                            <th className="px-3 py-2 font-medium text-right">Score</th>
                            <th className="px-3 py-2 font-medium text-right">Acc Weight</th>
                            <th className="px-3 py-2 font-medium">Rationale &amp; Cross-Agent Challenges</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-800/70">
                          {opp.council_votes.map((v) => (
                            <tr key={v.vote_id} className="bg-[#0B111B]/70">
                              <td className="px-3 py-2 font-mono text-slate-200 whitespace-nowrap">
                                {v.agent_role}
                              </td>
                              <td className="px-3 py-2 font-mono whitespace-nowrap">
                                <span
                                  className={
                                    v.stance === 'SUPPORT'
                                      ? 'text-emerald-400'
                                      : v.stance === 'OPPOSE'
                                      ? 'text-rose-400'
                                      : 'text-amber-300'
                                  }
                                >
                                  {v.stance}
                                </span>
                              </td>
                              <td className="px-3 py-2 text-right font-mono tabular-nums text-slate-100">
                                {v.score.toFixed(1)}
                              </td>
                              <td className="px-3 py-2 text-right font-mono tabular-nums text-slate-300">
                                {v.historical_accuracy_weight.toFixed(2)}x
                              </td>
                              <td className="px-3 py-2 text-slate-300 space-y-1">
                                <div>{v.rationale}</div>
                                {v.challenges.length > 0 ? (
                                  <div className="text-[11px] text-amber-300/90">
                                    {v.challenges
                                      .map((ch) => `Challenge → ${ch.target}: ${ch.challenge}`)
                                      .join(' | ')}
                                  </div>
                                ) : null}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  ) : null}
                </article>
              );
            })
          )}
        </div>
      ) : null}

      {/* TAB 4: STRATEGY DECAY & CONTINUOUS LEARNING */}
      {subTab === 'learning' ? (
        <div className="space-y-5">
          {/* Strategy Decay Alerts */}
          <section className="rounded-xl border border-slate-800 bg-[#111827] overflow-hidden">
            <div className="px-5 py-3.5 border-b border-slate-800 flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="text-sm font-semibold text-slate-100 flex items-center gap-2">
                  <ShieldAlert className="w-4 h-4 text-amber-400" />
                  Strategy Decay Alerts &amp; Automatic Confidence Reduction
                </h2>
                <p className="text-xs text-slate-400">
                  Flags declining win rate, rising drawdown, or falling profit factor across out-of-sample splits and lowers strategy confidence automatically without altering live trading locks.
                </p>
              </div>
              <span className="text-xs font-mono text-indigo-300">Historical Research</span>
            </div>

            {decayAlerts.length === 0 ? (
              <div className="p-5 text-xs text-slate-400">
                No active strategy decay alerts recorded. Run backtests or click <strong className="text-slate-200">Check Decay</strong>.
              </div>
            ) : (
              <div className="divide-y divide-slate-800/70">
                {decayAlerts.map((alert) => {
                  const sev = formatDecaySeverity(alert.severity);
                  return (
                    <div key={alert.alert_id} className="p-4 flex flex-col md:flex-row md:items-center justify-between gap-3 text-xs">
                      <div className="space-y-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className={`font-mono font-semibold ${sev.toneClass}`}>{sev.label}</span>
                          <span className="font-semibold text-slate-100">{alert.strategy_name}</span>
                          <span className="font-mono text-slate-500">({alert.strategy_id})</span>
                        </div>
                        <div className="text-slate-300">{alert.reason}</div>
                      </div>
                      <div className="font-mono tabular-nums text-right shrink-0 space-y-0.5">
                        <div className="text-slate-200">
                          Confidence {(alert.previous_confidence * 100).toFixed(0)}% →{' '}
                          <span className="text-amber-300">{(alert.updated_confidence * 100).toFixed(0)}%</span>
                        </div>
                        <div className="text-[11px] text-slate-500">
                          Decay Score {alert.decay_score.toFixed(1)} · {formatTimestampShort(alert.detected_at)}
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </section>

          {/* 7-Agent Historical Accuracy & Weights */}
          <section className="rounded-xl border border-slate-800 bg-[#111827] overflow-hidden">
            <div className="px-5 py-3.5 border-b border-slate-800 flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="text-sm font-semibold text-slate-100">
                  7-Agent Opportunity Council Calibration &amp; Accuracy Weights
                </h2>
                <p className="text-xs text-slate-400">
                  Updated only from TRAIN/VALIDATION verified outcomes; TEST-split outcomes are quarantined from analyst weight tuning.
                </p>
              </div>
              <div className="text-xs font-mono tabular-nums text-sky-400">
                Resolved: {data.learning_summary.resolved_count} · Quarantined TEST: {data.learning_summary.quarantined_test_count} · Mean Brier:{' '}
                {data.learning_summary.mean_brier_score !== null
                  ? data.learning_summary.mean_brier_score.toFixed(4)
                  : '—'}
              </div>
            </div>
            <div className="px-5 py-4 border-b border-slate-800 bg-[#0E1522]/70">
              <div className="flex flex-wrap items-start justify-between gap-3 mb-3">
                <div>
                  <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-300">Probability reliability</h3>
                  <p className="text-[11px] text-slate-500 mt-1">
                    VALIDATION live-paper outcomes only · {data.learning_summary.calibration_metrics.sample_count} walk-forward scored
                    {data.learning_summary.calibration_metrics.sample_count === 1 ? ' outcome' : ' outcomes'} ·{' '}
                    {data.learning_summary.calibration_method === 'regularized_platt'
                      ? 'calibration active'
                      : `needs ${data.learning_summary.calibration_min_samples} outcomes and both YES/NO results`}
                  </p>
                </div>
                <div className="flex flex-wrap gap-4 text-xs font-mono tabular-nums">
                  <span className="text-slate-400">Brier <b className="text-slate-100">{data.learning_summary.calibration_metrics.brier_score?.toFixed(4) ?? '—'}</b></span>
                  <span className="text-slate-400">Log loss <b className="text-slate-100">{data.learning_summary.calibration_metrics.log_loss?.toFixed(4) ?? '—'}</b></span>
                  <span className="text-slate-400">ECE <b className="text-slate-100">{data.learning_summary.calibration_metrics.ece?.toFixed(4) ?? '—'}</b></span>
                </div>
              </div>
              {data.learning_summary.calibration_metrics.reliability_bins.length > 0 && (
                <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-2">
                  {data.learning_summary.calibration_metrics.reliability_bins.map((bin) => (
                    <div key={`${bin.lower}-${bin.upper}`} className="rounded-md border border-slate-800 bg-[#111827] px-3 py-2 text-[11px]">
                      <div className="flex justify-between gap-2 text-slate-400">
                        <span>{Math.round(bin.lower * 100)}–{Math.round(bin.upper * 100)}% forecast</span>
                        <span>{bin.count} sample{bin.count === 1 ? '' : 's'}</span>
                      </div>
                      <div className="mt-1 text-slate-200">
                        Predicted {Math.round(bin.mean_probability * 100)}% · observed {Math.round(bin.observed_rate * 100)}%
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs font-mono tabular-nums">
                <thead className="bg-[#0E1522] text-slate-400 border-b border-slate-800 font-sans">
                  <tr>
                    <th className="px-4 py-2.5 font-medium">Council Role</th>
                    <th className="px-3 py-2.5 font-medium text-right">Resolved Samples</th>
                    <th className="px-3 py-2.5 font-medium text-right">Empirical Accuracy</th>
                    <th className="px-4 py-2.5 font-medium text-right">Active Weight Multiplier</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/70">
                  {data.learning_summary.analyst_scorecard.map((row) => (
                    <tr key={row.agent_role} className="hover:bg-slate-800/30">
                      <td className="px-4 py-2.5 text-slate-200">{row.agent_role}</td>
                      <td className="px-3 py-2.5 text-right text-slate-300">{row.sample_size}</td>
                      <td className="px-3 py-2.5 text-right text-slate-200">
                        {row.accuracy_pct !== null ? `${row.accuracy_pct.toFixed(1)}%` : 'Pending samples'}
                      </td>
                      <td className="px-4 py-2.5 text-right text-sky-300 font-semibold">
                        {row.current_weight.toFixed(3)}x
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          {/* Learning Evaluation Records */}
          <section className="rounded-xl border border-slate-800 bg-[#111827] overflow-hidden">
            <div className="px-5 py-3.5 border-b border-slate-800 flex items-center justify-between">
              <h2 className="text-sm font-semibold text-slate-100">
                Continuous Learning Post-Outcome Audit Log
              </h2>
              <span className="text-xs font-mono text-sky-400">Verified Outcomes</span>
            </div>
            {learningRecords.length === 0 ? (
              <div className="p-5 text-xs text-slate-400">
                No verified opportunity resolutions recorded yet. Confirm an open opportunity in the{' '}
                <strong className="text-slate-200">Opportunity Radar &amp; 7-Agent Council</strong> tab to feed the continuous learning loop.
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="bg-[#0E1522] text-slate-400 border-b border-slate-800">
                    <tr>
                      <th className="px-4 py-2.5 font-medium">Opportunity / Prediction</th>
                      <th className="px-3 py-2.5 font-medium">Split</th>
                      <th className="px-3 py-2.5 font-medium">Outcome</th>
                      <th className="px-3 py-2.5 font-medium text-right">Brier</th>
                      <th className="px-3 py-2.5 font-medium text-right">Sim PnL</th>
                      <th className="px-3 py-2.5 font-medium">Entry / Exit</th>
                      <th className="px-4 py-2.5 font-medium">Notes</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/70">
                    {learningRecords.map((rec) => (
                      <tr key={rec.record_id} className="hover:bg-slate-800/30">
                        <td className="px-4 py-2.5 font-mono text-slate-200">
                          <div>{rec.opp_id}</div>
                          <div className="text-[11px] text-slate-500">{rec.linked_prediction_id ?? '—'}</div>
                        </td>
                        <td className="px-3 py-2.5 font-mono">
                          <span className="text-slate-300">{rec.dataset_split}</span>
                          {rec.quarantined_from_tuning ? (
                            <div className="text-[10px] text-amber-300">QUARANTINED</div>
                          ) : null}
                        </td>
                        <td className="px-3 py-2.5 font-mono">
                          {rec.forecast_correct === null ? (
                            <span className="text-amber-300">VOID</span>
                          ) : rec.forecast_correct ? (
                            <span className="text-emerald-400">CORRECT</span>
                          ) : (
                            <span className="text-rose-400">INCORRECT</span>
                          )}
                        </td>
                        <td className="px-3 py-2.5 text-right font-mono tabular-nums text-slate-200">
                          {rec.brier_score !== null ? rec.brier_score.toFixed(4) : '—'}
                        </td>
                        <td
                          className={`px-3 py-2.5 text-right font-mono tabular-nums ${
                            (rec.simulated_trade_pnl_pct ?? 0) >= 0 ? 'text-emerald-400' : 'text-rose-400'
                          }`}
                        >
                          {formatSignedPct(rec.simulated_trade_pnl_pct, 2)}
                        </td>
                        <td className="px-3 py-2.5 font-mono text-[11px] text-slate-300">
                          {rec.entry_quality} / {rec.exit_quality}
                        </td>
                        <td className="px-4 py-2.5 text-slate-400 max-w-xs truncate" title={rec.notes}>
                          {rec.notes || '—'}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </div>
      ) : null}
    </div>
  );
}
