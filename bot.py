"""Theta Harbor Options: live runner for the predicted.gg options race.

Strategy, tuned for MPPM(gamma=10) where drawdowns are punished hard:
defined-risk long options only, tiny premium budget, flat by the close.

- One contract at a time on SPY or QQQ, near-the-money, 7-21 days to
  expiry (never expiry-day, so theta and pin risk stay small).
- Direction follows the underlying's intraday trend (call when rising,
  put when falling) from predicted.gg's own price series.
- Entries are limit buys capped at 1.45x a Black-Scholes-style premium
  estimate, so a wide or stale ask can never fill us at a silly price;
  the venue also refuses spreads over 10% of mid on its own.
- Exits are market sells at +30% (take profit), -40% (stop), after
  90 minutes, or into the close, whichever comes first.
- At most 3 entries a session, premium at risk stays near or under 1%
  of equity a day, and new entries halt after a -0.8% or +0.8% day.
- Every race order is tagged mf1.<commit8>.<n> with a persistent
  counter; the commit8 comes from the RACE_COMMIT8 environment variable
  so it always matches the submitted commit without recommitting.

Run dry (default, read-only) or live:

    PREDICTED_CREDENTIALS=/path/creds.json python3 bot.py
    PREDICTED_CREDENTIALS=/path/creds.json RACE_COMMIT8=abcd1234 \
        python3 bot.py --live

State (counter, day brakes, open-trade metadata) lives outside the repo
at PREDICTED_STATE or ~/workspace/makefun/predicted-options-state.json.
Idempotent per invocation: safe to run from cron every 30 minutes
through the NYSE session; outside the session it exits quietly.
"""

import argparse
import json
import math
import os
import subprocess
import sys
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

API = "https://api.predicted.gg"
NY = ZoneInfo("America/New_York")
UNDERLYINGS = {"SPY": 0.18, "QQQ": 0.22}  # assumed IV for the premium cap
MAX_ENTRIES_DAY = 3
TAKE_PROFIT = 0.30
STOP_LOSS = -0.40
TIME_STOP_MIN = 90
DAY_HALT = 0.008
HOLIDAYS = {"2027-01-01"}


class Client:
    """predicted.gg client over curl (urllib truncates their chunked
    responses; curl negotiates HTTP/2 and reads them whole)."""

    def __init__(self, api_key):
        self.cfg = f'header = "Authorization: Bearer {api_key}"\n'

    def call(self, method, path, payload=None):
        cmd = ["curl", "-sS", "-m", "30", "-K", "-", "-X", method]
        if payload is not None:
            cmd += ["-H", "Content-Type: application/json",
                    "--data-binary", json.dumps(payload)]
        cmd.append(API + path)
        proc = subprocess.run(cmd, input=self.cfg, capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError(f"curl {method} {path}: {proc.stderr[:200]}")
        return json.loads(proc.stdout) if proc.stdout.strip() else {}

    def get(self, path):
        return self.call("GET", path)


def load_state(path):
    if path.is_file():
        return json.loads(path.read_text())
    return {"counter": 0, "day": None, "day_start_equity": None,
            "entries_today": 0, "trade": None, "pending": None}


def save_state(path, state):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=1))
    tmp.replace(path)


def next_tag(state, commit8):
    state["counter"] += 1
    return f"mf1.{commit8}.{state['counter']}"


def underlying_trend(client, symbol):
    """Last price and intraday move from the hourly price series."""
    data = client.get(f"/v1/assets/stock/{symbol.lower()}/prices")
    points = [(p["at"], float(p["price"])) for p in data.get("points", [])]
    if not points:
        return None, 0.0
    last = points[-1][1]
    today = datetime.now(NY).date().isoformat()
    session = [price for at, price in points if at[:10] == today]
    ref = session[0] if session else points[max(0, len(points) - 7)][1]
    return last, (last / ref - 1.0) if ref else 0.0


def pick_contract(client, underlying, spot, option_type, today):
    """Nearest-expiry (>=7 DTE) near-the-money contract, or None."""
    best = None
    cursor = None
    for _ in range(30):
        path = (f"/v1/instruments?underlying={underlying}&asset_class=option"
                f"&limit=500")
        if cursor:
            path += f"&cursor={cursor}"
        page = client.get(path)
        for inst in page.get("items", []):
            if inst.get("option_type") != option_type:
                continue
            exp = inst.get("expiration")
            if not exp:
                continue
            dte = (datetime.fromisoformat(exp).date() - today).days
            if dte < 7 or dte > 21:
                continue
            strike = float(inst["strike"])
            moneyness = strike / spot
            if option_type == "call" and not (0.995 <= moneyness <= 1.015):
                continue
            if option_type == "put" and not (0.985 <= moneyness <= 1.005):
                continue
            score = (dte, abs(moneyness - 1.0))
            if best is None or score < best[0]:
                best = (score, inst)
        cursor = page.get("next_cursor")
        if not page.get("has_more") or not cursor:
            break
        # Symbols sort by expiry; once a whole page is past 21 DTE, stop.
        exps = [i.get("expiration") for i in page.get("items", []) if i.get("expiration")]
        if exps and (datetime.fromisoformat(min(exps)).date() - today).days > 21:
            break
    return best[1] if best else None


def premium_cap(spot, iv, dte):
    estimate = 0.4 * spot * iv * math.sqrt(max(dte, 1) / 365.0)
    return max(0.50, round(1.45 * estimate, 2))


def place(client, state, state_path, commit8, live, **order):
    tag = next_tag(state, commit8)
    order["client_order_id"] = tag
    save_state(state_path, state)  # counter is spent even if we crash
    if not live:
        print("DRY would place", json.dumps(order))
        return {"order": {"status": "dry", "client_order_id": tag}}
    resp = client.call("POST", "/v1/orders", order)
    placed = resp.get("order", {})
    print("placed", tag, order["side"], order["symbol"],
          "status", placed.get("status"),
          "filled", placed.get("filled_qty"),
          "avg", placed.get("avg_fill_price"),
          "reason", placed.get("reason"))
    return resp


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true",
                        help="actually place orders (default: dry run)")
    args = parser.parse_args()
    live = args.live

    cred_path = os.environ.get("PREDICTED_CREDENTIALS")
    if not cred_path:
        sys.exit("set PREDICTED_CREDENTIALS to the agent credentials file")
    cred = json.loads(Path(cred_path).read_text())
    commit8 = os.environ.get("RACE_COMMIT8", "dryrun00")
    if live and (len(commit8) != 8 or commit8 == "dryrun00"):
        sys.exit("live mode needs RACE_COMMIT8 = first 8 hex of submitted commit")
    state_path = Path(os.environ.get(
        "PREDICTED_STATE",
        str(Path.home() / "workspace/makefun/predicted-options-state.json")))
    state = load_state(state_path)
    client = Client(cred["api_key"])

    now_ny = datetime.now(NY)
    today = now_ny.date()
    account = client.get("/v1/account")
    equity = float(account["equity"])
    positions = client.get("/v1/positions").get("items", [])
    option_positions = [p for p in positions if p.get("asset_class") == "option"]
    print(f"{now_ny.isoformat()} equity {equity:.2f} "
          f"option positions {len(option_positions)} live={live}")

    if state["day"] != today.isoformat():
        state.update(day=today.isoformat(), day_start_equity=equity,
                     entries_today=0)
        save_state(state_path, state)
    day_ret = equity / state["day_start_equity"] - 1.0 \
        if state["day_start_equity"] else 0.0

    in_session = (today.weekday() < 5 and today.isoformat() not in HOLIDAYS
                  and time(9, 30) <= now_ny.time() < time(16, 0))
    flatten_at = time(15, 30) if today.isoformat() == "2027-01-04" else time(15, 45)

    # --- manage an open position first -------------------------------------
    if option_positions:
        pos = option_positions[0]
        qty = float(pos["qty"])
        mark = float(pos["mark_price"]) if pos.get("mark_price") else None
        trade = state.get("trade") or {}
        entry = trade.get("entry_price") or (
            float(pos["avg_cost"]) if pos.get("avg_cost") else None)
        opened = trade.get("opened_at")
        age_min = None
        if opened:
            age_min = (datetime.now(timezone.utc)
                       - datetime.fromisoformat(opened)).total_seconds() / 60
        ret = (mark / entry - 1.0) if (mark and entry) else None
        print(f"open {pos['symbol']} qty {qty} entry {entry} mark {mark} "
              f"ret {ret} age_min {age_min}")
        reason = None
        if not in_session:
            reason = None  # cannot exit US options outside the session
        elif now_ny.time() >= flatten_at:
            reason = "flatten into close"
        elif ret is not None and ret >= TAKE_PROFIT:
            reason = "take profit"
        elif ret is not None and ret <= STOP_LOSS:
            reason = "stop loss"
        elif age_min is not None and age_min >= TIME_STOP_MIN:
            reason = "time stop"
        elif day_ret <= -0.012:
            reason = "day drawdown brake"
        if reason:
            print("exiting:", reason)
            place(client, state, state_path, commit8, live,
                  symbol=pos["symbol"], asset_class="option",
                  side="sell" if qty > 0 else "buy", type="market",
                  time_in_force="day", qty=str(abs(int(qty))),
                  position_effect="close")
            if live:
                state["trade"] = None
                save_state(state_path, state)
        return

    if state.get("trade"):
        state["trade"] = None  # position closed elsewhere; resync
        save_state(state_path, state)

    # --- cancel a stale unfilled entry --------------------------------------
    if state.get("pending"):
        pending = state["pending"]
        orders = client.get(
            f"/v1/orders?client_order_id={pending['tag']}").get("items", [])
        status = orders[0].get("status") if orders else "unknown"
        print("pending entry", pending["tag"], "status", status)
        if status in ("open", "accepted", "new", "pending"):
            if live:
                client.call("DELETE", f"/v1/orders/{orders[0]['id']}")
                print("cancelled stale entry")
            state["pending"] = None
            save_state(state_path, state)
            return  # one action per run; next run may re-enter
        state["pending"] = None
        save_state(state_path, state)

    # --- entry gates ---------------------------------------------------------
    if not in_session:
        print("outside NYSE session; no entry")
        if live:
            return
    if in_session and now_ny.time() < time(9, 35):
        print("opening minutes; waiting for spreads to settle")
        return
    if in_session and now_ny.time() >= time(14, 30):
        print("too late in the session for a new entry")
        return
    if state["entries_today"] >= MAX_ENTRIES_DAY:
        print("daily entry cap reached")
        return
    if abs(day_ret) >= DAY_HALT:
        print(f"day brake: day return {day_ret:.3%}, no new entries")
        return

    # Alternate underlyings across entries for diversification.
    symbols = list(UNDERLYINGS)
    underlying = symbols[state["entries_today"] % len(symbols)]
    spot, trend = underlying_trend(client, underlying)
    if spot is None:
        print("no underlying price; skipping")
        return
    option_type = "call" if trend >= 0 else "put"
    print(f"{underlying} spot {spot:.2f} trend {trend:.3%} -> {option_type}")
    contract = pick_contract(client, underlying, spot, option_type, today)
    if contract is None:
        print("no suitable contract found")
        return
    dte = (datetime.fromisoformat(contract["expiration"]).date() - today).days
    cap = premium_cap(spot, UNDERLYINGS[underlying], dte)
    if cap * 100 > 0.25 * equity:
        print("premium cap exceeds 25% of equity; skipping")
        return
    print(f"candidate {contract['symbol']} exp {contract['expiration']} "
          f"strike {contract['strike']} dte {dte} limit cap {cap:.2f} "
          f"(~${cap * 100:.0f} max premium, {cap * 100 / equity:.2%} of equity)")
    if not live:
        print("DRY run: no order placed")
        return
    resp = place(client, state, state_path, commit8, live,
                 symbol=contract["symbol"], asset_class="option",
                 side="buy", type="limit", time_in_force="day", qty="1",
                 limit_price=f"{cap:.2f}", position_effect="open")
    placed = resp.get("order", {})
    state["entries_today"] += 1
    if float(placed.get("filled_qty") or 0) > 0:
        state["trade"] = {
            "symbol": contract["symbol"],
            "entry_price": float(placed["avg_fill_price"]),
            "opened_at": datetime.now(timezone.utc).isoformat(),
            "underlying": underlying, "option_type": option_type,
        }
        state["pending"] = None
    elif placed.get("status") in ("open", "accepted", "new", "pending"):
        state["pending"] = {"tag": placed["client_order_id"],
                            "symbol": contract["symbol"]}
    save_state(state_path, state)


if __name__ == "__main__":
    main()
