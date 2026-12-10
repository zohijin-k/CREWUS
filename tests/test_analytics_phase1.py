import unittest
from crewus.domain import ScoreEvent
from crewus.analytics_phase1 import analyze_observation_sequence


class SequenceTests(unittest.TestCase):
    def test_run_breaks_on_missing_transition(self):
        values=[(0,0),(1,0),(2,0),(2,1),(2,3),(2,4),(2,5)]
        events=[ScoreEvent("A","m","s","replay","synthetic",i*100,*v,.9,f"e{i}") for i,v in enumerate(values)]
        stats=analyze_observation_sequence(events,"A")
        self.assertEqual(stats["latest_contiguous_display_run"],{"side":"away","observed_transitions":2})
        self.assertEqual(stats["longest_contiguous_display_runs"],{"home":2,"away":2})
        self.assertIn("unknown",stats["recent_display_transitions"])
        self.assertIsNone(stats["rally_count"])
