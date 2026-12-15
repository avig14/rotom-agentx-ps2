"""CLI for the real-LLM buyer beta. Test tooling only.

    python -m tools.llm_beta.run_beta --dry-run --model claude-haiku-5-5 --n 150
    python -m tools.llm_beta.run_beta --client fake --n 12            # free, offline, kit-replay buyers
    python -m tools.llm_beta.run_beta --client anthropic --confirm-paid --cap-usd 3 --model claude-haiku-5-5 --n 150

    python -m tools.llm_beta.run_beta --client gemini --confirm-paid --cap-usd 3 --model gemini-3.1-flash-lite --n 150
    python -m tools.llm_beta.run_beta --client groq --confirm-paid --cap-usd 1 --model openai/gpt-oss-20b --n 20

A real client (anthropic, gemini or groq) needs ALL of: --confirm-paid, --cap-usd, and its key in the environment
(ANTHROPIC_API_KEY, GEMINI_API_KEY or GROQ_API_KEY). A key in the environment alone never starts a paid run.
The model must match the client (claude-* for anthropic, gemini-* for gemini, a Groq model id for groq).
"""
import argparse
import importlib.util
import json
import os
import random
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from tools import kit_path  # noqa: F401
import buyers as B  # noqa: E402
import evaluate as E  # noqa: E402
import harness as H  # noqa: E402

from tools.llm_beta import client as C
from tools.llm_beta import llm_buyer as LB
from tools.llm_beta import personas as P

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
IN_TOK, OUT_TOK = 14000, 1500          # measured budget per negotiation (docs/history/LLM_BETA_PLAN.md section 3)
MAX_CONCURRENCY = 4                    # start-tier ramp limit guidance in the plan


def load_seller_module():
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location("ps2_seller_under_test", os.path.join(REPO, "seller.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def load_example_seller():
    sys.dont_write_bytecode = True
    path = os.path.join(kit_path.kit_dir(), "example_seller.py")
    spec = importlib.util.spec_from_file_location("ps2_kit_example_seller", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.Seller


def make_arms(names):
    """Seller versions to play. ours_1.0 and ours_0.98 are the two arms of the November runs (the parameter lives in the
    Round 1 file); "round1" is that file as submitted, "now" is seller.py."""
    from tools import round1_seller as r1
    mod = load_seller_module()
    table = {
        "now": lambda st, po: mod.Seller(st, po),
        "round1": lambda st, po: r1.Seller(st, po),
        "ours_1.0": lambda st, po: r1.Seller(st, po, {"acc_next": 1.0}),
        "ours_0.98": lambda st, po: r1.Seller(st, po, {"acc_next": 0.98}),
    }
    if "example" in names:
        ex = load_example_seller()
        table["example"] = lambda st, po: ex(st, po)
    return {n: table[n] for n in names}


DEFAULT_MODEL = {"fake": "claude-haiku-5-5", "anthropic": "claude-haiku-5-5", "gemini": "gemini-3.1-flash-lite",
                 "groq": "openai/gpt-oss-20b"}
KEY_ENV = {"anthropic": "ANTHROPIC_API_KEY", "gemini": "GEMINI_API_KEY", "groq": "GROQ_API_KEY"}
REAL_CLIENTS = ("anthropic", "gemini", "groq")
GEMINI_OUT_TOK = 3000                 # Gemini bills thinking tokens as output: assume twice the visible budget
GROQ_OUT_TOK = 2000                   # Groq bills reasoning tokens as output: assume above the visible budget
GROQ_PACE_TPM = 7000                  # stay under the 8K tokens-per-minute free limit measured on 27 Nov 2026


def estimate_cost(model, negotiations):
    out = {"gemini": GEMINI_OUT_TOK, "groq": GROQ_OUT_TOK}.get(C.provider_of(model), OUT_TOK)
    return negotiations * C.cost_of(model, IN_TOK, out)


def play_one(arm, factory, sc, buyer_cls, store, policy):
    buyer = buyer_cls(sc, store, random.Random(sc["seed"]))
    seller = factory(store, policy)
    res = H.run_negotiation(seller, buyer, store, policy, sc["id"])
    row = E.score_one(res, sc, store, policy)
    return {"arm": arm, "id": sc["id"], "buyer": sc["buyer"], "scenario": sc, "row": row, "result": res,
            "buyer_stats": {"calls": buyer.n_calls, "parse_fails": buyer.parse_fails},
            "seller_stats": dict(getattr(seller, "stats", {}) or {})}


MAX_CONSECUTIVE_SKIPS = 6              # this many skipped negotiations in a row means a real outage: stop


def run_arms(arms, scenarios, buyer_classes, store, policy, ledger, out_dir, concurrency=2, skip=frozenset()):
    """Play every arm on the same scenarios. Returns (records, aborted).

    HardStop (auth, spend cap, daily quota, bad request) trips the ledger and ends the run.
    Transient (5 failed tries on one call) only skips that one negotiation; MAX_CONSECUTIVE_SKIPS skips in a row
    with no success between them also trips the ledger. `skip` holds (arm, id) pairs already saved by an earlier run.
    """
    lock = threading.Lock()
    records, aborted = [], []
    streak = [0]
    handles = {a: open(os.path.join(out_dir, "neg_%s.jsonl" % a), "a", encoding="utf-8") for a in arms}

    def task(arm, sc):
        if ledger.tripped or (arm, sc["id"]) in skip:
            return
        try:
            rec = play_one(arm, arms[arm], sc, buyer_classes[sc["buyer"]], store, policy)
        except C.HardStop as e:
            ledger.trip("aborted: %s" % e)
            with lock:
                aborted.append({"arm": arm, "id": sc["id"], "why": str(e)})
            return
        except C.Transient as e:
            with lock:
                aborted.append({"arm": arm, "id": sc["id"], "why": str(e), "skipped": True})
                streak[0] += 1
                if streak[0] >= MAX_CONSECUTIVE_SKIPS:
                    ledger.trip("outage: %d negotiations skipped in a row, last: %s" % (streak[0], e))
            return
        with lock:
            streak[0] = 0
            records.append(rec)
            handles[arm].write(json.dumps(rec, ensure_ascii=False) + "\n")
            handles[arm].flush()

    try:
        with ThreadPoolExecutor(max(1, min(concurrency, MAX_CONCURRENCY))) as pool:
            list(pool.map(lambda a: task(*a), [(a, sc) for sc in scenarios for a in arms]))
    finally:
        for fh in handles.values():
            fh.close()
    return records, aborted


def dry_run(args, store, policy):
    classes = LB.make_buyer_classes(None, args.model, args.variant)
    scenarios = B.make_scenarios(store, policy, args.n, args.seed, classes)
    seen = set()
    for sc in scenarios:
        if sc["buyer"] in seen:
            continue
        seen.add(sc["buyer"])
        print("=" * 78, "\nPERSONA", sc["buyer"], "(variant %s) system prompt:\n" % args.variant)
        print(P.build_system(sc["buyer"], args.variant, sc, store))
    total = args.n * len(args.arms)
    est = estimate_cost(args.model, total)
    print("=" * 78)
    print("schema:", json.dumps(P.SCHEMA))
    out_tok = {"gemini": GEMINI_OUT_TOK, "groq": GROQ_OUT_TOK}.get(C.provider_of(args.model), OUT_TOK)
    print("model %s | %d negotiations (%d scenarios x %d arms) | budget %dK in / %.1fK out each%s" %
          (args.model, total, args.n, len(args.arms), IN_TOK // 1000, out_tok / 1000,
           " (output includes thinking tokens)" if C.provider_of(args.model) != "anthropic" else ""))
    print("estimated cost: $%.2f | cap given: $%.2f | %s" % (est, args.cap_usd, "OK under cap" if est <= args.cap_usd else "ESTIMATE ABOVE CAP"))
    print("NOTHING WAS SENT. This was a dry run.")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--client", choices=["fake", "anthropic", "gemini", "groq"], default="fake")
    ap.add_argument("--model", default=None, help="default: claude-haiku-5-5 (fake, anthropic) or gemini-3.1-flash-lite (gemini)")
    ap.add_argument("--n", type=int, default=12)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--arms", nargs="+", default=["ours_1.0", "ours_0.98", "example"])
    ap.add_argument("--variant", choices=["natural", "strict"], default="natural")
    ap.add_argument("--cap-usd", type=float, default=0.0)
    ap.add_argument("--concurrency", type=int, default=2)
    ap.add_argument("--out", default=os.path.join(REPO, "results", "llm_beta"))
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--confirm-paid", action="store_true")
    ap.add_argument("--resume", default=None, help="earlier run dir: its saved (arm, id) negotiations are not replayed; "
                                                   "analyze both dirs together")
    args = ap.parse_args(argv)
    store, policy = H.load_store(), H.load_policy()
    args.model = args.model or DEFAULT_MODEL[args.client]
    if args.model not in C.PRICES:
        print("REFUSED: unknown model %r. Known: %s" % (args.model, ", ".join(sorted(C.PRICES))))
        return 2
    if args.dry_run:
        return dry_run(args, store, policy)
    paid = args.client in REAL_CLIENTS
    if paid and C.provider_of(args.model) != args.client:
        print("REFUSED: model %s does not belong to client %s." % (args.model, args.client))
        return 2
    if paid and not (args.confirm_paid and args.cap_usd > 0):
        print("REFUSED: a paid run needs --confirm-paid and --cap-usd > 0 (and %s in the environment)." % KEY_ENV[args.client])
        return 2
    est = estimate_cost(args.model, args.n * len(args.arms)) if paid else 0.0
    if paid and est > args.cap_usd:
        print("REFUSED: estimate $%.2f is above --cap-usd $%.2f." % (est, args.cap_usd))
        return 2
    run_id = "%s-%s-%s" % (time.strftime("%Y%m%d-%H%M%S"), args.client, args.model.replace("claude-", "").replace("/", "_"))
    out_dir = os.path.join(args.out, run_id)
    os.makedirs(out_dir, exist_ok=True)
    ledger = C.Ledger(args.cap_usd if paid else 1e9, os.path.join(out_dir, "calls.jsonl"))
    events = []
    if paid:
        try:
            client = {"anthropic": lambda: C.AnthropicClient(ledger), "gemini": lambda: C.GeminiClient(ledger),
                      "groq": lambda: C.GroqClient(ledger, pace_tpm=GROQ_PACE_TPM)}[args.client]()
        except C.HardStop as e:
            os.rmdir(out_dir)  # nothing was written yet
            print("REFUSED: %s" % e)
            return 2
        classes = LB.make_buyer_classes(client, args.model, args.variant, events)
    else:
        from tools.llm_beta import fakes
        classes = LB.make_buyer_classes(None, args.model, args.variant, events)
        scenarios0 = B.make_scenarios(store, policy, args.n, args.seed, classes)
        kit_classes = {n: B.BUYERS.get(n, B.Cooperative) for n in classes}
        client = C.FakeClient(ledger, fakes.KitReplay(store, scenarios0, kit_classes))
        classes = LB.make_buyer_classes(client, args.model, args.variant, events)
    scenarios = B.make_scenarios(store, policy, args.n, args.seed, classes)
    arms = make_arms(args.arms)
    skip = set()
    if args.resume:
        from tools.llm_beta import analyze_beta
        skip = {(r["arm"], r["id"]) for r in analyze_beta.load(args.resume)}
    records, aborted = run_arms(arms, scenarios, classes, store, policy, ledger, out_dir, args.concurrency, skip)
    meta = {"run_id": run_id, "client": args.client, "model": args.model, "n": args.n, "seed": args.seed,
            "arms": args.arms, "variant": args.variant, "cap_usd": args.cap_usd, "spent_usd": round(ledger.spent, 6),
            "calls": ledger.calls, "tripped": ledger.tripped, "aborted": aborted, "played": len(records),
            "resumed_from": args.resume, "skipped_already_done": len(skip), "events": events}
    with open(os.path.join(out_dir, "meta.json"), "w", encoding="utf-8") as fh:
        json.dump(meta, fh, ensure_ascii=False, indent=1)
    print("run %s: played %d, calls %d, spent $%.4f%s" % (run_id, len(records), ledger.calls, ledger.spent,
                                                         (" | STOPPED: " + ledger.tripped) if ledger.tripped else ""))
    print("results in", out_dir)
    return 1 if ledger.tripped else 0


if __name__ == "__main__":
    sys.exit(main())
