import tempfile
import unittest
from pathlib import Path

from body_fonts import normalize_body_fonts, caption_line_units
from candidate_captions import write_srt
from caption_layout import write_caption_ass
from caption_timing import prepare_captions
from ending_slide import write_ass


class BodyFontTests(unittest.TestCase):
    def test_missing_and_boundaries(self):
        self.assertEqual(normalize_body_fonts({}),
                         {'bodyTitleFontSize': None, 'bodyCaptionFontSize': 78})
        for size in (24, 180):
            self.assertEqual(normalize_body_fonts({'bodyTitleFontSize': size})['bodyTitleFontSize'], size)
        for size in (32, 120):
            self.assertGreater(caption_line_units(size), 0)

    def test_final_snapshot_accepts_and_preserves_sizes(self):
        from candidate_pipeline import validate_selection
        design = {'title': '말씀', 'bodyTitleFontSize': 160, 'bodyCaptionFontSize': 100}
        selection = {'candidateId': '1', 'speed': 1.2, 'musicId': 'none',
                     'backgroundId': 'sky', 'design': design}
        result = validate_selection(selection, [{'id': '1'}])
        for key in design:
            self.assertEqual(result['design'][key], design[key])
        for invalid in (True, 181, '120'):
            with self.assertRaises(ValueError):
                validate_selection(dict(selection, design=dict(design, bodyTitleFontSize=invalid)), [{'id': '1'}])

    def test_invalid_values(self):
        for key, values in [('bodyTitleFontSize', (True, 23, 181, '90', 40.5)),
                            ('bodyCaptionFontSize', (None, False, 31, 121, '78', float('nan')))]:
            for value in values:
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    normalize_body_fonts({key: value})

    def test_ass_sizes_and_three_line_pages_preserve_text(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, paged, ass = (root / name for name in ('in.srt', 'pages.srt', 'out.ass'))
            write_srt(source, [{'start': 0, 'end': 15, 'text': '하나님의 사랑을 함께 나누는 시간입니다. ' * 5}])
            for size in (32, 78, 120):
                metrics = prepare_captions(source, paged, 15, font_size=size)
                self.assertGreater(metrics['pages'], 0)
                write_caption_ass(paged, ass, 15, 'NanumGothic', pre_paged=True, font_size=size)
                self.assertIn(f'NanumGothic,{size},', ass.read_text())
                for line in ass.read_text().splitlines():
                    if line.startswith('Dialogue:'):
                        self.assertLessEqual(line.count('\\N'), 2)
            for size in (24, 120, 180):
                write_ass(ass, '말씀', title=True, font_size=size)
                self.assertIn(f'NanumGothic,{size},', ass.read_text())
                self.assertIn(r'\pos(540,326)', ass.read_text())
