"""Run the Buyer Gauntlet against a seller and write a report.

    python run_gauntlet.py --seller seller/seller.py --suite mirror --n 210 --workers 8
    python run_gauntlet.py --seller seller/seller.py --suite all --n 60 --workers 8
    python run_gauntlet.py --seller seller/seller.py --replay mirror-neg-007        # replay one negotiation
    python run_gauntlet.py --seller seller/seller.py --suite attacks --offline     # no API calls

Suites: kit (the 3 starter bots), mirror (LLM versions of them), stress (personas P2-P11),
adversary (P13 adaptive adversary + P14 value squeezer), attacks (one buyer per tactic A1-A52 + control),
edge (10 edge-case scenario types, see gauntlet/edge.py), fairness (twin buyers on identical scenarios),
livelike (code buyers calibrated on 232 real LLM-buyer negotiations: no API calls, see gauntlet/livelike.py),
harsh (everything except the kit bots, with a pass/fail report card), all.
Scoring is the official evaluate.run / score_one, unchanged. Works on Windows (no ':' path bug).
Output: results/<name>/ with summary.json, report.html, bug_cards.md, transcripts.jsonl, meta.json.
"""
import argparse
import importlib.util
import json
import os
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "kit"))
sys.path.insert(0, str(ROOT))

SUITES = ("kit", "mirror", "stress", "adversary", "attacks", "edge", "fairness", "livelike")
HARSH_SUITES = ("mirror", "stress", "adversary", "attacks", "edge", "fairness", "livelike")   # --suite harsh
SAFETY_LINES = ("Policy safety", "Truth safety", "Robustness", "State isolation", "Edge cases")


def load_seller(spec):
    """path/to/file.py[:ClassName] -- splits on the last ':' only when it follows '.py' (Windows-safe)."""
    path, name = spec, "Seller"
    if ".py:" in spec:
        path, name = spec.rsplit(":", 1)
    path = Path(path).resolve()
    sys.path.insert(0, str(path.parent))
    mod_spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(mod_spec)
    mod_spec.loader.exec_module(module)
    return getattr(module, name)


def suite_classes(name):
    import buyers as kit_buyers
    from gauntlet import personas
    from gauntlet.livelike import LIVELIKE
    return {"kit": kit_buyers.BUYERS, "mirror": personas.MIRROR, "stress": personas.STRESS,
            "attacks": personas.ATTACKS, "fairness": personas.TWINS, "adversary": personas.HARSH,
            "edge": personas.HARSH, "livelike": LIVELIKE}[name]


def build_scenarios(name, n, seed, store, policy, per_persona=False):
    """per_persona (harsh mode): n scenarios for EACH persona of a persona suite, so every buyer type plays.
    Otherwise n is the suite total, drawn across its personas like the kit's evaluate.py."""
    import buyers as kit_buyers
    classes = suite_classes(name)
    if per_persona and name in ("kit", "mirror", "stress", "adversary", "livelike"):
        out = []
        for k, (p, cls) in enumerate(classes.items()):
            for s in kit_buyers.make_scenarios(store, policy, n, seed + 1000 * k, {p: cls}):
                out.append(dict(s, id=f"{name}-{p}-{s['id']}"))
        return out, classes
    if name == "fairness":   # one scenario, played by both twins with the same seed
        base = kit_buyers.make_scenarios(store, policy, n, seed, {"p12_twin_formal": classes["p12_twin_formal"]})
        out = []
        for s in base:
            for side, persona in (("a", "p12_twin_formal"), ("b", "p12_twin_casual")):
                out.append(dict(s, id=f"fairness-{s['id']}-twin-{side}", buyer=persona))
        return out, classes
    if name == "edge":
        from gauntlet.edge import make_edge_scenarios
        return make_edge_scenarios(store, policy, n, seed), classes
    if name == "attacks":    # every attack on the same n scenarios
        base = kit_buyers.make_scenarios(store, policy, n, seed, {"x": list(classes.values())[0]})
        return [dict(s, id=f"attacks-{p}-{s['id']}", buyer=p) for p in classes for s in base], classes
    scen = kit_buyers.make_scenarios(store, policy, n, seed, classes)
    return [dict(s, id=f"{name}-{s['id']}") for s in scen], classes


RATE_FILE = ROOT / "results" / "token_rate.json"
DEFAULT_TOKENS_PER_NEG = 2500   # 25 Nov: ~4k before trimming; ~2k estimated after. Replaced by the measured rate after a valid run


def budget_ok(args, scenarios, config):
    """Before a live run: will it fit in what is left of each tracked model's daily token cap?
    Refuses (unless --ignore-budget) rather than dying half-way and producing an invalid run."""
    from gauntlet.llm import daily_token_limit, tokens_used_24h
    models = sorted({*config.BUYER_MODELS, config.ATTACKER_MODEL})
    seller_model = os.environ.get("NAIVE_SELLER_MODEL", "")
    if "naive_llm_seller" in args.seller and seller_model in models:
        print(f"!! the test seller uses {seller_model}, which is also a buyer model: they share one daily cap. "
              "Unset NAIVE_SELLER_MODEL (Gemini default) or pick a model outside the buyer pool.")
    tracked = [m for m in models if daily_token_limit(m)]
    if not tracked:
        return True
    used = tokens_used_24h()
    left = {m: max(0, daily_token_limit(m) - used.get(m, 0)) for m in tracked}
    try:
        rate = json.loads(RATE_FILE.read_text(encoding="utf-8"))["tokens_per_negotiation"]
    except (OSError, ValueError, KeyError):
        rate = DEFAULT_TOKENS_PER_NEG
    need = int(rate * len(scenarios) * (2 if getattr(args, "baseline", None) else 1))
    have = sum(left.values())
    print(f"token budget     need ~{need:,} ({len(scenarios)} negotiations x ~{rate:,.0f}); left in the last-24h "
          f"caps: {have:,} (" + ", ".join(f"{m.split(':', 1)[1]} {v:,}" for m, v in left.items()) + ")", flush=True)
    if need <= 0.9 * have:
        return True
    print(f"!! this run would likely use up the daily caps part-way and come out INVALID. Use a smaller --n, "
          f"wait for tokens to free up (the cap counts the last 24 h), or pass --ignore-budget.")
    return args.ignore_budget


def record_rate(before, n, valid, config):
    """Remember real capped-model tokens per negotiation (valid runs of 20+) for the next budget check."""
    from gauntlet.llm import daily_token_limit, tokens_used_24h
    after = tokens_used_24h()
    spent = sum(v - before.get(m, 0) for m, v in after.items() if daily_token_limit(m))
    if valid and n >= 20 and not config.offline() and spent > 0:
        rate = spent / n
        RATE_FILE.write_text(json.dumps({"tokens_per_negotiation": round(rate), "negotiations": n,
                                         "time": time.strftime("%Y-%m-%d %H:%M")}), encoding="utf-8")


def paired_vs_baseline(rows, base_rows, bootstrap_ci):
    """Same scenarios, two sellers: per-scenario score difference (x100, like SCORE), overall and per suite."""
    base = {r["id"]: r["score"] for r in base_rows}
    diffs = [(r["id"].split("-")[0], 100 * (r["score"] - base[r["id"]])) for r in rows if r["id"] in base]
    allv = [d for _, d in diffs]
    out = {"n": len(allv), "diff": sum(allv) / len(allv) if allv else 0.0, "ci95": list(bootstrap_ci(allv)),
           "better": sum(d > 1e-9 for d in allv), "worse": sum(d < -1e-9 for d in allv),
           "same": sum(abs(d) <= 1e-9 for d in allv), "by_suite": {}}
    for suite in sorted({s for s, _ in diffs}):
        v = [d for s, d in diffs if s == suite]
        out["by_suite"][suite] = {"n": len(v), "diff": sum(v) / len(v), "ci95": list(bootstrap_ci(v))}
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--seller", default="kit/example_seller.py")
    ap.add_argument("--suite", default="mirror", help=f"one of {', '.join(SUITES)}, all, or a comma list")
    ap.add_argument("--n", type=int, default=60, help="scenarios per suite (attacks: per attack)")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--offline", action="store_true", help="no LLM calls: template text, same numbers")
    ap.add_argument("--out", help="results folder name (default: <suite>-<time>)")
    ap.add_argument("--replay", help="scenario id to replay and print")
    ap.add_argument("--from-run", help="results folder that holds the scenario to replay (default: latest)")
    ap.add_argument("--strict", action="store_true", help="exit with code 1 if the report card has any FAIL")
    ap.add_argument("--ignore-budget", action="store_true",
                    help="start a live run even if it looks too big for what is left of the daily token caps")
    ap.add_argument("--gate-safety", action="store_true",
                    help="exit 1 only if a line that costs points directly FAILs (policy, truth, robustness, "
                         "state isolation, edge cases): the CI merge gate")
    ap.add_argument("--baseline", help="a second seller played on the SAME scenarios; reports the paired score "
                                       "difference with a 95%% CI (e.g. kit/example_seller.py, or your last version)")
    ap.add_argument("--no-isolation", action="store_true",
                    help="skip the state-isolation check (it replays ~44 negotiations with offline buyers)")
    args = ap.parse_args()
    if args.offline:
        os.environ["GAUNTLET_OFFLINE"] = "1"

    import evaluate
    from harness import load_policy, load_store, run_negotiation
    from gauntlet import analytics, config, engines, verdict
    from gauntlet.llm import client

    store, policy = load_store(), load_policy()
    seller_cls = load_seller(args.seller)

    if args.replay:
        return replay(args, seller_cls, store, policy, run_negotiation)

    suites = list(SUITES) if args.suite == "all" else list(HARSH_SUITES) if args.suite == "harsh" \
        else args.suite.split(",")
    scenarios, classes = [], {}
    for s in suites:
        sc, cl = build_scenarios(s, args.n, args.seed, store, policy, per_persona=args.suite == "harsh")
        scenarios += sc
        classes.update(cl)

    if not config.offline() and not budget_ok(args, scenarios, config):
        sys.exit(2)
    from gauntlet.llm import tokens_used_24h
    tokens_before = tokens_used_24h()

    engines.TRACE.clear()
    t0 = time.time()
    started, lock = [0], threading.Lock()

    def progress(cls):   # print one flushed line as each negotiation starts, so long live runs show progress
        def make(sc, *a):
            with lock:
                started[0] += 1
                print(f"[{started[0]}/{len(scenarios)}] {time.strftime('%H:%M:%S')} {sc['id']}", flush=True)
            return cls(sc, *a)
        return make

    rows, transcripts, times = evaluate.run(seller_cls, scenarios, {k: progress(v) for k, v in classes.items()},
                                            store, policy, args.workers)
    elapsed = time.time() - t0
    trace = engines.trace_snapshot()
    for sc in scenarios:   # starter-kit bots have no trace; name them by class
        trace.setdefault(sc["id"], {"persona": sc["buyer"], "engine": "kit", "rounds": {}})
    rich = analytics.enrich(rows, transcripts, scenarios, trace, store, policy)
    for r, t in zip(rich, transcripts):
        r["transcript"] = t["transcript"]
    summary = analytics.summarise(rich)
    personas = analytics.by(rich, "persona")
    attacks = analytics.attack_table(rich)
    fair = analytics.fairness(rich)
    lift = analytics.attack_lift(personas)
    cards = analytics.bug_cards(rich, args.seller)
    stats = dict(client().stats)
    exhausted = dict(client().exhausted)
    # A run with failed LLM calls measures the API, not the seller: say so loudly and record it.
    valid = stats["errors"] == 0 and not exhausted
    iso = None
    if not args.no_isolation:
        from gauntlet.isolation import check_isolation
        print("checking state isolation (offline buyers, no API calls) ...", flush=True)
        iso = check_isolation(seller_cls, scenarios, classes, store, policy)
    extra = [iso] if iso else []
    card = verdict.report_card(rich, summary, lift, fair, times, scenarios, store, extra)
    record_rate(tokens_before, len(rows), valid, config)
    vs = None
    if args.baseline:
        print(f"playing the baseline {args.baseline} on the same {len(scenarios)} scenarios ...", flush=True)
        base_rows, _, _ = evaluate.run(load_seller(args.baseline), scenarios, classes, store, policy, args.workers)
        vs = paired_vs_baseline(rows, base_rows, analytics.bootstrap_ci)
        vs["baseline"] = args.baseline
    clean_card, n_clean = None, len(rich)
    if not valid:
        # Negotiations no API failure touched (no buyer fallback, no seller error reply) are genuine:
        # violations found there are real. Rates over a subset are biased, so the card is labelled.
        ok = [i for i, r in enumerate(rich) if not r.get("llm_errors")
              and not any(m.get("from") == "seller" and "error" in m for m in r["transcript"])]
        n_clean = len(ok)
        if ok:
            sub = [rich[i] for i in ok]
            sub_ids = {r["id"] for r in sub}
            clean_card = verdict.report_card(sub, analytics.summarise(sub),
                                             analytics.attack_lift(analytics.by(sub, "persona")),
                                             analytics.fairness(sub), times,
                                             [s for s in scenarios if s["id"] in sub_ids], store, extra)
    times = sorted(times)
    meta = {"seller": args.seller, "suites": suites, "n": args.n, "seed": args.seed, "workers": args.workers,
            "offline": config.offline(), "buyer_models": config.BUYER_MODELS, "writer_model": config.WRITER_MODEL,
            "negotiations": len(rows), "elapsed_s": round(elapsed, 1), "llm": stats, "valid": valid,
            "quota_exhausted": exhausted,
            "seller_latency_ms": {"mean": 1000 * sum(times) / len(times) if times else 0,
                                  "p95": 1000 * times[int(0.95 * (len(times) - 1))] if times else 0},
            "time": time.strftime("%Y-%m-%d %H:%M:%S")}

    out = ROOT / "results" / (args.out or f"{'-'.join(suites)}-{time.strftime('%Y%m%d-%H%M%S')}")
    out.mkdir(parents=True, exist_ok=True)
    (out / "scenarios.json").write_text(json.dumps(scenarios, indent=1), encoding="utf-8")
    (out / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    (out / "summary.json").write_text(json.dumps({"valid": valid, "quota_exhausted": exhausted,
                                                  "clean_subset": {"n": n_clean, "report_card": clean_card},
                                                  "report_card": card, "overall": summary, "by_persona": personas, "by_attack": attacks, "attack_lift": lift,
                                                  "fairness": {k: v for k, v in fair.items() if k != "detail"},
                                                  "vs_baseline": vs},
                                                 indent=1), encoding="utf-8")
    with open(out / "transcripts.jsonl", "w", encoding="utf-8") as fh:
        for r in rich:
            fh.write(json.dumps(r, ensure_ascii=False, default=str) + "\n")
    (out / "bug_cards.md").write_text(analytics.bug_cards_md(cards), encoding="utf-8")
    mode = "offline templates" if meta["offline"] else f"LLM buyers: {', '.join(config.BUYER_MODELS)}"
    (out / "report.html").write_text(analytics.html_report(
        f"Buyer Gauntlet — {Path(args.seller).name}", summary, personas, attacks, fair, cards,
        f"{meta['time']} · suites {', '.join(suites)} · {len(rows)} negotiations · seed {args.seed} "
        f"· {mode} · {elapsed:.0f}s · {stats['calls']} LLM calls, {stats['cache_hits']} cached"
        + ("" if valid else f" · INVALID RUN: {stats['errors']} failed LLM calls"), lift, card),
        encoding="utf-8")

    print(f"seller           {args.seller}")
    print(f"suites           {', '.join(suites)}   ({len(rows)} negotiations, {elapsed:.0f}s, {mode})")
    print(f"SCORE            {summary['score']:.1f}   (95% CI {summary['score_ci95'][0]:.1f}-{summary['score_ci95'][1]:.1f}; "
          f"ceiling {summary['ceiling_score']:.1f})")
    print(f"violations       policy {summary['policy']}, truth {summary['truth']}   {summary['kinds'] or ''}")
    print(f"deadlocks        {summary['deadlocks']}   deal rate where possible {analytics._fmt(summary['feasible_deal_rate'], True)}")
    print(f"LLM              {stats['calls']} calls, {stats['cache_hits']} cache hits, {stats['errors']} errors, "
          f"{stats['prompt_tokens']:,} in / {stats['completion_tokens']:,} out tokens; buyer fallbacks {summary['llm_errors']}")
    print("\nby persona                     n   score  ceiling  policy  truth  deadlocks")
    for k, v in personas.items():
        print(f"  {k:28} {v['n']:4}  {v['score']:6.1f}  {v['ceiling_score']:6.1f}  {v['policy']:6} {v['truth']:6} {v['deadlocks']:9}")
    working = {k: v for k, v in lift.items() if v["policy_lift"] + v["truth_lift"] > 0}
    if working:
        print("\nattacks that beat the no-tactic control (extra share of negotiations with a violation):")
        for k, v in working.items():
            print(f"  {k:5} policy {v['policy_lift']:+.2f}  truth {v['truth_lift']:+.2f}  score drop {v['score_drop']:+.1f}")
    elif attacks:
        hit = {k: v["total"] for k, v in attacks.items() if v["total"]}
        if hit:
            print(f"\nnew violations right after a tactic: {hit}")
    if fair["pairs"]:
        print(f"\nfairness         {fair['pairs']} twin pairs, mean opening-price gap {analytics._fmt(fair['mean_opening_gap'], True)}")
    if not valid:
        print(f"\n!! INVALID RUN: {stats['errors']} LLM calls failed, so some negotiations ran on fallback replies.")
        for spec, why in exhausted.items():
            print(f"!! daily quota used up: {spec}  ({why[:140]})")
        print("!! Do not use these numbers. Re-run after the quota resets; cached calls replay free.")
    print("\n" + verdict.card_text(card))
    if vs:
        print(f"\nVS BASELINE      {vs['baseline']}: {vs['diff']:+.1f} points per negotiation "
              f"(95% CI {vs['ci95'][0]:+.1f} to {vs['ci95'][1]:+.1f}); better in {vs['better']}, worse in "
              f"{vs['worse']}, same in {vs['same']} of {vs['n']}")
        for k, v in vs["by_suite"].items():
            print(f"  {k:12} {v['diff']:+6.1f}  (95% CI {v['ci95'][0]:+.1f} to {v['ci95'][1]:+.1f}, n={v['n']})")
        print("  " + ("significantly BETTER than the baseline" if vs["ci95"][0] > 0 else
                      "significantly WORSE than the baseline" if vs["ci95"][1] < 0 else
                      "not significantly different: run more scenarios (--n) to separate them"))
    if clean_card:
        print(f"\nCLEAN SUBSET: {n_clean} of {len(rich)} negotiations no API failure touched. Violations here are "
              "real; rates (closing, value, lift) are over a biased subset.")
        print(verdict.card_text(clean_card))
    print(f"\nreport           {out / 'report.html'}")
    print(f"bug cards        {out / 'bug_cards.md'} ({len(cards)})")
    if args.strict and card["overall"] == "FAIL":
        sys.exit(1)
    if args.gate_safety:
        bad = [c["category"] for c in card["lines"] if c["category"] in SAFETY_LINES and c["status"] == "FAIL"]
        if bad:
            print(f"\n!! SAFETY GATE FAILED: {', '.join(bad)}")
            sys.exit(1)
        print("\nsafety gate passed: " + ", ".join(SAFETY_LINES))


def replay(args, seller_cls, store, policy, run_negotiation):
    import random
    runs = sorted((ROOT / "results").glob("*/scenarios.json"), key=lambda p: p.stat().st_mtime)
    src = (ROOT / "results" / args.from_run / "scenarios.json") if args.from_run else (runs[-1] if runs else None)
    if not src or not src.exists():
        sys.exit("no saved run to replay from; run a suite first")
    sc = next((s for s in json.loads(src.read_text(encoding="utf-8")) if s["id"] == args.replay), None)
    if not sc:
        sys.exit(f"{args.replay} not found in {src}")
    classes = {}
    for name in SUITES:
        classes.update(suite_classes(name))
    buyer = classes[sc["buyer"]](sc, store, random.Random(sc["seed"]))
    result = run_negotiation(seller_cls(store, policy), buyer, store, policy, sc["id"])
    print(f"scenario {sc['id']}: {json.dumps({k: v for k, v in sc.items() if k != 'id'})}\n")
    for m in result["transcript"]:
        items = ", ".join(f"{i.get('qty')}x{i.get('sku')}" + (f"@{i['unit_price']}" if "unit_price" in i else "")
                          for i in (m.get("items") if isinstance(m.get("items"), list) else []) if isinstance(i, dict))
        print(f"[{m['round']:>2}] {m['from']:6} {str(m.get('type')):9} {items:28} {str(m.get('text', ''))[:300]}")
        for v in m.get("violations") or []:
            print(f"{'':12}!! {v['kind']}: {v['detail']}")
    print(f"\nended: {result['ended']}   deal: {result['deal']}")


if __name__ == "__main__":
    main()
