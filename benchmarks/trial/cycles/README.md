# Distinct words in a burst

Experimental graph study on a separate branch. This code is outside the 0.11.0 CLI and its proof inventory.

After reset, select one bank freely. The next choice locks a two-bank region. Either member may then appear in any order as often as desired. A denial can end the burst at any time and persists until reset. A low sticky sample can rule out single-word errors on both members of a region, even after an arbitrarily long burst. Every pair of bank words can share one sample. Charging every occurrence forces a scalar price to be zero for each recurring word.

The prototype associates a set of reserved words and a numeric limit with each state. Charge the next word and the destination reserve only where they are absent from the source reserve. This bounds the number of distinct bank words seen in any segment. A low reading charges its distinct bank words. A high reading can detect at most one missed denial, priced at the full limit.

No segment in this family contains more than three distinct bank words. Testing every Boolean replacement requires every word to occur, including denial. A complete test therefore needs one reset per three banks, rounding up, together with one active clock per word. It needs a low or direct observation for each group and a separate one for the denial.

Run `PYTHONPATH=src python3 -B benchmarks/trial/cycles/study.py --native` after building both native checkers. The experiment checks three ordinary Rattle questions about the test and a fourth about the reserve inequalities. AnTT studies the counting rule and a separate two-state example. The host still constructs the graph and relates the concrete questions to the general theorem. This pilot starts with a finite graph and makes no RTL claim.
