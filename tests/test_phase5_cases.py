"""The Phase 5 unpublished set and its real-video sources are frozen: any edit changes these hashes."""
import hashlib
import json
import unittest
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FROZEN = {
    'evals/phase5_fresh_cases.json': '57902473481f9a64d8431fed678092b2e802de92daa5c2a47f8ad15c1a03ea4e',
    'docs/evaluation/phase5-video/set1/pipeline.json': 'b63aa6b6e7a867b98728bbe3e134070da0dc78d22bace2052eb652b78d57a848',
    'docs/evaluation/phase5-video/set2/pipeline.json': 'ddf83786631ee058cd8c2daf766431613889a182ef1837c17fd3f967d4d03e41',
}


class FrozenPhase5Set(unittest.TestCase):
    def test_files_are_unchanged(self):
        for name, expected in FROZEN.items():
            self.assertEqual(hashlib.sha256((ROOT / name).read_bytes()).hexdigest(), expected, name)

    def test_shape_and_balance(self):
        spec = json.loads((ROOT / 'evals/phase5_fresh_cases.json').read_text(encoding='utf-8'))
        cases = spec['cases']
        self.assertEqual(len(cases), 33)
        self.assertEqual(len({c['id'] for c in cases}), 33)
        self.assertEqual(Counter(c['expect']['decision'] for c in cases), {'action': 13, 'silence': 14, 'hold': 6})
        self.assertEqual(sum(c['source'].startswith('kusf') for c in cases), 27)
        for c in cases:
            self.assertIn(c['source'], spec['sources'])
            self.assertTrue((ROOT / spec['sources'][c['source']]).is_file())

    def test_no_case_id_or_expectation_in_runtime_code(self):
        ids = [c['id'] for c in json.loads((ROOT / 'evals/phase5_fresh_cases.json').read_text(encoding='utf-8'))['cases']]
        for path in (ROOT / 'crewus').glob('*.py'):
            text = path.read_text(encoding='utf-8')
            for case_id in ids:
                self.assertNotIn(case_id, text, f'{path.name} mentions an evaluation case')


if __name__ == '__main__':
    unittest.main()
