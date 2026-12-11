"""Judgment contract phase7-staff-v7 (opt-in): v6 with three answers of the check_condition tool corrected.

v6 on its unpublished set (33 cases) and in the reproduction run showed three ways in which the tool itself led
the Agent away from what the facts and the director's sentence say:

1. On an issue that is already handled, the tool still answered "SUPPORTS a task now" when the written condition
   was true. The lifecycle fact said no new work is allowed; the tool's answer said the opposite, and the Agent
   followed the tool (0 of 5 handled-issue cases).
   v7: on a handled issue the tool does not evaluate for a task. It says that the issue is closed and that nothing
   supports a task now.
2. The Agent could send any threshold. For "only after either team has reached 20 points" it sent ">= 2 points in
   a row", the engine truthfully answered "true", and the Agent acted.
   v7: when the guidance item states numbers, the threshold must be one of them. Another number is not a
   translation of that sentence; the tool says which numbers the item states and asks for the call again. The
   verifier and the stored-judgment check apply the same rule.
3. The answer did not restate how the Agent had read the sentence, so a wrong reading ("no task while true" for
   "a task only when true") stayed invisible to the Agent itself.
   v7: every answer begins with the reading in plain words, both halves of it.

Nothing else changes: the engine evaluates, the Agent translates and judges, the verifier holds the Agent to its
own results, the server never picks the decision. The prompt is the v6 prompt.
"""
from __future__ import annotations

import json

from . import judgment as J
from . import judgment5 as V5
from . import judgment6 as V6

PHASE7_V7 = 'phase7-staff-v7'
PROMPT_P7 = V6.PROMPT_P6

REVIEW_FINDINGS = {
    **V6.REVIEW_FINDINGS,
    'action_for_closed_or_duplicate_issue': 'decision is action, but the lifecycle fact says this issue is already handled: no new work is allowed on it, '
                                            'whatever a written condition says. hold is only for unverified facts.',
    'threshold_not_written_in_guidance': 'a check_condition call used a number that the guidance item does not state. The threshold must be the coach\'s own number.',
}


def stated_numbers(text: str) -> set[int]:
    """Numbers a guidance item states: digits and spelled-out counts (English and Korean)."""
    return set(J.numeric_claims(text)) | {int(n) for n in J._NUMBER.findall(text)}


def threshold_ok(text: str, value: int) -> bool:
    """A threshold translates the sentence only if the sentence states it. Items that state no number are not restricted."""
    numbers = stated_numbers(text)
    return not numbers or int(value) in numbers


def reading(ref: str, quantity: str, comparison: str, value: int, says: str) -> str:
    cond = f'{V6._LABEL[quantity]} {comparison} {int(value)}'
    if says == 'task_when_true':
        return f'Your reading of {ref}: it asks for a task when {cond}; when that is false, {ref} asks for nothing.'
    if says == 'task_only_when_true':
        return f'Your reading of {ref}: it allows a task only when {cond}; when that is false, {ref} is against a task.'
    return f'Your reading of {ref}: it forbids a task while {cond}; when that is false, {ref} says nothing.'


def condition_tools(env: dict) -> list:
    """check_condition for one run. Calls that are evaluated are recorded in the session; refused calls are recorded apart."""
    sheet, session, context = env['sheet'], env['session'], env['context']
    texts = {g['ref']: g['text'] for g in env['guidance']}
    session.setdefault('checks', [])
    session.setdefault('refused_checks', [])
    closed = not J.issue_open(context)

    def check_condition(guidance_ref: str, quantity: V6.Quantity, comparison: V6.Comparison, value: int, guidance_says: V6.Says) -> str:
        """Have the server evaluate one written score condition of one guidance item on the verified facts.
        guidance_ref: the item's ref (G, P or N). quantity: what the condition is about, as it stands right now. comparison and value: the threshold in the coach's own words (">= 3" for "three or more"); the number must be one the item states. guidance_says: task_when_true, task_only_when_true ("only when", "unless", "not before") or no_task_when_true. Use quantity no_score_condition for an item whose number is not a condition on the score."""
        session['tool_calls']['check_condition'] = session['tool_calls'].get('check_condition', 0) + 1
        if session['tool_calls']['check_condition'] > V6.MAX_CHECKS:
            env['out']['refused_tool_calls'] += 1
            return json.dumps({'refused': 'check budget exhausted; submit StaffJudgment now using the results you have'})
        if guidance_ref not in texts:
            return json.dumps({'error': f'unknown guidance_ref; the guidance refs are {sorted(texts)}'})
        row = {'ref': guidance_ref, 'quantity': quantity, 'comparison': comparison, 'value': int(value), 'guidance_says': guidance_says}
        if quantity == V6.NOT_A_CONDITION:
            row.update(bearing='not_a_condition')
            session['checks'].append(row)
            return json.dumps({'guidance_ref': guidance_ref, 'result': f'Recorded: {guidance_ref} states no condition on the score. Judge it by its words.'})
        if closed:
            row.update(bearing='closed')
            session['checks'].append(row)
            return json.dumps({'guidance_ref': guidance_ref, 'result': 'Not evaluated for a task: the lifecycle fact says this issue is already handled (closed). '
                               f'No new work is allowed on it whatever this condition is, so {guidance_ref} does not support a task now. '
                               'Do not call check_condition again for this observation; submit StaffJudgment.'})
        if not threshold_ok(texts[guidance_ref], value):
            session['refused_checks'].append(row)
            return json.dumps({'guidance_ref': guidance_ref, 'error': f'{guidance_ref} does not state the number {int(value)}. The numbers written in {guidance_ref} are '
                               f'{sorted(stated_numbers(texts[guidance_ref]))}. Translate the coach\'s own sentence (its quantity, its number) and call check_condition again.'})
        check = V6.evaluate(sheet, quantity, comparison, value, guidance_says)
        row.update({k: check.get(k) for k in ('bearing', 'value_now', 'met', 'fact_ref')})
        session['checks'].append(row)
        if not check['available']:
            return json.dumps({'guidance_ref': guidance_ref, 'result': 'Cannot be checked: ' + check['why'] + '. No condition can be checked on this observation; '
                               'do not call check_condition again, submit StaffJudgment.'})
        return json.dumps({'guidance_ref': guidance_ref, 'your_reading': reading(guidance_ref, quantity, comparison, value, guidance_says),
                           'condition': f'{V6._LABEL[quantity]} {comparison} {int(value)}', 'value_now': check['value_now'], 'from_fact': check['fact_ref'],
                           'condition_true': check['met'], 'result': V6._result_text(guidance_ref, guidance_says, check)})

    return [check_condition]


def verify_judgment(context: dict, raw: dict, reads: dict[str, int], session: dict) -> dict:
    out = V6.verify_judgment(context, raw, reads, session)
    if out['errors'] == ['invalid_schema_or_context']:
        return out
    errors, detail = list(out['errors']), list(out.get('review_detail') or [])
    texts = {g['ref']: g['text'] for g in out['guidance']}
    for c in out.get('condition_checks') or []:
        if c.get('bearing') in ('supports', 'permits', 'against', 'neutral') and c['ref'] in texts and not threshold_ok(texts[c['ref']], c['value']):
            errors.append('threshold_not_written_in_guidance')
            detail.append(f"{c['ref']}: the check used {c['value']}, but {c['ref']} states {sorted(stated_numbers(texts[c['ref']]))}.")
    out.update(errors=list(dict.fromkeys(errors)), review_detail=detail)
    return out


def judgment_record(context: dict, check: dict, raw: dict) -> dict:
    record = V6.judgment_record(context, check, raw)
    record.update(contract=PHASE7_V7)
    return record


def review_message(errors: list[str], check: dict) -> str:
    rows = [REVIEW_FINDINGS[e] for e in errors if e in REVIEW_FINDINGS] + list(check.get('review_detail') or [])
    rows += [e.replace('_', ' ') for e in errors if e not in REVIEW_FINDINGS and e not in ('own_check_result_not_followed', 'score_condition_not_checked')]
    return ('Server integrity review of your StaffJudgment. The server does not choose the decision; it only reports what does not fit together:\n- '
            + '\n- '.join(rows) + '\nUse the facts and guidance you already retrieved (do not call get_observation or get_coach_context again; '
            'check_condition may be called), decide again, and submit one corrected StaffJudgment.')


V7_SPEC = {'version': PHASE7_V7, 'contract': 'phase7', 'prompt': PROMPT_P7, 'scope': V6.scope_v6, 'verify': verify_judgment, 'record': judgment_record,
           'review_message': review_message, 'tools': condition_tools, 'recursion_limit': 30, 'reminder_after_review': True}


def decide_judgment(context: dict, *, mode: str = 'local', model: str | None = None, model_instance=None, native_retry: bool = True,
                    prompt_version: str = PHASE7_V7, repair: bool = False, usage_label: str | None = None, use_pregate: bool = False,
                    review: bool = True) -> dict:
    """Same call shape as v5 and v6."""
    return V5.run_contract(V7_SPEC, context, mode=mode, model=model, model_instance=model_instance, prompt_version=prompt_version,
                           usage_label=usage_label, use_pregate=use_pregate, review=review)
