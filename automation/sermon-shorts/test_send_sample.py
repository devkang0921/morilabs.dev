import json
from pathlib import Path
import tempfile
import unittest

from send_sample import prepare


class PrivateUploadTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.media = self.root / "input file"
        self.media.write_bytes(b"fixture")

    def prepare(self, **changes):
        args = dict(source=self.media, title_card=self.media, ending_cards=[self.media],
                    start=0, duration=31, title="설교", subtitles=None,
                    bundle=self.root / "bundle", remote="/private/jobs/test")
        args.update(changes)
        return prepare(**args)

    def test_private_bundle_and_fixed_paths(self):
        job = self.prepare(subtitles=self.media)
        bundle = self.root / "bundle"
        self.assertEqual(bundle.stat().st_mode & 0o777, 0o700)
        self.assertEqual((bundle / "source").stat().st_mode & 0o777, 0o600)
        self.assertEqual(job["clip"]["source"], "/private/jobs/test/source")
        self.assertEqual(job["clip"]["subtitles"], "/private/jobs/test/captions")
        self.assertEqual(json.loads((bundle / "manifest.json").read_text()), job)
        self.assertEqual(job["upload"], {"privacyStatus": "private", "autoPublish": False})

    def test_manual_intake_without_instagram_uses_admin_snapshot(self):
        job = self.prepare(title_card=None, ending_cards=[])
        self.assertEqual(job['segments'], [{'kind': 'sermon'}])
        self.assertTrue(job['useAdminEndingText'])
        self.assertNotIn('endingText', job)
        self.assertFalse((self.root / 'bundle' / 'title-card').exists())

    def test_explicit_text_and_blank_override(self):
        job = self.prepare(title_card=None, ending_cards=[], ending_text=' 감사해요 ')
        self.assertEqual(job['endingText'], '감사해요')
        self.assertNotIn('useAdminEndingText', job)
        import shutil
        shutil.rmtree(self.root / 'bundle')
        job = self.prepare(title_card=None, ending_cards=[], ending_text=' \n ')
        self.assertEqual(job['endingText'], '')

    def test_multiple_explicit_slides(self):
        job = self.prepare(title_card=None, ending_cards=[],
                           ending_texts=[' 첫째 ', ' ', '둘째'])
        self.assertEqual(job['endingTexts'], ['첫째', '둘째'])
        self.assertNotIn('useAdminEndingText', job)

    def test_invalid_ending_text_rejected_before_copy(self):
        for value in (42, 'x' * 301, 'a\t'):
            with self.assertRaises(ValueError):
                self.prepare(title_card=None, ending_cards=[], ending_text=value)
        self.assertFalse((self.root / 'bundle').exists())

    def test_missing(self):
        with self.assertRaises(FileNotFoundError):
            self.prepare(source=self.root / "absent")
        self.assertFalse((self.root / "bundle").exists())

    def test_empty(self):
        self.media.write_bytes(b"")
        with self.assertRaises(ValueError):
            self.prepare()

    def test_invalid_parameters(self):
        for changes in [dict(start=-1), dict(start=float("nan")),
                        dict(duration=float("inf")), dict(duration=30),
                        dict(ending_cards=[]), dict(ending_cards=[self.media] * 3)]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.prepare(**changes)
        self.assertFalse((self.root / "bundle").exists())


if __name__ == "__main__":
    unittest.main()
