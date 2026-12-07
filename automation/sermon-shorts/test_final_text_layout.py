import tempfile
import unicodedata
import unittest
from pathlib import Path

from caption_layout import pages, write_caption_ass
from candidate_captions import write_srt
from ending_slide import wrap_text, write_ass


class FinalTextLayoutTests(unittest.TestCase):
    def test_nfd_and_nfc_have_same_layout_and_clock(self):
        text = '낮은 곳으로\n함께 걸어갑니다.'
        self.assertEqual(wrap_text(text, 8), wrap_text(unicodedata.normalize('NFD', text), 8))
        cue = dict(start=0, end=21.42, text=text * 20)
        self.assertEqual(pages(cue), pages(dict(cue, text=unicodedata.normalize('NFD', cue['text']))))

    def test_long_cue_never_exceeds_three_lines_or_loses_words(self):
        text = '채 한 달도 남지 않은 이 시간에 성탄절을 기다리면서 예수님의 성육신 사건이 우리에게 주는 여러가지 의미들이 있지만 오늘 세가지만 함께 살펴보고자 합니다. 첫 번째로는 성육신은 성부 하나님의 계획, 약속에 대한 순종하심입니다.'
        result = pages(dict(start=0, end=21.42, text=text))
        self.assertGreater(len(result), 2)
        compact = lambda value: ''.join(value.split())
        self.assertEqual(compact(''.join(p['text'] for p in result)), compact(text))
        self.assertEqual(result[0]['start'], 0)
        self.assertEqual(result[-1]['end'], 21.42)
        for index, page in enumerate(result):
            self.assertLessEqual(len(page['text'].splitlines()), 3)
            for line in page['text'].splitlines():
                self.assertLessEqual(sum(2 if unicodedata.east_asian_width(c) in 'WF' else 1 for c in line), 22)
            if index:
                self.assertEqual(page['start'], result[index - 1]['end'])
        self.assertEqual(pages(dict(start=0, end=1, text=' ')), [])

    def test_wrap_prefers_words_preserves_blank_lines_and_splits_long_words(self):
        self.assertEqual(wrap_text('하나님의 계획과 약속', 12), '하나님의\n계획과 약속')
        self.assertEqual(wrap_text('제목\n\n본문입니다', 12), '제목\n\n본문입니다')
        self.assertEqual(wrap_text('가나다라마바사', 6), '가나다\n라마바\n사')
        self.assertEqual(wrap_text('', 6), '')

    def test_ass_fixed_resolution_safe_center_and_title_fitting(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            srt, ass = root / 'in.srt', root / 'out.ass'
            write_srt(srt, [dict(start=0, end=10, text='테스트입니다. ' * 30)])
            write_caption_ass(srt, ass, 10, 'NanumGothic')
            value = ass.read_text()
            self.assertIn('PlayResY: 1920', value)
            self.assertIn('\\pos(540,1594)', value)
            self.assertIn('NanumGothic,78,', value)
            for line in value.splitlines():
                if line.startswith('Dialogue:'):
                    self.assertLessEqual(line.count('\\N'), 2)
            write_ass(ass, unicodedata.normalize('NFD', '낮은 곳으로'), intro=True, font_size=200)
            value = ass.read_text()
            self.assertNotIn('\u1102', value)
            self.assertIn('낮은', value)
            self.assertIn('\\N', value)
            with self.assertRaises(ValueError):
                write_ass(ass, '제목', intro=True, font_size=201)


if __name__ == '__main__':
    unittest.main()
