"""Smart Money Intelligence & Strategy Replication package for The Certainty Stack.

Strict architectural invariants:
- Read-only external data providers only (zero private keys, zero wallet control, zero order execution).
- Never fabricates trader histories, wallet transactions, or live fills.
- Preserves existing DuckDBStore, DeterministicRiskGate (live_trading_enabled=False),
  ProbabilityIntelligenceEngine, and strict TRAIN / VALIDATION / TEST isolation.
"""

from backend.smart_money.service import SmartMoneyIntelligenceService

__all__ = ["SmartMoneyIntelligenceService"]
