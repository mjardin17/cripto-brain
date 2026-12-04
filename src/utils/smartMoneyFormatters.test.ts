import test from 'node:test';
import assert from 'node:assert/strict';
import {
  formatCompactUsd,
  formatCouncilDecision,
  formatDecaySeverity,
  formatMomentumLabel,
  formatProvenanceMode,
  formatProviderAccessStatus,
  formatQualityTier,
  formatSignedPct,
} from './smartMoneyFormatters';

test('formatQualityTier strictly distinguishes disqualified vs qualified traders', () => {
  assert.equal(formatQualityTier(90, false).label, 'Disqualified');
  assert.equal(formatQualityTier(82, true).label, 'High-Conviction Qualified');
  assert.equal(formatQualityTier(66, true).label, 'Qualified');
  assert.equal(formatQualityTier(54, true).label, 'Provisional');
});

test('formatProviderAccessStatus reports public vs restricted providers clearly', () => {
  assert.equal(formatProviderAccessStatus('AVAILABLE').label, 'Live Read-Only');
  assert.equal(formatProviderAccessStatus('SUBSCRIPTION_REQUIRED').label, 'Subscription Required');
  assert.equal(formatProviderAccessStatus('API_KEY_REQUIRED').label, 'API Key Required');
});

test('formatProvenanceMode separates live, historical, simulated, and verified modes', () => {
  assert.equal(formatProvenanceMode('LIVE').label, 'Live Observation');
  assert.equal(formatProvenanceMode('HISTORICAL').label, 'Historical Research');
  assert.equal(formatProvenanceMode('SIMULATED').label, 'Paper Simulation');
  assert.equal(formatProvenanceMode('VERIFIED').label, 'Verified Outcome');
});

test('formatCouncilDecision and formatDecaySeverity handle risk gate blocks and decay alerts', () => {
  assert.equal(formatCouncilDecision('BLOCKED_BY_RISK_GATE').label, 'Blocked by Risk Gate');
  assert.equal(formatCouncilDecision('HIGH_CONVICTION_RESEARCH').label, 'High-Conviction Research');
  assert.equal(formatDecaySeverity('DECAYING_CRITICAL').label, 'Critical Decay');
  assert.equal(formatDecaySeverity('WARNING').label, 'Decay Warning');
  assert.equal(formatDecaySeverity('HEALTHY').label, 'Healthy');
});

test('numeric and momentum formatters handle bounds and nulls cleanly', () => {
  assert.equal(formatSignedPct(4.256), '+4.26%');
  assert.equal(formatSignedPct(-1.5), '-1.50%');
  assert.equal(formatSignedPct(null), '—');
  assert.equal(formatCompactUsd(1_250_000), '$1.25M');
  assert.equal(formatCompactUsd(-42_500), '-$42.5K');
  assert.equal(formatCompactUsd(undefined), '—');
  assert.match(formatMomentumLabel(0.55), /Momentum/);
  assert.match(formatMomentumLabel(-0.4), /Mean-Reversion/);
});
