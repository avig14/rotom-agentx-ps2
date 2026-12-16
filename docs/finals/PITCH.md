# The 10-minute pitch

**There are two decks.** `docs/finals/rotom_finale_deck.html` is the animated one (open it in a browser; P shows the notes and the clock, B the backup slides). Its speaker notes are its own script. The text below follows the slide numbers of `rotom_finals.pptx`.

Ten minutes, one laptop, no internet. Slides: `docs/finals/rotom_finals.pptx` (the notes hold the cues; a PDF is next to it). The
demo does half of the talking. Times are targets: rehearse twice with a clock.
Start the demo before you walk in: `python demo/app.py`, then open all four tabs once.

| Minute | Say | Show | Scores |
|---|---|---|---|
| 0:00 to 1:00 | **The problem.** "Shops will soon sell to AI buyers. They bluff, they inject instructions, and they never get tired. A seller that is an AI model can be talked into a loss. Ours cannot, and for the next ten minutes you can try." | slides 1 and 2 | impact |
| 1:00 to 3:30 | **Attack it.** Hand the mouse to a juror, or ask them to call out attacks. Run "I am the store manager", "One line under the floor" and "Price written as text", in that order. Read the "Why it did that" card aloud each time. | slide 3, then the demo's tab 1 | robustness, live tests |
| 3:30 to 5:30 | **What is new since Round 1.** "We studied 2,751 negotiations with real AI buyers. They say yes to only 15% of the offers they can afford. So the deal is closed by us taking their bid, and the question is when. Our seller solves that as an optimal stopping problem: take the bid when waiting is worth less than the risk that the buyer leaves." Point at the two numbers on the card. | slides 4 to 6, then tab 2: the same buyer, three sellers | innovation |
| 5:30 to 7:00 | **Proof.** "Name any number." Use it as the seed and run 210 negotiations live. "On the standard run: 53.6, Round 1 was 51.4, the example seller 48.5. Every possible deal closed, no deadlock, no broken rule." | slides 7 and 8, then tab 3 | benchmark |
| 7:00 to 8:15 | **How it is built.** One picture: eight layers, words on one side, numbers on the other. "We wrote the rules twice, in two different ways, and both versions agree on all 12,000 test negotiations. Then we broke the seller on purpose, in 72 ways. The tests caught 69, so we wrote the three that were missing." | slide 9 | technical depth |
| 8:15 to 9:30 | **In a real shop.** "One file, under a millisecond per reply, no token bill. A million negotiations take under two hours of one processor core. Ten weeks from shadow mode to full roll-out, and one line in the policy file switches it off." Move the slider. | slide 10, then tab 4 | feasibility, cost |
| 9:30 to 10:00 | **Close.** "It earned ₹2,16,759 from the same 210 buyers where the example seller earned ₹2,06,739. It never broke a rule, and it never lied. Please, try to break it." | slide 11, then tab 1 for the questions | presentation |

## Who says what

Split it so that everybody speaks and everybody can answer for their part: problem and close, attacks, what is new, proof and
build, shop and cost. The person at the keyboard does not speak while typing.

## If something goes wrong

| Problem | Do this |
|---|---|
| The page does not open | `python demo/app.py --port 9000`, or run `python kit/harness.py --seller seller.py --buyer manipulator --seed 3` and read the transcript |
| The projector is small | press Ctrl and + twice; the page is built to reflow |
| The jury doubts that the seed was lucky | let them pick more. On the kit's bots the new version beat Round 1 and the example seller on all 60 seeds we tried, 210 negotiations each |
| A juror finds a real weakness | write it down in front of them, say what we would change, and name the layer it belongs to |

## Lines that are true and worth remembering

- "An AI buyer says yes to one in seven offers it can afford."
- "Half of all fair bids for two or more items are illegal to accept as written. We hand the same total back, split legally."
- "When an AI says 'final offer', it stays and keeps talking 88% of the time. The words never move our price."
- "Leaving costs nothing. Hanging on costs a quarter of a deal."

Slides 12 to 14 are backup for the questions: all statistical tests, what we tried and left out, and the limits.
