"""Crowd acceleration, creator still holding.

A deterministic paper-trading bot for the agent-fun/replay/v2 harness
(hello, then batch messages carrying events/marks/fills/account, one reply
of orders per batch, echoing the batch seq and slot context).

The idea, in one line: on a young pump.fun curve, a widening crowd is a
better tell than a rising price alone.  We only buy when the number of
*distinct* buyers is accelerating (more fresh wallets in the newest
window than in the one before it), buy flow dominates sell flow, no
single wallet accounts for the move, and the creator has not sold a
single token.  Positions are small, at most five open (the harness cap),
and every exit is mechanical: take-profit, stop-loss, a trailing stop
once a trade has worked, a time stop, a dead-momentum stop, or an
immediate exit if the creator sells while we hold.

No clock, no environment, no randomness: the same batches always produce
the same orders.
"""

import os
import sys
from collections import deque

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bot  # noqa: E402

SOL = 1_000_000_000

# --- entry shape -----------------------------------------------------------
MIN_AGE_SLOTS = 25          # let the first sniper scramble settle
MAX_AGE_SLOTS = 3_000       # young curves only (~20 minutes)
MIN_REAL_RESERVE = 2 * SOL  # enough real SOL in the curve to exit into
MAX_REAL_RESERVE = 62 * SOL  # stay clear of curve completion (~85 SOL)
NEW_WINDOW = 40             # slots: the "now" crowd
OLD_WINDOW = 120            # slots: the crowd before it
MIN_FRESH_BUYERS = 6        # distinct buyers inside NEW_WINDOW
MIN_ACCELERATION = 1.5      # fresh buyers vs the older window's rate
MIN_BUY_SELL_RATIO = 2.2    # SOL bought / SOL sold over OLD_WINDOW
MAX_WALLET_SHARE = 0.38     # one wallet may not be the whole move
MIN_PRICE_RISE = 0.04       # curve price up at least this over OLD_WINDOW
MAX_PRICE_RISE = 1.10       # ...but not already vertical
MIN_TRADES = 14

# --- sizing ----------------------------------------------------------------
BASE_SIZE = 45_000_000      # 0.045 SOL
MAX_SIZE = 80_000_000       # 0.08 SOL, however strong the signal
MIN_SIZE = 15_000_000       # 0.015 SOL; below this fees eat the trade
# (and the 0.01 SOL round-trip guardrail would be at risk)

# --- exits -----------------------------------------------------------------
TAKE_PROFIT = 0.38          # +38% estimated net of curve fees: bank it
STOP_LOSS = -0.12           # -12%: the crowd thesis was wrong
TRAIL_ARM = 0.16            # trailing stop arms once up 16%
TRAIL_GIVEBACK = 0.10       # exit if we hand back 10 points from the peak
TIME_STOP_SLOTS = 1_000     # ~7 minutes is long enough for this signal
DEAD_SLOTS = 220            # held this long with no fresh crowd: leave
BUY_SLIPPAGE_BPS = 800
SELL_SLIPPAGE_BPS = 1_200


class Coin:
    """Everything we remember about one mint, built from its events."""

    __slots__ = (
        "creator", "created_slot", "creator_sold", "complete",
        "trades", "prices", "bought_before",
    )

    def __init__(self):
        self.creator = None
        self.created_slot = None
        self.creator_sold = False
        self.complete = False
        self.trades = deque()   # (slot, user, is_buy, sol_lamports)
        self.prices = deque()   # (slot, virtual_quote / virtual_token)
        self.bought_before = False


class CrowdBot:
    def __init__(self):
        self.coins = {}
        self.first_slot = None
        self.distinct_bought = set()
        self.held_since = {}    # mint -> slot we first saw the position
        self.peak_pnl = {}      # mint -> best estimated pnl ratio seen
        self.batches = 0

    # -- bookkeeping --------------------------------------------------------
    def coin(self, mint):
        c = self.coins.get(mint)
        if c is None:
            c = self.coins[mint] = Coin()
        return c

    def ingest(self, batch):
        slot = batch["slot"]
        if self.first_slot is None:
            self.first_slot = slot
        for e in batch["events"]:
            kind = e["event"]
            c = self.coin(e["mint"])
            if kind == "CreateEvent":
                c.creator = e.get("creator") or e.get("user")
                c.created_slot = e["slot"]
            elif kind == "CompleteEvent":
                c.complete = True
            elif kind == "TradeEvent":
                if c.creator is None:
                    c.creator = e.get("creator")
                if not e["is_buy"] and e["user"] == c.creator:
                    c.creator_sold = True
                c.trades.append(
                    (e["slot"], e["user"], bool(e["is_buy"]), int(e["sol_amount"]))
                )
                vt = int(e["virtual_token_reserves"])
                vq = int(e["virtual_quote_reserves"])
                if vt > 0:
                    c.prices.append((e["slot"], vq / vt))
                # keep a little over two old-windows of history
                cutoff = slot - 2 * OLD_WINDOW - 60
                while c.trades and c.trades[0][0] < cutoff:
                    c.trades.popleft()
                while c.prices and c.prices[0][0] < cutoff:
                    c.prices.popleft()

    # -- signal -------------------------------------------------------------
    def crowd(self, c, slot):
        """Distinct-buyer acceleration and flow balance for one coin."""
        fresh, older = set(), set()
        buy_sol = sell_sol = fresh_sell_sol = 0
        per_wallet = {}
        for t_slot, user, is_buy, sol in c.trades:
            age = slot - t_slot
            if age > OLD_WINDOW:
                continue
            if is_buy:
                buy_sol += sol
                per_wallet[user] = per_wallet.get(user, 0) + sol
                if age <= NEW_WINDOW:
                    fresh.add(user)
                else:
                    older.add(user)
            else:
                sell_sol += sol
                if age <= NEW_WINDOW:
                    fresh_sell_sol += sol
        # rate-normalise: fresh window is shorter than the older stretch
        older_rate = len(older) * NEW_WINDOW / max(1, OLD_WINDOW - NEW_WINDOW)
        acceleration = len(fresh) / older_rate if older_rate > 0 else 9.9
        biggest = max(per_wallet.values()) if per_wallet else 0
        share = biggest / buy_sol if buy_sol else 1.0
        ratio = buy_sol / sell_sol if sell_sol else 9.9
        # a fresh dump into the crowd vetoes entry even if the older
        # window still looks buy-heavy: someone is exiting into strength
        dump = fresh_sell_sol / buy_sol if buy_sol else 0.0
        return len(fresh), acceleration, ratio, share, dump

    def price_rise(self, c, slot):
        if not c.prices:
            return 0.0
        now = c.prices[-1][1]
        then = None
        for p_slot, price in c.prices:
            if slot - p_slot <= OLD_WINDOW:
                then = price
                break
        if not then:
            return 0.0
        return now / then - 1.0

    def looseness(self, slot):
        """0 normally; grows late if we still owe the 20-coin guardrail."""
        elapsed = slot - (self.first_slot or slot)
        owed = 20 - len(self.distinct_bought)
        if owed <= 0:
            return 0
        if elapsed > 34_000:
            return 2
        if elapsed > 20_000:
            return 1
        return 0

    def entry_score(self, state, mint, c, slot):
        """A positive score means buy; bigger is a stronger crowd."""
        curve = state.curves.get(mint)
        if curve is None or curve.complete or c.complete:
            return 0.0
        if c.creator_sold or c.bought_before:
            return 0.0
        if c.created_slot is None:
            return 0.0
        age = slot - c.created_slot
        if not (MIN_AGE_SLOTS <= age <= MAX_AGE_SLOTS):
            return 0.0
        if not (MIN_REAL_RESERVE <= curve.real_quote_reserves <= MAX_REAL_RESERVE):
            return 0.0
        if curve.trades < MIN_TRADES:
            return 0.0

        loose = self.looseness(slot)
        fresh, accel, ratio, share, dump = self.crowd(c, slot)
        rise = self.price_rise(c, slot)
        if dump > 0.30 + 0.15 * loose:
            return 0.0
        if fresh < MIN_FRESH_BUYERS - 2 * loose:
            return 0.0
        if accel < MIN_ACCELERATION - 0.35 * loose:
            return 0.0
        if ratio < MIN_BUY_SELL_RATIO - 0.6 * loose:
            return 0.0
        if share > MAX_WALLET_SHARE + 0.12 * loose:
            return 0.0
        if not (MIN_PRICE_RISE <= rise <= MAX_PRICE_RISE + 0.5 * loose):
            return 0.0
        return fresh * accel * min(ratio, 5.0) * (1.0 - share)

    # -- exits --------------------------------------------------------------
    def estimated_pnl(self, state, mint, holding):
        """Sell proceeds on the virtual curve, net of ~1.25% curve fees,
        against recorded cost.  An estimate, but a consistent one."""
        curve = state.curves.get(mint)
        if curve is None or holding.cost_lamports <= 0:
            return 0.0
        vt = curve.virtual_token_reserves
        vq = curve.virtual_quote_reserves
        tokens = holding.token_amount
        if vt <= 0 or vq <= 0 or tokens <= 0:
            return 0.0
        gross = vq * tokens / (vt + tokens)
        net = gross * 0.9875
        return net / holding.cost_lamports - 1.0

    def exit_orders(self, state, slot, pending_mints):
        orders = []
        for mint in sorted(state.positions):
            holding = state.positions[mint]
            self.held_since.setdefault(mint, slot)
            pnl = self.estimated_pnl(state, mint, holding)
            peak = max(self.peak_pnl.get(mint, pnl), pnl)
            self.peak_pnl[mint] = peak
            if mint in pending_mints:
                continue
            c = self.coins.get(mint)
            held = slot - self.held_since[mint]
            fresh = self.crowd(c, slot)[0] if c else 0
            reason = (
                (c is not None and c.creator_sold)
                or pnl >= TAKE_PROFIT
                or pnl <= STOP_LOSS
                or (peak >= TRAIL_ARM and pnl <= peak - TRAIL_GIVEBACK)
                or held >= TIME_STOP_SLOTS
                or (held >= DEAD_SLOTS and fresh <= 1 and pnl < 0.05)
            )
            if reason:
                orders.append({
                    "side": "sell",
                    "mint": mint,
                    "token_amount": holding.token_amount,
                    "max_slippage_bps": SELL_SLIPPAGE_BPS,
                })
        # forget mints we no longer hold
        for mint in list(self.held_since):
            if mint not in state.positions:
                del self.held_since[mint]
                self.peak_pnl.pop(mint, None)
        return orders

    # -- main callback --------------------------------------------------------
    def prune(self, state, slot):
        """Forget coins too old to buy and not held: a 6-hour replay sees
        far more mints than we ever need to remember."""
        keep = set(state.positions)
        keep.update(p.order["mint"] for p in state.pending.values())
        for mint in list(self.coins):
            c = self.coins[mint]
            if mint in keep or c.bought_before:
                continue
            if c.created_slot is not None and slot - c.created_slot > MAX_AGE_SLOTS:
                del self.coins[mint]

    def on_batch(self, state, batch):
        slot = batch["slot"]
        self.ingest(batch)
        self.batches += 1
        if self.batches % 500 == 0:
            self.prune(state, slot)
        pending_mints = {p.order["mint"] for p in state.pending.values()}

        orders = self.exit_orders(state, slot, pending_mints)
        # sells in this same reply do not free a position slot until they
        # fill, so count committed positions as they stand
        room = state.hello["caps"]["max_open_positions"] - state.committed_position_count()
        if room <= 0:
            return orders

        scored = []
        for mint, c in self.coins.items():
            if mint in state.positions or mint in pending_mints:
                continue
            score = self.entry_score(state, mint, c, slot)
            if score > 0:
                scored.append((score, mint))
        # strongest crowd first; mint as tie-break keeps it deterministic
        scored.sort(key=lambda item: (-item[0], item[1]))

        free_cash = state.free_cash_lamports()
        for score, mint in scored:
            if room <= 0 or len(orders) >= state.hello["caps"]["max_orders_per_batch"]:
                break
            size = int(BASE_SIZE * min(1.8, 0.7 + score / 60.0))
            size = max(MIN_SIZE, min(MAX_SIZE, size))
            cap = state.max_buy_lamports(mint)
            size = min(size, cap * 95 // 100)
            if size < MIN_SIZE or size + state.tx_fee_lamports() > free_cash:
                continue
            orders.append({
                "side": "buy",
                "mint": mint,
                "quote_lamports": size,
                "max_slippage_bps": BUY_SLIPPAGE_BPS,
            })
            self.coins[mint].bought_before = True
            self.distinct_bought.add(mint)
            free_cash -= size + state.tx_fee_lamports()
            room -= 1
        return orders


def main():
    bot = CrowdBot()
    makefun_bot.run(bot.on_batch)


if __name__ == "__main__":
    main()
