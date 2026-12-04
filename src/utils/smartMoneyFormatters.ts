/** Pure formatting and classification helpers for Smart Money Intelligence UI. */

export function formatQualityTier(score: number, qualified: boolean): {
  label: string;
  toneClass: string;
} {
  if (!qualified) {
    return { label: 'Disqualified', toneClass: 'text-rose-400' };
  }
  if (score >= 78) {
    return { label: 'High-Conviction Qualified', toneClass: 'text-emerald-400' };
  }
  if (score >= 62) {
    return { label: 'Qualified', toneClass: 'text-sky-400' };
  }
  return { label: 'Provisional', toneClass: 'text-amber-400' };
}

export function formatProviderAccessStatus(status: string): {
  label: string;
  toneClass: string;
} {
  switch (status.toUpperCase()) {
    case 'AVAILABLE':
      return { label: 'Live Read-Only', toneClass: 'text-emerald-400' };
    case 'SUBSCRIPTION_REQUIRED':
      return { label: 'Subscription Required', toneClass: 'text-amber-400' };
    case 'API_KEY_REQUIRED':
      return { label: 'API Key Required', toneClass: 'text-amber-300' };
    case 'DEGRADED':
      return { label: 'Degraded', toneClass: 'text-amber-400' };
    default:
      return { label: status, toneClass: 'text-rose-400' };
  }
}

export function formatProvenanceMode(provenance: string): {
  label: string;
  toneClass: string;
} {
  switch (provenance.toUpperCase()) {
    case 'LIVE':
      return { label: 'Live Observation', toneClass: 'text-emerald-400' };
    case 'VERIFIED':
      return { label: 'Verified Outcome', toneClass: 'text-sky-400' };
    case 'HISTORICAL':
      return { label: 'Historical Research', toneClass: 'text-indigo-300' };
    case 'SIMULATED':
    default:
      return { label: 'Paper Simulation', toneClass: 'text-amber-300' };
  }
}

export function formatCouncilDecision(decision: string): {
  label: string;
  toneClass: string;
} {
  switch (decision.toUpperCase()) {
    case 'HIGH_CONVICTION_RESEARCH':
      return { label: 'High-Conviction Research', toneClass: 'text-emerald-400' };
    case 'WATCHLIST_CONTESTED':
      return { label: 'Watchlist (Contested)', toneClass: 'text-amber-300' };
    case 'BLOCKED_BY_RISK_GATE':
      return { label: 'Blocked by Risk Gate', toneClass: 'text-rose-400' };
    case 'REJECTED_BY_RISK_ANALYST':
      return { label: 'Rejected by Risk Analyst', toneClass: 'text-rose-400' };
    default:
      return { label: 'Pass (Insufficient Edge)', toneClass: 'text-slate-400' };
  }
}

export function formatDecaySeverity(severity: string): {
  label: string;
  toneClass: string;
} {
  if (severity.toUpperCase().includes('CRITICAL')) {
    return { label: 'Critical Decay', toneClass: 'text-rose-400' };
  }
  if (severity.toUpperCase().includes('WARNING')) {
    return { label: 'Decay Warning', toneClass: 'text-amber-400' };
  }
  return { label: 'Healthy', toneClass: 'text-emerald-400' };
}

export function formatSignedPct(value: number | null | undefined, decimals = 2): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return '—';
  }
  const sign = value > 0 ? '+' : '';
  return `${sign}${value.toFixed(decimals)}%`;
}

export function formatCompactUsd(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return '—';
  }
  const abs = Math.abs(value);
  const sign = value < 0 ? '-' : '';
  if (abs >= 1_000_000_000) return `${sign}$${(abs / 1_000_000_000).toFixed(2)}B`;
  if (abs >= 1_000_000) return `${sign}$${(abs / 1_000_000).toFixed(2)}M`;
  if (abs >= 1_000) return `${sign}$${(abs / 1_000).toFixed(1)}K`;
  return `${sign}$${abs.toFixed(2)}`;
}

export function formatMomentumLabel(score: number): string {
  if (!Number.isFinite(score)) return 'Balanced Hybrid';
  if (score >= 0.35) return `Momentum / Breakout (${score > 0 ? '+' : ''}${score.toFixed(2)})`;
  if (score <= -0.25) return `Mean-Reversion / Liquidity (${score.toFixed(2)})`;
  return `Adaptive Hybrid (${score > 0 ? '+' : ''}${score.toFixed(2)})`;
}
