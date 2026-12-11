"""Judgment contract phase8-staff-v8 (opt-in): v7 plus one last, tool-free request for the judgment.

On the third unpublished set the most frequent failure of v6 (4 of 9) and v7 (8 of 11) was not a wrong judgment:
the Agent read the facts, had its conditions checked correctly, and then answered in plain text. It never called
StaffJudgment, also not after the one reminder. Almost all of these were cases in which no task was needed. The
run ended as a safe hold with no judgment on record.

v8 changes the submission path only. When no judgment has been submitted after the reminder, the Agent is asked
once more in a new conversation without tools. The message restates what it read (the observation, the coach
context) and what its own check_condition calls returned, and the reply must be the StaffJudgment structure
(provider-side structured output, so a plain-text reply is not possible). The same is done when a review turn ends
without a resubmission. The server suggests no decision; the reply goes through the same verifier, and an output
that fails it is held as before.

Everything else is v7: same prompt, same tools, same verifier, same storage rules.
"""
from __future__ import annotations

import json

from . import judgment5 as V5
from . import judgment6 as V6
from . import judgment7 as V7

PHASE8_V8 = 'phase8-staff-v8'
PROMPT_P8 = V7.PROMPT_P7


def condition_tools(env: dict) -> list:
    """The v7 tool, with every call and the server's answer kept so that they can be restated in the final request."""
    inner = V7.condition_tools(env)[0]
    answers = env['session'].setdefault('check_answers', [])

    def check_condition(guidance_ref: str, quantity: V6.Quantity, comparison: V6.Comparison, value: int, guidance_says: V6.Says) -> str:
        text = inner(guidance_ref, quantity, comparison, value, guidance_says)
        answers.append({'call': {'guidance_ref': guidance_ref, 'quantity': quantity, 'comparison': comparison, 'value': int(value), 'guidance_says': guidance_says},
                        'answer': json.loads(text)})
        return text

    check_condition.__doc__ = inner.__doc__
    return [check_condition]


def final_submission_text(env: dict) -> str:
    checks = env['session'].get('check_answers') or []
    rows = ['In this run you already read the data below and had the server check the conditions below, but no StaffJudgment was submitted. '
            'The tools are closed now. Judge from exactly this data, as your instructions say, and reply with the StaffJudgment.',
            'get_observation returned: ' + json.dumps(env['observation'], ensure_ascii=False),
            'get_coach_context returned: ' + json.dumps(env['coach'], ensure_ascii=False),
            'Your check_condition calls and the server answers: ' + (json.dumps(checks, ensure_ascii=False) if checks else 'none were made')]
    if env.get('note'):
        rows.append(env['note'])
    return '\n'.join(rows)


def judgment_record(context: dict, check: dict, raw: dict) -> dict:
    record = V6.judgment_record(context, check, raw)
    record.update(contract=PHASE8_V8)
    return record


V8_SPEC = {**V7.V7_SPEC, 'version': PHASE8_V8, 'contract': 'phase8', 'prompt': PROMPT_P8, 'record': judgment_record, 'tools': condition_tools,
           'final_submission': final_submission_text}


def decide_judgment(context: dict, *, mode: str = 'local', model: str | None = None, model_instance=None, native_retry: bool = True,
                    prompt_version: str = PHASE8_V8, repair: bool = False, usage_label: str | None = None, use_pregate: bool = False,
                    review: bool = True) -> dict:
    """Same call shape as v5 to v7."""
    return V5.run_contract(V8_SPEC, context, mode=mode, model=model, model_instance=model_instance, prompt_version=prompt_version,
                           usage_label=usage_label, use_pregate=use_pregate, review=review)
