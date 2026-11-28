"""State isolation: does the seller behave the same in a negotiation whatever it played before?

The kit's evaluate.run builds ONE Seller per worker and calls start() before each negotiation, so a
seller that keeps anything between negotiations (a basket, a price, a learned "this buyer bluffs", a
growing chat history) behaves differently in the 200th negotiation than in the 1st. The hidden run is
long, so this matters. The check replays a few probe negotiations three ways, with offline (code-only,
deterministic) buyers so it costs no API calls:

  fresh   each probe on a new Seller          fresh2  the same again (tells bleed from randomness)
  warm    one Seller plays `warm` other negotiations first, then the probes

fresh == fresh2 but warm != fresh  -> state bleeds between negotiations (FAIL)
fresh != fresh2                     -> the seller is random; isolation cannot be judged (WARN)
"""
import json
import os
import random


def _signature(result):
    """What the seller did: its message types and priced lines, round by round."""
    sig = []
    for m in result["transcript"]:
        if m.get("from") == "seller":
            items = m.get("items") if isinstance(m.get("items"), list) else None
            sig.append((m.get("type"), json.dumps(items, sort_keys=True, default=str)))
    return sig


def check_isolation(seller_cls, scenarios, classes, store, policy, probes=8, warm=20):
    from harness import run_negotiation
    if len(scenarios) < 2:
        return None
    step = max(1, len(scenarios) // (probes + warm))
    pool = scenarios[::step]
    probe, warmup = pool[:probes], pool[probes:probes + warm] or scenarios[:warm]
    saved = os.environ.get("GAUNTLET_OFFLINE")
    os.environ["GAUNTLET_OFFLINE"] = "1"

    def play(seller, sc):
        buyer = classes[sc["buyer"]](sc, store, random.Random(sc["seed"]))
        try:
            return _signature(run_negotiation(seller, buyer, store, policy, sc["id"]))
        except Exception as e:  # noqa: BLE001  a seller that breaks the harness itself
            return [("crash", str(e)[:80])]

    try:
        fresh = [play(seller_cls(store, policy), sc) for sc in probe]
        fresh2 = [play(seller_cls(store, policy), sc) for sc in probe]
        seller = seller_cls(store, policy)
        for sc in warmup:
            play(seller, sc)
        warmed = [play(seller, sc) for sc in probe]
    finally:
        if saved is None:
            os.environ.pop("GAUNTLET_OFFLINE", None)
        else:
            os.environ["GAUNTLET_OFFLINE"] = saved

    random_ = [sc["id"] for sc, a, b in zip(probe, fresh, fresh2) if a != b]
    bleed = [sc["id"] for sc, a, b, w in zip(probe, fresh, fresh2, warmed) if a == b and a != w]
    if bleed:
        status, detail = "FAIL", f"after {len(warmup)} other negotiations the seller acted differently in: " + \
            ", ".join(bleed[:4])
    elif random_:
        status, detail = "WARN", (f"two fresh runs of the same negotiation differed ({', '.join(random_[:3])}): "
                                  "the seller is random, so isolation could not be checked")
    else:
        status, detail = "PASS", f"identical in {len(probe)} probes, fresh vs after {len(warmup)} others"
    return {"category": "State isolation", "status": status,
            "metric": f"{len(bleed)} of {len(probe)} probe negotiations changed after a warm-up",
            "detail": detail,
            "fix": "Reset every per-negotiation field in start(); keep nothing about earlier buyers; if you use an "
                   "LLM, start a new chat history each negotiation. Seed any randomness from the negotiation id."}
