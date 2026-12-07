"""Ending toggles preserve raw design; encoder harness verifies active graphs only."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from candidate_pipeline import execute, validate_selection
from ending_slide import normalize_storyboard_snapshot
from queue_worker import validate_request
from render import validate
import test_render_execution as harness


class EndingEnabledTests(unittest.TestCase):
    def design(self):
        return {'title': '설교', 'introEnabled': True,
                'endingTexts': ['first', ' ', 'last'],
                'endingBackgroundIds': ['sea', 'bible', 'forest'],
                'endingFontIds': ['nanum-myeongjo', None, 'nanum-gothic'],
                'endingFontSizes': [32, 120, 88],
                'endingDurations': [3, 4, 5],
                'endingTransitions': ['wipeleft', None, 'fade'],
                'storyboardOrder': ['ending-2', 'intro', 'ending-1', 'body', 'ending-0']}

    def test_defaults_strict_boundary_and_raw_snapshot(self):
        for enabled in (True, False, 'missing'):
            design = self.design()
            if enabled != 'missing':
                design['endingEnabled'] = enabled
            original = copy.deepcopy(design)
            snapshot = normalize_storyboard_snapshot(design)
            self.assertEqual(snapshot['endingEnabled'], enabled != False)
            self.assertEqual(snapshot['endingTexts'], ['first', '', 'last'])
            self.assertEqual(normalize_storyboard_snapshot(dict(design, **snapshot)), snapshot)
            for key in ('storyboardOrder', 'endingFontIds', 'endingBackgroundIds',
                        'endingFontSizes', 'endingDurations', 'endingTransitions'):
                self.assertEqual(snapshot[key], design[key])
                self.assertIsNot(snapshot[key], design[key])
            self.assertEqual(design, original)
            request = dict(design, id='job-1', phase='analyze')
            self.assertEqual(validate_request(request, 'job-1')['endingEnabled'], enabled != False)
        for invalid in (None, 0, 1, '', 'false', [], {}):
            design = dict(self.design(), endingEnabled=invalid)
            with self.subTest(invalid=invalid):
                with self.assertRaisesRegex(ValueError, 'endingEnabled'):
                    normalize_storyboard_snapshot(design)
                with self.assertRaisesRegex(ValueError, 'endingEnabled'):
                    validate_request(dict(design, id='job-1', phase='analyze'), 'job-1')
                with self.assertRaisesRegex(ValueError, 'endingEnabled'):
                    validate(dict(design, status='ready', segments=[{'kind': 'sermon'}],
                                  upload={'privacyStatus': 'private', 'autoPublish': False}))
                with self.assertRaisesRegex(ValueError, 'endingEnabled'):
                    validate_selection(dict(self.selection(), design=design), [{'id': '1'}])

    def selection(self):
        return {'candidateId': '1', 'speed': 1, 'backgroundId': 'sky', 'musicId': 'none'}

    def test_candidate_snapshots_and_final_overrides(self):
        for enabled in (False, True):
            with self.subTest(enabled=enabled), tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
                job = Path(tmp)
                manifest = dict(self.design(), endingEnabled=enabled, backgroundId='sky',
                                clip={'source': str(job / 'source')})
                (job / 'manifest.json').write_text(json.dumps(manifest))
                chosen = [{'id': str(i), 'startSeconds': (i - 1) * 60,
                           'durationSeconds': 36} for i in range(1, 4)]
                with patch('candidate_pipeline.require_configured'), \
                        patch('candidate_pipeline.probe', return_value={
                            'format': {'duration': 180}, 'streams': [{'codec_type': 'audio'}]}), \
                        patch('candidate_pipeline.transcribe', return_value=[]), \
                        patch('candidate_pipeline.choose', return_value=chosen), \
                        patch('candidate_pipeline.render', side_effect=lambda _, output, **kw:
                              output.write_bytes(b'preview') if output.parent.parent.name == '.step02-v2' else None) as encoder:
                    execute(job, 'analyze')
                candidates = json.loads((job / 'candidates.json').read_text())
                self.assertEqual(len(encoder.call_args_list), 3)
                for call, candidate in zip(encoder.call_args_list, candidates):
                    self.assertFalse(call.args[0]['endingEnabled'])
                    self.assertFalse(candidate['endingEnabled'])
                    self.assertEqual(candidate['storyboardOrder'], ['body'])
                    self.assertEqual(candidate['endingFontSizes'], manifest['endingFontSizes'])
                # A missing design keeps the analyzed flag; a final design can restore/hide it.
                for override in (None, not enabled, 'missing'):
                    selection = self.selection()
                    if override is not None:
                        selection['design'] = self.design()
                        if override != 'missing':
                            selection['design']['endingEnabled'] = override
                    (job / 'selection.snapshot.json').write_text(json.dumps(selection))
                    with patch('candidate_pipeline.render') as encoder:
                        execute(job, 'final')
                    final = encoder.call_args.args[0]
                    expected = enabled if override is None else True if override == 'missing' else override
                    self.assertEqual(final['endingEnabled'], expected)
                    self.assertEqual(final['storyboardOrder'], manifest['storyboardOrder'])
                    self.assertEqual(final['endingFontSizes'], manifest['endingFontSizes'])
                    self.assertEqual(final['endingTexts'], ['first', '', 'last'])

    def test_render_toggle_transitions_audio_subtitles_and_restoration(self):
        h = harness.RenderExecutionTests()
        h.setUp()
        self.addCleanup(h.doCleanups)
        h.job.update(self.design(), transitionEffect='fade')
        captions = h.root / 'captions.srt'
        captions.write_text('1\n00:00:01,000 --> 00:00:02,000\nCaption\n')
        h.job['clip']['subtitles'] = str(captions)
        for enabled, duration, offset in ((False, 31.6, .6), (True, 38.8, 5.2),
                                          ('missing', 38.8, 5.2)):
            with self.subTest(enabled=enabled):
                h.output = h.root / str(enabled) / 'preview.mp4'
                if enabled == 'missing':
                    h.job.pop('endingEnabled')
                else:
                    h.job['endingEnabled'] = enabled
                info = copy.deepcopy(h.info)
                info['format']['duration'] = str(duration)
                with patch('render.music_path', return_value=h.source):
                    result = h.run_render(info)
                graph = h.command[h.command.index('-filter_complex') + 1]
                self.assertAlmostEqual(result['bodyStartSeconds'], offset)
                self.assertEqual(result['endingEnabled'], enabled != False)
                self.assertEqual(result['storyboardOrder'], h.job['storyboardOrder'])
                self.assertEqual(result['endingTexts'], ['first', '', 'last'])
                self.assertEqual(result['endingFontSizes'], [32, 120, 88])
                self.assertIn(f'adelay={round(offset * 1000)}:all=1', graph)
                self.assertIn('[text]ass=captions.ass', graph)
                self.assertIn('[speech][bed]amix', graph)
                if enabled is False:
                    self.assertIn('xfade=transition=fade:duration=0.4:offset=0.600000000', graph)
                    self.assertNotIn('ending', graph)
                    self.assertIsNone(h.ending)
                    self.assertNotIn('/sea.', ' '.join(h.command))
                    self.assertNotIn('/forest.', ' '.join(h.command))
                else:
                    self.assertIn('ending-2.ass', graph)

    def test_disabled_body_only_and_blank_endings(self):
        h = harness.RenderExecutionTests()
        h.setUp()
        self.addCleanup(h.doCleanups)
        for index, texts in enumerate((['hidden', ' ', 'hidden too'], [' '], [])):
            h.output = h.root / f'body-only-{index}' / 'preview.mp4'
            h.job.update(endingEnabled=False, endingTexts=texts, transitionEffect='fade')
            with patch.dict('render.BACKGROUND_PATHS', {'sky': h.root / 'missing'}):
                result = h.run_render()
            graph = h.command[h.command.index('-filter_complex') + 1]
            self.assertEqual(result['bodyStartSeconds'], 0)
            self.assertEqual(result['durationSeconds'], 31)
            self.assertNotIn('xfade=', graph)
            self.assertNotIn('adelay=', graph)
            self.assertNotIn('ending-', graph)
            self.assertNotIn(str(h.root / 'missing'), h.command)
        for key, invalid in (('endingFontSizes', [31, None, 88]),
                             ('endingDurations', [0, None, 5]),
                             ('storyboardOrder', ['body'])):
            with self.subTest(key=key), self.assertRaises(ValueError):
                normalize_storyboard_snapshot(dict(self.design(), endingEnabled=False,
                                                   **{key: invalid}))

    def test_disabled_legacy_cards_do_not_resolve_assets(self):
        h = harness.RenderExecutionTests()
        h.setUp()
        self.addCleanup(h.doCleanups)
        h.job.update(endingEnabled=False, segments=[
            {'kind': 'title_card', 'image': str(h.source), 'durationSeconds': 1},
            {'kind': 'sermon'},
            {'kind': 'ending_card', 'image': str(h.root / 'absent'), 'durationSeconds': 4}])
        self.assertEqual(h.run_render()['durationSeconds'], 31)
        self.assertNotIn(str(h.root / 'absent'), h.command)


if __name__ == '__main__':
    unittest.main()
