"""Our agentic buyer bots, in the format the official evaluate.py expects (a BUYERS dict).

    cd kit
    python evaluate.py --seller ../seller/seller.py --buyers ../our_buyers.py --workers 8 --no-baseline

Set BUYER_SET=mirror (default: LLM versions of the 3 starter bots), stress, harsh, attacks, twins or all.
For suites, analytics and reports, use run_gauntlet.py instead.
"""
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "kit"))      # the kit's buyers.Buyer and harness
sys.path.insert(0, str(HERE))

from gauntlet import personas  # noqa: E402

BUYERS = {"mirror": personas.MIRROR, "stress": personas.STRESS, "harsh": personas.HARSH, "attacks": personas.ATTACKS,
          "twins": personas.TWINS, "all": {**personas.ALL, **personas.ATTACKS}}[os.environ.get("BUYER_SET", "mirror")]
