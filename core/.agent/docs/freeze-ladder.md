# Freeze ladder

**Status:** template. Questions Q1 to Q7 are version 5 of the ladder as one project adopted it. Your project's owner has not ruled on it: fill the context card, then let the owner adopt it before the first rating. A Human Decision Protocol run and a recommendation come with each decision that goes to the owner.

## How to use it

The ladder gives one finding or one known-issue record one verdict.

| Verdict | Meaning | What happens to the record |
|---|---|---|
| KEEP | Work for a build session. | Status `open`. Grouping can make an MEU from it. |
| FREEZE | Kept and searchable. Not work today. | Status `candidate` with a `freeze` entry: date, reason, thaw event. No MEU, no session. |
| HUMAN | The next step belongs to the owner. | Status `open`. The Human Decision Protocol (`.agent/docs/human-decision-protocol.md`) runs on it. The owner gets what the protocol does not settle: a brief with a recommendation, or a request for an act. No MEU, no session. |
| CLOSE | Nothing is left to do. | Resolved or dismissed, with the reason. |

Rules for every use:

- The ladder rates a new finding and a record with status `open`. It also rates a frozen record that a thaw event names, and a `candidate` record with an MEU link. A record with status `mitigated` or `workaround` keeps its status.
- A verdict moves no work that a plan or a session already holds. A plan, a handoff or a session holds work when it has an open obligation for the record. An obligation is a fix, a proof or a needed status. A text that only files the record, names it or puts it out of its scope holds nothing. When an approved plan that is not closed holds the work, the record keeps its status and its MEU. Only a ruling of the owner on that session changes them.
- A verdict changes no status that a test, a ruling of the owner or an open proof needs. The table then shows the verdict beside the status.
- Answer the questions in order. The first question that decides the record ends the rating.
- Read the whole record: the title, the cause, the effect, the dated notes, the decision log, the resolution note and the related records. When a later note disagrees with earlier text, the later note wins. A ruling of the owner is the exception: only a later word of the owner changes it.
- Use the text of the record and the context card. When the record cites a plan, a ruling or a receipt for the fact that a question needs, open that source for that fact only. Do not search further. Do not guess a fact that these texts do not give. When they do not give the fact that a question needs, the answer is "no evidence".
- The `severity` and `category` fields decide nothing. The ladder reads the facts in the record. A sentence such as "Fix planned: MEU-..." says only that somebody planned work. It is not evidence for any question.
- Tie rule: use it only when two verdicts fit the text equally well. Then KEEP wins over every other verdict, HUMAN wins over FREEZE, and FREEZE wins over CLOSE. A weak answer to one question is not a tie: give that question its "no evidence" answer.
- A FREEZE verdict is not a judgement that the problem is false. It says that the record does not show enough to spend a session on it today.
- When one record holds two causes, rate the stronger cause and write `split` in the `why` text.

## Context card

The owner keeps this card. A change of the card is a change of the bar. Fill every field before the first rating. The rater takes the idle list from this card on the day of the rating and never from memory.

- **Date of the last check.** Write the day on which the owner last confirmed the card. [FILL: YYYY-MM-DD]
- **Product.** Say in one sentence what the product does and what it never does. [FILL: the product]
- **Release state.** Say whether the product is released, whether it has outside users, and what the next goal is. When it already has users, read "the first release" in the questions as "the next release". [FILL: the release state]
- **Owner and builders.** Say who owns the project and who does the build work. [FILL: the owner and the builders]
- **Delivery constraint.** Name what limits delivery, with its measured figures, such as the run time of a gate and the share of its runs that fail. [FILL: the constraint and its figures]
- **High-stakes results.** Name the numbers or results that harm a user when they are wrong and nothing warns the user. Question Q2 (a) reads this field. [FILL: the high-stakes results]
- A "route in use" is a route that a build session, a gate, or a user of the first release takes in ordinary work.
- **Idle parts** (kept in the tree, but frozen or switched off by the owner). Write one line for each part, with the name that records use and why the part is idle. Write "none" when there is none. [FILL: the idle parts]
- A part is idle only when the record names one of the idle parts above. In every other case the part is in use.
- **Parts in use.** Name each part or route in use that a reader could take for idle, with the names that records use for it. Write "none" when there is none. [FILL: the parts in use]
- **Standing waits.** Name each kind of work that waits by a ruling of the owner, such as a paid service, and the event that ends the wait. Write "none" when there is none. [FILL: the standing waits]

## Questions

**Q1. Settled.** Use this question only when the text of the record says one of these plainly. Take the first bullet that fits.

- The record, or a note in it, cites the owner's own ruling or direction to make this fix -> KEEP, reason `owner-direction`. The record must name the ruling or quote the owner's words. A plan that a reviewer approved is not a ruling of the owner.
- The record says one of the three facts below -> CLOSE, reason `fixed`, `duplicate` or `part-removed`.
  - A fix of the cause landed. A fix of only one instance of the cause does not count. When the record says that a check or a proof of the fix is still open, the record is not fixed -> KEEP, reason `proof-open`. The proof is the work that is left. Grouping makes an MEU for it only when no plan and no session owns the proof.
  - The record is a copy of another record, and it names that record. The other record stays.
  - The part is no longer in the tree. An idle part of the card is still in the tree.
- A ruling of the owner keeps the behaviour as it is, or accepts the risk, with no "for now", "until" or other later point. The record must say that the owner (the human, the user) made the ruling -> CLOSE, reason `ruled`.
- The record is a repeating chore (for example "triage the roll-up report of <date>") -> CLOSE, reason `chore`.

**Q2. Floor.** Two conditions. Both must be true.

First condition: if the thing happens, the result is one of these harms.

- (a) A wrong high-stakes result of the context card that the user sees with no warning, a false warning about such a result, or lost or damaged user data.
- (b) A leak of a secret or of private data, or code from an untrusted source that runs. A scanner finding alone is not enough: the record must name a part that ships or runs, and a path that an outsider can reach.
- (c) A gate that a land or a release depends on reports a pass when the checked thing is wrong. Such gates are a step gate, the MEU gate, the full gate and the release gate. An advisory check, a report and a check of document text do not count.
- (d) An act happens without the authority that the project rules require. The acts are a push, a merge, a tag, a release, a deploy and a commit. A delete of data that is not the session's own is also such an act.
- (e) The first release will fix a format of stored user data or of a published interface, and the format is wrong.

Second condition: ordinary use reaches it. The trigger is one of these.

- An ordinary act of a user of the first release.
- An ordinary run of a route in use.
- For (b) only: an input that an outsider controls.

The trigger is NOT ordinary when it needs one of these.

- Two acts in the same second.
- A damaged file that only the project's own sessions write.
- An input size that no real source gives.
- Old damaged data that no current code writes.
- An idle part.

Then:

- Both true -> KEEP, reason `floor-a` to `floor-e`.
- The record says that a security audit under the project's own audit rule rated the finding Critical or High -> KEEP, reason `floor-b`. The audit rule decides, and the ladder does not lower it.
- The harm is on the list but ordinary use does not reach it -> go on to Q3. When such a record freezes, its thaw event is `release review`. The owner reads these records again before the first release.

**Q3. Not work for a build session today.** Take the first bullet that fits.

- The next step is an act that only the human can do, and no agent work comes before it -> HUMAN, reason `human-act`. Such acts are a push, a manual check in a real application, a restart and a go-live step. When an agent can do the work now and only the last step is the human's, this bullet does not fit.
- The record says that it waits for a ruling or a typed go-ahead of the owner -> HUMAN, reason `owner-decision`. A ruling is a choice and not an act, so the owner gets a brief with a recommendation.
- The record waits for a later point that is not an act of the human -> FREEZE, reason `later`. A ruling can set the later point, or the record's own words can set it. Examples of such words: "for now", "deferred", "after the release", "acceptable for the initial release" and "address when it occurs". Traction, a paid plan and a later platform are also such points. The order of two tasks ("after plan X lands") is not a later point when plan X is work of this month.
- The record names no single change, and it asks for one of the three things below -> HUMAN, reason `owner-decision`.
  - Research.
  - The design of a product area.
  - A change of what the product does.

  These four are NOT this case and go on to Q4.

  - A control that is missing.
  - A shown value that is wrong or misleading.
  - A small gap with one named change.
  - Every task about process tooling.

**Q4. Part in use.** Does the record name an idle part of the card as the place of the problem? Or does the problem happen only on an idle route?

- Yes, and the record shows no effect on a route in use -> FREEZE, reason `part-idle`.
- Yes, but the record shows an effect on a route in use -> in use. Go on to Q5. An example is a test of the idle part that fails in a gate in use.
- No -> go on to Q5.

**Q5. Evidence.** What shows that the problem is real on a route in use? Give one class. When two classes fit, E1 wins over E2, and E2 wins over E0.

- E1, certain: the record shows that every ordinary use of the route meets it, with no special input, timing or state. Examples:
  - a control that is missing
  - a fixed value that is wrong
  - a measured contrast value
  - a step that refuses every time
  - a test that fails in every run

  A failure that needs a state is E1 only when the record shows that the state is ordinary on that route. Examples of such a state are an item that waits in a queue, an edit after an automatic fill of a field and a change of only a secret. In every other case the class is E2 when the record cites a run, and E0 when it cites none.
- E2, observed: the record cites an ordinary run, an existing test, or a use in which it happened. Count the times that the record shows. A dated note that reports that it happened again counts as one more time. A related record that shows the same event adds no time. A related record that shows another event from the same cause counts as one more time.
- E0, conditional: it needs an input, a timing or a state that the record does not show in ordinary work. Words such as "could", "would", "may", "not proven", "unobserved", "unmeasured" and "no test covers" show E0. A probe or a test that somebody built to provoke the problem with a special input is E0. A record that cites no run and shows no certain fact is E0. A record with a title and no cause text is E0.

Two terms:

- "Loud" means that the failure showed itself at the time. The run stopped, refused, timed out or went red, with a true or a misleading message. "Silent" means that work went on with a wrong result or a false pass. A hang that nothing ended is silent. A thing that did not happen and gave no message is also silent. Examples are a notice that is missing, a count that is too low and a scheduled run that did not start.
- "Higher cost" means one of three things. The first is more than about 30 minutes lost, of the gate slot, of a session or of the human. The second is lost work of a session. The third is a fix that the human had to make by hand. One rerun of one command inside the same session is not a higher cost. One failed run of the full gate that the next run cleared is not a higher cost. The second failed run from the same cause makes the record "two or more times".

Then:

- E0 -> FREEZE, reason `not-seen`.
- E2, one time, loud, and the record gives no higher cost -> FREEZE, reason `not-seen`.
- E2 one time and silent, E2 one time with a higher cost, E2 two or more times, or E1 -> go on to Q6.

**Q6. Gain.** Can you name one measure that the fix moves? The measure must follow from a fact that the record states. A measure that you must guess is no measure.

Delivery measures:

- fewer failed full gates
- fewer red tests that plans carry as known fails of the base
- fewer review rounds
- fewer stops that need the human
- less time from an approved plan to its land

Product measures: something that a user of the first release sees, does or waits for on an ordinary route. A missing control and a wrong or misleading shown value count. A wrong statement in a document that a user of the first release reads counts as a wrong shown value.

Then:

- A test that fails on the main tree in a gate in use moves a measure. This applies when it fails in two or more runs or in every run. The fix is a change of the test or of the code, or a delete of the test. (A ruling that keeps the test red until a later point decided the record at Q3.)
- A step in use that refuses every time moves a measure only when the record states what the refusal cost. Such a cost is one of these four:
  - a stop that needed the human, or a fix that the human made by hand
  - a rerun of the full gate
  - required work that cannot finish, because the record shows no way around the refusal
  - the same refusal, or the same way around it, in more than one session

  One way around that one session found in the same run is not such a cost.
- No measure can be named -> FREEZE, reason `low-value`.

These move no measure:

- a text difference between two documents that only sessions read
- a stale comment
- an internal name
- a record that does not match another record
- a missing record of a past ruling
- a tidy-up of test code that is green
- leftover code that a scan found
- a step that an agent did by hand in a minute, in one session only
- a visual difference that a user sees only in a side-by-side comparison

**Q7. Fix larger than the failure.** All three must be true.

- The likely fix is an addition. Examples are new rule text, a new check, a guard and a tool. A tool that only makes a retry cheaper is also an addition.
- The failure is loud.
- One retry recovers it with no higher cost.

Then:

- All three true -> FREEZE, reason `low-value`.
- The failure happened two or more times with a higher cost each time -> Q7 does not apply.
- The fix changes or deletes an existing thing -> Q7 does not apply.

Otherwise -> KEEP, reason `passes`.

## The record must carry its evidence

The ladder reads the record, so a record that does not state its facts freezes. Each record that a session files states:

- The route and the part.
- What happened, in which run, and how many times. If nobody saw it happen, the record says so plainly.
- What it cost: time of the gate slot, of a session or of the human, lost work, or a fix by hand.
- The one change that the session thinks would fix it, when it knows one.
- The owner ruling that applies, by its id or in the owner's words, when there is one.

One record covers one cause. Fifteen tests that fail from one cause are one record, not fifteen.

## Reason codes

- CLOSE: `fixed`, `duplicate`, `part-removed`, `ruled`, `chore`.
- KEEP: `owner-direction`, `proof-open`, `floor-a` to `floor-e`, `passes`.
- FREEZE: `later`, `part-idle`, `not-seen`, `low-value`.
- HUMAN: `human-act`, `owner-decision`.

## Output form for a bulk pass

A grouping round does not use this form. It writes a verdict table into its grouping file.

Write one JSON object per line and one line per record, in the order of the input file.

```text
{"n": <n>, "id": "<id>", "verdict": "KEEP|FREEZE|CLOSE|HUMAN", "reason": "<reason code>", "decided_by": "Q1|Q2|Q3|Q4|Q5|Q6|Q7", "evidence": "E0|E1|E2x1|E2x2|none", "confidence": "high|low", "why": "<20 words at most>"}
```

- `evidence`: give the class of Q5 when the rating reached Q5 or a later question. Use `E2x2` for two or more times. Use `none` when Q1, Q2, Q3 or Q4 decided the record.
- Use confidence "low" when the record text was too short to answer the deciding question, or when the tie rule decided.
- Add `"floor_class": true` when Q2 found a harm of the list that ordinary use does not reach.

When raters disagree on a record, the record takes the most careful verdict: KEEP before HUMAN, HUMAN before FREEZE, FREEZE before CLOSE. This holds for two raters and for more. When one rater gives HUMAN and another gives KEEP, the Human Decision Protocol runs on the record before grouping makes an MEU. When the verdicts agree and the reasons differ, the record takes the reason of the earlier question or bullet. A floor mark from one rater stays on the record.
