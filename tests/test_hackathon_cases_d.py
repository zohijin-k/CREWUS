"""The fourth unpublished judgment set (written after v7 was scored, before any phase8 contract code) is frozen: any edit changes this hash."""
import hashlib
import json
import unittest
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / 'evals/hackathon_judgment_cases_d.json'
FROZEN = '05417b1bb72d8c76ae70baa1d38e21c67240d46ad569c6dd369a2a95f65ece05'


class FrozenHackathonSetD(unittest.TestCase):
    def setUp(self):
        self.spec = json.loads(CASES.read_text(encoding='utf-8'))

    def test_file_is_unchanged(self):
        self.assertEqual(hashlib.sha256(CASES.read_bytes()).hexdigest(), FROZEN)

    def test_shape_and_balance(self):
        cases = self.spec['cases']
        self.assertEqual(len(cases), 24)
        self.assertEqual(len({c['id'] for c in cases}), 24)
        self.assertEqual(Counter(c['expect']['decision'] for c in cases), {'action': 8, 'silence': 11, 'hold': 5})
        self.assertEqual(sum(c['source'].startswith('kusf') for c in cases), 17)
        for c in cases:
            self.assertTrue((ROOT / self.spec['sources'][c['source']]).is_file())
        ids = {c['id'] for c in cases}
        for pair in self.spec['pairs']:
            self.assertTrue(set(pair['cases']) <= ids)

    def test_no_overlap_with_the_earlier_sets(self):
        old = [c for name in ('phase5_fresh_cases.json', 'hackathon_judgment_cases.json', 'hackathon_judgment_cases_c.json') for c in json.loads((ROOT / 'evals' / name).read_text(encoding='utf-8'))['cases']]
        moment = lambda c: (c['source'], c['end_ms'], c['our_side'])
        self.assertFalse({moment(c) for c in old} & {moment(c) for c in self.spec['cases']})
        key = lambda c: (c['source'], c['end_ms'], c['our_side'], json.dumps(c['coach'], sort_keys=True), json.dumps(c.get('preferences', []), sort_keys=True))
        self.assertFalse({key(c) for c in old} & {key(c) for c in self.spec['cases']})

    def test_no_case_id_or_guidance_text_in_runtime_code(self):
        texts = [c['id'] for c in self.spec['cases']]
        for c in self.spec['cases']:
            # 'important changes only' is the product's own default profile text (crewus/workflow.py); a case that uses the default is not a leak
            texts += [v for v in c['coach'].values() if len(v) > 20 and v != 'important changes only'] + [p['text'] for p in c.get('preferences', [])]
            if c.get('one_time_instruction'):
                texts.append(c['one_time_instruction'])
        for path in (ROOT / 'crewus').glob('*.py'):
            source = path.read_text(encoding='utf-8')
            for text in texts:
                self.assertNotIn(text, source, f'{path.name} contains evaluation case text')


if __name__ == '__main__':
    unittest.main()
