# Strategy dev guide (IMC4 minimal project)

File bạn sẽ sửa chủ yếu: **`strategy.py`**.

## Luồng chạy backtest

- Notebook gọi `run_backtest(...)` trong `backtest_core.py`
- `run_backtest` sẽ:
  - Đọc CSV `data/round{N}/prices_round_{N}_day_{d}.csv`
  - Dựng `TradingState` (theo `datamodel.py`)
  - Mỗi `timestamp`:
    - Fill `state.order_depths` (sổ lệnh top 3 mức)
    - Set `state.position` (vị thế hiện tại)
    - Gọi `strategy.Trader().run(state)`
    - Khớp lệnh (match với orderbook, và *có thể* match với market trades nếu có file trades)
    - Tính **PnL mark-to-mid** = `cash + position * mid`

## Bạn phải code gì trong `strategy.py`

### 1) Class bắt buộc: `Trader`

Phải có đúng method:

- **`Trader.run(self, state: TradingState)`**

### 2) `run()` phải return gì

Trả về **3-tuple**:

1. **`result`**: `dict[str, list[Order]]`
   - Key là `product` (ví dụ `"KELP"`)
   - Value là list các lệnh bạn muốn gửi tại timestamp đó
2. **`conversions`**: `int`
   - Minimal engine hiện **bỏ qua conversions**, cứ return `0`
3. **`traderData`**: `str`
   - Chuỗi để bạn lưu state giữa các timestamp (ví dụ history giá, tham số, cache…)
   - Nên encode JSON để dễ debug

Ví dụ khung tối thiểu:

```python
from datamodel import Order, TradingState

class Trader:
    def run(self, state: TradingState):
        result = {}
        for product, depth in state.order_depths.items():
            result[product] = []  # list[Order]
        return result, 0, state.traderData
```

## Matching “hàm gì với hàm gì”

Trong minimal engine:

- **Bạn tạo**: `Order(product, price, quantity)`
- **Engine khớp**:
  - Nếu `quantity > 0` (BUY): khớp với ask tốt nhất trong `OrderDepth.sell_orders` miễn `ask_price <= price`
  - Nếu `quantity < 0` (SELL): khớp với bid tốt nhất trong `OrderDepth.buy_orders` miễn `bid_price >= price`

Vì vậy, code strategy thường cần:

- Đọc best bid/ask từ `state.order_depths[product]`
- Tính giá bạn muốn đặt (thường đặt đúng `best_ask` để mua / `best_bid` để bán nếu muốn chắc fill)
- Tính size theo limit và liquidity

## Limit vị thế (position limits)

- Limits nằm trong `limits.py` (dict `LIMITS`)
- Engine sẽ **drop toàn bộ orders của product** nếu batch lệnh của bạn vượt limit.

Gợi ý pattern:

- `pos = state.position.get(product, 0)`
- `lim = LIMITS.get(product, 50)`
- Room:
  - `max_buy = lim - pos`
  - `max_sell = lim + pos`

## Cách lưu data cho SMA/EMA/… (indicator)

### 1) Lưu history trong `traderData` (JSON)

Bạn sẽ:

- `hist = json.loads(state.traderData)` (nếu rỗng thì `{}`)
- Append mid vào list `hist["mid_hist"][product]`
- Cắt bớt cho gọn: chỉ giữ N điểm gần nhất
- `traderData = json.dumps(hist)`

Trong `strategy.py` hiện có helper kiểu:
- `_load_hist(...)` / `_dump_hist(...)`

### 2) Mid price lấy từ đâu?

`OrderDepth` chứa:
- `buy_orders: dict[price -> volume]` (volume dương)
- `sell_orders: dict[price -> volume]` (volume âm)

Best bid/ask:
- `best_bid = max(depth.buy_orders)`
- `best_ask = min(depth.sell_orders)`

Mid:
\[
mid = \frac{best\_bid + best\_ask}{2}
\]

## Công thức indicator (khuyến nghị: ghi trong code comment ngắn, hoặc giữ trong MD như dưới)

### SMA (Simple Moving Average)

Với window \(n\), chuỗi giá \(x_t\):
\[
SMA_t = \frac{1}{n}\sum_{i=0}^{n-1} x_{t-i}
\]

Python:
- `sma = sum(series[-n:]) / n`

### EMA (Exponential Moving Average)

Hệ số:
\[
\alpha = \frac{2}{n + 1}
\]

EMA cập nhật online:
\[
EMA_t = \alpha x_t + (1-\alpha) EMA_{t-1}
\]

Implementation gợi ý:
- Lưu `ema_prev` trong `traderData` (per product)
- Mỗi tick cập nhật 1 lần, không cần giữ toàn bộ series

### Std / Volatility (độ lệch chuẩn)

Với SMA/mean \(\mu\):
\[
\sigma = \sqrt{\frac{1}{n}\sum_{i=0}^{n-1}(x_{t-i}-\mu)^2}
\]

Trong code: có thể dùng `statistics.pstdev(series[-n:])`.

### Z-score (dùng cho mean reversion)
\[
z = \frac{x_t - \mu}{\sigma}
\]

Rule mẫu:
- `z <= -z_entry` → buy
- `z >= z_entry` → sell

## Nên ghi công thức trong strategy luôn không?

- **Không bắt buộc**.
- Best practice:
  - **MD**: ghi công thức/giải thích (để bạn học + review dễ)
  - **Code**: chỉ cần comment ngắn “EMA update: ema = a*x + (1-a)*ema_prev”

## Checklist khi dev strategy

- **Đảm bảo `run()` luôn return** `(result, 0, traderData_str)`
- **Không vượt limit** (hoặc engine sẽ drop lệnh)
- **Xử lý case thiếu bid/ask** (order book rỗng 1 phía)
- **Giữ history ngắn** (traderData không phình)
- **Deterministic** khi backtest (tránh `random` nếu chưa seed)

