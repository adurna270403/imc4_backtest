from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

from datamodel import Listing, Observation, Order, OrderDepth, Trade, TradingState


@dataclass(frozen=True)
class DayId:
    round_num: int
    day_num: int


@dataclass(frozen=True)
class BacktestConfig:
    # Limit mặc định nếu không có trong limits.py
    default_limit: int = 50
    # Có match order với market trades (nếu có file trades_*.csv)
    match_market_trades: bool = True


@dataclass
class Fill:
    timestamp: int
    product: str
    price: int
    quantity: int  # + buy, - sell
    counterparty: str


@dataclass
class SnapshotRow:
    timestamp: int
    product: str
    mid: float
    position: int
    cash: float
    pnl: float  # mark-to-mid


@dataclass
class BacktestResult:
    day: DayId
    fills: List[Fill]
    snapshots: List[SnapshotRow]
    trader_logs: List[str]

    def final_pnl_by_product(self) -> Dict[str, float]:
        last_ts = self.snapshots[-1].timestamp if self.snapshots else None
        out: Dict[str, float] = {}
        if last_ts is None:
            return out
        for row in self.snapshots:
            if row.timestamp == last_ts:
                out[row.product] = row.pnl
        return out

    def total_pnl(self) -> float:
        return sum(self.final_pnl_by_product().values())


def _candidate_round_dirs(root: Path, round_num: int) -> List[Path]:
    # hỗ trợ cả round0 và round_0
    return [root / f"round{round_num}", root / f"round_{round_num}"]


def _find_file(data_root: Path, round_num: int, filename: str) -> Optional[Path]:
    for d in _candidate_round_dirs(data_root, round_num):
        p = d / filename
        if p.is_file():
            return p
    return None


def has_day_data(data_root: Path, round_num: int, day_num: int) -> bool:
    return (
        _find_file(data_root, round_num, f"prices_round_{round_num}_day_{day_num}.csv") is not None
    )


def discover_days(data_root: Path, round_num: int, day_range: Iterable[int] = range(-5, 100)) -> List[DayId]:
    return [DayId(round_num, d) for d in day_range if has_day_data(data_root, round_num, d)]


@dataclass
class _PriceRow:
    timestamp: int
    product: str
    bid_prices: List[int]
    bid_vols: List[int]
    ask_prices: List[int]
    ask_vols: List[int]
    mid: float


def _parse_price_line(line: str) -> _PriceRow:
    # day;timestamp;product;bid_price_1;bid_volume_1;...;mid_price;profit_and_loss
    c = line.split(";")
    ts = int(c[1])
    product = c[2]

    def take(indices: List[int]) -> List[int]:
        out: List[int] = []
        for i in indices:
            if i >= len(c) or c[i] == "":
                break
            out.append(int(float(c[i])))
        return out

    bid_prices = take([3, 5, 7])
    bid_vols = take([4, 6, 8])
    ask_prices = take([9, 11, 13])
    ask_vols = take([10, 12, 14])
    mid = float(c[15])
    return _PriceRow(ts, product, bid_prices, bid_vols, ask_prices, ask_vols, mid)


def read_prices(data_root: Path, day: DayId) -> Dict[int, Dict[str, _PriceRow]]:
    p = _find_file(data_root, day.round_num, f"prices_round_{day.round_num}_day_{day.day_num}.csv")
    if p is None:
        raise FileNotFoundError(f"Missing prices for round {day.round_num} day {day.day_num}")
    by_ts: Dict[int, Dict[str, _PriceRow]] = {}
    lines = p.read_text(encoding="utf-8").splitlines()
    for line in lines[1:]:
        row = _parse_price_line(line)
        by_ts.setdefault(row.timestamp, {})[row.product] = row
    return by_ts


def read_trades(data_root: Path, day: DayId) -> Dict[int, Dict[str, List[Trade]]]:
    p = _find_file(data_root, day.round_num, f"trades_round_{day.round_num}_day_{day.day_num}.csv")
    if p is None:
        return {}
    by_ts: Dict[int, Dict[str, List[Trade]]] = {}
    lines = p.read_text(encoding="utf-8").splitlines()
    for line in lines[1:]:
        c = line.split(";")
        ts = int(c[0])
        buyer = c[1]
        seller = c[2]
        product = c[3]
        price = int(float(c[5]))
        qty = int(c[6])
        by_ts.setdefault(ts, {}).setdefault(product, []).append(Trade(product, price, qty, buyer, seller, ts))
    return by_ts


def _limits() -> Dict[str, int]:
    # file optional
    try:
        from limits import LIMITS  # type: ignore

        return dict(LIMITS)
    except Exception:
        return {}


def _mk_depth(row: _PriceRow) -> OrderDepth:
    d = OrderDepth()
    for px, vol in zip(row.bid_prices, row.bid_vols):
        d.buy_orders[int(px)] = int(vol)
    for px, vol in zip(row.ask_prices, row.ask_vols):
        # engine expects sell volumes negative
        d.sell_orders[int(px)] = -int(vol)
    return d


def _enforce_limit(product: str, pos: int, orders: List[Order], cfg: BacktestConfig) -> List[Order]:
    lim = _limits().get(product, cfg.default_limit)
    buy_qty = sum(o.quantity for o in orders if o.quantity > 0)
    sell_qty = sum(-o.quantity for o in orders if o.quantity < 0)
    if pos + buy_qty > lim or pos - sell_qty < -lim:
        return []
    return orders


def _match_against_book(depth: OrderDepth, order: Order) -> List[Tuple[int, int]]:
    """
    Return list of (price, qty_filled) with qty_filled > 0 in order direction.
    Mutates depth to consume liquidity.
    """
    fills: List[Tuple[int, int]] = []
    if order.quantity == 0:
        return fills

    if order.quantity > 0:
        # buy hits asks <= limit price
        prices = sorted([p for p in depth.sell_orders.keys() if p <= order.price])
        for p in prices:
            avail = abs(depth.sell_orders[p])
            q = min(order.quantity, avail)
            if q <= 0:
                continue
            fills.append((p, q))
            order.quantity -= q
            depth.sell_orders[p] += q
            if depth.sell_orders[p] == 0:
                depth.sell_orders.pop(p)
            if order.quantity == 0:
                break
    else:
        # sell hits bids >= limit price
        prices = sorted([p for p in depth.buy_orders.keys() if p >= order.price], reverse=True)
        for p in prices:
            avail = depth.buy_orders[p]
            q = min(-order.quantity, avail)
            if q <= 0:
                continue
            fills.append((p, q))
            order.quantity += q
            depth.buy_orders[p] -= q
            if depth.buy_orders[p] == 0:
                depth.buy_orders.pop(p)
            if order.quantity == 0:
                break
    return fills


def _match_against_market_trades(
    order: Order, trades: List[Trade], mode_all: bool = True
) -> List[Tuple[int, int, str]]:
    """
    Simplified: match remaining order with market trades at same-or-better price.
    Returns list of (price, qty, counterparty). Does not mutate trades (tutorial-level).
    """
    out: List[Tuple[int, int, str]] = []
    if order.quantity == 0:
        return out
    if order.quantity > 0:
        for t in trades:
            if t.price > order.price:
                continue
            q = min(order.quantity, t.quantity if t.quantity > 0 else abs(t.quantity))
            if q <= 0:
                continue
            out.append((order.price if mode_all else t.price, q, t.seller or "MKT"))
            order.quantity -= q
            if order.quantity == 0:
                break
    else:
        for t in trades:
            if t.price < order.price:
                continue
            q = min(-order.quantity, t.quantity if t.quantity > 0 else abs(t.quantity))
            if q <= 0:
                continue
            out.append((order.price if mode_all else t.price, q, t.buyer or "MKT"))
            order.quantity += q
            if order.quantity == 0:
                break
    return out


def run_backtest(
    trader: object,
    *,
    data_root: Path,
    day: DayId,
    cfg: BacktestConfig = BacktestConfig(),
) -> BacktestResult:
    prices = read_prices(data_root, day)
    trades = read_trades(data_root, day) if cfg.match_market_trades else {}

    timestamps = sorted(prices.keys())
    products = sorted({p for ts in timestamps for p in prices[ts].keys()})

    trader_data = ""
    state = TradingState(
        traderData=trader_data,
        timestamp=0,
        listings={p: Listing(p, p, 1) for p in products},
        order_depths={},
        own_trades={},
        market_trades={},
        position={},
        observations=Observation({}, {}),
    )

    cash: Dict[str, float] = {p: 0.0 for p in products}
    fills: List[Fill] = []
    snapshots: List[SnapshotRow] = []
    logs: List[str] = []

    for ts in timestamps:
        state.timestamp = ts
        state.traderData = trader_data
        state.order_depths = {p: _mk_depth(prices[ts][p]) for p in prices[ts].keys()}
        state.own_trades = {}
        state.market_trades = trades.get(ts, {})

        # call strategy
        orders_by_product, conversions, trader_data = trader.run(state)  # type: ignore[attr-defined]
        _ = conversions  # conversions ignored in this minimal engine
        logs.append(trader_data if isinstance(trader_data, str) else "")

        for p in products:
            depth = state.order_depths.get(p)
            if depth is None:
                continue
            pos = state.position.get(p, 0)
            submitted = list(orders_by_product.get(p, []) or [])
            submitted = _enforce_limit(p, pos, submitted, cfg)

            # apply fills
            for o in submitted:
                # copy-like order for remaining matching
                order = Order(o.symbol, int(o.price), int(o.quantity))

                # book fills
                for px, q in _match_against_book(depth, order):
                    signed = q if o.quantity > 0 else -q
                    state.position[p] = state.position.get(p, 0) + signed
                    cash[p] -= px * signed
                    fills.append(Fill(ts, p, px, signed, "BOOK"))

                # market trade fills (optional)
                if cfg.match_market_trades and order.quantity != 0:
                    for px, q, cp in _match_against_market_trades(order, trades.get(ts, {}).get(p, [])):
                        signed = q if o.quantity > 0 else -q
                        state.position[p] = state.position.get(p, 0) + signed
                        cash[p] -= px * signed
                        fills.append(Fill(ts, p, px, signed, cp))

        # snapshot PnL mark-to-mid for each product at timestamp
        for p in products:
            row = prices[ts].get(p)
            if row is None:
                continue
            pos = state.position.get(p, 0)
            pnl = cash[p] + pos * row.mid
            snapshots.append(SnapshotRow(ts, p, row.mid, pos, cash[p], pnl))

    return BacktestResult(day=day, fills=fills, snapshots=snapshots, trader_logs=logs)

