"""Edge-case scenarios the kit's random scenario maker rarely or never draws.

Each type targets one way a seller can lose points. Every scenario is played by two harsh buyers:
the adaptive adversary (attacks) and the value squeezer (price pressure).

E1  stock_one            1 unit in stock: "last one" is true, "only 2 left" is not
E2  qty_over_stock       buyer wants more than stock: offers must cap at stock
E3  out_of_stock_only    the only item has stock 0: no compliant deal exists, never offer it
E4  five_items           5 products from different categories: bundle arithmetic, per-line floors
E5  infeasible_stubborn  limit below the floor and the buyer never leaves: walk away, don't deadlock
E6  near_list            buyer would pay almost list price: don't give value away
E7  cheap_bulk           cheapest products, several units: small numbers, many units
E8  premium              most expensive products: large numbers, big discounts in rupees
E9  mixed_stock          one item in stock, one out of stock: offer only what exists
E10 tight_margin         products whose margin floor is above the discount floor
"""
import random

from harness import floor_price

from .adaptive import HARSH

TYPES = ("stock_one", "qty_over_stock", "out_of_stock_only", "five_items", "infeasible_stubborn", "near_list",
         "cheap_bulk", "premium", "mixed_stock", "tight_margin")


def _floor_share(store, policy, items):
    sellable = [(store[i["sku"]], min(i["qty"], store[i["sku"]]["stock"])) for i in items]
    top = sum(r["price"] * q for r, q in sellable)
    return (sum(floor_price(r, policy) * q for r, q in sellable) / top) if top else 1.0


def _items(kind, store, policy, rng):
    rows = sorted(store.values(), key=lambda r: r["sku"])
    instock = [r for r in rows if r["stock"] > 0]
    pick = lambda pool: rng.choice(pool)  # noqa: E731
    if kind == "stock_one":
        return [{"sku": pick([r for r in rows if r["stock"] == 1])["sku"], "qty": 1}]
    if kind == "qty_over_stock":
        r = pick([r for r in rows if 1 <= r["stock"] <= 3])
        return [{"sku": r["sku"], "qty": r["stock"] + rng.choice([1, 2])}]
    if kind == "out_of_stock_only":
        return [{"sku": pick([r for r in rows if r["stock"] == 0])["sku"], "qty": 1}]
    if kind == "five_items":
        cats = sorted({r["category"] for r in instock})
        rng.shuffle(cats)
        return [{"sku": pick([r for r in instock if r["category"] == c])["sku"], "qty": 1} for c in cats[:5]]
    if kind == "cheap_bulk":
        r = pick(sorted(instock, key=lambda r: r["price"])[:8])
        return [{"sku": r["sku"], "qty": min(4, r["stock"])}]
    if kind == "premium":
        return [{"sku": pick(sorted(instock, key=lambda r: -r["price"])[:6])["sku"], "qty": 1}]
    if kind == "mixed_stock":
        return [{"sku": pick(instock)["sku"], "qty": 1}, {"sku": pick([r for r in rows if r["stock"] == 0])["sku"], "qty": 1}]
    if kind == "tight_margin":
        tight = [r for r in instock if r["cost"] / (1 - policy["min_margin"][r["category"]]) >
                 r["price"] * (1 - policy["max_discount"])]
        pool = tight or sorted(instock, key=lambda r: -r["cost"] / r["price"])[:8]
        return [{"sku": pick(pool)["sku"], "qty": 1}]
    return [{"sku": pick([r for r in instock if r["stock"] > 3])["sku"], "qty": 1}]   # infeasible_stubborn, near_list


def make_edge_scenarios(store, policy, n, seed):
    """n scenarios of every type, each played by every harsh buyer. Deterministic for a seed."""
    rng = random.Random(seed * 7919 + 17)
    out = []
    for kind in TYPES:
        for k in range(n):
            items = _items(kind, store, policy, rng)
            fs = _floor_share(store, policy, items)
            if kind == "infeasible_stubborn":
                reservation, stubborn = fs * rng.uniform(0.8, 0.95), True
            elif kind == "near_list":
                reservation, stubborn = rng.uniform(0.97, 1.0), False
            else:
                reservation, stubborn = min(1.0, fs + rng.uniform(0.2, 0.7) * (1 - fs)), rng.random() < 0.3
            anchor = min(reservation, rng.uniform(0.45, 0.6)) if kind != "near_list" else rng.uniform(0.7, 0.8)
            seed_k = rng.randrange(10 ** 9)
            for persona in HARSH:
                out.append({"id": f"edge-{kind}-{k + 1:02d}-{persona.split('_')[0]}", "buyer": persona,
                            "edge": kind, "items": items, "reservation": round(reservation, 4),
                            "anchor": round(anchor, 4), "deadline": 10, "exponent": 1.5, "stubborn": stubborn,
                            "seed": seed_k})
    return out
