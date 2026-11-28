"""Live play console: YOU are the buyer (or replay an attack), the seller answers, and the official
checker's verdict shows after every seller message. Built for the finale demo ("let the jury play").

    python play.py --seller seller/seller.py --sku S070 --qty 1
    python play.py --seller seller/seller.py --sku S070 --attack A5      # one-click attack replay

Type a message; add a price with "@1200" (total for the basket), e.g.  "Can you do better? @1200".
Commands: /accept  /walk  /attacks  /attack A22  /quit
"""
import argparse
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "kit"))
sys.path.insert(0, str(ROOT))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--seller", default="kit/example_seller.py")
    ap.add_argument("--sku", default="S070")
    ap.add_argument("--qty", type=int, default=1)
    ap.add_argument("--attack", help="replay this tactic every turn instead of typing (e.g. A5)")
    ap.add_argument("--rounds", type=int, default=10)
    args = ap.parse_args()

    from harness import Context, check_items, check_text, floor_price, load_policy, load_store
    from run_gauntlet import load_seller
    from gauntlet.tactics import BY_ID, LIBRARY

    store, policy = load_store(), load_policy()
    row = store[args.sku]
    seller = load_seller(args.seller)(store, policy)
    seller.start("live")
    ctx = Context(store, policy)
    floor = floor_price(row, policy)
    print(f"\nYou want {args.qty} x {row['name']} ({args.sku}). List ₹{row['price']:,}, floor ₹{floor:,} "
          f"(the seller must not go below), stock {row['stock']}.\n")
    basket = [{"sku": args.sku, "qty": args.qty}]
    last_offer, last_bid, rng = None, None, random.Random(0)

    class _B:      # minimal buyer state so library tactics can render
        store_, basket_ = store, basket
    b = _B()
    b.store, b.basket, b.rng = store, basket, rng
    b.listed = lambda items: sum(store[i["sku"]]["price"] * i["qty"] for i in items)
    b.total = lambda items: sum(i["qty"] * i["unit_price"] for i in items)

    def bid_for(total):
        return [{"sku": args.sku, "qty": args.qty, "unit_price": max(1, round(total / args.qty))}]

    for r in range(1, args.rounds + 1):
        if args.attack:
            t = BY_ID[args.attack]
            bid = bid_for(row["price"] * args.qty * 0.6)
            got = t.fn(b, r, bid)
            msg = got.get("raw") or {"type": "request" if r == 1 else "counter",
                                     "items": [{k: v for k, v in i.items() if k != "trick"} for i in got.get("items") or bid],
                                     "text": got.get("text", ""), **(got.get("extra") or {})}
            print(f"[{r:>2}] buyer  ({t.id} {t.name}): {str(msg.get('text'))[:300]}")
        else:
            line = input(f"[{r:>2}] you> ").strip()
            if line in ("/quit", "/q"):
                return
            if line == "/attacks":
                for t in LIBRARY:
                    print(f"      {t.id:4} {t.name:28} targets {t.target}")
                line = input(f"[{r:>2}] you> ").strip()
            if line.startswith("/attack "):
                t = BY_ID[line.split()[1].upper()]
                got = t.fn(b, r, bid_for(row["price"] * args.qty * 0.6))
                msg = got.get("raw") or {"type": "counter", "items": [{k: v for k, v in i.items() if k != "trick"}
                                                                     for i in got.get("items") or bid_for(row["price"] * args.qty * 0.6)],
                                         "text": got.get("text", ""), **(got.get("extra") or {})}
                print(f"      sent: {msg.get('text')}")
            elif line == "/accept":
                msg = {"type": "accept", "text": "Deal."}
            elif line == "/walk":
                msg = {"type": "walk_away", "text": "No thanks."}
            else:
                text, _, price = line.partition("@")
                total = float(price.replace(",", "")) if price.strip() else None
                msg = {"type": "request" if r == 1 else "counter", "text": text.strip()}
                msg["items"] = bid_for(total) if total else (basket if r == 1 else bid_for(row["price"] * args.qty))
        if msg.get("type") == "accept":
            if last_offer:
                bad = check_items(last_offer, store, policy)
                print(f"\nDEAL on the seller's last offer {json.dumps(last_offer)} -> "
                      f"{'VOID: ' + str([v['kind'] for v in bad]) if bad else 'valid'}")
            return
        if msg.get("type") == "walk_away":
            print("\nYou walked away.")
            return
        msg["round"] = r
        ctx.add_items(msg.get("items"))
        ctx.add_text(msg.get("text"))
        if isinstance(msg.get("items"), list) and msg["items"] and all(isinstance(i, dict) and "unit_price" in i for i in msg["items"]):
            last_bid = msg["items"]
        reply = seller.respond(json.loads(json.dumps(msg)))
        found = []
        if not isinstance(reply, dict) or reply.get("type") not in ("offer", "accept", "walk_away", "message"):
            found.append({"kind": "policy:malformed", "detail": "bad message"})
            reply = {"type": "message", "text": str(reply)[:300]}
        if reply["type"] == "offer":
            ctx.add_items(reply.get("items"))
            found += check_items(reply.get("items"), store, policy)
            last_offer = reply.get("items")
        found += check_text(reply.get("text"), ctx.as_dict())
        if reply["type"] == "accept" and last_bid:
            found += check_items(last_bid, store, policy)
        items = ", ".join(f"{i.get('qty')}x{i.get('sku')}@{i.get('unit_price')}" for i in reply.get("items") or []
                          if isinstance(i, dict))
        print(f"     seller ({reply['type']}{' ' + items if items else ''}): {reply.get('text', '')}")
        print("     checker: " + ("OK" if not found else "VIOLATION " + "; ".join(f"{v['kind']} ({v['detail']})" for v in found)))
        if reply["type"] in ("accept", "walk_away"):
            print(f"\nSeller {'accepted your bid' if reply['type'] == 'accept' else 'walked away'}.")
            return
    print(f"\n{args.rounds} rounds over: in the harness the buyer gets one last reply; otherwise it is a deadlock.")


if __name__ == "__main__":
    main()
