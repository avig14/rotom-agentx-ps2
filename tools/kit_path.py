"""Locate the organiser kit (harness.py, evaluate.py, buyers.py, store.csv, policy.json).

Order: env var PS2_KIT, then a `kit/` folder inside this repo, then the sibling kit folder.
Importing this module puts the kit on sys.path so `import harness` works in tests/tools only.
The seller itself never imports the kit.
"""
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SIBLING = os.path.join(os.path.dirname(REPO), "ps2-selling-to-machines")


def kit_dir():
    for cand in (os.environ.get("PS2_KIT"), os.path.join(REPO, "kit"), _SIBLING):
        if cand and os.path.isfile(os.path.join(cand, "harness.py")):
            return os.path.abspath(cand)
    raise FileNotFoundError("kit not found: set PS2_KIT to the folder holding harness.py")


sys.dont_write_bytecode = True  # importing the kit must never leave a __pycache__ inside the read-only kit folder
KIT = kit_dir()
if KIT not in sys.path:
    sys.path.insert(0, KIT)
if REPO not in sys.path:
    sys.path.insert(0, REPO)
