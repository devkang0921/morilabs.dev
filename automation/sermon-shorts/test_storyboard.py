"""Raw storyboard contract and render graph checks; no real FFmpeg execution."""
import copy
import itertools
import unittest
from unittest.mock import patch

from ending_slide import normalize_storyboard, normalize_storyboard_snapshot
from queue_worker import validate_request
from render import validate
from test_render_execution import RenderExecutionTests


class StoryboardContractTests(unittest.TestCase):
    def test_legacy_defaults_and_intro_removed_restored(self):
        self.assertEqual(normalize_storyboard({}), ['body'])
        self.assertEqual(normalize_storyboard({'endingText': 'legacy'}), ['body', 'ending-0'])
        job = {'introEnabled': True, 'endingTexts': ['one', ' ', 'two']}
        self.assertEqual(normalize_storyboard(job),
                         ['intro', 'body', 'ending-0', 'ending-1', 'ending-2'])
        job['storyboardOrder'] = ['ending-2', 'body', 'ending-1', 'intro', 'ending-0']
        original = list(job['storyboardOrder'])
        job['introEnabled'] = False
        job['storyboardOrder'].remove('intro')
        self.assertEqual(normalize_storyboard(job), ['ending-2', 'body', 'ending-1', 'ending-0'])
        job.update(introEnabled=True, storyboardOrder=original)
        self.assertEqual(normalize_storyboard(job), original)

    def test_invalid_orders_rejected_at_queue_and_render_boundary(self):
        job = {'id': 'job-1', 'phase': 'analyze', 'title': '', 'introEnabled': True,
               'endingTexts': ['one', ''], 'status': 'ready',
               'upload': {'privacyStatus': 'private', 'autoPublish': False},
               'clip': {'startSeconds': 0, 'durationSeconds': 31},
               'segments': [{'kind': 'sermon'}]}
        for order in (None, {}, 'body', [], [True], [1], [['body']],
                      ['intro', 'body', 'ending-0'],
                      ['intro', 'body', 'ending-0', 'ending-0'],
                      ['intro', 'body', 'body', 'ending-0', 'ending-1'],
                      ['body', 'ending-0', 'ending-1'],
                      ['intro', 'body', 'ending-0', 'ending-01'],
                      ['intro', 'body', 'ending-0', 'ending-10'],
                      ['intro', 'body', 'ending-0', 'unknown']):
            with self.subTest(order=order):
                invalid = dict(job, storyboardOrder=order)
                with self.assertRaises(ValueError):
                    validate_request(invalid, 'job-1')
                with self.assertRaises(ValueError):
                    validate(invalid)
        with self.assertRaises(ValueError):
            normalize_storyboard({'introEnabled': False, 'storyboardOrder': ['intro', 'body']})

    def test_raw_snapshot_is_idempotent_and_copies_arrays(self):
        request = {'id': 'job-1', 'phase': 'analyze', 'title': '', 'introEnabled': True,
                   'endingTexts': ['one', ' ', 'two'],
                   'endingBackgroundIds': ['sea', 'bible', 'forest'],
                   'endingFontSizes': [32, 120, 88],
                   'endingFontIds': [None, 'nanum-gothic', 'nanum-myeongjo'],
                   'storyboardOrder': ['ending-2', 'intro', 'ending-1', 'body', 'ending-0']}
        manifest = validate_request(request, 'job-1')
        self.assertEqual(manifest['endingTexts'], ['one', '', 'two'])
        self.assertEqual(normalize_storyboard_snapshot(manifest),
                         normalize_storyboard_snapshot(request))
        for key in ('endingBackgroundIds', 'endingFontSizes', 'endingFontIds', 'storyboardOrder'):
            self.assertEqual(manifest[key], request[key])
            request[key].clear()
            self.assertTrue(manifest[key])
        ten = {'endingTexts': [''] * 10,
               'storyboardOrder': ['body'] + [f'ending-{i}' for i in reversed(range(10))]}
        self.assertEqual(normalize_storyboard(ten), ten['storyboardOrder'])


class StoryboardRenderTests(unittest.TestCase):
    def setUp(self):
        self.harness = RenderExecutionTests('test_blank_has_no_ending_and_completion_persists')
        self.harness.setUp()
        self.addCleanup(self.harness.doCleanups)

    def test_all_orders_body_audio_captions_and_raw_styles(self):
        h = self.harness
        subtitles = h.root / 'captions.srt'
        subtitles.write_text('1\n00:00:01,000 --> 00:00:02,000\nCaption\n')
        h.job['clip']['subtitles'] = str(subtitles)
        h.job.update(introEnabled=True, endingTexts=['first', ' ', 'last'],
                     endingFontSizes=[32, 120, 88],
                     endingBackgroundIds=['sea', 'bible', 'forest'])
        info = copy.deepcopy(h.info)
        info['format']['duration'] = '40'
        styles = {}
        def encoder(command, cwd, **kwargs):
            from pathlib import Path
            styles.update({p.name: p.read_text() for p in Path(cwd).glob('ending-*.ass')})
            self.assertEqual((Path(cwd) / 'clip.srt').read_text(), subtitles.read_text())
            h.encoder(command, cwd, **kwargs)
        for index, order in enumerate(itertools.permutations(['intro', 'body', 'ending-0', 'ending-2'])):
            with self.subTest(order=order):
                h.output = h.root / f'order-{index}' / 'preview.mp4'
                h.job['storyboardOrder'] = ['ending-1', *order]
                result = h.run_render(info, encoder)
                graph = h.command[h.command.index('-filter_complex') + 1]
                labels = {'intro': '[intro]', 'body': '[main]',
                          'ending-0': '[ending0]', 'ending-2': '[ending1]'}
                self.assertIn(''.join(labels[token] for token in order) + 'concat=n=4', graph)
                prefix = order[:order.index('body')]
                offset = sum(1 if token == 'intro' else 4 for token in prefix)
                self.assertEqual(result['bodyStartSeconds'], offset)
                self.assertEqual(result['durationSeconds'], 40)
                self.assertEqual(result['endingTexts'], ['first', '', 'last'])
                self.assertEqual(result['endingFontSizes'], [32, 120, 88])
                self.assertEqual(result['endingBackgroundIds'], ['sea', 'bible', 'forest'])
                if offset:
                    self.assertIn(f'adelay={offset * 1000}:all=1', graph)
                else:
                    self.assertNotIn('adelay=', graph)
                self.assertIn('[text]ass=captions.ass', graph)
                self.assertLess(graph.index('ass=captions.ass'), graph.index('concat='))
                self.assertIn(',32,', styles['ending-1.ass'])
                self.assertIn(',88,', styles['ending-2.ass'])
                self.assertNotIn('ending-3.ass', styles)
                self.assertNotIn('/bible.', ' '.join(h.command))

    def test_sped_up_audio_only_body_last_keeps_caption_clock(self):
        h = self.harness
        subtitle = h.root / 'subtitles.srt'
        subtitle.write_text('1\n00:00:06,000 --> 00:00:07,000\nCaption\n')
        h.job['clip'].update(subtitles=str(subtitle), durationSeconds=36)
        h.job.update(speed=1.2, introEnabled=True, endingTexts=['ending'],
                     storyboardOrder=['ending-0', 'intro', 'body'])
        source_info = {'streams': [{'codec_type': 'audio'}], 'format': {'duration': 120}}
        info = copy.deepcopy(h.info)
        info['format']['duration'] = '35'
        from render import render
        from pathlib import Path
        with patch('render.probe', side_effect=lambda path: source_info if Path(path) == h.source else info), \
                patch('render.subprocess.run', side_effect=h.encoder), \
                patch('render.korean_font', return_value=h.source), \
                patch('render.Path.home', return_value=h.root):
            result = render(h.job, h.output)
        graph = h.command[h.command.index('-filter_complex') + 1]
        self.assertIn('[ending0][intro][main]concat=n=3', graph)
        self.assertIn('[text]setpts=PTS*1.2,ass=captions.ass', graph)
        self.assertIn("fontsdir=fonts,setpts=PTS/1.2[main]", graph)
        self.assertIn('atempo=1.2,asetpts=N/SR/TB,afade=t=in:st=0:d=0.080000000,', graph)
        self.assertIn('afade=t=out:st=29.850000000:d=0.150000000,adelay=5000:all=1', graph)
        self.assertEqual(result['bodyStartSeconds'], 5)

    def test_intro_disabled_and_global_music(self):
        h = self.harness
        h.job.update(introEnabled=False, endingTexts=['last'],
                     storyboardOrder=['ending-0', 'body'])
        info = copy.deepcopy(h.info)
        info['format']['duration'] = '35'
        with patch('render.music_path', return_value=h.source):
            result = h.run_render(info)
        graph = h.command[h.command.index('-filter_complex') + 1]
        self.assertIn('[ending0][main]concat=n=2', graph)
        self.assertNotIn('[intro]', graph)
        self.assertIn('adelay=4000:all=1', graph)
        self.assertIn('atrim=duration=35.0', graph)
        self.assertIn('[speech][bed]amix', graph)
        self.assertEqual(result['storyboardOrder'], ['ending-0', 'body'])


if __name__ == '__main__':
    unittest.main()
