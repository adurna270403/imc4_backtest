from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional

from backtest_core import BacktestResult, SnapshotRow


def final_pnl_by_product(result: BacktestResult) -> Dict[str, float]:
    return result.final_pnl_by_product()


def total_pnl(result: BacktestResult) -> float:
    return result.total_pnl()


def snapshots_by_product(result: BacktestResult, product: str) -> List[SnapshotRow]:
    return [r for r in result.snapshots if r.product == product]


def pnl_timeseries(result: BacktestResult, product: str) -> List[tuple[int, float]]:
    return [(r.timestamp, r.pnl) for r in result.snapshots if r.product == product]

