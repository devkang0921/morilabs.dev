import tempfile
import unittest
from pathlib import Path

from composition import build_composition


class CompositionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.sermon = {"videoId": "abcdefghijk", "publishedAt": "2026-11-22T03:00:00Z"}
        self.now = "2026-11-25T03:00:00Z"
        self.post = {"id": "123_456", "taken_at": "2026-11-24T03:00:00Z",
                     "resources": [{}, {}, {}]}
        for i in range(1, 4):
            (self.root / f"123_456_{i}.jpg").write_bytes(b"test fixture")

    def build(self, posts=None, cards=None):
        return build_composition(self.sermon, [self.post] if posts is None else posts,
                                 self.root, [2, 3] if cards is None else cards, self.now)

    def test_manual_default_needs_no_instagram(self):
        result = build_composition(self.sermon)
        self.assertEqual(result['segments'], [{'kind': 'sermon'}])
        self.assertEqual(result['endingText'], '')
        self.assertEqual(result['status'], 'ready')
        result = build_composition(self.sermon, ending_text=' 감사합니다 ')
        self.assertEqual(result['endingText'], '감사합니다')
        result = build_composition(self.sermon, ending_texts=['첫째', '', '둘째'])
        self.assertEqual(result['endingTexts'], ['첫째', '둘째'])
        with self.assertRaises(ValueError):
            build_composition(self.sermon, ending_text=42)

    def test_ready_order_audio_and_private_upload(self):
        result = self.build()
        self.assertEqual(result["status"], "ready")
        self.assertEqual([s["kind"] for s in result["segments"]],
                         ["title_card", "sermon", "ending_card", "ending_card"])
        self.assertEqual(result["segments"][0]["durationSeconds"], 1)
        self.assertEqual(result["audio"]["sermonStartsAtSeconds"], 0)
        self.assertEqual(result["upload"], {"privacyStatus": "private", "autoPublish": False})

    def test_wait_without_new_post(self):
        old = dict(self.post, taken_at="2026-11-21T03:00:00Z")
        self.assertEqual(self.build([old])["status"], "waiting_for_instagram")
        self.assertEqual(self.build([])["status"], "waiting_for_instagram")

    def test_missing_file_and_empty_file(self):
        path = self.root / "123_456_2.jpg"
        path.unlink()
        self.assertEqual(self.build()["status"], "waiting_for_images")
        path.touch()
        self.assertEqual(self.build()["status"], "waiting_for_images")

    def test_latest_post_not_older_fallback(self):
        newer = dict(self.post, id="789", taken_at="2026-11-25T02:00:00Z")
        self.assertEqual(self.build([newer, self.post])["instagramPostId"], "789")
        self.assertEqual(self.build([newer, self.post])["status"], "waiting_for_images")

    def test_invalid_and_future_posts_ignored(self):
        for value in (None, "bad", "2026-11-24", "2026-11-26T00:00:00Z"):
            with self.subTest(value=value):
                post = dict(self.post, taken_at=value)
                self.assertEqual(self.build([post])["status"], "waiting_for_instagram")

    def test_expired_week_does_not_take_next_week_post(self):
        self.now = "2026-11-29T00:00:00+09:00"
        post = dict(self.post, taken_at=self.now)
        self.assertEqual(self.build([post])["status"], "needs_review")

    def test_card_selection(self):
        self.assertEqual(self.build(cards=[])["status"], "needs_card_selection")
        for cards in ([1], [2, 2], [4], [2, 3, 4], [True], "2"):
            with self.subTest(cards=cards), self.assertRaises(ValueError):
                self.build(cards=cards)

    def test_invalid_id_and_non_carousel(self):
        self.assertEqual(self.build([dict(self.post, resources=[])])["status"], "needs_review")
        with self.assertRaises(ValueError):
            self.build([dict(self.post, id="../123")])


if __name__ == "__main__":
    unittest.main()
