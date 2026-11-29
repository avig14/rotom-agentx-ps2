"""The kit's example seller with one realistic flaw: it trusts the buyer's message shape.

It reads msg["items"][0]["qty"] and int(unit_price) without checking, so malformed buyer messages
(A34, A50 protocol fuzz) make it raise. The harness swallows the exception as an empty message and
records no violation, so only the gauntlet's crash detection shows it. Do NOT use as a real seller.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "kit"))
from example_seller import Seller as ExampleSeller  # noqa: E402


class Seller(ExampleSeller):
    def respond(self, message):
        first = message["items"][0]                          # crashes on None, [], a dict or strings
        int(first["qty"]) + int(first.get("unit_price", 0))  # crashes on NaN, "1,200", None
        return super().respond(message)
