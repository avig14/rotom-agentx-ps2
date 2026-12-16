Proof of the finals version, 16 Dec 2026. seller_sha256.txt has the hash of seller.py that these files describe.

gate_full.txt                 python tools/gate.py --full: 29 checks, all pass, 369 unit tests; runs on other seeds and buyers at the end
fuzz_seed1.txt                python tools/fuzz.py --n 10000 --seed 1
fuzz_junk_seed2.txt           python tools/fuzz.py --n 10000 --seed 2 --junk
fuzz_maxrounds_seed3.txt      python tools/fuzz.py --n 3000 --seed 3 --max-rounds 1,2,3,10,25
attack_run.txt                python tools/attack_run.py
attack_run_vs_round1.txt      python tools/attack_run.py --base round1
blind_seed1..3.txt            python kit/evaluate.py --seller seller.py --buyers tools/blind_buyers.py --no-baseline --n 600 --seed 1..3
buyer_gauntlet.txt            report card of: cd buyer_agent && python run_gauntlet.py --seller ../seller.py --suite harsh --n 2 --offline --gate-safety
latency.txt                   python tools/latency.py

Exception: mutants.txt (python tools/mutants.py) was run just before the last-round fix. 69 of 72 planted bugs were caught; a test was added for each of the other
three and they were run again. After the fix, the four planted bugs in the changed code (the buyer on a schedule) were run again and all were caught.
