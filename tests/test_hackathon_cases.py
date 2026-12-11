"""The hackathon unpublished judgment set is frozen: any edit changes this hash."""
import hashlib
import json
import unittest
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / 'evals/hackathon_judgment_cases.json'
FROZEN = 'fcdc6622a2c3cd4e7478ef372e5085ba27ff6b3c6edd48b664e8409adc7d498c'


class FrozenHackathonSet(unittest.TestCase):
    def setUp(self):
        self.spec = json.loads(CASES.read_text(encoding='utf-8'))

    def test_file_is_unchanged(self):
        self.assertEqual(hashlib.sha256(CASES.read_bytes()).hexdigest(), FROZEN)

    def test_shape_and_balance(self):
        cases = self.spec['cases']
        self.assertEqual(len(cases), 33)
        self.assertEqual(len({c['id'] for c in cases}), 33)
        self.assertEqual(Counter(c['expect']['decision'] for c in cases), {'action': 12, 'silence': 16, 'hold': 5})
        self.assertEqual(sum(c['source'].startswith('kusf') for c in cases), 22)
        for c in cases:
            self.assertTrue((ROOT / self.spec['sources'][c['source']]).is_file())
        ids = {c['id'] for c in cases}
        for pair in self.spec['pairs']:
            self.assertTrue(set(pair['cases']) <= ids)

    def test_no_overlap_with_the_phase5_set(self):
        old = json.loads((ROOT / 'evals/phase5_fresh_cases.json').read_text(encoding='utf-8'))['cases']
        key = lambda c: (c['source'], c['end_ms'], c['our_side'], json.dumps(c['coach'], sort_keys=True), json.dumps(c.get('preferences', []), sort_keys=True))
        self.assertFalse({key(c) for c in old} & {key(c) for c in self.spec['cases']})

    def test_no_case_id_or_guidance_text_in_runtime_code(self):
        texts = [c['id'] for c in self.spec['cases']]
        for c in self.spec['cases']:
            texts += [v for v in c['coach'].values() if len(v) > 20] + [p['text'] for p in c.get('preferences', [])]
            if c.get('one_time_instruction'):
                texts.append(c['one_time_instruction'])
        for path in (ROOT / 'crewus').glob('*.py'):
            source = path.read_text(encoding='utf-8')
            for text in texts:
                self.assertNotIn(text, source, f'{path.name} contains evaluation case text')


if __name__ == '__main__':
    unittest.main()
