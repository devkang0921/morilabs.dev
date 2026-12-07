"""PHP finalizeDirect caption revision contract at the worker boundary."""
import unittest

from candidate_pipeline import validate_selection


class FinalCaptionContractTests(unittest.TestCase):
    def test_direct_final_revision_matches_frozen_override(self):
        candidates = [{'id': '2', 'durationSeconds': 44.72}]
        base = dict(candidateId='2', speed=1.2, backgroundId='sea', musicId='none',
                    musicVolume=.25, captionsRevision=0,
                    candidateOverrides=[dict(id='2', captions=[], captionsRevision=0)])
        self.assertEqual(validate_selection(base, candidates)['captionsRevision'], 0)
        for value in (True, None, '0', -1, 2147483648, 1):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_selection(dict(base, captionsRevision=value), candidates)
        legacy = {key: value for key, value in base.items() if key != 'captionsRevision'}
        self.assertNotIn('captionsRevision', validate_selection(legacy, candidates))


if __name__ == '__main__':
    unittest.main()
