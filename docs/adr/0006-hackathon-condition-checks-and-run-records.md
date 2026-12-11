# ADR 0006 — Hackathon: engine-checked conditions, held-to-own-checks verification, Deep Agents in the team loop, run records

Status: accepted for the hackathon build (2026-12-11). Branch `hackathon`. Builds on ADR 0005.
Which contract is the operating default is decided by the frozen-set results and recorded in `docs/hackathon/report.md`, not here.

## Context

ADR 0005 split the work: the engine states verified facts, the Agent judges. Phase 5 (`phase5-staff-v5`) removed the formal causes of the hold bias: every guidance item got a ref, schema errors were answered inside the tool loop, and an integrity finding got one review turn.

Run on the frozen Phase 5 set (33 cases, 27 from a real broadcast record, qwen3:8b, two runs), v5 still failed where the director's guidance contains a condition on the score:

- it took a run that had ended ("longest run so far: 4") for the current run and declared "four in a row" met;
- it read a restriction whose condition is not met ("open a task only when …") as "does not apply", left it out of both lists, and acted on the focus item;
- it stayed silent on an open issue with unverified evidence.

Rejection-lesson cases were 8 of 14. Requests were not truncated (largest request 2,389 tokens, context 4,096). The model reads the director's sentence correctly more often than it evaluates it correctly.

Separately, the team loop (schedule → per-player preparation → approval → delivery → follow-up) had no model in it. Per-player material came from a fixed template, so the director's philosophy could not change what a player prepares first.

## Decisions

1. **Reading stays with the Agent, arithmetic goes to the engine** (`crewus/judgment6.py`, contract `phase6-staff-v6`, opt-in).
   The Agent translates a written score condition into `check_condition(guidance_ref, quantity, comparison, value, guidance_says)`. Quantities are the current situation only (points in a row now, lead, score reached), read from the engine's fact envelopes. `guidance_says` is the Agent's reading of the sentence: a task when the condition is true, a task only when it is true, or no task when it is true. The engine answers whether that item supports a task now, is against one, or neither. Nothing is evaluated on unverified evidence.
2. **The verifier holds the Agent to its own checks.** An item its own check found against a task must be listed as against; an item whose condition was false cannot be listed as support; an item that states a number must have been checked, or declared not to be a score condition. Two conditions on one item with different results are left to the Agent, because the server cannot know whether the director wrote "and" or "or".
3. **The focus item is a topic, not a trigger.** An action supported only by the focus is a finding.
4. **Silence needs verified evidence.** Silence on an open issue whose evidence is not usable is a finding (the mirror of v5's rule for hold).
5. **The coach's own numbers are not claims about the match.** A number written in a guidance item, or sent as a threshold to `check_condition`, is not checked against the score facts. For an action every specific claim check (run length, score pair, margin, scoring team) still applies to the whole text.
6. **The server still never picks the decision.** A finding leads to one review turn in the same conversation, then to a held output. The first pass and the reviewed output are both recorded. Stored judgments are recomputed: a condition check the engine would answer differently is refused at storage.
7. **Deep Agents in the team loop** (`crewus/crew_agent.py`). For each player and match the Agent selects one measured item to focus on and up to three written guidance items, by ref. The server composes the player's material from the verified text of those refs, so no number or coaching sentence shown to a player is written by a model. The model runs before the job is claimed and outside any transaction; one run per distinct input (`scope_hash` + contract). An output that fails verification is not used: the template is shown and labelled as held.
   - `crew-prep-v1`: priority order stated in the prompt, verifier checks refs and consistency.
   - `crew-prep-v2` (opt-in): every director philosophy item must be assessed as setting this player's focus or not applying, each one is checked through `check_player_condition` against the player's record trends, the Agent is held to that result, and the focus must be of the skill the item it listed puts first.
8. **Run records** (`crewus/runlog.py`, table `ag_run`, `GET /api/agent-runs`). One record per run: run id, time, input event, user and role, data read, tool calls with results, references, applied guidance, judgment state (INTERVENE, SILENT, DEFER, guard states), who decided (agent, server guard, safe hold), output, approval, delivery, follow-up, model, contract, latency, tokens. LangSmith is not connected; the records are local structured files and say so.
9. **Evaluation protocol.** Each contract is committed before its unpublished set is run: the Phase 5 set before v5, the hackathon judgment set (33 cases) before v6, the second preparation set (8 cases) before `crew-prep-v2`. Sets a contract's design has seen are reported as development sets, never as the adoption result. Model output and service outcome are reported in separate columns and never added.

## Consequences

- One more tool call per written condition: more tokens and a few more seconds per judgment on the local model.
- The Agent can still misread a sentence (wrong quantity, wrong `guidance_says`). The check makes that reading explicit and recorded, so the director sees "opponent points in a row now 2, needs ≥ 4, not met" next to the decision instead of a paraphrase.
- Remote models remain blocked for real-source records and for team records (`cloud_consent_not_established`). No paid API is used.
- `phase2-staff-v1` stays the server default unless the report records a decision to change it.

## Addendum (2026-12-12): what the unpublished sets showed, and v7 and v8

v6 was run once on three unpublished sets (33, 28 and 24 cases, qwen3:8b). Its share of correct judgments on the cases no guard decides was 21 of 23, then 13 of 17, then 11 of 15. The first number was the best of the three; it is not the expected level.

Two further opt-in contracts were written, each after a new set had been frozen:

10. **`phase7-staff-v7`** (`crewus/judgment7.py`) corrects three answers of `check_condition`: on a handled issue nothing is evaluated for a task; a threshold must be a number the guidance item states (also enforced by the verifier and at storage); each answer restates the Agent's reading in both directions. The prompt is the v6 prompt. On its unpublished set (the third) v7 passed 17 of 28 and v6 passed 19. **Not adopted.** The threshold rule did what it was written for in the reproduction run (the two-director case passed), but on handled issues the Agent now stopped without submitting anything.
11. **`phase8-staff-v8`** (`crewus/judgment8.py`) is v7 plus one change to the submission path (`run_contract`, opt-in per contract): when no judgment has been submitted after the reminder, the Agent is asked once more in a new conversation without tools; what it read and what its checks returned are restated and the reply must be the StaffJudgment structure (provider-side structured output). The reply is verified like any other. On its unpublished set (the fourth) v8 passed 19 of 24 and v6 passed 17; all of the difference is on handled issues and unusable evidence, which the service answers with a guard before any model is asked. On the cases the Agent alone decides v8 was right in 10 of 15 and v6 in 11 of 15.

What this means for the design: the engine-checked condition (decision 1) and the held-to-own-checks verifier (decision 2) are kept. The remaining errors are readings of the director's sentence (which quantity, "only when" against "not while") and they are made by the model, not by the plumbing. With this local 8B model no contract reached the directive's targets on every unpublished set. The report gives the numbers per set and pooled.

## Not decided here

Live camera input, automatic recognition of player actions, interpreting beyond the existing translation gate, and other sports are out of scope for the hackathon build.
