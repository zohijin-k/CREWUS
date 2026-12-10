# ADR 0004 — Phase 3: one agent's work system, team intelligence, skill engine

Status: accepted for the hackathon build (2026-12-10). Base commit: `ccb991f` (Phase 2, fast-forwarded into `main`).

## Context

Phase 2 ended with a conditional Go. The local 8B model passed the seven strict cases, but it failed most unseen cases. Phase 3 asks for three things.

- **Work system:** six work areas for the one CREWUS agent, driven by events and schedules (proactive routines).
- **Team intelligence:** director, coach, player, opponent and past-work knowledge combined into per-player material.
- **Skill engine:** deterministic and independent of any LLM.
- **Model-based expansion:** only after the judgement gate is met.

## Decisions

1. **One agent, six domains.** The six domains are areas of one agent's job, not separate agents or chatbots: 경기 준비, 실시간 경기 지원, 경기 사후 분석, 훈련 설계 및 관리, 선수 개인 매니징, 팀 운영 지원. `crewus/routines.py` maps each routine to a domain and to the Phase 2 capabilities it uses (전력분석, 영상분석, 포지션 코칭 보조, 매니징, 통역).
2. **P0 work text is deterministic.** Prep material, briefs, post-match summaries and training plans come from templates (`generator: deterministic_template_v1`, recorded in every payload). The model gate is not met (see the Phase 3 report), so no model writes this text. The LLM agent stays where Phase 1 and 2 validated it: the score-observation decision loop, now labelled 실시간 관찰.
3. **Durable routines.** Each trigger writes a row with an idempotency key. Each routine is a job with a unique dedupe key.
   - Jobs are claimed under a lease. A crash leaves a `running` job whose lease expires, and the next tick recovers it. Leases use wall-clock time, so moving the virtual demo clock never expires a job another request is running.
   - A job's work items and its completion commit in one transaction, so recovery never duplicates work.
   - Rescheduling cancels pending jobs and re-plans them under a new match version. It also cancels the briefs and live-support items made for the old time; preps are kept and re-checked against their inputs. Cancelling a match cancels pending jobs and undelivered work.
   - Forms send a client request id. A repeated submit (double click or retry) returns the first result instead of creating new work.
   - Demo runs use a per-team virtual clock. Everything they create is labelled `demo_replay`; real-clock teams are `operational`.
4. **Approval stays exact.** Work items reuse the Phase 1 and 2 integrity model.
   - Director approval is bound to a version and payload hash.
   - Approval can be revoked before delivery.
   - There is one delivery per version.
   - A prep whose inputs changed (knowledge, goals, records, another match becoming final) cannot be delivered under the old approval. The routine, or the delivery attempt itself, re-renders it as a new draft version that needs a new approval, so an approval is never stranded.
   - Rejecting, cancelling or revoking a training plan cancels the undelivered training tasks it created.
   - A human edit is kept unless the inputs change. `source_hash` is compared, not the edited text.
5. **Team intelligence has provenance.** Every knowledge item carries:
   - author and author role
   - kind and scope (team, position, player, opponent or match)
   - persistence (`standing`, or `one_time`, which must name one match)
   - visibility (`team_staff` or `private`) and version history

   Private notes are visible only to their author and never enter generated work unless the author explicitly shares them. Chat is never stored as knowledge.
6. **Conflicts are structural, not inferred.** Only optional structured directives (topic + stance) are compared. Two items conflict when they share a topic, have different stances, overlap in scope and come from different authors. A conflict opens a director review, and both items are excluded from player material until it is resolved. Free text is never interpreted for contradiction. Conflict records are kept as history. A wording-only edit never reopens a decided conflict, and closing a conflict by any path also closes its review item.
7. **The skill engine is exact and coach-independent.**
   - Counted outcomes go in, and published-formula ratios come out with numerator and denominator.
   - Unmeasured is never 0. Fewer than 10 attempts carries a small-sample flag.
   - Corrections supersede the old record and keep the history. Records come from authorized manual entry or a verified CSV whose sha256 is kept.
   - There is no composite or 0–100 score and no ranking. The usage policy forbids selection, contract or discipline use.
8. **Report contract.** Every work item, home screen and chat answer leads with a conclusion, followed by at most three points; details are folded (`crewus/report.py`, enforced on creation).
9. **Model failure is a service outcome.** An invalid model decision is returned as `service_outcome: safe_hold_model_validation_failed`, and the issue shows `agent_status: model_failed_safe_hold`. Nothing is drafted or delivered, so this is distinct from a hold the model chose itself.
10. **New contract rule.** `phase3-staff-v3` adds a structured assessment before the decision. Its unseen set (`evals/phase3_fresh_cases.json`) was committed in `928990c` before any v3 code existed. The verifier checks the copied facts and that the decision does not contradict the model's own bearings. It never chooses the decision. **Outcome (2026-12-11): v3 is rejected.** With qwen3:8b it passed 2/26 on the Phase 3 unseen set, against 6/26 for v1, and 0/38 on the Phase 2 set. The model filled `latest_run_side` as `unknown` in 88/90 runs, before it had read the run that its own reason later cited. The default stays `phase2-staff-v1`. Facts to be copied should be computed by the server, not generated by the model. Any future contract needs a new unseen set, because the Phase 3 set has now been used for analysis (see `docs/phase3-report.md`).

## Consequences

- The vertical slice (prep → approval → delivery → response → post-match → training task → outcome) works without any model, so it does not depend on the unmet model gate.
- The template text is plain. Richer wording is a model task for after the gate passes.
- Conflict detection covers only items that use structured directives.
