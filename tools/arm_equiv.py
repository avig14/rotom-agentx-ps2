"""Shows that the default seller equals the `ours_0.98` arm of the live-buyer tests.

    python tools/arm_equiv.py

The live-buyer runs (27 Nov) were played with `Seller(store, policy, {"acc_next": 0.98})` while the file still
defaulted to 1.0. The default is now 0.98. This replays the kit's default run (seed 0, 210 negotiations) three ways
and compares every negotiation score. Test tooling only.
"""
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

from tools import runner as R  # noqa: E402
import seller as S  # noqa: E402


def run(over):
    def make(store, policy):
        return S.Seller(store, policy) if over is None else S.Seller(store, policy, over)

    rows, _, _, _ = R.play(make, R.B.BUYERS, 210, 0)
    return [(r["id"], r["score"]) for r in rows], R.score(rows)


def main():
    default, s_default = run(None)
    arm098, s_098 = run({"acc_next": 0.98})
    arm10, s_10 = run({"acc_next": 1.0})
    print("default seller          %.2f" % s_default)
    print("override acc_next 0.98  %.2f   identical per negotiation to default: %s" % (s_098, default == arm098))
    print("override acc_next 1.0   %.2f   (the old default)" % s_10)
    print("default differs from 1.0 in %d of %d negotiations" % (sum(1 for x, y in zip(default, arm10) if x != y), len(default)))


if __name__ == "__main__":
    main()
