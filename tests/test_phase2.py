"""Phase 2 contract, staff roles, personalization and security tests.

Wiring tests use an explicit scripted chat model through the real Deep Agents tool
loop; they verify contracts and guards, never model quality (status wiring_only).
"""
import json
import os
import re
import subprocess
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from langchain_core.messages import AIMessage

from crewus.agent import ScriptedModel
from crewus.decision import decide
from crewus.domain import ScoreEvent, digest
from crewus.staff import role_errors, build_work_package, delivery_block_reason, player_view, interpreter_needed
from crewus.staff_agent import scope, verify, PHASE2_VERSION, MAX_READS_PER_TOOL
from crewus.usage import record_usage, summarize, contains_secret
from crewus.workflow import Workflow

ROOT = Path(__file__).resolve().parents[1]
CLIP = ROOT / 'docs/evaluation/sample-evidence.mp4'


def ctx(**changes):
    base = {'team_id': 'team-a', 'event_id': 'ev-a', 'issue_id': 'issue-a', 'issue_state': 'new', 'evidence_status': 'confirmed',
            'coach_profile': {'focus': 'blocking', 'version': 3, 'intervention_preference': 'opponent runs only'},
            'evidence': [{'evidence_id': 'clip-actual', 'team_id': 'team-a', 'home': 16, 'away': 8, 'first_ms': 0, 'last_ms': 900}],
            'analytics': {'last_display_score': [16, 8], 'rotation': None, 'rally_count': None}, 'content_kind': 'synthetic',
            'coach_preferences': [{'preference_id': 'pref-1', 'text': 'Clip timeline first.', 'source': 'revision_lesson'}],
            'recipient': {'language': 'ko', 'coach_language': 'ko'}, 'our_side': 'home', 'context_hash': 'h'}
    base.update(changes)
    return base


def staff_action(**changes):
    base = {'decision': 'action', 'reason': 'Score display alone cannot establish technique.',
            'draft': 'Review additional blocking footage; the score display cannot show technique.',
            'evidence_refs': ['E1'], 'stats_refs': ['S1'], 'coach_focus': 'blocking',
            'staff_roles': ['video_analyst', 'performance_analyst'], 'applied_preference_refs': ['P1']}
    base.update(changes)
    return base


def quiet(kind='silence'):
    return {'decision': kind, 'reason': 'Already handled.', 'draft': '', 'evidence_refs': [], 'stats_refs': [], 'coach_focus': '',
            'staff_roles': [], 'applied_preference_refs': []}


READS = {'get_observation': 1, 'get_coach_context': 1}


class StaffContractTests(unittest.TestCase):
    def test_valid_action_resolves_all_refs(self):
        errors, refs, stats, prefs = verify(ctx(), staff_action(), READS)
        self.assertEqual((errors, refs, stats, prefs), ([], ['clip-actual'], ['last_display_score'], ['pref-1']))

    def test_phase1_guards_still_apply(self):
        self.assertIn('unverified_numeric_claim', verify(ctx(), staff_action(reason='Opponent scored 4 in a row.'), READS)[0])
        self.assertIn('unknown_evidence_ref', verify(ctx(), staff_action(evidence_refs=['E9']), READS)[0])
        self.assertIn('action_for_closed_or_duplicate_issue', verify(ctx(issue_state='resolved'), staff_action(), READS)[0])

    def test_invented_preference_ref_blocked(self):
        self.assertIn('unknown_preference_ref', verify(ctx(coach_preferences=[]), staff_action(), READS)[0])

    def test_action_requires_coach_philosophy_read(self):
        self.assertIn('coach_context_read_missing', verify(ctx(), staff_action(), {'get_observation': 1, 'get_coach_context': 0})[0])

    def test_silence_needs_no_coach_read_and_no_roles(self):
        self.assertEqual(verify(ctx(issue_state='duplicate'), quiet(), {'get_observation': 1, 'get_coach_context': 0})[0], [])
        bad = dict(quiet(), staff_roles=['team_manager'])
        self.assertIn('non_action_has_staff_role', verify(ctx(), bad, READS)[0])
        bad = dict(quiet('hold'), applied_preference_refs=['P1'])
        self.assertIn('non_action_has_artifact', verify(ctx(), bad, READS)[0])

    def test_role_preconditions(self):
        self.assertIn('performance_analyst_without_statistics', verify(ctx(), staff_action(stats_refs=[]), READS)[0])
        self.assertIn('action_without_staff_role', verify(ctx(), staff_action(staff_roles=[]), READS)[0])
        self.assertIn('interpreter_not_needed', verify(ctx(), staff_action(staff_roles=['position_coach_assistant', 'interpreter']), READS)[0])
        foreign = ctx(recipient={'language': 'en', 'coach_language': 'ko'})
        self.assertIn('interpreter_required_for_recipient_language', verify(foreign, staff_action(staff_roles=['position_coach_assistant']), READS)[0])
        self.assertEqual(verify(foreign, staff_action(staff_roles=['position_coach_assistant', 'interpreter']), READS)[0], [])
        self.assertIn('unknown_staff_role', role_errors(['head_coach'], decision='action', evidence_refs=['x'], stats_refs=[], draft='d', recipient={}))

    def test_tool_budget(self):
        self.assertIn('tool_call_budget_exceeded', verify(ctx(), staff_action(), {'get_observation': MAX_READS_PER_TOOL + 1, 'get_coach_context': 1})[0])

    def test_scope_separates_one_time_instruction_from_standing_preferences(self):
        obs, coach, _a, _s, prefs = scope(ctx(observation_notes='Only for today.'))
        self.assertEqual(coach['one_time_instruction'], 'Only for today.')
        self.assertEqual(coach['standing_preferences'], [{'ref': 'P1', 'text': 'Clip timeline first.', 'source': 'revision_lesson'}])
        self.assertNotIn('coach_preferences', obs)
        self.assertFalse(coach['recipient']['interpreter_needed'])
        with self.assertRaises(ValueError):
            scope(ctx(coach_preferences=[{'preference_id': 'x', 'text': 'inferred taste', 'source': 'model_inferred'}]))

    def test_work_package_renders_only_verified_data(self):
        pkg = build_work_package(['interpreter', 'video_analyst', 'position_coach_assistant'], draft='Task', evidence=ctx()['evidence'],
                                 evidence_refs=['clip-actual'], resolved_statistics={}, recipient={'language': 'en', 'coach_language': 'ko'})
        self.assertEqual(pkg['roles'], ['video_analyst', 'position_coach_assistant', 'interpreter'])
        self.assertEqual(pkg['sections']['video_analyst']['clips'][0]['display_score'], [16, 8])
        self.assertEqual(pkg['audience'], 'player')
        self.assertEqual(delivery_block_reason({'work_package': pkg}), 'interpreter translation required before delivery')
        staff = build_work_package(['video_analyst'], draft='x', evidence=ctx()['evidence'], evidence_refs=['clip-actual'], resolved_statistics={}, recipient={})
        self.assertEqual(delivery_block_reason({'work_package': staff}), 'staff-only work package has no player delivery')
        self.assertTrue(interpreter_needed({'language': 'en', 'coach_language': 'ko'}))


def scripted_staff(decision_args, extra_reads=0):
    calls = [AIMessage(content='', tool_calls=[{'name': 'get_observation', 'args': {}, 'id': 'r1'}]),
             AIMessage(content='', tool_calls=[{'name': 'get_coach_context', 'args': {}, 'id': 'r2'}])]
    for i in range(extra_reads):
        calls.append(AIMessage(content='', tool_calls=[{'name': 'get_observation', 'args': {}, 'id': f'x{i}'}]))
    calls.append(AIMessage(content='', tool_calls=[{'name': 'StaffDecision', 'args': decision_args, 'id': 'decision'}]))
    return ScriptedModel(responses=calls + [AIMessage(content='done')])


class StaffSDKWiringTests(unittest.TestCase):
    def test_real_sdk_loop_counts_reads_and_is_wiring_only(self):
        r = decide(ctx(), prompt_version=PHASE2_VERSION, model_instance=scripted_staff(staff_action()))
        self.assertEqual(r['model_status'], 'wiring_only')
        self.assertEqual(r['tool_calls'], {'get_observation': 1, 'get_coach_context': 1})
        self.assertEqual(r['redundant_tool_calls'], 0)
        self.assertEqual(r['staff_roles'], ['video_analyst', 'performance_analyst'])
        self.assertEqual(r['applied_preference_ids'], ['pref-1'])

    def test_repeated_reads_counted_then_refused(self):
        r = decide(ctx(), prompt_version=PHASE2_VERSION, model_instance=scripted_staff(staff_action(), extra_reads=2))
        self.assertEqual(r['redundant_tool_calls'], 1)
        self.assertEqual(r['refused_tool_calls'], 1)
        self.assertIn('tool_call_budget_exceeded', r['validation_errors'])
        self.assertEqual(r['model_status'], 'invalid')
        refused = [t for t in r['trace'] if t.get('tool_result') == 'get_observation' and 'refused' in t.get('result', '')]
        self.assertEqual(len(refused), 1)

    @patch.dict('os.environ', {'CREWUS_FREE_PROVIDER_CONFIRMED': 'groq', 'GROQ_API_KEY': 'dummy-test-key'}, clear=True)
    def test_remote_never_receives_consented_data_in_phase2(self):
        r = decide(ctx(content_kind='consented'), mode='groq', model='openai/gpt-oss-20b', prompt_version=PHASE2_VERSION)
        self.assertEqual(r['validation_errors'], ['cloud_consent_not_established'])
        self.assertFalse(r['trace'])

    @patch.dict('os.environ', {}, clear=True)
    def test_remote_without_free_confirmation_is_blocked_before_any_call(self):
        r = decide(ctx(), mode='gemini', model='gemini-3.5-flash-lite', prompt_version=PHASE2_VERSION)
        self.assertEqual(r['validation_errors'], ['free_only_account_confirmation_required'])
        self.assertEqual(r['model_attempts'], [])


class Phase2WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.db = self.root / 'wf.sqlite'
        self.w = Workflow(self.db, allow_test_decisions=True)
        t = self.w.seed_demo()
        self.d, self.c, self.p, self.p2, self.o = t['director'], t['coach'], t['player'], t['player2'], t['other_director']

    def tearDown(self):
        self.w.close()
        self.tmp.cleanup()

    def ingest(self, source='s', recipient='player', **kw):
        path = self.root / source
        path.mkdir(exist_ok=True)
        ev = ScoreEvent('demo-team', 'm', source, 'replay', 'synthetic', 1300, 1, 0, 0.9, digest(['demo-team', source, 'clip']))
        clip = path / 'e.mp4'
        clip.write_bytes(CLIP.read_bytes())
        report = {'events': [ev.to_dict()], 'evidence': [{'evidence_id': ev.evidence_id, 'first_ms': 1000, 'last_ms': 2000, 'file': 'e.mp4',
                                                           'sha256': sha256(clip.read_bytes()).hexdigest()}], 'unknown_observations': []}
        return self.w.ingest(report, self.d, artifact_dir=path, recipient_id=recipient, **kw)['issue_id'], report, path

    def decision(self, issue, roles, prefs=(), draft='Review the clip for blocking; the score display cannot show technique.', stats=True):
        c = self.w.context(self.d, issue)
        refs = ['last_display_score'] if stats else []
        return {'context_hash': c['context_hash'], 'decision': 'action', 'reason': 'Wiring test only.', 'draft': draft,
                'evidence_refs': [c['evidence'][-1]['evidence_id']], 'stats_refs': refs,
                'resolved_statistics': {k: c['analytics'][k] for k in refs}, 'staff_roles': roles, 'applied_preference_ids': list(prefs),
                'model': 'explicit-test-double', 'model_status': 'wiring_only', 'validation_errors': [], 'trace': [], 'prompt_version': PHASE2_VERSION}

    def approve(self, p):
        return self.w.review(self.d, p['proposal_id'], p['version'], p['payload_hash'], 'approved')

    def deliver(self, p):
        return self.w.deliver(self.d, p['proposal_id'], p['version'], p['payload_hash'])

    def test_preference_crud_is_director_only_and_team_isolated(self):
        with self.assertRaises(PermissionError):
            self.w.add_preference(self.c, 'coach cannot write director prefs')
        with self.assertRaises(PermissionError):
            self.w.add_preference(self.p, 'player cannot either')
        pid = self.w.add_preference(self.d, 'Clip timeline before player tasks.')['preference_id']
        self.assertEqual([x['text'] for x in self.w.get_profile(self.d)['preferences']], ['Clip timeline before player tasks.'])
        self.assertEqual(self.w.get_profile(self.o)['preferences'], [])
        with self.assertRaises(KeyError):
            self.w.delete_preference(self.o, pid)
        self.w.update_preference(self.d, pid, 'Clip timeline first, then player tasks.')
        self.assertEqual(self.w.get_profile(self.d)['preferences'][0]['text'], 'Clip timeline first, then player tasks.')
        self.w.delete_preference(self.d, pid)
        prof = self.w.get_profile(self.d)
        self.assertEqual(prof['preferences'], [])
        self.assertNotIn('Clip timeline', json.dumps(prof['memory']))  # history keeps only ids
        mem_id = prof['memory'][0]['id']
        self.w.delete_memory(self.d, mem_id)
        self.assertNotIn(mem_id, [m['id'] for m in self.w.get_profile(self.d)['memory']])

    def test_rejection_lesson_reaches_next_context_but_one_time_revision_does_not(self):
        issue, *_ = self.ingest('first')
        p = self.w.apply_decision(self.d, issue, self.decision(issue, ['video_analyst']))['proposal']
        p = self.w.revise(self.d, p['proposal_id'], p['version'], p['payload_hash'], 'One-off wording change.', reason='just this time')
        self.w.review(self.d, p['proposal_id'], p['version'], p['payload_hash'], 'rejected', 'No tasks for routine swings.', remember_reason=True)
        issue2, *_ = self.ingest('second')
        prefs = self.w.context(self.d, issue2)['coach_preferences']
        self.assertEqual([(x['text'], x['source']) for x in prefs], [('No tasks for routine swings.', 'rejection_lesson')])
        with self.assertRaises(ValueError):
            self.w.review(self.d, p['proposal_id'], p['version'], p['payload_hash'], 'approved', 'x', remember_reason=True)

    def test_applied_preference_snapshot_and_unknown_preference_blocked(self):
        pid = self.w.add_preference(self.d, 'Attach statistics for the analyst.')['preference_id']
        issue, *_ = self.ingest('a')
        bad = self.w.apply_decision(self.d, issue, self.decision(issue, ['video_analyst'], prefs=['pref-invented']))
        self.assertFalse(bad['applied'])
        issue2, *_ = self.ingest('b')
        ok = self.w.apply_decision(self.d, issue2, self.decision(issue2, ['performance_analyst', 'video_analyst'], prefs=[pid]))
        payload = ok['proposal']['payload']
        self.assertEqual(payload['applied_preferences'], [{'preference_id': pid, 'text': 'Attach statistics for the analyst.', 'source': 'explicit'}])
        self.assertEqual(payload['work_package']['sections']['performance_analyst']['statistics'], {'last_display_score': [1, 0]})

    def test_server_rechecks_role_preconditions(self):
        issue, *_ = self.ingest('pre')
        r = self.w.apply_decision(self.d, issue, self.decision(issue, ['performance_analyst'], stats=False))
        self.assertFalse(r['applied'])
        self.assertIn('performance_analyst_without_statistics', r['validation_errors'][0])

    def test_staff_only_work_is_never_delivered_to_player(self):
        issue, *_ = self.ingest('staff')
        p = self.w.apply_decision(self.d, issue, self.decision(issue, ['video_analyst']))['proposal']
        p = self.approve(p)
        with self.assertRaisesRegex(ValueError, 'staff-only'):
            self.deliver(p)
        self.assertEqual(self.w.inbox(self.p), [])

    def test_interpreter_translation_must_be_approved_before_delivery(self):
        issue, *_ = self.ingest('foreign', recipient='player2')
        self.assertEqual(self.w.context(self.d, issue)['recipient']['language'], 'en')
        bad = self.w.apply_decision(self.d, issue, self.decision(issue, ['position_coach_assistant']))
        self.assertFalse(bad['applied'])  # interpreter required for an English-speaking recipient
        issue, *_ = self.ingest('foreign2', recipient='player2')
        p = self.w.apply_decision(self.d, issue, self.decision(issue, ['position_coach_assistant', 'interpreter']))['proposal']
        approved = self.approve(p)
        with self.assertRaisesRegex(ValueError, 'translation required'):
            self.deliver(approved)
        p2 = self.w.revise(self.d, approved['proposal_id'], approved['version'], approved['payload_hash'], approved['payload']['draft'],
                           translation='Review the clip with staff; the score display cannot show technique.')
        with self.assertRaises(ValueError):  # the edit created a new version; the old approved version is stale
            self.w.deliver(self.d, approved['proposal_id'], approved['version'], approved['payload_hash'])
        with self.assertRaises(ValueError):
            self.deliver(p2)  # new version is not approved yet
        self.assertEqual(self.deliver(self.approve(p2))['delivered'], True)
        self.assertTrue(self.w.deliver(self.d, p2['proposal_id'], p2['version'], p2['payload_hash'])['duplicate'])
        inbox = self.w.inbox(self.p2)
        self.assertEqual(len(inbox), 1)
        view = inbox[0]['payload']
        self.assertEqual(view['translation']['language'], 'en')
        self.assertNotIn('work_package', view)
        self.assertNotIn('reason', view)
        self.assertNotIn('model', view)
        self.assertEqual(self.w.inbox(self.p), [])

    def test_same_objective_statistics_across_coach_philosophies(self):
        issue, *_ = self.ingest('same')
        before = self.w.context(self.d, issue)
        self.w.update_profile(self.d, {'focus': 'serve pressure', 'tactical_philosophy': 'Aggressive serving.'}, 'explicit change')
        self.w.add_preference(self.d, 'Prefer staff reviews.')
        after = self.w.context(self.d, issue)
        self.assertEqual(before['analytics'], after['analytics'])
        self.assertEqual(before['evidence'], after['evidence'])
        self.assertNotEqual(before['context_hash'], after['context_hash'])

    def test_full_loop_timeline_and_restart_recovery(self):
        issue, report, path = self.ingest('loop', our_side='home', observation_notes='Today only.')
        self.assertEqual(self.w.context(self.d, issue)['our_side'], 'home')
        p = self.w.apply_decision(self.d, issue, self.decision(issue, ['video_analyst', 'position_coach_assistant', 'team_manager']))['proposal']
        p = self.w.revise(self.d, p['proposal_id'], p['version'], p['payload_hash'], 'Edited player task; score display cannot show technique.',
                          reason='Shorter task for players next time.', remember_reason=True)
        self.assertEqual(p['payload']['work_package']['sections']['position_coach_assistant']['player_task'],
                         'Edited player task; score display cannot show technique.')
        p = self.approve(p)
        self.deliver(p)
        self.w.acknowledge(self.p, p['proposal_id'], p['version'], 'Received.')
        follow = ScoreEvent('demo-team', 'm', 'loop-follow', 'replay', 'synthetic', 1300, 2, 0, 0.9, digest(['demo-team', 'loop-follow', 'clip']))
        fpath = self.root / 'loop-follow'; fpath.mkdir()
        clip = fpath / 'e.mp4'; clip.write_bytes(CLIP.read_bytes())
        self.w.followup_observation(self.d, issue, {'events': [follow.to_dict()], 'evidence': [{'evidence_id': follow.evidence_id, 'first_ms': 1000,
                                    'last_ms': 2000, 'file': 'e.mp4', 'sha256': sha256(clip.read_bytes()).hexdigest()}], 'unknown_observations': []}, artifact_dir=fpath)
        self.w.followup(self.d, issue, 'insufficient_evidence', 'Score display only; technique unverified.')
        self.w.close()
        self.w = Workflow(self.db)  # restart
        t = self.w.timeline(self.d, issue)
        stages = [s['stage'] for s in t['steps']]
        for stage in ('observation', 'agent_decision', 'proposal_version', 'director_review', 'delivered_to_player', 'player_response', 'followup_outcome'):
            self.assertIn(stage, stages)
        self.assertTrue(t['loop_complete'])
        self.assertEqual(self.w.get_profile(self.d)['preferences'][0]['source'], 'revision_lesson')
        with self.assertRaises(KeyError):
            self.w.timeline(self.o, issue)
        with self.assertRaises(PermissionError):
            self.w.timeline(self.p, issue)

    def test_player_cannot_manage_personalization(self):
        for call in (lambda: self.w.get_profile(self.p), lambda: self.w.delete_memory(self.p, 1), lambda: self.w.update_preference(self.c, 'x', 'y')):
            with self.assertRaises(PermissionError):
                call()


class UsageAndSecretTests(unittest.TestCase):
    def test_ledger_only_counts_actual_invocations_and_never_secrets(self):
        with tempfile.TemporaryDirectory() as d:
            log = Path(d) / 'u.jsonl'
            self.assertIsNone(record_usage({'model_attempts': [], 'mode': 'groq'}, path=log))
            row = record_usage({'model_attempts': [{}], 'mode': 'groq', 'model': 'openai/gpt-oss-20b', 'usage': {'input_tokens': 10, 'output_tokens': 3},
                                'validation_errors': ['remote_quota_exhausted'], 'quota_exhausted': True}, path=log)
            self.assertEqual(row['failure_type'], 'quota_exhausted')
            with self.assertRaises(RuntimeError):
                record_usage({'model_attempts': [{}], 'mode': 'groq', 'model': 'gsk_' + 'a' * 30}, path=log)
            s = summarize(log)['groq:openai/gpt-oss-20b']
            self.assertEqual((s['invocations'], s['input_tokens'], s['failure_types']), (1, 10, {'quota_exhausted': 1}))

    def test_no_secret_shaped_values_in_tracked_files(self):
        files = subprocess.run(['git', 'ls-files'], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split()
        offenders = []
        for name in files:
            path = ROOT / name
            if path.suffix in ('.mp4', '.webm', '.png', '.jpg', '.traineddata', '.sqlite') or not path.is_file():
                continue
            try:
                if contains_secret(path.read_text(encoding='utf-8')):
                    offenders.append(name)
            except UnicodeDecodeError:
                continue
        self.assertEqual(offenders, [])

    def test_env_files_are_ignored(self):
        out = subprocess.run(['git', 'check-ignore', '.env', '.env.local'], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(out.stdout.split(), ['.env', '.env.local'])


class E2EScriptWiringTest(unittest.TestCase):
    """Runs scripts/phase2_e2e.py end to end with real OCR and a declared test-double decision (wiring only)."""

    def test_e2e_script_loop_with_test_double(self):
        import sys
        import scripts.phase2_e2e as e2e
        original_init = Workflow.__init__

        def init(self, path, *, allow_test_decisions=False):
            original_init(self, path, allow_test_decisions=True)

        def double(context, **kw):
            eid = context['evidence'][-1]['evidence_id']
            return {'context_hash': context['context_hash'], 'decision': 'action', 'reason': 'WIRING TEST ONLY.',
                    'draft': 'WIRING TEST ONLY: review serve reception clips; the score display cannot show technique.',
                    'evidence_refs': [eid], 'stats_refs': [], 'resolved_statistics': {}, 'coach_focus': 'serve reception',
                    'staff_roles': ['video_analyst', 'position_coach_assistant', 'team_manager'],
                    'applied_preference_ids': [p['preference_id'] for p in context['coach_preferences']],
                    'trace': [], 'validation_errors': [], 'model': 'e2e-test-double', 'model_status': 'wiring_only',
                    'prompt_version': PHASE2_VERSION, 'elapsed_seconds': 0.0}
        with tempfile.TemporaryDirectory() as d, patch.object(Workflow, '__init__', init), patch('crewus.decision.decide', double), \
                patch.object(sys, 'argv', ['phase2_e2e', '--out', str(Path(d) / 'run')]):
            code = e2e.main()
            rec = json.loads((Path(d) / 'run' / 'result.json').read_text())
        self.assertEqual(rec['status'], 'complete_loop_and_lesson_applied', rec.get('error'))
        self.assertEqual(code, 0)
        self.assertTrue(rec['stages']['next_observation']['same_objective_statistics'])
        self.assertTrue(rec['stages']['duplicate_delivery']['duplicate'])
        self.assertEqual(rec['stages']['other_player_inbox'], 0)
        self.assertIn('not approved', rec['stages']['unapproved_delivery_blocked'])


class EvalHarnessTests(unittest.TestCase):
    def test_phase2_cases_never_leak_expectations_into_model_context(self):
        from scripts.phase2_eval import load_cases, build_context
        spec = load_cases()
        self.assertGreaterEqual(len(spec['cases']), 14)
        for case in spec['cases']:
            c = build_context(case, spec['sources'])
            obs, coach, *_ = scope(c)
            blob = json.dumps([obs, coach], ensure_ascii=False)
            self.assertNotIn(case['id'], blob)
            self.assertNotIn(case['category'], blob)
            self.assertNotIn('expect', blob)

    def test_pairs_share_identical_objective_statistics(self):
        from scripts.phase2_eval import load_cases, build_context
        spec = load_cases()
        by = {c['id']: build_context(c, spec['sources']) for c in spec['cases']}
        for a, b in (('p2_coach_runs_only_routine', 'p2_coach_every_change_routine'), ('p2_coach_serve_pressure', 'p2_coach_reception_first'),
                     ('p2_foreign_player_task', 'p2_same_language_task')):
            self.assertEqual(by[a]['analytics'], by[b]['analytics'])
            self.assertEqual(by[a]['evidence'], by[b]['evidence'])


if __name__ == '__main__':
    unittest.main()


class ReviewFindingRegressionTests(Phase2WorkflowTests):
    """Regressions for the independent Phase 2 review findings."""
    test_preference_crud_is_director_only_and_team_isolated = None
    test_rejection_lesson_reaches_next_context_but_one_time_revision_does_not = None
    test_applied_preference_snapshot_and_unknown_preference_blocked = None
    test_server_rechecks_role_preconditions = None
    test_staff_only_work_is_never_delivered_to_player = None
    test_interpreter_translation_must_be_approved_before_delivery = None
    test_same_objective_statistics_across_coach_philosophies = None
    test_full_loop_timeline_and_restart_recovery = None
    test_player_cannot_manage_personalization = None

    def foreign_proposal(self, source):
        issue, *_ = self.ingest(source, recipient='player2')
        return issue, self.w.apply_decision(self.d, issue, self.decision(issue, ['position_coach_assistant', 'interpreter']))['proposal']

    def test_changed_draft_invalidates_old_translation(self):
        _, p = self.foreign_proposal('stale')
        p = self.w.revise(self.d, p['proposal_id'], p['version'], p['payload_hash'], p['payload']['draft'], translation='TRANSLATION ONE')
        p = self.w.revise(self.c, p['proposal_id'], p['version'], p['payload_hash'], 'A completely different task; score display cannot show technique.')
        interp = p['payload']['work_package']['sections']['interpreter']
        self.assertIsNone(interp['translation'])
        with self.assertRaisesRegex(ValueError, 'translation required'):
            self.deliver(self.approve(p))

    def test_only_director_translates_and_is_recorded(self):
        _, p = self.foreign_proposal('coach-tr')
        with self.assertRaises(PermissionError):
            self.w.revise(self.c, p['proposal_id'], p['version'], p['payload_hash'], p['payload']['draft'], translation='coach wrote this')
        p = self.w.revise(self.d, p['proposal_id'], p['version'], p['payload_hash'], p['payload']['draft'], translation='director wrote this')
        self.assertEqual(p['payload']['work_package']['sections']['interpreter']['translated_by'], 'director')

    def test_followup_not_allowed_while_player_task_awaits_delivery(self):
        issue, *_ = self.ingest('mixed')
        a = self.approve(self.w.apply_decision(self.d, issue, self.decision(issue, ['video_analyst']))['proposal'])
        self.assertEqual(a['payload']['work_package']['audience'], 'staff')
        # Simulate a second approved player-audience proposal on the same issue.
        self.w.db.execute("UPDATE wf_proposal SET payload=json_set(payload,'$.work_package.audience','player') WHERE proposal_id=?", (a['proposal_id'],))
        follow = ScoreEvent('demo-team', 'm', 'mixed-f', 'replay', 'synthetic', 1300, 2, 0, 0.9, digest(['demo-team', 'mixed-f', 'clip']))
        with self.assertRaisesRegex(ValueError, 'delivery or prior followup required'):
            self.w.followup_observation(self.d, issue, {'events': [follow.to_dict()], 'evidence': [], 'unknown_observations': []})

    def test_usage_log_failure_does_not_crash_decision(self):
        with patch('crewus.staff_agent.record_usage', side_effect=OSError('disk')), \
                patch('crewus.decision._provider', return_value=(scripted_staff(staff_action()), 'scripted-real-path')):
            r = decide(ctx(), prompt_version=PHASE2_VERSION)
        self.assertEqual(r['usage_log_error'], 'OSError')


class StaffV2SchemaTests(unittest.TestCase):
    def test_v2_schema_limits_refs_to_existing_aliases_same_prompt(self):
        from crewus.staff_agent import response_schema, PHASE2_V2, PROMPTS
        self.assertEqual(PROMPTS[PHASE2_V2], PROMPTS[PHASE2_VERSION])
        m = response_schema(PHASE2_V2, {'E1': 'a'}, {'S1': 'x'}, {})
        self.assertEqual(m.__name__, 'StaffDecision')
        props = m.model_json_schema()['properties']
        items = props['evidence_refs']['items']  # one alias -> 'const', several -> 'enum'
        self.assertEqual(items.get('enum', [items.get('const')]), ['E1'])
        two = response_schema(PHASE2_V2, {'E1': 'a', 'E2': 'b'}, {}, {}).model_json_schema()['properties']
        self.assertEqual(two['evidence_refs']['items']['enum'], ['E1', 'E2'])
        self.assertEqual(two['stats_refs']['maxItems'], 0)
        self.assertEqual(props['applied_preference_refs']['maxItems'], 0)

    def test_v2_invented_preference_never_becomes_a_decision(self):
        from crewus.staff_agent import PHASE2_V2
        r = decide(ctx(coach_preferences=[]), prompt_version=PHASE2_V2,
                   model_instance=scripted_staff(staff_action(applied_preference_refs=['intervention_preference'])))
        self.assertEqual(r['model_status'], 'invalid')
        self.assertIsNone(r['raw_decision'])
