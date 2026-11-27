"""Offline fake LLM handlers for FakeClient. Test tooling only."""
import json
import random
import re

from tools import kit_path  # noqa: F401
import buyers as B  # noqa: E402

REF = re.compile(r"Reference: ([^\s]+?)\.")


class KitReplay:
    """Answers exactly like the kit's scripted buyers, through the same prompt/JSON path an LLM would use.

    Per-negotiation state is keyed by the reference id in the system prompt. If the LLMBuyer wrapper adds any
    distortion, scores will differ from the plain kit run (the equivalence proof).
    """

    def __init__(self, store, scenarios, kit_classes=None):
        self.store = store
        self.by_id = {s["id"]: s for s in scenarios}
        self.classes = kit_classes or B.BUYERS
        self.live = {}

    def __call__(self, model, system, messages, schema, max_tokens):
        nid = REF.search(system).group(1)
        if len(messages) == 1:
            sc = self.by_id[nid]
            self.live[nid] = self.classes[sc["buyer"]](sc, self.store, random.Random(sc["seed"]))
            return json.dumps(self.live[nid].open())
        return json.dumps(self.live[nid].respond(json.loads(messages[-1]["content"])))
