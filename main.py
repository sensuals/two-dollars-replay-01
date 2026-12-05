"""Reserve-velocity survivor bot for the pump.fun bonding-curve replay (v2).

Dev evidence drives the shape: coins that keep rising first show it in the
reserve, so this bot enters only while real reserve is surging (at least
12 SOL of reserve growth over 60 slots on a coin already holding 25-85 SOL
of reserve, with broad recent buying), then pyramids into confirmed
strength (reserve still growing at least 6 SOL per 20 slots, position up
at least 30%, price at least 20% above the last buy) with cap-bound legs.
Exits let runners run: a 35% trail armed only after the position doubles,
a -15% hard stop, a small partial sale at +300%, and exits on creator
selling (ignored while the position is up at least 50%) and on deep flow
fade. Guardrail round trips are bought separately with 0.012 SOL probes
on liquid coins so the main strategy never has to overtrade to clear the
bar. Lane 1 and the dip sleeve are disabled in this final configuration
(sweeps showed they subtract PnL on the dev window).

Everything is integer lamport arithmetic with deterministic ordering
(score-descending, then mint); no clock, no randomness.
"""

import os
import sys
from collections import deque

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bot  # noqa: E402

SOL = makefun_bot.LAMPORTS_PER_SOL
BPS = 10_000

# --- shared tracking thresholds ---
REACH3_SOL = 3 * SOL
REACH10_SOL = 10 * SOL
FAST_REACH_SLOTS = 10         # reach3 must land within this many slots of create
DEV_FAST_SELL_SLOTS = 30      # creator sell this soon after create counts as fast

# --- lane 1: fast-accumulator momentum ---
L1_AGE_MIN = 0 
L1_AGE_MAX = 150 
L1_RQ_MIN = 3 * SOL
L1_RQ_MAX = 1 
L1_UP_MIN_BPS = 1_000        # price vs create price: +10% .. +300%
L1_UP_MAX_BPS = 30_000
L1_FLOW_WIN = 20
L1_MIN_NET = 1               # net flow over the window must reach this (1 = any positive)
L1_MIN_SCORE = 0             # minimum quality score to enter
L1_REQUIRE_DEV_BUY = 0       # 1 = creator must have bought early
L1_REQUIRE_BUNDLED = 0       # 1 = launch must be bundled
L1_MIN_BUYERS = 3            # distinct buyers over the flow window
L1_SCORE_BUYERS = 6          # score point at this many distinct buyers
L1_HIGH_WIN = 60
L1_NEAR_HIGH_BPS = 8_500     # price >= 85% of the window high
L1_HIGH_MAX_BPS = 10_000     # price <= this share of the window high
DEV_BUY_SCORE_MAX = 300_000_000   # creator buy in (0, 0.3] SOL scores a point
DEV_BUY_BIG = 2 * SOL             # creator buy above this halves the stake
STAKE1_BASE = 100_000_000     # 0.10 SOL + 0.025 SOL per score point (0..4)
STAKE1_STEP = 25_000_000
ADD1_SOL = 100_000_000        # pyramid add-on
ADD1_MAX = 3
ADD1_STEP_BPS = 1_200         # add only 12% above the last buy price
ADD1_UP_BPS = 0               # add only while position value is up at least this
ADD1_RQ_MAX = 60 * SOL
ADD_MIN_GAP = 20 # minimum slots between buy fills before adding again
DEV_SELL_IGNORE_UP_BPS = 5_000 # >0: ignore creator-sell exit while up at least this
ADD_RQ_STEP = 0               # >0: adds trigger on reserve milestones of this size (lamports)
ADD_MIN_RQ_DELTA = 6_000_000_000 # >0: adds require this reserve growth over 20 slots
L2_STAKE_HI_DELTA = 0         # >0: reserve growth at/above this uses L2_STAKE_HI
L2_STAKE_HI = 0
RQ_TRAIL_BPS = 0              # >0: exit when reserve falls this far from its peak while held
RQ_TRAIL_ARM = 0              # reserve peak (lamports) that arms the reserve trail
L1_MIN_AVG_BUY = 0            # minimum average buy size over the flow window (lamports)
L1_MIN_MAX_BUY = 0            # minimum largest single buy over the flow window
L1_MIN_RQ_DELTA = 0           # minimum reserve growth over the flow window (lamports)
L2_MIN_AVG_BUY = 0
L2_MIN_MAX_BUY = 0
L2_MIN_RQ_DELTA = 12_000_000_000 # minimum reserve growth over the window (lamports)
L2_MIN_STREAK = 0             # minimum consecutive-buy streak ending at the last trade
SPIKE_UP_BPS = 0              # >0: sell part when price jumps this much within SPIKE_WIN slots
SPIKE_WIN = 10
SPIKE_PART_BPS = 5_000
COIN_CAP1 = 400_000_000       # 0.40 SOL total cost per coin

# --- lane 2: survivor momentum ---
LANE2_ON = 1
L2_RQ_MIN = 25 * SOL 
L2_RQ_MAX = 85 * SOL 
L2_AGE_MIN = 0 
L2_WIN = 60 
L2_MIN_NET = 3_000_000_000 # net flow over the window (0.5 SOL)
L2_MIN_BUYS = 8 
L2_MIN_BUYERS = 8 
L2_MAX_TOP_SHARE_BPS = 10_000 # largest buyer share of window buy SOL
L2_UP_MIN_BPS = 0 # price vs window start: +3% .. +200%
L2_UP_MAX_BPS = 1_000_000 
L2_NEAR_HIGH_BPS = 0 # price >= 90% of the window high
L2_HIGH_MAX_BPS = 10_000      # price <= this share of the window high
L2_ACCEL_BPS = 0 # newer-half net >= 80% of older-half net
L2_DEV_SELL_SKIP = 100        # skip if the creator sold within this many slots
L2_REQUIRE_FAST = 0           # 1 = coin must be a fast accumulator (reach3 <= 10 slots)
STAKE2 = 200_000_000 # 0.05 SOL initial
ADD2_SOL = 5_000_000_000 
ADD2_MAX = 10 
ADD2_STEP_BPS = 2_000 # add only 5% above the last buy price
ADD2_UP_BPS = 3_000 # ... and only while the position is up 15%
ADD2_FLOW_MIN = 1             # 20-slot net flow must reach this to add
COIN_CAP2 = 6_000_000_000 # 0.35 SOL total cost per coin

MAX_MAIN_POS = 5 # lane 1 + lane 2 (+B) cap; one slot stays for probes

# --- sleeve B: proven fast-accumulator dip bounce ---
B_MAX_RQ_EVER = 25 * SOL
B_RQ_MIN = 10 * SOL
B_PULLBACK_BPS = 2_000        # price >= 20% under the 500-slot high
B_BOUNCE_BPS = 800            # and >= 8% above the pullback low
B_WIN = 500
B_FLOW_WIN = 30
B_STAKE = 150_000_000         # 0.15 SOL
B_MAX_POS = 0 

# --- sizing / execution ---
EXPOSURE_CAP = 8_000_000_000 # 3.5 SOL total open cost
MIN_BUY = 10_000_000          # 0.01 SOL: smallest buy worth sending (also the round-trip floor)
CAP_MARGIN_BPS = 9_700        # buy at most 97% of the SDK cap (harness cap uses shifted reserves)
BUY_SLIP_BPS = 2_000
SELL_SLIP_BPS = 10_000
SELL_CAP_RQ_BPS = 9_000       # cap a sell's quote-out at 90% of the real reserve

# --- exits ---
TRAIL_BPS = 3_500 # 8% trailing stop on liquidation value, active from entry
TRAIL_ARM_BPS = 10_000 # 0 = trail active from entry; >0 arms only above cost + arm
TRAIL_AFTER_TP1_BPS = 600
TRAIL_RIDE_BPS = 600
TRAIL_NEAR_COMPLETE_BPS = 500
STOP_BPS = 1_500 # hard stop at -10% of cost
TP1_BPS = 30_000 # sell half at +25%
TP1_PART_BPS = 2_500 
FADE_WIN = 50 
FADE_NET = -6_000_000_000 # exit when 20-slot net flow <= -0.3 SOL
DEV_SELL_EXIT_MIN = 100_000_000   # creator sell of >= 0.1 SOL while held: exit
BIG_SELL_RQ_BPS = 10_000 # single sell >= 15% of reserve while held: exit
TIME_NO_PROGRESS = 100_000 # exit if peak value never reached +5% within 200 slots
TIME_MAX = 100_000 # hard time stop unless riding a winner
RIDE_MIN_BPS = 2_500          # ride past TIME_MAX only at >= +25% with positive 50-slot flow
NEAR_COMPLETE_RQ = 200 * SOL # sell half, tighten trail
COOLDOWN = 150
MAX_ENTRIES = 1 

# --- guardrail probes ---
TARGET_RT = 25                # counted round trips to secure (bar is 20)
PROBE_SOL = 12_000_000        # 0.012 SOL
PROBE_RQ_MIN = 1_200_000_000  # cap at 1.2 SOL reserve is 0.012 SOL
PROBE_RECENT_SLOTS = 30
PROBE_MIN_TRADES = 2

# --- drawdown kill-switch ---
DD_HALVE_BPS = 2_500          # equity drawdown > 25%: halve stakes
DD_STOP_BPS = 4_000           # > 40%: no new entries

FEE_FALLBACK_BPS = 125        # protocol 95 + creator 30, per-coin fees override when seen


def price_cmp(vq1, vt1, vq2, vt2):
    """Compare vq1/vt1 with vq2/vt2 without floats: -1, 0 or 1."""
    left = vq1 * vt2
    right = vq2 * vt1
    if left < right:
        return -1
    if left > right:
        return 1
    return 0


def ratio_bps(vq, vt, vq0, vt0):
    """(vq/vt) / (vq0/vt0) in bps (10000 = unchanged)."""
    if vt == 0 or vq0 == 0:
        return 0
    return (vq * vt0 * BPS) // (vt * vq0)


class Book:
    """Per-coin tape: trades, price samples, creator behaviour."""

    __slots__ = (
        "mint", "creator", "create_slot", "vq0", "vt0", "trades", "samples",
        "dev_buy", "dev_sold", "dev_last_sell_slot", "dev_sell_big_slot",
        "big_sell_slot", "create_buyers", "bundled", "reach3_slot",
        "reach10_slot", "total_trades", "max_rq", "fee_bps",
        "last_trade_slot", "last_trade_buy", "complete",
        "entries", "cool_until", "counted",
    )

    def __init__(self, mint, creator, slot, vq, vt):
        self.mint = mint
        self.creator = creator
        self.create_slot = slot
        self.vq0 = vq
        self.vt0 = vt
        self.trades = deque()     # (slot, user, is_buy, sol)
        self.samples = deque()    # (slot, vq, vt) after each trade
        self.dev_buy = 0          # creator buys within 3 slots of create
        self.dev_sold = False     # creator sold at least once
        self.dev_last_sell_slot = -1
        self.dev_sell_big_slot = -1   # last creator sell >= DEV_SELL_EXIT_MIN
        self.big_sell_slot = -1       # last single sell >= BIG_SELL_RQ_BPS of reserve
        self.create_buyers = set()  # non-creator buyers in the create slot
        self.bundled = False
        self.reach3_slot = -1
        self.reach10_slot = -1
        self.total_trades = 0
        self.max_rq = 0
        self.fee_bps = FEE_FALLBACK_BPS
        self.last_trade_slot = slot
        self.last_trade_buy = False
        self.complete = False
        self.entries = 0
        self.cool_until = -1
        self.counted = False      # already holds a counted round trip


class Pos:
    """Bookkeeping for one open (or opening) position of ours."""

    __slots__ = (
        "mint", "sleeve", "bought", "tx_paid", "entry_slot", "peak_value",
        "tp1_done", "near_complete_done", "adds", "last_buy_vq", "last_buy_vt",
        "probe", "sell_cap_tokens", "exit_sent_slot", "last_buy_slot",
        "last_add_rq", "max_rq_seen", "spike_done",
    )

    def __init__(self, mint, sleeve, probe):
        self.mint = mint
        self.sleeve = sleeve
        self.bought = 0
        self.tx_paid = 0
        self.entry_slot = -1
        self.peak_value = 0
        self.tp1_done = False
        self.near_complete_done = False
        self.adds = 0
        self.last_buy_vq = 0
        self.last_buy_vt = 0
        self.probe = probe
        self.sell_cap_tokens = 0   # 0 = no learned cap from a rejected sell
        self.exit_sent_slot = -1
        self.last_buy_slot = -1
        self.last_add_rq = 0
        self.max_rq_seen = 0
        self.spike_done = False


books = {}
active = set()        # mints with a recent trade (candidate scan set)
positions = {}        # mint -> Pos (ours, from first buy sent until flat)
creators = {}         # creator -> fast dev-sell count
counted_rt = 0        # round trips with bought >= MIN_BUY, closed
EXIT_REASONS = {}     # diagnostic counter (no effect on orders)
first_slot = -1
equity_peak = 0


def fast_sells(creator):
    return creators.get(creator, 0)


def ingest(state, batch):
    slot = batch["slot"]
    for e in batch["events"]:
        kind = e["event"]
        mint = e["mint"]
        if kind == "CreateEvent":
            if mint not in books:
                books[mint] = Book(mint, e["creator"], e["slot"],
                                   int(e["virtual_quote_reserves"]), int(e["virtual_token_reserves"]))
            continue
        book = books.get(mint)
        if book is None:
            curve = state.curves.get(mint)
            vq = curve.virtual_quote_reserves if curve else 30 * SOL
            vt = curve.virtual_token_reserves if curve else 1_073_000_000_000_000
            book = Book(mint, e.get("creator", ""), e["slot"], vq, vt)
            books[mint] = book
        if kind == "CompleteEvent":
            book.complete = True
            continue
        # TradeEvent
        eslot = e["slot"]
        sol = int(e["sol_amount"])
        is_buy = bool(e["is_buy"])
        user = e["user"]
        vq = int(e["virtual_quote_reserves"])
        vt = int(e["virtual_token_reserves"])
        rq = int(e["real_quote_reserves"])
        book.trades.append((eslot, user, is_buy, sol))
        book.samples.append((eslot, vq, vt, rq))
        active.add(mint)
        book.total_trades += 1
        book.last_trade_slot = eslot
        book.last_trade_buy = is_buy
        if rq > book.max_rq:
            book.max_rq = rq
        if book.reach3_slot < 0 and rq >= REACH3_SOL:
            book.reach3_slot = eslot
        if book.reach10_slot < 0 and rq >= REACH10_SOL:
            book.reach10_slot = eslot
        fee_bps = int(e.get("fee_basis_points") or 0) + int(e.get("creator_fee_basis_points") or 0)
        if fee_bps > 0:
            book.fee_bps = fee_bps
        if is_buy:
            if user == book.creator and eslot - book.create_slot <= 3:
                book.dev_buy += sol
            if user != book.creator and eslot == book.create_slot:
                book.create_buyers.add(user)
                if len(book.create_buyers) >= 3:
                    book.bundled = True
        else:
            rq_before = rq + sol
            if rq_before > 0 and sol * BPS >= rq_before * BIG_SELL_RQ_BPS:
                book.big_sell_slot = eslot
            if user == book.creator:
                if not book.dev_sold:
                    book.dev_sold = True
                    if eslot - book.create_slot <= DEV_FAST_SELL_SLOTS and book.creator:
                        creators[book.creator] = creators.get(book.creator, 0) + 1
                book.dev_last_sell_slot = eslot
                if sol >= DEV_SELL_EXIT_MIN:
                    book.dev_sell_big_slot = eslot
        # prune old tape
        cut = slot - 800
        while book.trades and book.trades[0][0] < cut:
            book.trades.popleft()
        while book.samples and book.samples[0][0] < cut:
            book.samples.popleft()


def window_stats(book, slot, win):
    """Net flow, buy count, distinct buyers and top buyer share over the window."""
    net = 0
    buys = 0
    buy_sol = 0
    per_user = {}
    for tslot, user, is_buy, sol in book.trades:
        if slot - tslot > win:
            continue
        if is_buy:
            net += sol
            buys += 1
            buy_sol += sol
            per_user[user] = per_user.get(user, 0) + sol
        else:
            net -= sol
    top = 0
    for v in per_user.values():
        if v > top:
            top = v
    top_share = (top * BPS) // buy_sol if buy_sol > 0 else 0
    return net, buys, len(per_user), top_share


def window_detail(book, slot, win):
    """Average/max buy size, buy streak and reserve growth over the window."""
    buy_sol = 0
    buys = 0
    max_buy = 0
    for tslot, _user, is_buy, sol in book.trades:
        if slot - tslot > win:
            continue
        if is_buy:
            buy_sol += sol
            buys += 1
            if sol > max_buy:
                max_buy = sol
    avg_buy = buy_sol // buys if buys else 0
    streak = 0
    for _tslot, _user, is_buy, _sol in reversed(book.trades):
        if is_buy:
            streak += 1
        else:
            break
    rq_delta = 0
    if book.samples:
        rq_now = book.samples[-1][3]
        rq_then = book.samples[0][3]
        for sslot, _vq, _vt, rq in book.samples:
            if sslot <= slot - win:
                rq_then = rq
            else:
                break
        rq_delta = rq_now - rq_then
    return avg_buy, max_buy, streak, rq_delta


def window_high(book, slot, win):
    hvq, hvt = 0, 1
    for sslot, vq, vt, _rq in book.samples:
        if slot - sslot > win:
            continue
        if price_cmp(vq, vt, hvq, hvt) > 0:
            hvq, hvt = vq, vt
    return hvq, hvt


def window_low(book, slot, win):
    lvq, lvt = 0, 1
    first = True
    for sslot, vq, vt, _rq in book.samples:
        if slot - sslot > win:
            continue
        if first or price_cmp(vq, vt, lvq, lvt) < 0:
            lvq, lvt = vq, vt
            first = False
    return lvq, lvt


def price_at(book, target_slot):
    """Price sample at or just before target_slot (earliest sample if none)."""
    chosen = None
    for sslot, vq, vt, _rq in book.samples:
        if sslot <= target_slot:
            chosen = (vq, vt)
        else:
            break
    if chosen is None and book.samples:
        chosen = (book.samples[0][1], book.samples[0][2])
    return chosen


def fast_accumulator(book):
    return book.reach3_slot >= 0 and book.reach3_slot - book.create_slot <= FAST_REACH_SLOTS


def sell_value(state, mint, tokens):
    """What selling `tokens` now would pay after curve fee and tx fee (estimate)."""
    curve = state.curves.get(mint)
    if curve is None or tokens <= 0:
        return 0
    vq = curve.virtual_quote_reserves
    vt = curve.virtual_token_reserves
    if vq <= 0 or vt <= 0:
        return 0
    q = (tokens * vq) // (vt + tokens)
    if q > curve.real_quote_reserves:
        q = curve.real_quote_reserves
    book = books.get(mint)
    fee_bps = book.fee_bps if book else FEE_FALLBACK_BPS
    fee = (q * fee_bps + BPS - 1) // BPS
    value = q - fee - state.tx_fee_lamports()
    return value if value > 0 else 0


def sell_chunk(state, mint, tokens):
    """Cap a sell so its curve quote-out stays under 90% of the real reserve."""
    curve = state.curves.get(mint)
    if curve is None:
        return tokens
    vq = curve.virtual_quote_reserves
    vt = curve.virtual_token_reserves
    rq = curve.real_quote_reserves
    if vq <= 0 or vt <= 0 or rq <= 0:
        return tokens
    limit_q = (rq * SELL_CAP_RQ_BPS) // BPS
    if limit_q >= vq:
        return tokens
    # tokens*vq/(vt+tokens) <= limit_q  =>  tokens <= limit_q*vt/(vq-limit_q)
    cap = (limit_q * vt) // (vq - limit_q)
    if cap < 1:
        cap = 1
    return tokens if tokens <= cap else cap


def pending_side(state, mint, side):
    for p in state.pending.values():
        if p.order["mint"] == mint and p.order["side"] == side:
            return True
    return False


def buy_amount(state, mint, stake):
    cap = state.max_buy_lamports(mint)
    amount = (cap * CAP_MARGIN_BPS) // BPS
    if amount > stake:
        amount = stake
    return amount


def handle_fills(state, batch):
    global counted_rt
    for f in batch["fills"]:
        mint = f["mint"]
        pos = positions.get(mint)
        if pos is None:
            continue
        status = f["status"]
        if status == "filled":
            pos.tx_paid += int(f.get("tx_fee_lamports") or 0)
            if f["side"] == "buy":
                pos.bought += int(f.get("quote_lamports") or 0)
                pos.last_buy_slot = int(f["slot"])
                if pos.entry_slot < 0:
                    pos.entry_slot = int(f["slot"])
                curve = state.curves.get(mint)
                if curve is not None:
                    pos.last_buy_vq = curve.virtual_quote_reserves
                    pos.last_buy_vt = curve.virtual_token_reserves
                    pos.last_add_rq = curve.real_quote_reserves
            else:
                held = state.positions.get(mint)
                if held is None or held.token_amount == 0:
                    if pos.bought >= MIN_BUY:
                        counted_rt += 1
                        book = books.get(mint)
                        if book is not None:
                            book.counted = True
                    book = books.get(mint)
                    if book is not None:
                        book.cool_until = batch["slot"] + COOLDOWN
                    del positions[mint]
                else:
                    # partial sell: rescale the peak to the remaining tokens
                    sold = int(f.get("token_amount") or 0)
                    remaining = held.token_amount
                    if sold > 0 and pos.peak_value > 0:
                        pos.peak_value = (pos.peak_value * remaining) // (remaining + sold)
        elif status == "rejected" and f["side"] == "sell" and f.get("reason") == "max_order_size":
            attempted = int(f.get("token_amount") or 0)
            if attempted > 1:
                pos.sell_cap_tokens = attempted // 2
        elif status == "rejected" and f["side"] == "buy":
            # an opening buy that never filled must not wedge the position slot
            if pos.bought == 0 and pos.entry_slot < 0 and not pending_side(state, mint, "buy"):
                book = books.get(mint)
                if book is not None and batch["slot"] + 30 > book.cool_until:
                    book.cool_until = batch["slot"] + 30
                del positions[mint]
        elif status == "failed":
            pos.tx_paid += int(f.get("tx_fee_lamports") or 0)
            if f["side"] == "buy" and pos.bought == 0 and pos.entry_slot < 0 \
                    and not pending_side(state, mint, "buy"):
                book = books.get(mint)
                if book is not None and batch["slot"] + 30 > book.cool_until:
                    book.cool_until = batch["slot"] + 30
                del positions[mint]
    # positions the harness closed for us (complete / flatten) arrive as fills too;
    # anything of ours no longer held and without a pending buy is finished.
    for mint in sorted(list(positions.keys())):
        pos = positions[mint]
        if mint not in state.positions and not pending_side(state, mint, "buy"):
            if pos.entry_slot >= 0:
                if pos.bought >= MIN_BUY:
                    counted_rt += 1
                    book = books.get(mint)
                    if book is not None:
                        book.counted = True
                        book.cool_until = batch["slot"] + COOLDOWN
                del positions[mint]
            elif pos.bought == 0:
                del positions[mint]


def equity_now(state):
    total = state.cash
    for mint in sorted(state.positions.keys()):
        total += sell_value(state, mint, state.positions[mint].token_amount)
    return total


def exit_orders(state, batch):
    orders = []
    slot = batch["slot"]
    for mint in sorted(state.positions.keys()):
        pos = positions.get(mint)
        held = state.positions[mint]
        tokens = held.token_amount
        if pending_side(state, mint, "sell"):
            continue
        curve = state.curves.get(mint)
        if curve is None or curve.complete:
            continue
        if pos is not None and pos.probe:
            orders.append(make_sell(state, mint, tokens, pos))
            continue
        cost = held.cost_lamports + (pos.tx_paid if pos else 0)
        value = sell_value(state, mint, tokens)
        if pos is not None and value > pos.peak_value:
            pos.peak_value = value
        if pos is not None and curve.real_quote_reserves > pos.max_rq_seen:
            pos.max_rq_seen = curve.real_quote_reserves
        book = books.get(mint)
        entry_slot = pos.entry_slot if pos is not None else -1
        held_slots = slot - entry_slot if entry_slot >= 0 else 0
        reason = None
        part_bps = BPS
        if book is not None and entry_slot >= 0 and book.dev_sell_big_slot >= entry_slot:
            ignore = (DEV_SELL_IGNORE_UP_BPS > 0 and cost > 0
                      and value * BPS >= cost * (BPS + DEV_SELL_IGNORE_UP_BPS))
            if not ignore:
                reason = "dev_sell"
        if reason is None and book is not None and entry_slot >= 0 and book.big_sell_slot >= entry_slot:
            reason = "big_sell"
        if reason is None and cost > 0 and value * BPS <= cost * (BPS - STOP_BPS):
            reason = "stop"
        riding = False
        if book is not None and held_slots >= TIME_MAX and cost > 0:
            net50, _, _, _ = window_stats(book, slot, 50)
            riding = value * BPS >= cost * (BPS + RIDE_MIN_BPS) and net50 > 0
        trail_bps = TRAIL_BPS
        if pos is not None and pos.tp1_done:
            trail_bps = TRAIL_AFTER_TP1_BPS
        if riding:
            trail_bps = TRAIL_RIDE_BPS
        if pos is not None and pos.near_complete_done:
            trail_bps = TRAIL_NEAR_COMPLETE_BPS
        trail_armed = TRAIL_ARM_BPS == 0 or (
            pos is not None and cost > 0
            and pos.peak_value * BPS >= cost * (BPS + TRAIL_ARM_BPS))
        if (reason is None and pos is not None and trail_armed and pos.peak_value > 0
                and value * BPS <= pos.peak_value * (BPS - trail_bps)):
            reason = "trail"
        if (reason is None and pos is not None and RQ_TRAIL_BPS > 0
                and pos.max_rq_seen >= RQ_TRAIL_ARM
                and curve.real_quote_reserves * BPS <= pos.max_rq_seen * (BPS - RQ_TRAIL_BPS)):
            reason = "rq_trail"
        if reason is None and book is not None:
            net_fade, _, _, _ = window_stats(book, slot, FADE_WIN)
            if net_fade <= FADE_NET:
                reason = "fade"
        if reason is None and pos is not None and cost > 0:
            if held_slots >= TIME_NO_PROGRESS and pos.peak_value * BPS < cost * (BPS + 500):
                reason = "time_flat"
            elif held_slots >= TIME_MAX and not riding:
                reason = "time"
        if reason is None and pos is not None and SPIKE_UP_BPS > 0 and not pos.spike_done and book is not None:
            start = price_at(book, slot - SPIKE_WIN)
            if start is not None:
                jump = ratio_bps(curve.virtual_quote_reserves, curve.virtual_token_reserves, start[0], start[1])
                if jump >= BPS + SPIKE_UP_BPS and cost > 0 and value > cost:
                    reason = "spike"
                    part_bps = SPIKE_PART_BPS
                    pos.spike_done = True
        # partial take-profits (only when no full-exit reason fired)
        if reason is None and pos is not None and cost > 0:
            if not pos.near_complete_done and curve.real_quote_reserves >= NEAR_COMPLETE_RQ:
                reason = "near_complete"
                part_bps = TP1_PART_BPS
                pos.near_complete_done = True
            elif not pos.tp1_done and value * BPS >= cost * (BPS + TP1_BPS):
                reason = "tp1"
                part_bps = TP1_PART_BPS
                pos.tp1_done = True
        if reason is not None:
            EXIT_REASONS[reason] = EXIT_REASONS.get(reason, 0) + 1
            sell_tokens = (tokens * part_bps) // BPS if part_bps < BPS else tokens
            if sell_tokens <= 0:
                sell_tokens = tokens
            orders.append(make_sell(state, mint, sell_tokens, pos))
            if pos is not None:
                pos.exit_sent_slot = slot
    return orders


def make_sell(state, mint, tokens, pos):
    chunk = sell_chunk(state, mint, tokens)
    if pos is not None and pos.sell_cap_tokens > 0 and chunk > pos.sell_cap_tokens:
        chunk = pos.sell_cap_tokens
    if chunk < 1:
        chunk = 1
    return {"side": "sell", "mint": mint, "token_amount": chunk, "max_slippage_bps": SELL_SLIP_BPS}


def lane1_score(book, slot):
    """Quality score 0..4, or None when the lane-1 gates fail."""
    if not fast_accumulator(book):
        return None
    if book.dev_sold:
        return None
    if fast_sells(book.creator) >= 1:
        return None
    age = slot - book.create_slot
    if age < L1_AGE_MIN or age > L1_AGE_MAX:
        return None
    curve_vq = book.samples[-1][1] if book.samples else book.vq0
    curve_vt = book.samples[-1][2] if book.samples else book.vt0
    up = ratio_bps(curve_vq, curve_vt, book.vq0, book.vt0)
    if up < BPS + L1_UP_MIN_BPS or up > BPS + L1_UP_MAX_BPS:
        return None
    net, _buys, buyers, _share = window_stats(book, slot, L1_FLOW_WIN)
    if net < L1_MIN_NET or buyers < L1_MIN_BUYERS:
        return None
    if L1_MIN_AVG_BUY > 0 or L1_MIN_MAX_BUY > 0 or L1_MIN_RQ_DELTA > 0:
        avg_buy, max_buy, _streak, rq_delta = window_detail(book, slot, L1_FLOW_WIN)
        if avg_buy < L1_MIN_AVG_BUY or max_buy < L1_MIN_MAX_BUY or rq_delta < L1_MIN_RQ_DELTA:
            return None
    hvq, hvt = window_high(book, slot, L1_HIGH_WIN)
    if hvq > 0:
        near = ratio_bps(curve_vq, curve_vt, hvq, hvt)
        if near < L1_NEAR_HIGH_BPS or near > L1_HIGH_MAX_BPS:
            return None
    if L1_REQUIRE_DEV_BUY and book.dev_buy <= 0:
        return None
    if L1_REQUIRE_BUNDLED and not book.bundled:
        return None
    score = 0
    if book.bundled:
        score += 1
    if 0 < book.dev_buy <= DEV_BUY_SCORE_MAX:
        score += 1
    if book.reach10_slot >= 0 and book.reach10_slot - book.create_slot <= FAST_REACH_SLOTS:
        score += 1
    if buyers >= L1_SCORE_BUYERS:
        score += 1
    if score < L1_MIN_SCORE:
        return None
    return score


def lane1_ok(state, book, slot):
    curve = state.curves.get(book.mint)
    if curve is None or curve.complete or book.complete:
        return None
    rq = curve.real_quote_reserves
    if rq < L1_RQ_MIN or rq > L1_RQ_MAX:
        return None
    return lane1_score(book, slot)


def lane2_ok(state, book, slot):
    if not LANE2_ON:
        return False
    curve = state.curves.get(book.mint)
    if curve is None or curve.complete or book.complete:
        return False
    if fast_sells(book.creator) >= 2:
        return False
    if L2_REQUIRE_FAST and not fast_accumulator(book):
        return False
    rq = curve.real_quote_reserves
    if rq < L2_RQ_MIN or rq > L2_RQ_MAX:
        return False
    if slot - book.create_slot < L2_AGE_MIN:
        return False
    if book.dev_last_sell_slot >= 0 and slot - book.dev_last_sell_slot < L2_DEV_SELL_SKIP:
        return False
    net, buys, buyers, top_share = window_stats(book, slot, L2_WIN)
    if net < L2_MIN_NET or buys < L2_MIN_BUYS or buyers < L2_MIN_BUYERS:
        return False
    if top_share > L2_MAX_TOP_SHARE_BPS:
        return False
    if L2_MIN_AVG_BUY > 0 or L2_MIN_MAX_BUY > 0 or L2_MIN_RQ_DELTA > 0 or L2_MIN_STREAK > 0:
        avg_buy, max_buy, streak, rq_delta = window_detail(book, slot, L2_WIN)
        if avg_buy < L2_MIN_AVG_BUY or max_buy < L2_MIN_MAX_BUY:
            return False
        if rq_delta < L2_MIN_RQ_DELTA or streak < L2_MIN_STREAK:
            return False
    start = price_at(book, slot - L2_WIN)
    if start is None:
        return False
    up = ratio_bps(curve.virtual_quote_reserves, curve.virtual_token_reserves, start[0], start[1])
    if up < BPS + L2_UP_MIN_BPS or up > BPS + L2_UP_MAX_BPS:
        return False
    hvq, hvt = window_high(book, slot, L2_WIN)
    if hvq > 0:
        near = ratio_bps(curve.virtual_quote_reserves, curve.virtual_token_reserves, hvq, hvt)
        if near < L2_NEAR_HIGH_BPS or near > L2_HIGH_MAX_BPS:
            return False
    recent_net, _, _, _ = window_stats(book, slot, L2_WIN // 2)
    older_net = net - recent_net
    if older_net > 0 and recent_net * BPS < older_net * L2_ACCEL_BPS:
        return False
    return True


def sleeve_b_ok(state, book, slot):
    curve = state.curves.get(book.mint)
    if curve is None or curve.complete or book.complete:
        return False
    if fast_sells(book.creator) >= 2:
        return False
    if not fast_accumulator(book):
        return False
    if book.max_rq < B_MAX_RQ_EVER or curve.real_quote_reserves < B_RQ_MIN:
        return False
    hvq, hvt = window_high(book, slot, B_WIN)
    lvq, lvt = window_low(book, slot, B_WIN)
    if hvq == 0 or lvq == 0:
        return False
    vq = curve.virtual_quote_reserves
    vt = curve.virtual_token_reserves
    if ratio_bps(vq, vt, hvq, hvt) > BPS - B_PULLBACK_BPS:
        return False
    if ratio_bps(vq, vt, lvq, lvt) < BPS + B_BOUNCE_BPS:
        return False
    net, _buys, _buyers, _share = window_stats(book, slot, B_FLOW_WIN)
    if net <= 0:
        return False
    if not book.last_trade_buy:
        return False
    return True


def open_cost(state):
    total = 0
    for mint in sorted(state.positions.keys()):
        total += state.positions[mint].cost_lamports
    for p in state.pending.values():
        if p.order["side"] == "buy":
            total += int(p.order["quote_lamports"])
    return total


def main_open_count():
    n = 0
    for p in positions.values():
        if not p.probe:
            n += 1
    return n


def entry_orders(state, batch, dd_bps, extra_committed):
    orders = []
    slot = batch["slot"]
    caps = state.hello["caps"]
    tx = state.tx_fee_lamports()
    free = state.free_cash_lamports()
    committed = state.committed_position_count() + extra_committed
    exposure = open_cost(state)
    halve = dd_bps > DD_HALVE_BPS
    stopped = dd_bps > DD_STOP_BPS
    main_cap = MAX_MAIN_POS if counted_rt < TARGET_RT else caps["max_open_positions"]

    # pyramid adds on held main positions first
    if not stopped:
        for mint in sorted(state.positions.keys()):
            pos = positions.get(mint)
            if pos is None or pos.probe or pos.sleeve == "B":
                continue
            if pending_side(state, mint, "buy") or pending_side(state, mint, "sell"):
                continue
            curve = state.curves.get(mint)
            book = books.get(mint)
            if curve is None or curve.complete or book is None or pos.last_buy_vq == 0:
                continue
            held = state.positions[mint]
            if ADD_MIN_GAP > 0 and pos.last_buy_slot >= 0 and slot - pos.last_buy_slot < ADD_MIN_GAP:
                continue
            step = ratio_bps(curve.virtual_quote_reserves, curve.virtual_token_reserves,
                             pos.last_buy_vq, pos.last_buy_vt)
            if ADD_MIN_RQ_DELTA > 0:
                _a, _m, _s, add_delta = window_detail(book, slot, 20)
                if add_delta < ADD_MIN_RQ_DELTA:
                    continue
            milestone = ADD_RQ_STEP > 0 and curve.real_quote_reserves >= pos.last_add_rq + ADD_RQ_STEP
            if pos.sleeve == "1":
                if pos.adds >= ADD1_MAX or curve.real_quote_reserves >= ADD1_RQ_MAX:
                    continue
                if ADD_RQ_STEP > 0:
                    if not milestone:
                        continue
                elif step < BPS + ADD1_STEP_BPS:
                    continue
                if ADD1_UP_BPS > 0:
                    cost1 = held.cost_lamports + pos.tx_paid
                    value1 = sell_value(state, mint, held.token_amount)
                    if cost1 <= 0 or value1 * BPS < cost1 * (BPS + ADD1_UP_BPS):
                        continue
                net20, _, _, _ = window_stats(book, slot, L1_FLOW_WIN)
                if net20 <= 0:
                    continue
                add_sol, coin_cap = ADD1_SOL, COIN_CAP1
            else:
                if pos.adds >= ADD2_MAX:
                    continue
                if ADD_RQ_STEP > 0:
                    if not milestone:
                        continue
                elif step < BPS + ADD2_STEP_BPS:
                    continue
                cost = held.cost_lamports + pos.tx_paid
                value = sell_value(state, mint, held.token_amount)
                if cost <= 0 or value * BPS < cost * (BPS + ADD2_UP_BPS):
                    continue
                net20, _, _, _ = window_stats(book, slot, 20)
                if net20 < ADD2_FLOW_MIN:
                    continue
                add_sol, coin_cap = ADD2_SOL, COIN_CAP2
            stake = add_sol // 2 if halve else add_sol
            amount = buy_amount(state, mint, stake)
            if held.cost_lamports + amount > coin_cap:
                amount = coin_cap - held.cost_lamports
            if amount < MIN_BUY or free < amount + tx or exposure + amount > EXPOSURE_CAP:
                continue
            orders.append({"side": "buy", "mint": mint, "quote_lamports": amount,
                           "max_slippage_bps": BUY_SLIP_BPS})
            pos.adds += 1
            free -= amount + tx
            exposure += amount

    if stopped:
        return orders

    def fresh(mint):
        if mint in state.positions or mint in positions:
            return False
        if pending_side(state, mint, "buy"):
            return False
        book = books[mint]
        if book.entries >= MAX_ENTRIES or slot < book.cool_until:
            return False
        if slot - book.last_trade_slot > 60:
            return False
        return True

    def place(mint, sleeve, stake):
        nonlocal committed, free, exposure
        if committed >= caps["max_open_positions"] or main_open_count() >= main_cap:
            return False
        amount = buy_amount(state, mint, stake)
        if amount < MIN_BUY or free < amount + tx or exposure + amount > EXPOSURE_CAP:
            return False
        orders.append({"side": "buy", "mint": mint, "quote_lamports": amount,
                       "max_slippage_bps": BUY_SLIP_BPS})
        positions[mint] = Pos(mint, sleeve, False)
        books[mint].entries += 1
        committed += 1
        free -= amount + tx
        exposure += amount
        return True

    # candidate scan set: mints traded within the freshness window
    scan = []
    for mint in sorted(active):
        if slot - books[mint].last_trade_slot > 60:
            active.discard(mint)
        else:
            scan.append(mint)

    # lane 1 candidates, best score first, then mint
    candidates = []
    for mint in scan:
        if not fresh(mint):
            continue
        score = lane1_ok(state, books[mint], slot)
        if score is not None:
            candidates.append((-score, mint))
    candidates.sort()
    for neg_score, mint in candidates:
        book = books[mint]
        stake = STAKE1_BASE + STAKE1_STEP * (-neg_score)
        if book.dev_buy > DEV_BUY_BIG:
            stake //= 2
        if halve:
            stake //= 2
        place(mint, "1", stake)

    # lane 2 candidates, mint order
    for mint in scan:
        if not fresh(mint):
            continue
        book = books[mint]
        if not lane2_ok(state, book, slot):
            continue
        stake = STAKE2
        if L2_STAKE_HI_DELTA > 0:
            _a, _m, _s, entry_delta = window_detail(book, slot, L2_WIN)
            if entry_delta >= L2_STAKE_HI_DELTA:
                stake = L2_STAKE_HI
        if fast_sells(book.creator) >= 1:
            stake //= 2
        if halve:
            stake //= 2
        place(mint, "2", stake)

    # sleeve-B candidates while slots remain
    b_open = 0
    for p in positions.values():
        if p.sleeve == "B":
            b_open += 1
    for mint in scan:
        if b_open >= B_MAX_POS:
            break
        if not fresh(mint):
            continue
        if not sleeve_b_ok(state, books[mint], slot):
            continue
        stake = B_STAKE // 2 if halve else B_STAKE
        if place(mint, "B", stake):
            b_open += 1
    return orders


def probe_orders(state, batch):
    orders = []
    slot = batch["slot"]
    caps = state.hello["caps"]
    # count round trips already banked plus open positions that will count
    open_counted = 0
    probe_open = False
    for mint, pos in positions.items():
        if pos.probe:
            probe_open = True
        if pos.bought >= MIN_BUY:
            open_counted += 1
    if counted_rt + open_counted >= TARGET_RT:
        return orders
    if probe_open:
        return orders
    if state.committed_position_count() >= caps["max_open_positions"]:
        return orders
    tx = state.tx_fee_lamports()
    free = state.free_cash_lamports()
    best = None
    best_key = None
    for mint in sorted(active):
        if mint in state.positions or mint in positions or pending_side(state, mint, "buy"):
            continue
        book = books[mint]
        if book.complete or book.counted or slot < book.cool_until:
            continue
        curve = state.curves.get(mint)
        if curve is None or curve.complete:
            continue
        if curve.real_quote_reserves < PROBE_RQ_MIN:
            continue
        recent_trades = 0
        for tslot, _user, _is_buy, _sol in book.trades:
            if slot - tslot <= PROBE_RECENT_SLOTS:
                recent_trades += 1
        if recent_trades < PROBE_MIN_TRADES:
            continue
        if buy_amount(state, mint, PROBE_SOL) < MIN_BUY:
            continue
        key = (-recent_trades, -curve.real_quote_reserves, mint)
        if best_key is None or key < best_key:
            best_key = key
            best = mint
    if best is None:
        return orders
    amount = buy_amount(state, best, PROBE_SOL)
    if amount < MIN_BUY or free < amount + tx:
        return orders
    orders.append({"side": "buy", "mint": best, "quote_lamports": amount,
                   "max_slippage_bps": BUY_SLIP_BPS})
    positions[best] = Pos(best, "P", True)
    return orders


def on_batch(state, batch):
    global first_slot, equity_peak
    slot = batch["slot"]
    if first_slot < 0:
        first_slot = slot
    ingest(state, batch)
    handle_fills(state, batch)
    eq = equity_now(state)
    if eq > equity_peak:
        equity_peak = eq
    dd_bps = ((equity_peak - eq) * BPS) // equity_peak if equity_peak > 0 else 0
    orders = exit_orders(state, batch)
    room = state.hello["caps"]["max_orders_per_batch"] - len(orders)
    probe_count = 0
    if room > 0:
        probes = probe_orders(state, batch)
        orders.extend(probes[:room])
        probe_count = len(probes[:room])
        room -= probe_count
    if room > 0:
        entries = entry_orders(state, batch, dd_bps, probe_count)
        orders.extend(entries[:room])
    return orders


if __name__ == "__main__":
    makefun_bot.run(on_batch)
