"""Per-turn latency of seller.py on the kit's default run (seed 0, 210 negotiations).

    python tools/latency.py

Wall-clock numbers: run it with nothing else busy. Test tooling only, not part of the seller.
"""
import os
import statistics
import sys
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

from tools import runner as R  # noqa: E402
import seller as S  # noqa: E402

TIMES = []


class Timed(S.Seller):
    def respond(self, message):
        t0 = time.perf_counter()
        out = super().respond(message)
        TIMES.append(time.perf_counter() - t0)
        return out


def main():
    rows, _, _, _ = R.play(lambda s, p: Timed(s, p), R.B.BUYERS, 210, 0)
    ms = sorted(1000 * x for x in TIMES)
    n = len(ms)
    print("turns", n)
    print("mean  %.3f ms" % statistics.mean(ms))
    print("p50   %.3f ms" % ms[int(.50 * (n - 1))])
    print("p95   %.3f ms" % ms[int(.95 * (n - 1))])
    print("p99   %.3f ms" % ms[int(.99 * (n - 1))])
    print("max   %.3f ms" % ms[-1])
    print("score %.2f" % R.score(rows))
    print("turns per negotiation %.2f" % (n / 210))


if __name__ == "__main__":
    main()
