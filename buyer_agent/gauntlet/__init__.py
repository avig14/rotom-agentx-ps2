"""Buyer Gauntlet: agentic buyer bots and analytics for AgentX Challenge 2 (Selling to Machines)."""
import sys
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent / "kit"
if str(KIT) not in sys.path:
    sys.path.insert(0, str(KIT))
