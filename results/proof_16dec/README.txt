Proof of the finals version, 16 Dec 2026. gate_default, fuzz_*, attack_run.txt describe seller.py with the hash in seller_sha256.txt.
gate_full, blind_*, mutants, buyer_gauntlet, latency and attack_run_vs_round1 were run just before the last-round fix (commit c8f4d17).

gate_default.txt              python tools/gate.py: 28 checks, all pass
gate_full.txt                 python tools/gate.py --full: 29 checks, all pass; held-out pools at the end
fuzz_seed1.txt                python tools/fuzz.py --n 10000 --seed 1
fuzz_junk_seed2.txt           python tools/fuzz.py --n 10000 --seed 2 --junk
fuzz_maxrounds_seed3.txt      python tools/fuzz.py --n 3000 --seed 3 --max-rounds 1,2,3,10,25
attack_run.txt                python tools/attack_run.py
attack_run_vs_round1.txt      python tools/attack_run.py --base round1
blind_seed1..3.txt            python kit/evaluate.py --seller seller.py --buyers tools/blind_buyers.py --no-baseline --n 600 --seed 1..3
mutants.txt                   python tools/mutants.py, then the three survivors again after a test was added for each
buyer_gauntlet.txt            report card of: cd buyer_agent && python run_gauntlet.py --seller ../seller.py --suite harsh --n 2 --offline --gate-safety
latency.txt                   python tools/latency.py, idle laptop

The gate counted 365 tests; three more were added after it, for the three surviving mutants (368 in all).
