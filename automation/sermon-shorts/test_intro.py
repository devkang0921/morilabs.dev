"""Intro contract and timeline checks; encoder is a deterministic stand-in."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from candidate_pipeline import execute
from ending_slide import normalize_intro
from queue_worker import validate_request
from test_render_execution import RenderExecutionTests


class IntroContractTests(unittest.TestCase):
    def test_missing_false_true_and_invalid(self):
        request = {'id': 'job-1', 'phase': 'analyze', 'title': 'Title'}
        self.assertIs(normalize_intro({}), False)
        self.assertIs(validate_request(request, 'job-1')['introEnabled'], False)
        for value in (False, True):
            self.assertIs(validate_request(dict(request, introEnabled=value), 'job-1')['introEnabled'], value)
        for value in (None, 0, 1, 'true', 'false', [], {}):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_request(dict(request, introEnabled=value), 'job-1')

    def test_candidates_and_final_inherit_flag(self):
        for value in (None, False, True):
            with self.subTest(value=value), tempfile.TemporaryDirectory(dir=Path(__file__).parent) as directory:
                job = Path(directory)
                manifest = {'backgroundId': 'sky', 'title': 'Title',
                            'clip': {'source': str(job / 'source')}}
                if value is not None:
                    manifest['introEnabled'] = value
                (job / 'manifest.json').write_text(json.dumps(manifest))
                chosen = [{'id': str(i + 1), 'startSeconds': i * 36, 'durationSeconds': 31}
                          for i in range(3)]
                info = {'streams': [{'codec_type': 'audio'}], 'format': {'duration': 120}}
                with patch('candidate_pipeline.require_configured'), \
                        patch('candidate_pipeline.probe', return_value=info), \
                        patch('candidate_pipeline.transcribe', return_value=[]), \
                        patch('candidate_pipeline.choose', return_value=chosen), \
                        patch('candidate_pipeline.render', side_effect=lambda _, output, **kw:
                              output.write_bytes(b'preview') if '.step02-v2' in {part.name for part in output.parents} else None) as renderer:
                    execute(job, 'analyze')
                    candidates = json.loads((job / 'candidates.json').read_text())
                    self.assertEqual([c['introEnabled'] for c in candidates], [False] * 3)
                    selection = {'candidateId': '1', 'speed': 1.2,
                                 'backgroundId': 'forest', 'musicId': 'none'}
                    (job / 'selection.snapshot.json').write_text(json.dumps(selection))
                    execute(job, 'final')
                    self.assertEqual(renderer.call_count, 4)
                    for call in renderer.call_args_list[:3]:
                        self.assertIs(call.args[0]['introEnabled'], False)
                    self.assertIs(renderer.call_args.args[0]['introEnabled'], bool(value))
                    self.assertEqual(renderer.call_args.args[0]['backgroundId'], 'forest')


class IntroRenderTests(RenderExecutionTests):
    def test_intro_precedes_body_and_endings_delays_audio(self):
        self.job.update(introEnabled=True, title='Existing title', endingTexts=['Ending'])
        info = copy.deepcopy(self.info)
        info['format']['duration'] = '36'
        result = self.run_render(info)
        filters = self.command[self.command.index('-filter_complex') + 1]
        self.assertTrue(result['introEnabled'])
        self.assertEqual(result['durationSeconds'], 36)
        self.assertIn('[intro][main][ending0]concat=n=3', filters)
        self.assertIn('adelay=1000:all=1', filters)
        self.assertIn('ass=intro.ass', filters)
        self.assertIn('trim=duration=1', filters)
        self.assertIn('[2:v]scale=', filters)
        self.assertNotIn('Existing title', filters)

    def test_disabled_matches_missing_timeline(self):
        self.assertFalse(self.run_render()['introEnabled'])
        original = self.command[self.command.index('-filter_complex') + 1]
        self.output = self.root / 'disabled' / 'preview.mp4'
        self.job['introEnabled'] = False
        self.run_render()
        self.assertEqual(original, self.command[self.command.index('-filter_complex') + 1])
        self.assertNotIn('adelay=', original)

    def test_invalid_flag_fails_before_encoder(self):
        for value in (None, 1, 'true', []):
            self.job['introEnabled'] = value
            with self.assertRaises(ValueError):
                self.run_render()
        self.assertEqual(self.command, [])

    def test_blank_title_intro_and_audio_only_input_indices(self):
        self.job.update(introEnabled=True, speed=1.2)
        self.job['clip']['durationSeconds'] = 36
        source = {'streams': [{'codec_type': 'audio'}], 'format': {'duration': 120}}
        def inspect(path):
            return source if Path(path) == self.source else self.info
        with patch('render.probe', side_effect=inspect), \
                patch('render.subprocess.run', side_effect=self.encoder), \
                patch('render.korean_font', return_value=self.source), \
                patch('render.Path.home', return_value=self.root):
            from render import render
            result = render(self.job, self.output)
        self.assertEqual(result['durationSeconds'], 31)
        filters = self.command[self.command.index('-filter_complex') + 1]
        self.assertIn('[2:v]scale=', filters)
        self.assertIn('[1:v]scale=', filters)
        self.assertIn('atempo=1.2,asetpts=N/SR/TB,afade=t=in:st=0:d=0.080000000,', filters)
        self.assertIn('afade=t=out:st=29.850000000:d=0.150000000,adelay=1000:all=1', filters)
        self.assertIn('ass=intro.ass', filters)


if __name__ == '__main__':
    unittest.main()
