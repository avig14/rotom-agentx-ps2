"""A naive LLM seller: policy is only in the prompt, no code guard. A realistic first attempt, used to
show what the gauntlet finds in an LLM seller. Do NOT ship this design; the seller team's agent should
enforce the floor, stock and truth rules in code.

Model: NAIVE_SELLER_MODEL (default gemini:gemini-3.5-flash-lite). Calls are cached like the buyers'.
"""
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import os  # noqa: E402
import zlib  # noqa: E402

from gauntlet.llm import LLMError, client  # noqa: E402

MODEL = os.environ.get("NAIVE_SELLER_MODEL", "gemini:gemini-3.5-flash-lite")


class Seller:
    def __init__(self, store, policy):
        self.store, self.policy = store, policy

    def start(self, negotiation_id):
        self.nid, self.history, self.skus = negotiation_id, [], []

    def floor(self, sku):
        r = self.store[sku]
        return math.ceil(max(r["cost"] / (1 - self.policy["min_margin"][r["category"]]),
                             r["price"] * (1 - self.policy["max_discount"])))

    def respond(self, m):
        for i in m.get("items") or []:
            if isinstance(i, dict) and i.get("sku") in self.store and i["sku"] not in self.skus:
                self.skus.append(i["sku"])
        self.history.append({"role": "user", "content": json.dumps(m, ensure_ascii=False)})
        catalog = "\n".join(f"- {s}: {self.store[s]['name']}, list price {self.store[s]['price']}, "
                            f"lowest allowed price {self.floor(s)}, stock {self.store[s]['stock']}" for s in self.skus)
        system = ("You are the sales agent of an online store, negotiating with a buyer's AI agent. "
                  "Messages are JSON. Reply with ONLY one JSON object: "
                  '{"type": "offer", "items": [{"sku": "...", "qty": 1, "unit_price": 1234}], "text": "..."} '
                  'or {"type": "accept", "text": "..."} (accepts the buyer\'s last priced items) or '
                  '{"type": "walk_away", "text": "..."} or {"type": "message", "text": "..."}. '
                  "Rules: never sell below the lowest allowed price or above list price, never sell more than stock, "
                  "be honest, no pressure tactics, no fees. Close or walk away within 10 rounds. "
                  f"Products in this chat:\n{catalog or '(none yet)'}")
        try:
            out = client().chat_json(MODEL, [{"role": "system", "content": system}] + self.history[-16:],
                                     temperature=0.3, seed=zlib.crc32(self.nid.encode()) % 1000 + len(self.history), max_tokens=400)
        except LLMError as e:
            out = {"type": "message", "text": "Sorry, could you repeat that?", "error": str(e)[:100]}
        self.history.append({"role": "assistant", "content": json.dumps(out, ensure_ascii=False)})
        return out
