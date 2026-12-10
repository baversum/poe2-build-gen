#!/usr/bin/env python3
"""update_prices.py — refresh item prices from poe.ninja (optional, best-effort).

poe.ninja is not always available (rate limits, Cloudflare, empty leagues), so
this NEVER fails hard: on any error it keeps the existing prices.json (or falls
back to data/prices_base.json committed in the repo).

Output: <data_dir>/prices.json (merged: ninja values override base values).

Usage:
  python3 tools/update_prices.py [--league Standard] [--data /tmp/pob2-data] [--max-items 60]
"""
import argparse
import json
import os
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
BASE = os.path.join(REPO, "data", "prices_base.json")
UA = {"User-Agent": "poe2-build-gen/0.1 (local build tool; contact: repo owner)"}
BASE_URL = "https://poe.ninja/poe2/api/economy/exchange/current"
TYPES = ["Currency", "Essence", "UniqueItem", "UniqueWeapon", "UniqueArmour",
         "UniqueAccessory", "SkillGem", "Socketable"]


def fetch(url, timeout=12):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def league_ok(league):
    try:
        d = fetch(f"{BASE_URL}/overview?league={league}&type=Currency")
        return len(d.get("core", {}).get("items", [])) > 0
    except Exception:
        return False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--league", default=None)
    ap.add_argument("--data", default=os.environ.get("POB2_DATA", "/tmp/pob2-data"))
    ap.add_argument("--max-items", type=int, default=60)
    args = ap.parse_args()

    with open(BASE) as f:
        prices = json.load(f)
    prices.setdefault("currency", {})
    prices.setdefault("uniques", {})

    league = args.league
    if league is None:
        for cand in ("Standard", "Hardcore"):
            if league_ok(cand):
                league = cand
                break
    if league is None:
        print("poe.ninja: no league answered — keeping base prices", file=sys.stderr)
        return 0
    print(f"poe.ninja league: {league}", file=sys.stderr)

    updated = 0
    for t in TYPES:
        try:
            ov = fetch(f"{BASE_URL}/overview?league={league}&type={t}")
        except Exception as e:
            print(f"  overview {t}: unavailable ({e}) — skipped", file=sys.stderr)
            continue
        items = ov.get("core", {}).get("items", [])[: args.max_items]
        for it in items:
            name, iid = it.get("name"), it.get("id")
            if not name or not iid:
                continue
            try:
                cur = fetch(f"{BASE_URL}?league={league}&type={t}&id={iid}")
            except Exception:
                continue
            lines = cur.get("lines") or []
            if not lines:
                continue
            # cheapest listing price in chaos (primary currency of the response)
            vals = []
            for ln in lines:
                p = (ln.get("listing") or {}).get("price") or {}
                amt, cur_id = p.get("amount"), p.get("currency")
                if amt and cur_id:
                    vals.append((amt, cur_id))
            if not vals:
                continue
            vals.sort(key=lambda v: v[0])
            amt, cur_id = vals[0]
            chaos = amt if cur_id in ("chaos",) else amt * prices["currency"].get(
                {"divine": "Divine Orb"}.get(cur_id, "Divine Orb"), 200)
            key = name
            if t == "Currency":
                prices["currency"][key] = round(chaos, 4)
            elif t == "Essence":
                prices["currency"][key] = round(chaos, 4)
            else:
                prices["uniques"][key] = round(chaos, 2)
            updated += 1
            time.sleep(0.15)  # be polite

    prices["updated"] = f"poe.ninja league={league} at {time.strftime('%Y-%m-%d %H:%M')} ({updated} items)"
    prices["league"] = league
    out = os.path.join(args.data, "prices.json")
    os.makedirs(args.data, exist_ok=True)
    with open(out, "w") as f:
        json.dump(prices, f, indent=1)
    print(f"wrote {out} ({updated} prices updated; base kept as fallback)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
