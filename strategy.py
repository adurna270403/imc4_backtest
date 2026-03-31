from __future__ import annotations

from typing import Dict, List, Tuple

from datamodel import Order, OrderDepth, TradingState


TRUE_LIMIT = 80  

EMERALDS_LIMIT = 80
TOMATOES_LIMIT = 20

EMERALDS_FAIR = 10_000
EMERALDS_TAKE_BUY_PX = 9_999
EMERALDS_TAKE_SELL_PX = 10_001
EMERALDS_MAKE_BID_PX = 9_999
EMERALDS_MAKE_ASK_PX = 10_001


def _sorted_asks(depth: OrderDepth) -> List[Tuple[int, int]]:
    out: List[Tuple[int, int]] = []
    for p, v in (depth.sell_orders or {}).items():
        out.append((int(p), abs(int(v))))
    out.sort(key=lambda x: x[0])
    return out


def _sorted_bids(depth: OrderDepth) -> List[Tuple[int, int]]:
    out: List[Tuple[int, int]] = []
    for p, v in (depth.buy_orders or {}).items():
        out.append((int(p), int(v)))
    out.sort(key=lambda x: x[0], reverse=True)
    return out


class Trader:
    def run(self, state: TradingState):

        result: Dict[str, List[Order]] = {}
        conversions = 0
        trader_data = state.traderData  

        for product, depth in state.order_depths.items():
            orders: List[Order] = []

            if product == "EMERALDS":
                current_pos = int(state.position.get("EMERALDS", 0))

                for price, vol in _sorted_asks(depth):
                    if price > EMERALDS_TAKE_BUY_PX:
                        break
                    if current_pos >= EMERALDS_LIMIT:
                        break
                    buy_cap = EMERALDS_LIMIT - current_pos
                    qty = min(vol, buy_cap)
                    if qty <= 0:
                        continue
                    orders.append(Order("EMERALDS", price, qty))
                    current_pos += qty  

                for price, vol in _sorted_bids(depth):
                    if price < EMERALDS_TAKE_SELL_PX:
                        break
                    if current_pos <= -EMERALDS_LIMIT:
                        break
                    sell_cap = EMERALDS_LIMIT + current_pos  
                    qty = min(vol, sell_cap)
                    if qty <= 0:
                        continue
                    orders.append(Order("EMERALDS", price, -qty))
                    current_pos -= qty  #


                remaining_buy_capacity = int(EMERALDS_LIMIT - current_pos)
                remaining_sell_capacity = int(EMERALDS_LIMIT + current_pos)

                if remaining_buy_capacity > 0 or remaining_sell_capacity > 0:
                    if depth.buy_orders:
                        best_bid = max(depth.buy_orders.keys())
                    else:
                        best_bid = 9996

                    if depth.sell_orders:
                        best_ask = min(depth.sell_orders.keys())
                    else:
                        best_ask = 10004

                    bid_quote = min(int(best_bid) + 1, 9999)
                    ask_quote = max(int(best_ask) - 1, 10001)

                    if remaining_buy_capacity > 0:
                        orders.append(Order("EMERALDS", int(bid_quote), int(remaining_buy_capacity)))
                    if remaining_sell_capacity > 0:
                        orders.append(Order("EMERALDS", int(ask_quote), -int(remaining_sell_capacity)))


            elif product == "TOMATOES":
                # Increase operational limit to 40 (local override; EMERALDS untouched).
                TOMATOES_LIMIT_V4 = 40

                # Safely extract best bid/ask; skip if book empty.
                if not depth.buy_orders or not depth.sell_orders:
                    result[product] = orders
                    continue

                best_bid = max(depth.buy_orders.keys())
                best_ask = min(depth.sell_orders.keys())
                wall_mid = (best_bid + best_ask) / 2.0

                current_pos = int(state.position.get("TOMATOES", 0))

                skew = current_pos * 0.05
                adj_mid = wall_mid - skew

                # TAKE buys: asks <= adj_mid - 1 up to +limit
                for price, vol in _sorted_asks(depth):
                    if price > adj_mid - 1:
                        break
                    if current_pos >= TOMATOES_LIMIT_V4:
                        break
                    buy_cap = TOMATOES_LIMIT_V4 - current_pos
                    qty = min(vol, buy_cap)
                    if qty <= 0:
                        continue
                    orders.append(Order("TOMATOES", int(price), int(qty)))
                    current_pos += qty 

                # TAKE sells: bids >= adj_mid + 1 down to -limit
                for price, vol in _sorted_bids(depth):
                    if price < adj_mid + 1:
                        break
                    if current_pos <= -TOMATOES_LIMIT_V4:
                        break
                    sell_cap = TOMATOES_LIMIT_V4 + current_pos
                    qty = min(vol, sell_cap)
                    if qty <= 0:
                        continue
                    orders.append(Order("TOMATOES", int(price), -int(qty)))
                    current_pos -= qty  

                fair_int = int(round(adj_mid))
                bid_quote = min(int(best_bid) + 1, fair_int - 1)
                ask_quote = max(int(best_ask) - 1, fair_int + 1)

                bid_size = TOMATOES_LIMIT_V4 - current_pos
                ask_size = TOMATOES_LIMIT_V4 + current_pos

                if bid_size > 0:
                    orders.append(Order("TOMATOES", int(bid_quote), int(bid_size)))
                if ask_size > 0:
                    orders.append(Order("TOMATOES", int(ask_quote), -int(ask_size)))

            else:
                pass

            result[product] = orders

        return result, conversions, trader_data

