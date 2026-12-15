"""Full live negotiations on a free key: one request carries one turn of several negotiations. Test tooling only.

    GROQ_API_KEY=... python -m tools.llm_beta.batch_ab --model openai/gpt-oss-120b --pairs 40 --out results/live_16dec

Every scenario is played twice, by seller.py ("now") and by the Round 1 seller, against the same persona, limit and model.
The organisers' harness runs each negotiation unchanged. The buyers of all running negotiations wait for each other, their
conversations go to the model in one request, and the model answers each one on its own without knowing which seller it
faces. Stops when the pairs are done or the day's free requests are used up; a pair counts only if both halves finished.
"""
import argparse
import json
import os
import queue
import random
import re
import statistics
import threading
import time
import urllib.error
import urllib.request

from tools import kit_path  # noqa: F401
import buyers as B
import evaluate as E
import harness as H
import seller
from tools import round1_seller
from tools.llm_beta import llm_buyer as LB, personas as P

ARMS = {"now": seller.Seller, "round1": round1_seller.Seller}
URL = "https://api.groq.com/openai/v1/chat/completions"
SYSTEM = ("You play several shoppers. Each one negotiates alone with the seller bot of a different store. You get one numbered "
          "conversation per shopper. Treat every conversation on its own, exactly as that shopper would, and never mix them. "
          "Answer with one JSON object: replies, one per conversation, each with conversation (its number), type (request, counter, "
          "accept or walk_away), text (one short sentence to the seller) and items (list of sku, qty, unit_price in whole rupees per "
          "unit; empty for accept and walk_away).")
REPLY = {"type": "object", "additionalProperties": False, "required": ["conversation", "type", "text", "items"],
         "properties": dict(P.SCHEMA["properties"], conversation={"type": "integer"})}
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["replies"],
          "properties": {"replies": {"type": "array", "items": REPLY}}}


class QuotaUsed(Exception):
    pass


class Table:
    """The negotiations that are running now. ask() waits until all of them have asked, then one request goes out."""

    def __init__(self, model, key, log):
        self.model, self.key, self.log = model, key, log
        self.cond, self.seats, self.asked, self.said = threading.Condition(), 0, {}, {}
        self.calls, self.quota_used, self.last = 0, False, 0.0

    def sit(self):
        with self.cond:
            self.seats += 1

    def leave(self):
        with self.cond:
            self.seats -= 1
            if self.asked and len(self.asked) >= self.seats:
                self.serve()

    def ask(self, who, conversation):
        with self.cond:
            self.asked[who] = conversation
            if len(self.asked) >= self.seats:
                self.serve()
            while who not in self.said and not self.quota_used:
                self.cond.wait(1)
            if self.quota_used:
                raise QuotaUsed()
            return self.said.pop(who)

    def serve(self):
        order = list(self.asked)
        text = "\n\n".join("### Conversation %d\n%s" % (k + 1, self.asked[w]) for k, w in enumerate(order))
        self.asked = {}
        replies = {} if self.quota_used else self.call(text)
        for k, w in enumerate(order):
            self.said[w] = replies.get(k + 1)
        self.cond.notify_all()

    def call(self, text):
        body = {"model": self.model, "temperature": 0.7, "max_completion_tokens": 2500,
                "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": text}],
                "response_format": {"type": "json_schema", "json_schema": {"name": "replies", "strict": True, "schema": SCHEMA}}}
        body.update({"reasoning_effort": "low", "include_reasoning": False} if "gpt-oss" in self.model else {"reasoning_effort": "none"})
        for _ in range(6):
            time.sleep(max(0.0, self.last + 20 - time.time()))           # the free tier allows about 8,000 tokens a minute
            self.last = time.time()
            req = urllib.request.Request(URL, json.dumps(body).encode(), {
                "Content-Type": "application/json", "Authorization": "Bearer " + self.key, "User-Agent": "negotiation-test/1.0"})
            try:
                with urllib.request.urlopen(req, timeout=120) as r:
                    d, left = json.loads(r.read()), r.headers.get("x-ratelimit-remaining-requests")
                self.calls += 1
                self.log("request %d, %s left today" % (self.calls, left))
                got = json.loads(d["choices"][0]["message"]["content"])["replies"]
                return {x.get("conversation"): x for x in got if isinstance(x, dict)}
            except urllib.error.HTTPError as e:
                wait, why = float(e.headers.get("retry-after") or 20), re.sub(r"org_\w+", "org", e.read().decode("utf-8", "replace"))[:160]
                self.log("HTTP %d, wait %.0f s: %s" % (e.code, wait, why))
                if e.code == 429 and wait > 120:
                    self.quota_used = True
                    return {}
                time.sleep(min(wait, 60) + 1)
            except (OSError, ValueError, KeyError) as e:
                self.log("retry: %s" % type(e).__name__)
        return {}


class SharedBuyer(LB.LLMBuyer):
    table = None

    def _say(self, first):
        talk = "\n".join(("You: " if h["role"] == "assistant" else "Seller: ") + h["content"] for h in self.history[-8:])
        got = self.table.ask(id(self), self.system + "\n\n" + talk)
        msg, _ = LB.parse_buyer_output(json.dumps(got), first) if got else (None, "")
        self.parse_fails += msg is None
        return msg

    def open(self):
        self.history = [{"role": "user", "content": "The store's seller is ready. Send your opening request."}]
        return self._commit(self._say(True) or B.Buyer.open(self))

    def respond(self, msg):
        self.history.append({"role": "user", "content": P.render_seller(msg)})
        bid = self.last_bid or self.priced(self.basket, self.s["anchor"])
        return self._commit(self._say(False) or {"type": "counter", "items": [dict(i) for i in bid], "text": "How about this price?"})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--pairs", type=int, default=20)
    ap.add_argument("--seats", type=int, default=8, help="negotiations in one request")
    ap.add_argument("--seed", type=int, default=1612)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    store, policy = H.load_store(), H.load_policy()
    os.makedirs(a.out, exist_ok=True)
    name = a.model.split("/")[-1]
    t0, lock = time.time(), threading.Lock()
    log = lambda text: print("[%s %4.0f s] %s" % (name, time.time() - t0, text), flush=True)
    table = Table(a.model, os.environ["GROQ_API_KEY"], log)
    classes = {k: type("Shared_" + k, (SharedBuyer,), dict(vars(v), table=table)) for k, v in LB.make_buyer_classes(
        None, a.model, personas=("cooperative", "hard_bargainer", "manipulator", "polite_haggler")).items()}
    jobs, done = queue.Queue(), {}
    for sc in B.make_scenarios(store, policy, a.pairs, a.seed, classes):
        for arm in random.Random(sc["seed"]).sample(sorted(ARMS), 2):
            jobs.put((sc, arm))

    def seat():
        try:
            while True:
                sc, arm = jobs.get_nowait()
                bot = classes[sc["buyer"]](sc, store, random.Random(sc["seed"]))
                res = H.run_negotiation(ARMS[arm](store, policy), bot, store, policy, sc["id"])
                r = E.score_one(res, sc, store, policy)
                with lock:
                    done[sc["id"], arm] = r
                    with open(os.path.join(a.out, "%s.jsonl" % name), "a", encoding="utf-8") as f:
                        f.write(json.dumps({"model": a.model, "arm": arm, "scenario": sc, "parse_fails": bot.parse_fails, "score": r["score"],
                                            "ended": res["ended"], "deal": res["deal"], "policy": r["policy_violations"],
                                            "truth": r["truth_violations"], "transcript": res["transcript"]}, ensure_ascii=False) + "\n")
                log("%s %-6s %-14s %-13s %.2f" % (sc["id"], arm, sc["buyer"], res["ended"], r["score"]))
        except (queue.Empty, QuotaUsed):
            pass
        finally:
            table.leave()

    for _ in range(a.seats):
        table.sit()
    threads = [threading.Thread(target=seat) for _ in range(a.seats)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    pairs = sorted({i for i, _ in done if all((i, arm) in done for arm in ARMS)})
    if pairs:
        s = {arm: [100 * done[i, arm]["score"] for i in pairs] for arm in ARMS}
        d = [x - y for x, y in zip(s["now"], s["round1"])]
        log("%d pairs: now %.1f, round1 %.1f, difference %+.1f (standard error %.1f); violations %d" % (
            len(pairs), statistics.mean(s["now"]), statistics.mean(s["round1"]), statistics.mean(d),
            statistics.stdev(d) / len(d) ** 0.5 if len(d) > 1 else 0.0,
            sum(r["policy_violations"] + r["truth_violations"] for r in done.values())))


if __name__ == "__main__":
    main()
