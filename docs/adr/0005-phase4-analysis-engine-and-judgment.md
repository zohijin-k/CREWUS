# ADR 0005 — Phase 4: independent analysis engine, judgment-only Agent contract, skill views

Status: accepted for the hackathon build (2026-12-11). Base commit: `4490dd6` (Phase 3, fast-forwarded into `main`).

## Context

Phase 3 delivered the product base but not the model gate. The records showed where the model failed.

- Under `phase2-staff-v1` the local 8B model invented preference references, acted on closed, duplicate and unverified cases, and ignored rejection lessons.
- Under `phase3-staff-v3` the model was asked to copy facts into its answer (for example which side had the latest run). It copied them wrong in 70 of 90 runs and produced unsupported numbers.

Both failures have the same cause: the model was asked to derive or restate things that can be computed. Phase 4 therefore separates responsibilities instead of iterating on the prompt.

## Decisions

1. **What can be computed is computed, by a module with no model and no database.** `crewus/analysis.py` owns:
   - score and set state, consecutive points for and against, match flow and its changes, change between observations;
   - per-skill match records, change against the previous match and against the player's own earlier record, per-player position metrics, same-position reference, team metric;
   - whether required evidence exists and is valid, and data shortage or conflict.

   Arithmetic is exact (`Fraction`); rounding is for display only.
2. **Every result is an envelope.** `fact`, `status`, `value`, `sample_size`, `basis`, `sources`, `data_version`, `engine_version`, `unmeasured`. Status is one of `measured`, `small_sample`, `unmeasured`, `insufficient`, `conflict`. An unmeasured value is `None`, never zero. `unmeasured` lists what the figure does not say (causes, technique, opponent strength, significance).
3. **A missing score is never assumed.** A run is consecutive single-point display transitions by one side; any other step (gap, repeat, reset) ends it. Two different scores at one timestamp are a conflict and both are dropped. When evidence is not usable, the fact sheet withholds every score figure.
4. **The Agent judges; it does not restate.** Contract `phase4-staff-v4` (`crewus/judgment.py`):
   - the server gives the model a numbered fact sheet (F1…) in plain statements;
   - the model returns only a judgment: the facts it relies on, how they relate to this coach's written preferences, importance, decision (action, silence, hold), the staff roles needed and a short draft;
   - references are limited by the schema to the ones that exist, so an unknown reference cannot be expressed;
   - evidence clips, statistics, the coach's focus, the score limitation and the cited facts are attached by the server, not copied by the model.
5. **Verification holds wrong judgments before anything leaves.** `verify_judgment` keeps every Phase 1 guard and adds:
   - a number in the model's text must appear in a fact it cited (digits and spelled-out numbers, English and Korean, including Sino-Korean numerals); only reference tokens that exist in this context are exempt;
   - a number is also checked against the fact of its own kind: a run length against the cited run fact and against the team the sentence plainly names as scoring, a score pair against the cited score or recent split, a margin against the cited margin. A number borrowed from an unrelated fact is not grounded;
   - the decision must agree with the model's own assessment;
   - an action needs a cited fact, a coach-context read and a valid role set.

   An invalid result is never replaced or repaired into an action. It becomes a safe hold with no draft. The workflow recomputes the fact sheet itself when a decision is applied and rejects a mismatch, so a stored judgment can only show server-computed facts.
6. **Guard success and Agent success are counted apart.**
   - `pregate` is a deterministic service guard: a closed lifecycle gives silence, unusable evidence gives hold, and no model is called. It is recorded as `server_guard`, shown in the UI as a server guard, and never as an Agent decision.
   - A guard hold on unusable evidence moves the issue to `hold`, the state a held judgment reaches, so a later observation or a staff outcome continues it. It creates no decision row and no proposal.
   - Evaluation asks the model every case with the guard off, then `scripts/phase4_split.py` classifies each run: Agent correct, guard blocked a wrong judgment, no structured output (safe hold), wrong action reaching director review, wrong quiet. The service outcome with guards on is reported next to it.
7. **The unpublished set was frozen first.** `evals/phase4_fresh_cases.json` (21 cases) was committed before the engine or the contract existed, and a test pins its hash. Runtime code contains no case id and no expected answer (tested). The new contract was checked on public cases only before one run on the frozen set.
8. **v1 stays the default.** `phase3-staff-v3` is not adopted. `phase4-staff-v4` is opt-in (`--prompt-version phase4-staff-v4`) until the gate is met on a free remote model; the local model's limits are reported as they are. The server now names `phase2-staff-v1` as its default explicitly. Before Phase 4 the flag had no default, so an unset flag fell through to the library default, the Phase 1 single-review contract `phase1-review-v2`, while the Phase 3 report described v1 as the default.
9. **Routine work is not presented as Agent work.** Preparation material, briefs, reviews and training plans remain deterministic templates and keep `generator: deterministic_template_v1` in every payload. The UI labels them as rule-based drafts. The Agent label is used only for the observation loop.
10. **Skill views are engine facts under a data version.** (`crewus/team4.py`)
    - A player's report carries, per position metric, the period total, a per-match series whose points name their records, sources and linked match videos, and both comparisons.
    - `tm_analysis` stores one analysis per data version. A corrected or added record changes the version and produces a new row: the recalculation record. The same version is not computed twice. An open graph polls a cheap version route and re-reads only on change.
    - The same-position reference is pooled counts only, never per-player values. It is withheld below a minimum group size: two for staff, three for a player, so a player never sees a "group" that is one other athlete. The minimum applies to each match on its own: a match with fewer contributors is withheld and left out of the period total, so neither a point nor the total minus the other points can stand for one athlete.
    - The version an open graph polls covers what that viewer is shown, including the reference line, so a teammate's corrected record refreshes a staff graph and signals nothing to a player whose reference is withheld.
    - The squad view is pooled team and position lines plus each player's own line, in a fixed id order. There is no composite score and no ordering by value.
11. **Results feed the next work.** A coach-recorded training result emits `work_outcome_recorded`. The `outcome_followup` routine re-renders the affected preparation (a new draft that still needs approval) and, only for an unfinished task, creates one staff item. Focus order is: director-approved goal, unfinished training task, largest measured decline, and the roster and the pre-match brief use the same rule. A result that does not shape a preparation is not stored with it, so it cannot discard an approved or hand-edited version.
12. **Asking twice does not create work twice.** Chat answers from prepared material and the stored analysis. A repeated question with unchanged data returns the earlier answer. A forwarded player question that is still open is not created again.
13. **Brand and IA are unchanged.** Six role menus, role permissions, Full Dark default, Full Light, Staff Black and Power Blue tokens are kept. Phase 4 only adds layouts for the four surfaces and the graph and briefing blocks. Final high-fidelity design is out of scope here.

## Consequences

- The model can no longer be wrong about a figure, a side or a reference, because it does not produce them. What remains measurable is its judgment, and the split tally shows how much of the service's correctness comes from guards.
- A coach's preference that depends on something the engine does not state (for example a technique) cannot be acted on by the Agent; it stays a hold or a request for evidence. This is intended.
- Same-position comparison is often unavailable to players in small squads. This is intended.
- The fact sheet is in English with Korean statements for display; the local model reads the English statements.

## Not decided here

- A free remote model for the judgment contract (no key yet; not evaluated).
- Technique or player recognition from real match video (no licensed footage yet).
- Final visual design, typography and logo.
