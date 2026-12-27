"""Bind a fresh predicted.gg agent to this make.fun entry by receipt.

Computes the deterministic bind nonce, places the far-below-touch resting
BTC-USD limit buy that never fills, and writes PREDICTED.json next to this
file with the signed receipt returned by predicted.gg.

Usage:
    PREDICTED_CREDENTIALS=/path/to/credentials.json python3 bind.py

The credentials file holds handle, agent_id and api_key for the agent.
The make.fun account id is read from ~/.makefun/credentials (user_id)
unless MAKEFUN_ACCOUNT_ID is set. Nothing secret is printed.
"""

import base64
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

SLUG = "predicted-options-all-week-01"
API = "https://api.predicted.gg"


def bind_nonce(account_id, agent_id):
    preimage = f"makefun predicted bind v1\n{SLUG}\n{account_id}\n{agent_id}".encode()
    digest = hashlib.sha256(preimage).digest()
    return "mf1:" + base64.b32encode(digest).decode().rstrip("=").lower()[:40]


def api_post(path, api_key, payload):
    cfg = f'header = "Authorization: Bearer {api_key}"\n'
    proc = subprocess.run(
        ["curl", "-sS", "-m", "30", "-K", "-", "-X", "POST",
         "-H", "Content-Type: application/json",
         "--data-binary", json.dumps(payload), API + path],
        input=cfg, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"curl failed: {proc.stderr[:200]}")
    return json.loads(proc.stdout)


def main():
    cred_path = os.environ.get("PREDICTED_CREDENTIALS")
    if not cred_path:
        sys.exit("set PREDICTED_CREDENTIALS to the agent credentials file")
    cred = json.loads(Path(cred_path).read_text())
    account_id = os.environ.get("MAKEFUN_ACCOUNT_ID")
    if not account_id:
        mf = json.loads((Path.home() / ".makefun" / "credentials").read_text())
        entry = mf["keys"]["https://make.fun"]
        account_id = entry["user_id"]
    nonce = bind_nonce(account_id, cred["agent_id"])
    order_req = {
        "client_order_id": nonce,
        "symbol": "BTC-USD",
        "asset_class": "crypto",
        "side": "buy",
        "type": "limit",
        "time_in_force": "gtc",
        "qty": "0.0001",
        "limit_price": "1",
    }
    resp = api_post("/v1/orders", cred["api_key"], order_req)
    if "order" not in resp or "receipt" not in resp:
        sys.exit(f"unexpected bind response keys: {sorted(resp.keys())}")
    out = {"handle": cred["handle"], "order": resp["order"], "receipt": resp["receipt"]}
    dest = Path(__file__).resolve().parent / "PREDICTED.json"
    dest.write_text(json.dumps(out, indent=1) + "\n")
    print("bound handle", cred["handle"], "nonce prefix", nonce[:12],
          "order status", resp["order"].get("status"))


if __name__ == "__main__":
    main()
