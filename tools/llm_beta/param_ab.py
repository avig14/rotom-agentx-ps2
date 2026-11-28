"""Live A/B of one seller parameter on stock-short scenarios, with the LLM buyers of this rig (the LLM writes its
own items). Same seller.py, arm 'off' = parameter overridden, arm 'on' = default. Needs GROQ_API_KEY or GEMINI_API_KEY.

    python -m tools.llm_beta.param_ab --model qwen/qwen3.8-27b --n 10 --param short_note=false --out results/x

Used on 28 Nov for results/live_ab_28nov/reminder_test_* and first_note_test_*.
"""
import argparse
import importlib.util
import json
import os

from tools import kit_path  # noqa: F401
import buyers as B
import harness as H
from tools.llm_beta import client as C, llm_buyer as LB, run_beta as RB

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--n", type=int, default=10)
    ap.add_argument("--param", required=True, help="name=json_value, e.g. short_note=false")
    ap.add_argument("--seed", type=int, default=950)
    ap.add_argument("--cap-usd", type=float, default=3.0)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    name, _, val = a.param.partition("=")
    spec = importlib.util.spec_from_file_location("seller_ab", os.path.join(REPO, "seller.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    store, policy = H.load_store(), H.load_policy()
    os.makedirs(a.out, exist_ok=True)
    ledger = C.Ledger(a.cap_usd, os.path.join(a.out, "calls.jsonl"))
    client = C.GeminiClient(ledger) if a.model.startswith("gemini") else C.GroqClient(ledger, pace_tpm=RB.GROQ_PACE_TPM)
    classes = LB.make_buyer_classes(client, a.model, "natural", [])
    short = lambda sc: any(store[i["sku"]]["stock"] > 0 for i in sc["items"]) and \
        any(i["qty"] > store[i["sku"]]["stock"] for i in sc["items"])
    scen, seed = [], a.seed
    while len(scen) < a.n:
        scen += [dict(s, id="short-%d-%s" % (seed, s["id"])) for s in B.make_scenarios(store, policy, 40, seed, classes) if short(s)]
        seed += 1
    arms = {"off": lambda st, po: mod.Seller(st, po, {name: json.loads(val)}), "on": lambda st, po: mod.Seller(st, po)}
    records, aborted = RB.run_arms(arms, scen[:a.n], classes, store, policy, ledger, a.out, 2)
    print("played", len(records), "aborted", len(aborted))


if __name__ == "__main__":
    main()
