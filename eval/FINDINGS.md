# Findings: where the pipeline fails today

This is the structural read on where extraction breaks, from the design and from running the
harness. The exact per-case rates depend on the model configured (`LLM_MODEL`) and vary run to
run, which is why the runner prints three runs and the variance; fill the table below from a
run against your model.

```
                 sample firms        generated firms
  recall           __ %                 __ %
  total match      __ %                 __ %
  review raised    __ %                 __ %
  perfect cases    __ / 8               __ / N
```

## Where it fails

**1. Quantity inference from words, not digits.** The hardest lines are the ones where the
quantity is implied rather than stated: "ongoing monthly" → 12, "quarterly" → 4, five K-1s
counted as the total (not minus the firm's free units). The schema tells the model to count the
total and never subtract free units, and pricing applies the free-unit rule in code, so the
split of responsibility is right. But the model still sometimes returns the already-discounted
count, or reads "quarterly" as 1. These show up as `wrong quantity` misses on T2, and the total
then misses by exactly one unit's price.

**2. Implied services are under-detected.** A mid-year move between states implies an extra
state return (a7); "a bit of consulting on the side" implies a sole-proprietor business. These
are never named with a service word, so a literal extraction misses them. This is the most
common recall miss on the adversarial set, and the one with real revenue impact — an unbilled
service.

**3. The line/review boundary is a judgment call the model makes inconsistently.** "Bookkeeping
next year, but not now" (t3) should be neither a line nor, strictly, a review — but a model may
put it in either. Vague quantities (a3) should go to review rather than be guessed; whether the
model raises them or silently drops them varies. The evidence-grounding check catches an
*invented* line, but it cannot catch a defensible-but-wrong routing decision.

## The first two changes I would make

**1. Give quantity-bearing phrases their own resolution step.** Today one model call does
extraction, routing and quantity reading at once. I would add a second, cheap, deterministic
pass over just the matched line items: a small set of rules and a focused model prompt that
turns "quarterly", "monthly ongoing", "a handful" into a number or an explicit "unknown →
review", with the transcript span it came from. Quantity is where the total breaks, and it is
the most rule-like part of the task, so it is the highest-leverage place to stop trusting a
single free-form answer. It also makes the a3 "don't guess" behaviour explicit rather than
hoped-for.

**2. Add a coverage pass that looks for services the first pass may have missed.** After the
first extraction, make a second check that asks, service by service from the firm's catalogue,
"is there evidence in this transcript for this service?" — the inverse of the current
transcript-to-services direction. This directly targets the implied-service misses (the move,
the side business): a catalogue-driven sweep catches what a transcript-driven read skips,
because it forces every service to be considered. It costs one more model call per proposal,
which the import queue already absorbs.

## Stretch: LLM-as-judge on the evidence field

The evidence field is already checked mechanically (the quoted sentence must appear in the
transcript, within a sentence window, with numbers matching). An LLM judge could go further and
check that the evidence actually *supports* the line — that "I sold both rentals" is not
accepted as evidence *for* a rental line. I would trust it only as a flag that moves a line to
review, never as something that removes a line automatically: a judge that can delete lines is
a second place for a model mistake to become a wrong price, and the whole design keeps model
output away from the final number. So: judge advises, a person decides.
