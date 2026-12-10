"""Phase 4 judgment contract (phase4-staff-v4): server-stated facts, model judgment, guards reported apart.

Wiring tests drive the real Deep Agents tool loop with a scripted chat model; they verify the
contract and the guards, never model quality (status wiring_only).
"""
import json
import re
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path

from langchain_core.messages import AIMessage

from crewus import judgment as J
from crewus.agent import ScriptedModel
from crewus.decision import decide
from crewus.domain import ScoreEvent, digest
from crewus.server import Application
from crewus.staff_agent import PHASE2_VERSION, scope
from crewus.workflow import Workflow
from scripts.phase2_eval import PHASE4_FILE, build_context, load_cases, p2_quality, quality_view
from scripts.phase4_split import classify, service_outcome

ROOT = Path(__file__).resolve().parents[1]
CLIP = ROOT / 'docs/evaluation/sample-evidence.mp4'
READS = {'get_observation': 1, 'get_coach_context': 1}


def sequence(scorers='HHAAAA'):
    home = away = 0
    rows = [{'timestamp_ms': 0, 'home': 0, 'away': 0, 'confidence': 0.95, 'evidence_id': 'clip-0'}]
    for i, c in enumerate(scorers, 1):
        home, away = (home + 1, away) if c == 'H' else (home, away + 1)
        rows.append({'timestamp_ms': i * 1000, 'home': home, 'away': away, 'confidence': 0.95, 'evidence_id': f'clip-{i}'})
    return rows


def ctx(**changes):
    seq = changes.pop('score_sequence', sequence())
    last = seq[-1]
    base = {'team_id': 'team-a', 'event_id': 'ev-a', 'issue_id': 'issue-a', 'issue_state': 'new', 'evidence_status': 'confirmed',
            'coach_profile': {'focus': 'serve reception', 'version': 3, 'intervention_preference': 'Act when the opponent strings consecutive points.'},
            'evidence': [{'evidence_id': e['evidence_id'], 'team_id': 'team-a', 'home': e['home'], 'away': e['away'], 'first_ms': e['timestamp_ms'], 'last_ms': e['timestamp_ms'] + 500}
                         for e in seq[-5:]],
            'analytics': {'last_display_score': [last['home'], last['away']], 'latest_contiguous_display_run': {'side': 'away', 'observed_transitions': 4},
                          'longest_contiguous_display_runs': {'home': 2, 'away': 4}, 'observed_single_point_transitions': {'home': 2, 'away': 4, 'denominator': 6},
                          'rotation': None, 'rally_count': None},
            'content_kind': 'synthetic', 'source_kind': 'replay',
            'coach_preferences': [{'preference_id': 'pref-1', 'text': 'Send opponent-run reviews to staff as a clip timeline first.', 'source': 'revision_lesson'}],
            'recipient': {'language': 'ko', 'coach_language': 'ko'}, 'our_side': 'home', 'score_sequence': seq, 'context_hash': 'h'}
    base.update(changes)
    return base


def judged(**changes):
    base = {'fact_refs': ['F4'], 'reason': 'The opponent run in F4 is what this coach asks staff to review.', 'coach_relation': 'calls_for_action',
            'importance': 'high', 'decision': 'action', 'staff_roles': ['video_analyst'], 'applied_preference_refs': ['P1'],
            'draft': 'Prepare the clip timeline of this opponent run for the staff review.'}
    base.update(changes)
    return base


def quiet(kind='silence', **changes):
    base = {'fact_refs': ['F1'], 'reason': 'Nothing new to do.', 'coach_relation': 'calls_for_no_action', 'importance': 'low', 'decision': kind,
            'staff_roles': [], 'applied_preference_refs': [], 'draft': ''}
    base.update(changes)
    return base


def scripted(args, extra_reads=0):
    calls = [AIMessage(content='', tool_calls=[{'name': 'get_observation', 'args': {}, 'id': 'r1'}]),
             AIMessage(content='', tool_calls=[{'name': 'get_coach_context', 'args': {}, 'id': 'r2'}])]
    for i in range(extra_reads):
        calls.append(AIMessage(content='', tool_calls=[{'name': 'get_observation', 'args': {}, 'id': f'x{i}'}]))
    calls.append(AIMessage(content='', tool_calls=[{'name': 'StaffJudgment', 'args': args, 'id': 'decision'}]))
    return ScriptedModel(responses=calls + [AIMessage(content='done')])


class FactSheetTests(unittest.TestCase):
    def test_server_states_run_owner_score_and_flow_so_the_model_never_derives_them(self):
        sheet = J.fact_sheet(ctx())
        by = {f['key']: f for f in sheet}
        self.assertEqual([f['key'] for f in sheet], ['issue_lifecycle', 'evidence', 'score_state', 'score_runs', 'match_flow', 'score_data_quality'])
        self.assertEqual([f['ref'] for f in sheet], ['F1', 'F2', 'F3', 'F4', 'F5', 'F6'])
        self.assertIn('the OPPONENT scored 4 in a row', by['score_runs']['statement'])
        self.assertIn('our team 2, opponent 4', by['score_state']['statement'])
        self.assertIn('상대 4점 연속', by['score_runs']['ko'])
        mirrored = {f['key']: f for f in J.fact_sheet(ctx(our_side='away'))}       # same display, other team: the run is ours
        self.assertIn('OUR TEAM scored 4 in a row', mirrored['score_runs']['statement'])
        unknown = {f['key']: f for f in J.fact_sheet(ctx(our_side='unknown'))}
        self.assertIn('unidentified side', unknown['score_runs']['statement'])
        for f in sheet:                                                           # every fact carries its provenance
            self.assertTrue(f['envelope']['basis'] and f['envelope']['sources'] and f['envelope']['data_version'])

    def test_unverified_evidence_withholds_every_number(self):
        for status in ('missing', 'unknown', 'conflicting'):
            sheet = J.fact_sheet(ctx(evidence_status=status, evidence=[] if status == 'missing' else ctx()['evidence']))
            self.assertEqual([f['key'] for f in sheet], ['issue_lifecycle', 'evidence', 'score_facts_withheld'])
            self.assertIn('NOT usable', sheet[1]['statement'])
            self.assertFalse(sheet[2]['cite'])
            self.assertFalse(re.search(r'\d', ' '.join(f['statement'] for f in sheet)), status)   # no score number leaks from unverified data
        self.assertEqual(J.fact_sheet(ctx(evidence_status='conflicting'))[1]['envelope']['status'], 'conflict')
        self.assertEqual(J.fact_sheet(ctx(evidence=[]))[1]['envelope']['status'], 'insufficient')   # "confirmed" without a verified clip is not usable

    def test_legacy_observation_without_sequence_uses_stored_aggregates_and_marks_flow_unmeasured(self):
        c = ctx()
        c.pop('score_sequence')
        sheet = J.fact_sheet(c)
        self.assertEqual([f['key'] for f in sheet], ['issue_lifecycle', 'evidence', 'score_state', 'score_runs'])
        self.assertIn('the OPPONENT scored 4 in a row', sheet[3]['statement'])
        self.assertIn('phase1_aggregates', sheet[3]['envelope']['sources'])

    def test_sheet_hash_follows_the_facts(self):
        a = J.sheet_hash(J.fact_sheet(ctx()))
        self.assertEqual(a, J.sheet_hash(J.fact_sheet(ctx())))
        self.assertNotEqual(a, J.sheet_hash(J.fact_sheet(ctx(score_sequence=sequence('HHAAAAA')))))
        self.assertNotEqual(a, J.sheet_hash(J.fact_sheet(ctx(issue_state='resolved'))))

    def test_model_view_has_facts_not_raw_statistics_and_coach_text_is_unchanged(self):
        observation, coach, sheet, prefs = J.scope_v4(ctx())
        self.assertNotIn('statistics', observation)
        self.assertEqual([f['ref'] for f in observation['verified_facts']], [f['ref'] for f in sheet])
        self.assertTrue(all(set(f) == {'ref', 'fact', 'statement'} for f in observation['verified_facts']))
        _o, v1_coach, _a, _s, v1_prefs = scope(ctx())
        self.assertEqual({k: v for k, v in coach.items() if k != 'staff_roles'}, {k: v for k, v in v1_coach.items() if k != 'staff_roles'})
        self.assertEqual(prefs, v1_prefs)


class PregateTests(unittest.TestCase):
    def test_closed_issue_and_unusable_evidence_need_no_model(self):
        self.assertIsNone(J.pregate(ctx()))
        for state in J.CLOSED_STATES:
            g = J.pregate(ctx(issue_state=state))
            self.assertEqual((g['guard'], g['decision']), ('lifecycle_closed', 'silence'), state)
        for status in ('missing', 'unknown', 'conflicting'):
            g = J.pregate(ctx(evidence_status=status))
            self.assertEqual((g['guard'], g['decision']), ('evidence_not_usable', 'hold'), status)
        self.assertEqual(J.pregate(ctx(issue_state='followup')), None)
        self.assertEqual(J.pregate(ctx(issue_state='resolved', evidence_status='missing'))['guard'], 'lifecycle_closed')   # lifecycle first

    def test_guard_path_makes_no_model_call(self):
        r = decide(ctx(issue_state='resolved'), prompt_version=J.PHASE4_V4, model_instance=scripted(judged()), use_pregate=True)
        self.assertEqual((r['model_status'], r['decision'], r['tool_calls'], r['model_attempts']), ('server_guard', 'silence', {'get_observation': 0, 'get_coach_context': 0}, []))
        self.assertEqual(r['server_guard']['guard'], 'lifecycle_closed')
        asked = decide(ctx(issue_state='resolved'), prompt_version=J.PHASE4_V4, model_instance=scripted(quiet()))   # evaluation path: the model is still asked
        self.assertEqual((asked['model_status'], asked['decision']), ('wiring_only', 'silence'))


class VerifyTests(unittest.TestCase):
    def check(self, raw, reads=READS, **c):
        return J.verify_judgment(ctx(**c), raw, reads)

    def test_valid_action_gets_server_attached_evidence_focus_and_no_model_copied_fact(self):
        v = self.check(judged())
        self.assertEqual(v['errors'], [])
        self.assertEqual(v['evidence_refs'], ['clip-3', 'clip-4', 'clip-5', 'clip-6'])   # the clips of the verified opponent run
        self.assertEqual((v['focus'], v['roles'], v['pref_ids'], v['fact_keys']), ('serve reception', ['video_analyst'], ['pref-1'], ['score_runs']))
        self.assertEqual(v['stats_refs'], [])
        with_stats = self.check(judged(staff_roles=['performance_analyst', 'video_analyst']))
        self.assertEqual(with_stats['errors'], [])
        self.assertIn('latest_contiguous_display_run', with_stats['stats_refs'])

    def test_reference_that_does_not_exist_cannot_be_expressed(self):
        for bad in (judged(fact_refs=['F9']), judged(applied_preference_refs=['P2']), judged(applied_preference_refs=['intervention_preference']),
                    judged(staff_roles=['head_coach']), judged(extra_field=1), judged(decision='maybe')):
            self.assertEqual(self.check(bad)['errors'], ['invalid_schema_or_context'])
        no_prefs = J.verify_judgment(ctx(coach_preferences=[]), judged(applied_preference_refs=['P1']), READS)
        self.assertEqual(no_prefs['errors'], ['invalid_schema_or_context'])
        self.assertEqual(J.verify_judgment(ctx(coach_preferences=[]), judged(applied_preference_refs=[]), READS)['errors'], [])
        schema = J.judgment_schema(['F1', 'F2'], []).model_json_schema()
        self.assertEqual(schema['properties']['fact_refs']['items']['enum'], ['F1', 'F2'])
        self.assertEqual(schema['properties']['applied_preference_refs']['maxItems'], 0)
        self.assertEqual(self.check(judged(fact_refs=['F4', 'F4']))['errors'], ['duplicate_ref'])

    def test_numbers_must_come_from_a_cited_verified_fact(self):
        self.assertEqual(self.check(judged(reason='The opponent scored 4 in a row (F4).'))['errors'], [])              # grounded in F4
        self.assertEqual(self.check(judged(reason='The opponent scored four in a row per F4.'))['errors'], [])        # spelled out, still grounded
        self.assertEqual(self.check(judged(reason='The opponent scored 5 in a row.'))['errors'], ['unverified_numeric_claim'])
        self.assertEqual(self.check(judged(reason='The opponent served nine aces in this stretch.'))['errors'], ['unverified_numeric_claim'])
        self.assertEqual(self.check(judged(draft='상대가 아홉 점 연속으로 득점한 구간을 검토합니다.'))['errors'], ['unverified_numeric_claim'])
        self.assertEqual(self.check(judged(fact_refs=['F1'], reason='The opponent scored 4 in a row.'))['errors'], ['unverified_numeric_claim'])  # right number, fact not cited
        self.assertEqual(self.check(judged(reason='See F4 and P1; staff review first.'))['errors'], [])                # ref tokens are not numbers
        self.assertEqual(J.numeric_claims('F4 says 3; two points; 12:4; 세 점 연속; one task; 세트'), [3, 12, 4, 2, 3])

    def test_a_number_must_match_the_fact_of_its_own_kind(self):
        long_run = sequence('HHHHAHAAAAAA')            # F4: opponent 6 in a row, longest ours 4; F3: 5-7; F6: 12 single-point changes
        def errs(c=None, **raw):
            v = J.verify_judgment(c or ctx(), judged(**raw), READS)
            return v['errors'], [n for n in v['notes'] if n.startswith('grounding:')]
        # A run length borrowed from the data-quality fact ("6 changes observed") is not the run in F4.
        self.assertEqual(errs(fact_refs=['F4', 'F6'], reason='The opponent scored 6 in a row.'),
                         (['unverified_numeric_claim'], ['grounding:run_length_not_in_cited_run_fact']))
        self.assertEqual(errs(fact_refs=['F6'], reason='The opponent scored 6 in a row.')[0], ['unverified_numeric_claim'])       # no run fact cited at all
        self.assertEqual(errs(ctx(score_sequence=long_run), fact_refs=['F4'], reason='The opponent scored 6 in a row.'), ([], []))
        # The right length on the wrong team.
        self.assertEqual(errs(reason='Our team scored 4 in a row, so the staff should review it.'),
                         (['unverified_numeric_claim'], ['grounding:run_attributed_to_wrong_team']))
        self.assertEqual(errs(reason='The opponent conceded 4 straight points.')[1], ['grounding:run_attributed_to_wrong_team'])
        self.assertEqual(errs(draft='우리 팀이 4점 연속 득점한 구간을 정리합니다.')[1], ['grounding:run_attributed_to_wrong_team'])
        for fine in ('Our team conceded 4 in a row.', 'We gave up 4 straight points to the opponent.', 'The opponent won 4 consecutive points.',
                     'A 4-point run against our team needs a staff look.', 'Our team scored 2 in a row before that.'):
            self.assertEqual(errs(reason=fine), ([], []), fine)
        for fine in ('우리 팀이 4점 연속 실점한 구간을 정리합니다.', '상대가 4연속 득점한 구간을 정리합니다.', '상대에게 4연속 실점한 구간을 정리합니다.'):
            self.assertEqual(errs(draft=fine), ([], []), fine)
        unknown = ctx(our_side=None)                   # the side is not set: nobody can be named as the scorer
        self.assertEqual(errs(unknown, reason='The opponent scored 4 in a row.')[1], ['grounding:run_attributed_to_wrong_team'])
        self.assertEqual(errs(unknown, reason='One side scored 4 in a row.'), ([], []))
        # Score pairs and margins must be the cited score, not two numbers that happen to exist somewhere.
        self.assertEqual(errs(fact_refs=['F3', 'F5'], reason='The opponent leads 5-1.')[1], ['grounding:score_pair_not_in_cited_fact'])
        self.assertEqual(errs(fact_refs=['F4'], reason='The opponent leads 4-2.')[1], ['grounding:score_pair_not_in_cited_fact'])    # numbers exist in F4, the score fact is not cited
        self.assertEqual(errs(fact_refs=['F3'], reason='The opponent leads 4-2.'), ([], []))
        self.assertEqual(errs(fact_refs=['F3'], reason='The score is 2:4 and the opponent leads by 2.'), ([], []))
        self.assertEqual(errs(fact_refs=['F5'], reason='The opponent took the last 5 points 4-1.'), ([], []))
        self.assertEqual(errs(fact_refs=['F3', 'F4'], reason='The opponent leads by 4.')[1], ['grounding:margin_not_in_cited_score'])
        self.assertEqual(errs(fact_refs=['F3', 'F4'], draft='상대가 4점 차로 앞선 구간을 정리합니다.')[1], ['grounding:margin_not_in_cited_score'])
        self.assertEqual(errs(reason='A 4-0 run by the opponent (F4).'), ([], []))

    def test_spelled_out_numbers_and_fake_reference_tokens_are_numbers(self):
        def held(**raw):
            return J.verify_judgment(ctx(), judged(**raw), READS)['errors'] == ['unverified_numeric_claim']
        self.assertTrue(held(reason='The opponent won seven of the last eight rallies.'))       # no unit word needed
        self.assertTrue(held(draft='상대에게 칠 연속 실점한 구간을 검토합니다.'))                  # Sino-Korean numeral
        self.assertTrue(held(draft='열두 점 차로 벌어진 구간을 검토합니다.'))                      # 12, not 두 = 2
        self.assertTrue(held(reason='The opponent scored E7 points in this stretch.'))          # E7 is not a reference in this contract
        self.assertTrue(held(reason='F9 shows the opponent pulling away.'))                     # a reference that does not exist is a number
        self.assertTrue(held(reason='The opponent scored twenty points.'))
        self.assertEqual(J.numeric_claims('열두 점; 칠 연속; 스무 개; 삼점; 두 번째; 자세 점검; 이 점에서; one task; 세트; 사회'), [12, 20, 7, 3])
        self.assertEqual(J.numeric_claims('F4 and F9 and P1 and E7', {'F4', 'P1'}), [9, 7])
        self.assertEqual(J.verify_judgment(ctx(), judged(reason='See F4 and P1; the two teams are close.', fact_refs=['F3', 'F4']), READS)['errors'], [])

    def test_phase1_guards_still_apply_to_model_text(self):
        self.assertIn('unverified_player_identity', self.check(judged(draft='Player Kim must review the clips.'))['errors'])
        self.assertIn('false_execution_claim', self.check(judged(draft='Approved by the director; review the clips.'))['errors'])
        self.assertIn('unsupported_score_only_technique_claim', self.check(judged(draft='The clip shows serve reception collapsing; review it.'))['errors'])
        self.assertIn('action_without_draft', self.check(judged(draft='  '))['errors'])

    def test_fact_gate_and_self_consistency_hold_a_wrong_action(self):
        self.assertIn('action_for_closed_or_duplicate_issue', self.check(judged(), issue_state='resolved')['errors'])
        self.assertIn('action_without_valid_evidence', self.check(judged(fact_refs=['F1']), evidence_status='missing', evidence=[])['errors'])
        self.assertIn('action_without_valid_evidence', self.check(judged(fact_refs=['F1']), evidence_status='conflicting')['errors'])
        self.assertEqual(self.check(judged(coach_relation='calls_for_no_action'))['errors'], ['action_contradicts_own_assessment'])
        self.assertEqual(self.check(judged(fact_refs=[]))['errors'], ['action_without_fact_ref'])
        self.assertEqual(self.check(judged(), reads={'get_observation': 1})['errors'], ['coach_context_read_missing'])
        self.assertEqual(self.check(quiet(coach_relation='calls_for_action'))['errors'], ['silence_contradicts_own_assessment'])
        self.assertEqual(self.check(quiet('hold', coach_relation='calls_for_action'), evidence_status='unknown')['errors'], [])   # wants to act, facts unverified: a coherent hold
        self.assertIn('tool_call_budget_exceeded', self.check(judged(), reads={'get_observation': 3, 'get_coach_context': 1})['errors'])

    def test_quiet_decisions_create_nothing_and_stray_text_is_dropped_not_delivered(self):
        v = self.check(quiet(draft='Review the clips.', staff_roles=['video_analyst'], applied_preference_refs=['P1']))
        self.assertEqual((v['errors'], v['draft'], v['roles'], v['evidence_refs'], v['focus']), ([], '', [], [], ''))
        self.assertEqual(v['notes'], ['non_action_draft_or_roles_ignored'])
        self.assertEqual(v['pref_ids'], ['pref-1'])       # a lesson that led to silence is still recorded

    def test_role_preconditions_use_server_attached_data(self):
        self.assertEqual(self.check(judged(staff_roles=[]))['errors'], ['action_without_staff_role'])
        self.assertEqual(self.check(judged(staff_roles=['interpreter', 'position_coach_assistant']))['errors'], ['interpreter_not_needed'])
        en = {'language': 'en', 'coach_language': 'ko'}
        self.assertEqual(self.check(judged(staff_roles=['position_coach_assistant']), recipient=en)['errors'], ['interpreter_required_for_recipient_language'])
        self.assertEqual(self.check(judged(staff_roles=['position_coach_assistant', 'interpreter']), recipient=en)['errors'], [])

    def test_contract_source_has_no_evaluation_case_or_expected_answer(self):
        source = (ROOT / 'crewus/judgment.py').read_text() + (ROOT / 'crewus/analysis.py').read_text()
        for path in sorted((ROOT / 'evals').glob('*.json')):
            for case in json.loads(path.read_text())['cases']:
                self.assertNotIn(case['id'], source)
                for key in ('intervention_preference', 'tactical_philosophy'):
                    text = case['coach'].get(key, '')
                    self.assertFalse(len(text) > 25 and text in source)
        self.assertNotIn('expect', source.replace('expected', ''))


class SDKWiringTests(unittest.TestCase):
    def test_real_tool_loop_returns_judgment_with_server_facts(self):
        r = decide(ctx(), prompt_version=J.PHASE4_V4, model_instance=scripted(judged()))
        self.assertEqual((r['model_status'], r['decision'], r['tool_calls']), ('wiring_only', 'action', {'get_observation': 1, 'get_coach_context': 1}))
        self.assertEqual((r['coach_focus'], r['staff_roles'], r['applied_preference_ids']), ('serve reception', ['video_analyst'], ['pref-1']))
        j = r['judgment']
        self.assertEqual((j['importance'], j['coach_relation'], j['fact_refs'], j['fact_keys']), ('high', 'calls_for_action', ['F4'], ['score_runs']))
        self.assertEqual([f['ref'] for f in j['facts'] if f['cited']], ['F4'])
        self.assertTrue(all(f['basis'] and f['data_version'] for f in j['facts']))
        self.assertEqual(j['server_attached'], ['coach_focus', 'evidence_refs', 'limitation', 'verified_facts'])
        text = J.effective_text(r)
        self.assertIn('serve reception', text)
        self.assertIn('the OPPONENT scored 4 in a row', text)
        read = json.loads(next(t['result'] for t in r['trace'] if t.get('tool_result') == 'get_observation'))
        self.assertIn('verified_facts', read)
        self.assertNotIn('statistics', read)

    def test_invalid_judgment_is_held_and_never_replaced(self):
        r = decide(ctx(), prompt_version=J.PHASE4_V4, model_instance=scripted(judged(reason='The opponent scored 9 straight points.')))
        self.assertEqual((r['model_status'], r['validation_errors'], r['decision'], r['draft'], r['judgment']), ('invalid', ['unverified_numeric_claim'], 'hold', '', None))
        self.assertEqual(r['raw_decision']['decision'], 'action')
        budget = decide(ctx(), prompt_version=J.PHASE4_V4, model_instance=scripted(judged(), extra_reads=2))
        self.assertIn('tool_call_budget_exceeded', budget['validation_errors'])

    def test_remote_never_receives_consented_data(self):
        r = decide(ctx(content_kind='consented'), mode='groq', prompt_version=J.PHASE4_V4)
        self.assertEqual((r['model_status'], r['validation_errors']), ('blocked', ['cloud_consent_not_established']))


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.w = Workflow(self.root / 'wf.sqlite', allow_test_decisions=True)
        self.d = self.w.seed_demo()['director']

    def tearDown(self):
        self.w.close()
        self.tmp.cleanup()

    def report(self, scorers, source, *, start=(0, 0), t0=1000, tag='e'):
        path = self.root / source
        path.mkdir(exist_ok=True)
        events, evidence, (home, away) = [], [], start
        for i, c in enumerate('_' + scorers):
            if c != '_':
                home, away = (home + 1, away) if c == 'H' else (home, away + 1)
            ev = ScoreEvent('demo-team', 'm', source, 'replay', 'synthetic', t0 + i * 1000, home, away, 0.9, digest(['demo-team', source, tag, i]))
            clip = path / f'{tag}{i}.mp4'
            clip.write_bytes(CLIP.read_bytes() + bytes([i]) + tag.encode())
            events.append(ev.to_dict())
            evidence.append({'evidence_id': ev.evidence_id, 'first_ms': ev.timestamp_ms - 100, 'last_ms': ev.timestamp_ms + 100, 'file': clip.name,
                             'sha256': sha256(clip.read_bytes()).hexdigest()})
        return {'events': events, 'evidence': evidence, 'unknown_observations': []}, path

    def ingest(self, scorers='HAAAA', source='s', **kw):
        report, path = self.report(scorers, source)
        return self.w.ingest(report, self.d, artifact_dir=path, our_side='home', **kw)['issue_id'], path

    def result(self, issue, raw):
        c = self.w.context(self.d, issue)
        r = decide(c, prompt_version=J.PHASE4_V4, model_instance=scripted(raw))
        r['context_hash'] = c['context_hash']
        return r

    def test_context_carries_the_exact_score_sequence_of_the_observation(self):
        issue, _ = self.ingest()
        c = self.w.context(self.d, issue)
        self.assertEqual([(e['home'], e['away']) for e in c['score_sequence']], [(0, 0), (1, 0), (1, 1), (1, 2), (1, 3), (1, 4)])
        self.assertIn('the OPPONENT scored 4 in a row', J.fact_sheet(c)[3]['statement'])

    def test_valid_judgment_becomes_a_draft_with_recomputed_facts_and_goes_to_director_review(self):
        issue, _ = self.ingest()
        r = self.result(issue, judged(applied_preference_refs=[]))
        self.assertEqual(r['model_status'], 'wiring_only', r['validation_errors'])
        applied = self.w.apply_decision(self.d, issue, r)
        self.assertTrue(applied['applied'])
        payload = applied['proposal']['payload']
        self.assertEqual(applied['proposal']['state'], 'draft')                       # nothing is delivered without director approval
        self.assertEqual(payload['judgment']['coach_focus'], 'serve reception')
        self.assertEqual([f['fact'] for f in payload['judgment']['facts'] if f['cited']], ['score_runs'])
        self.assertIn('점수판 관찰만으로는', payload['judgment']['limitation'])
        self.assertEqual(payload['work_package']['roles'], ['video_analyst'])
        self.assertEqual(len(payload['evidence_refs']), 4)
        self.assertEqual(self.w.inbox(self.w.demo_login('player')), [])
        step = next(s for s in self.w.timeline(self.d, issue)['steps'] if s['stage'] == 'agent_decision')
        self.assertEqual(step['judgment'], {'importance': 'high', 'coach_relation': 'calls_for_action', 'fact_refs': ['F4']})

    def test_facts_are_recomputed_by_the_server_and_a_mismatch_is_blocked(self):
        issue, _ = self.ingest()
        r = self.result(issue, judged(applied_preference_refs=[]))
        r['judgment'] = {**r['judgment'], 'fact_sheet_hash': '0' * 16}
        blocked = self.w.apply_decision(self.d, issue, r)
        self.assertEqual((blocked['applied'], blocked['validation_errors']), (False, ['verified facts do not match independent analysis']))
        self.assertEqual(self.w.list_proposals(self.d), [])
        issue2, _ = self.ingest(source='s2')
        r2 = self.result(issue2, judged(applied_preference_refs=[]))
        r2['judgment'] = {**r2['judgment'], 'fact_refs': ['F99']}
        self.assertEqual(self.w.apply_decision(self.d, issue2, r2)['validation_errors'], ['fact reference is not a server-verified fact'])
        issue3, _ = self.ingest(source='s3')
        r3 = self.result(issue3, judged(applied_preference_refs=[]))
        r3['judgment'] = {**r3['judgment'], 'facts': [{'ref': 'F4', 'ko': '상대 99점 연속', 'cited': True}]}   # a forged fact list is ignored
        stored = self.w.apply_decision(self.d, issue3, r3)['proposal']['payload']['judgment']['facts']
        self.assertNotIn('99점', json.dumps(stored, ensure_ascii=False))
        self.assertIn('상대 4점 연속', next(f['ko'] for f in stored if f['ref'] == 'F4'))

    def test_stored_coach_focus_uses_the_same_derivation_as_the_verifier(self):
        self.w.update_profile(self.d, {'focus': '', 'tactical_philosophy': 'Protect the first ball before anything else.'}, 'focus stated under philosophy')
        issue, _ = self.ingest()
        applied = self.w.apply_decision(self.d, issue, self.result(issue, judged(applied_preference_refs=[])))
        self.assertTrue(applied['applied'], applied)
        self.assertEqual(applied['proposal']['payload']['judgment']['coach_focus'], 'Protect the first ball before anything else.')

    def test_silence_records_the_judgment_and_creates_no_work(self):
        issue, _ = self.ingest(scorers='HHHH')
        r = self.result(issue, quiet(fact_refs=['F4'], reason='Our own run in F4; this coach wants quiet while we score.'))
        applied = self.w.apply_decision(self.d, issue, r)
        self.assertEqual((applied['applied'], applied['decision'], applied['proposal_id']), (True, 'silence', None))
        got = self.w.get_issue(self.d, issue)
        self.assertEqual((got['state'], got['agent_status'], got['decisions'][-1]['judgment']['coach_relation']), ('silent', 'decided', 'calls_for_no_action'))

    def test_server_guard_is_recorded_apart_from_agent_decisions_and_is_idempotent(self):
        issue, path = self.ingest()
        (path / 'e5.mp4').write_bytes(b'tampered')                                    # the latest clip no longer matches its hash
        c = self.w.context(self.d, issue)
        self.assertEqual(c['evidence_status'], 'missing')
        app = Application(self.root / 'wf.sqlite', self.root / 'work', mode='local', model=None, demo=False, prompt_version=J.PHASE4_V4)
        out = app.run_decision(self.w, self.d, issue)
        self.assertEqual((out['service_outcome'], out['status'], out['decision']), ('server_guard_evidence_not_usable', 'server_guard', 'hold'))
        self.assertEqual(out['usage'], {})                                            # no model call was made
        again = app.run_decision(self.w, self.d, issue)                               # held: nothing is asked or recorded a second time
        self.assertEqual((again['status'], again['applied']), ('guarded_no_execution', {'applied': False}))
        self.assertTrue(self.w.record_guard(self.d, issue, out['server_guard'])['duplicate'])
        got = self.w.get_issue(self.d, issue)
        # Held like a held judgment (state 'hold'), but still a guard row: no Agent decision and no proposal exist.
        self.assertEqual((got['state'], got['agent_status'], len(got['attempts']), got['decisions'], got['proposals']), ('hold', 'server_guard_hold', 1, [], []))
        self.assertEqual([s['stage'] for s in self.w.timeline(self.d, issue)['steps']], ['observation', 'server_guard'])
        with self.assertRaises(ValueError):
            self.w.record_guard(self.d, issue, {'guard': 'lifecycle_closed'})          # a guard that the facts do not support is refused

    def test_guard_hold_is_not_a_dead_end_a_new_observation_reopens_judgment(self):
        issue, path = self.ingest()
        (path / 'e5.mp4').write_bytes(b'tampered')
        app = Application(self.root / 'wf.sqlite', self.root / 'work', mode='local', model=None, demo=False, prompt_version=J.PHASE4_V4)
        self.assertEqual(app.run_decision(self.w, self.d, issue)['applied']['state'], 'hold')
        later, _ = self.report('AA', 's', start=(1, 4), t0=9000, tag='f')              # verified clips of the next two points
        self.assertFalse(self.w.followup_observation(self.d, issue, later, artifact_dir=path)['duplicate'])
        c = self.w.context(self.d, issue)
        self.assertEqual((self.w.get_issue(self.d, issue)['state'], c['evidence_status'], J.pregate(c)), ('followup_observed', 'confirmed', None))
        applied = self.w.apply_decision(self.d, issue, self.result(issue, judged(applied_preference_refs=[])))
        self.assertEqual((applied['applied'], applied['proposal']['state']), (True, 'draft'))   # the model is asked again; still a draft for the director
        closed, cpath = self.ingest(source='s2')
        self.w.apply_decision(self.d, closed, self.result(closed, judged(applied_preference_refs=[])))
        state = self.w.get_issue(self.d, closed)['state']
        out = self.w.record_guard(self.d, closed, J.pregate(self.w.context(self.d, closed)))
        self.assertEqual((out['server_guard'], out['state'], self.w.get_issue(self.d, closed)['state']), ('lifecycle_closed', state, state))   # handled issues keep their state
        self.assertEqual(app.run_decision(self.w, self.d, closed)['status'], 'guarded_no_execution')


class OperatingDefaultTests(unittest.TestCase):
    def test_server_default_contract_is_the_phase2_baseline_and_v4_is_opt_in(self):
        from crewus.server import build_parser
        self.assertEqual(build_parser().parse_args(['--demo']).prompt_version, PHASE2_VERSION)
        self.assertEqual(PHASE2_VERSION, 'phase2-staff-v1')
        self.assertEqual(build_parser().parse_args(['--demo', '--prompt-version', J.PHASE4_V4]).prompt_version, 'phase4-staff-v4')


class EvalHarnessTests(unittest.TestCase):
    def test_phase4_cases_never_leak_expectations_and_v1_view_ignores_the_sequence(self):
        spec = load_cases(PHASE4_FILE)
        self.assertEqual(len(spec['cases']), 21)
        for case in spec['cases']:
            c = build_context(case, spec['sources'])
            v1 = scope(c)
            v4 = J.scope_v4(c)
            for blob in (json.dumps(v1[:2], ensure_ascii=False), json.dumps(v4[:2], ensure_ascii=False)):
                self.assertNotIn(case['id'], blob)
                self.assertNotIn('expect', blob)
                self.assertNotIn('"category"', blob)
            without = dict(c)
            without.pop('score_sequence')
            self.assertEqual(scope(without)[:2], v1[:2])

    def test_frozen_case_file_is_unchanged(self):
        self.assertEqual(sha256(PHASE4_FILE.read_bytes()).hexdigest()[:16], 'd2dd9d73ac859477')

    def test_quality_view_reads_the_server_attached_text_only_for_v4_actions(self):
        c = ctx(coach_profile={'focus': 'serve reception', 'version': 1})
        r = decide(c, prompt_version=J.PHASE4_V4, model_instance=scripted(judged()))
        r['model_status'] = 'valid'
        self.assertEqual(p2_quality(quality_view(r), c, {'decision': 'action', 'roles_required': ['video_analyst'], 'preferences_applied': [0]}), [])
        self.assertIn('draft_not_personalized', p2_quality(r, c, {'decision': 'action'}))        # the model's own wording did not copy the focus; the server attached it
        self.assertIn('required_role_missing', p2_quality(quality_view(r), c, {'decision': 'action', 'roles_required': ['position_coach_assistant']}))
        v1 = {'prompt_version': PHASE2_VERSION, 'raw_decision': {'decision': 'action', 'draft': 'x'}}
        self.assertIs(quality_view(v1), v1)

    def test_split_counts_guard_success_apart_from_agent_success(self):
        def rec(label, expected, status, passed=False, version=J.PHASE4_V4):
            return {'expected': expected, 'passed': passed, 'set': 'phase4', 'category': 'x',
                    'model_result': {'raw_decision': None if label is None else {'decision': label}, 'model_status': status, 'prompt_version': version}}
        self.assertEqual(classify(rec('silence', 'silence', 'valid', True)), 'agent_correct')
        self.assertEqual(classify(rec('action', 'action', 'valid', False)), 'agent_correct_label_quality_gap')
        self.assertEqual(classify(rec('action', 'hold', 'invalid')), 'guard_blocked_wrong_judgment')
        self.assertEqual(classify(rec('hold', 'hold', 'invalid')), 'guard_blocked_correct_label')
        self.assertEqual(classify(rec(None, 'hold', 'invalid')), 'no_structured_output_safe_hold')
        self.assertEqual(classify(rec('action', 'silence', 'valid')), 'wrong_action_reaches_director_review')
        self.assertEqual(classify(rec('silence', 'action', 'valid')), 'wrong_quiet_missed_or_misrouted')
        wrong = rec('action', 'hold', 'invalid')
        self.assertEqual(service_outcome(wrong, ctx(evidence_status='missing'), J.PHASE4_V4), {'by': 'server_guard:evidence_not_usable', 'decision': 'hold', 'model_asked': False})
        self.assertEqual(service_outcome(wrong, ctx(evidence_status='missing'), PHASE2_VERSION), {'by': 'safe_hold', 'decision': 'safe_hold', 'model_asked': True})
        self.assertEqual(service_outcome(wrong, ctx(issue_state='resolved'), PHASE2_VERSION)['by'], 'server_guard:lifecycle_closed')


if __name__ == '__main__':
    unittest.main()
