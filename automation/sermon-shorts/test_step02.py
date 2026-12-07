"""No native encoder/provider required: STEP02, caption snapshots and audio clocks."""
import copy
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import ai_provider
from body_edit import trim_filters
from body_preview import matches_selection, validate_preview_request
from candidate_captions import (apply_captions, captions_from_transcript, snapshot_corrections,
                                validate_captions, validate_overrides)
from candidate_pipeline import execute, render_candidates, validate_selection
from music_catalog import normalize_speed
from regenerate_candidates import regenerate
from test_candidate_pipeline import PipelineQueueTests


class CaptionTests(unittest.TestCase):
    def setUp(self):
        self.candidates = [{'id': '1', 'startSeconds': 100, 'durationSeconds': 40,
                            'captions': [{'start': 0, 'end': 2, 'text': 'original'}]}]
        self.cues = [{'start': 0.2, 'end': 3.5, 'text': '교정된 말씀'}]
        self.override = {'id': '1', 'captions': self.cues, 'captionsRevision': 1}
        self.selection = {'candidateId': '1', 'backgroundId': 'sky', 'musicId': 'none',
                          'candidateOverrides': [self.override]}

    def test_clip_relative_cues_clamp_edges(self):
        cues = captions_from_transcript([
            {'start': 99, 'end': 102, 'text': 'first'},
            {'start': 139, 'end': 142, 'text': 'last'},
            {'start': 150, 'end': 152, 'text': 'outside'},
        ], self.candidates[0])
        self.assertEqual(cues, [{'start': 0, 'end': 2, 'text': 'first'},
                                {'start': 39, 'end': 40, 'text': 'last'}])

    def test_caption_normal_missing_invalid(self):
        self.assertEqual(validate_captions(self.cues, 40), self.cues)
        self.assertEqual(validate_captions([], 40), [])
        for bad in (None, {}, [None], [{'start': 0, 'end': 1}], self.cues * 513,
                    [{'start': 0, 'end': 1, 'text': 'a' * 2001}],
                    [{'start': 0, 'end': 1, 'text': '  '}],
                    [{'start': 0, 'end': 1, 'text': '\x00'}],
                    [{'start': 0, 'end': 1, 'text': 'x' * 2000}] * 51):
            with self.subTest(bad=str(bad)[:50]), self.assertRaises(ValueError):
                validate_captions(bad, 40)
        for duration in (None, True, -1, 0, float('inf'), float('nan')):
            with self.subTest(duration=duration), self.assertRaises(ValueError):
                validate_captions(self.cues, duration)
        for key, value in [('start', -1), ('start', True), ('end', 41), ('end', 0.2),
                           ('end', float('inf')), ('end', float('nan')), ('start', '0')]:
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                validate_captions([dict(self.cues[0], **{key: value})], 40)
        with self.assertRaises(ValueError):
            validate_captions([{'start': 4, 'end': 5, 'text': 'a'}, *self.cues], 40)

    def test_override_identity_and_revision(self):
        self.assertEqual(validate_selection(self.selection, self.candidates)['speed'], 1.2)
        for edit in ({'id': '../1'}, {'id': '2'}, {'captionsRevision': True},
                     {'captionsRevision': -1}, {'captionsRevision': 1.5}, {'extra': 1}):
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                validate_overrides({'candidateOverrides': [dict(self.override, **edit)]}, self.candidates, ['1'])
        with self.assertRaises(ValueError):
            validate_overrides({'candidateOverrides': [self.override, self.override]}, self.candidates, ['1'])

    def test_correction_snapshot_and_stale_requests(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as directory:
            root = Path(directory)
            fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
            try:
                legacy = {key: value for key, value in self.selection.items() if key != 'candidateOverrides'}
                self.assertEqual(snapshot_corrections(fd, legacy, self.candidates), legacy)
                with self.assertRaisesRegex(ValueError, 'stale'):
                    snapshot_corrections(fd, self.selection, self.candidates)
                folder = root / 'candidate-captions'
                folder.mkdir()
                saved = {'candidateId': '1', 'captions': self.cues, 'captionsRevision': 1}
                (folder / '1.json').write_text(json.dumps(saved))
                self.assertEqual(snapshot_corrections(fd, self.selection, self.candidates), self.selection)
                with self.assertRaisesRegex(ValueError, 'changed'):
                    snapshot_corrections(fd, legacy, self.candidates)
                (folder / '1.json').write_text(json.dumps(dict(saved, captionsRevision=2)))
                with self.assertRaisesRegex(ValueError, 'changed'):
                    snapshot_corrections(fd, self.selection, self.candidates)
            finally:
                os.close(fd)

    def test_body_matching_includes_immutable_caption_content_and_revision(self):
        request = validate_preview_request(dict(self.selection, revision='a' * 32,
                                                removeSilence=False), self.candidates)
        selection = validate_selection(dict(self.selection, removeSilence=False), self.candidates)
        self.assertTrue(matches_selection(request, selection))
        for edit in ({'captionsRevision': 2}, {'captions': []}):
            changed = dict(selection, candidateOverrides=[dict(self.override, **edit)])
            self.assertFalse(matches_selection(request, changed))
        self.assertFalse(matches_selection(request, dict(selection, candidateOverrides=[])))

    def test_final_uses_frozen_override_not_later_edits(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as directory:
            job = Path(directory)
            manifest = {'title': 'Final design', 'introEnabled': True, 'endingTexts': ['Ending'],
                        'backgroundId': 'sky', 'clip': {'source': '/original'}}
            for name, record in [('manifest.json', manifest), ('candidates.json', self.candidates),
                                 ('selection.snapshot.json', self.selection)]:
                (job / name).write_text(json.dumps(record))
            with patch('candidate_pipeline.render') as renderer:
                execute(job, 'final')
            rendered = renderer.call_args.args[0]
            self.assertEqual(rendered['title'], 'Final design')
            self.assertEqual(rendered['endingTexts'], ['Ending'])
            self.assertTrue(rendered['introEnabled'])
            self.assertEqual(rendered['speed'], 1.2)
            self.assertIn('교정된 말씀', Path(rendered['clip']['subtitles']).read_text())
            self.assertIn('00:00:00,200 --> 00:00:03,500', Path(rendered['clip']['subtitles']).read_text())
            clip = {'subtitles': '/old.srt'}
            apply_captions(clip, self.candidates[0],
                           {'candidateOverrides': [dict(self.override, captions=[])]}, job / 'empty.srt')
            self.assertNotIn('subtitles', clip)
            self.assertFalse((job / 'empty.srt').exists())


class PreviewTests(unittest.TestCase):
    def test_all_speed_steps_and_legacy_explicit_one(self):
        self.assertEqual(normalize_speed({}), 1.2)
        for step in range(10, 19):
            self.assertEqual(normalize_speed({'speed': step / 10}), step / 10)
        for value in (None, True, '1.2', 0.9, 1.85, 1.9, float('inf'), float('nan')):
            with self.subTest(value=value), self.assertRaises(ValueError):
                normalize_speed({'speed': value})

    def test_step02_body_only_and_cached_rebuild_without_paid_calls(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as directory:
            job = Path(directory)
            (job / 'source').write_bytes(b'retained source')
            manifest = {'phase': 'analyze', 'title': 'Final title', 'endingTexts': ['Final ending'],
                        'introEnabled': True, 'backgroundId': 'sky', 'musicId': 'calm',
                        'musicStartSeconds': 57.25, 'musicVolume': .8, 'removeSilence': True,
                        'clip': {'source': str(job / 'source'), 'subtitles': '/old.srt'},
                        'storyboardOrder': ['intro', 'body', 'ending-0']}
            (job / 'manifest.json').write_text(json.dumps(manifest))
            chosen = [{'id': str(i), 'startSeconds': 100 * i, 'durationSeconds': 40,
                       'previewFile': f'preview-{i}.mp4'} for i in range(1, 4)]
            (job / 'candidates.json').write_text(json.dumps(chosen))
            transcript = [{'start': 100 * i, 'end': 100 * i + 5, 'text': f'caption {i}'} for i in range(1, 4)]
            (job / 'transcript-000.json').write_text(json.dumps({'segments': transcript}))
            for candidate in chosen:
                (job / candidate['previewFile']).write_bytes(b'old intro ending')
            rendered = []
            def renderer(record, output, progress):
                rendered.append(copy.deepcopy(record))
                from review_handoff import persist_completion
                completion = persist_completion(output, record['title'])
                self.assertEqual(completion['id'], job.name)
                output.write_bytes(b'new body only')
            with patch('candidate_pipeline.render', side_effect=renderer), \
                    patch('candidate_pipeline.choose') as choose, patch('candidate_pipeline.transcribe') as transcribe, \
                    patch('candidate_pipeline.download') as download, patch('candidate_pipeline.require_configured') as config:
                execute(job, 'regenerate')
            choose.assert_not_called()
            transcribe.assert_not_called()
            download.assert_not_called()
            config.assert_not_called()
            self.assertEqual(len(rendered), 3)
            for record in rendered:
                self.assertEqual(record['speed'], 1)
                self.assertEqual(record['musicId'], 'none')
                self.assertNotIn('musicStartSeconds', record)
                self.assertNotIn('musicVolume', record)
                self.assertEqual(record['title'], '')
                self.assertFalse(record['introEnabled'])
                self.assertFalse(record['endingEnabled'])
                self.assertFalse(record['removeSilence'])
                self.assertEqual(record['endingTexts'], [])
                self.assertEqual(record['storyboardOrder'], ['body'])
                self.assertEqual(record['segments'], [{'kind': 'sermon'}])
                self.assertNotIn('subtitles', record['clip'])
            candidates = json.loads((job / 'candidates.json').read_text())
            self.assertTrue(all(row['previewVersion'] == 2 and row['captionsRevision'] == 0 for row in candidates))
            self.assertTrue(all('musicStartSeconds' not in row for row in candidates))
            self.assertEqual(candidates[1]['captions'], [{'start': 0, 'end': 5, 'text': 'caption 2'}])
            self.assertEqual(json.loads((job / 'manifest.json').read_text()), manifest)
            (job / 'selection.snapshot.json').write_text('{}')
            with self.assertRaisesRegex(ValueError, 'after final selection'):
                execute(job, 'regenerate')

    def test_cache_only_regeneration_uses_same_duration_bounds_without_losing_corrections(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as directory:
            job = Path(directory)
            (job / 'source').write_bytes(b'retained source')
            (job / 'manifest.json').write_text(json.dumps({'clip': {'source': str(job / 'source')}}))
            for duration in (36, 51, 120):
                chosen = [{'id': str(i + 1), 'startSeconds': i * 130, 'durationSeconds': duration,
                           'captions': [{'start': 0, 'end': 1, 'text': '수동 교정 문장'}],
                           'captionsRevision': 3} for i in range(3)]
                (job / 'candidates.json').write_text(json.dumps(chosen))
                with patch('candidate_pipeline.render_candidates', return_value=chosen) as render, \
                        patch('ending_suggestions.suggest', side_effect=lambda rows, *a, **k: rows), \
                        patch('candidate_pipeline.choose') as choose:
                    execute(job, 'regenerate')
                self.assertEqual(render.call_args.args[2], chosen)
                choose.assert_not_called()
            for duration in (35.99, 120.01, None):
                chosen[0]['durationSeconds'] = duration
                (job / 'candidates.json').write_text(json.dumps(chosen))
                with patch('candidate_pipeline.render_candidates') as render, \
                        patch('candidate_pipeline.choose') as choose, self.assertRaises(ai_provider.ProviderError):
                    execute(job, 'regenerate')
                render.assert_not_called()
                choose.assert_not_called()

    def test_missing_cache_fails_closed_without_provider(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as directory:
            job = Path(directory)
            (job / 'source').write_bytes(b'source')
            (job / 'manifest.json').write_text(json.dumps({'title': '', 'endingTexts': [], 'backgroundId': 'sky'}))
            (job / 'chosen.json').write_text(json.dumps([
                {'id': str(i), 'startSeconds': i * 40, 'durationSeconds': 40} for i in range(1, 4)]))
            with patch('candidate_pipeline.render') as renderer, patch('candidate_pipeline.transcribe') as provider:
                with self.assertRaisesRegex(ValueError, 'Cached transcripts required'):
                    execute(job, 'regenerate')
            provider.assert_not_called()
            renderer.assert_not_called()

    def test_trim_clock_normalized_before_ranges(self):
        graph = ';'.join(trim_filters([[2, 5], [8, 10]], video=True))
        # With first packet PTS=7, old atrim(start=2,end=5) selected nothing.
        # Both detection and render must reset that offset before range cuts.
        for kind, reset in [('v', 'setpts'), ('a', 'asetpts')]:
            self.assertIn(f'[0:{kind}:0]{reset}=PTS-STARTPTS[local{kind}]', graph)
            self.assertLess(graph.index(f'[0:{kind}:0]'), graph.index(f'[cut{kind}0]'))
        self.assertIn('atrim=start=2:end=5,asetpts=PTS-STARTPTS', graph)

    def test_transcription_explicit_first_audio_and_last_chunk_duration(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as directory:
            job = Path(directory)
            commands = []
            def encoder(command, **kwargs):
                commands.append(command)
                Path(command[-1]).write_bytes(b'audio fixture')
            with patch('ai_provider.require_configured'), patch('ai_provider.model', return_value='whisper-1'), \
                    patch('ai_provider.subprocess.run', side_effect=encoder), \
                    patch('ai_provider.request', return_value={'segments': [{'start': 0, 'end': 1, 'text': 'speech'}]}):
                cues = ai_provider.transcribe(job / 'source', job, 601, lambda *args: None)
            self.assertEqual(len(commands), 2)
            for command in commands:
                self.assertEqual(command[command.index('-map') + 1], '0:a:0')
                self.assertEqual(command[command.index('-af') + 1], 'asetpts=PTS-STARTPTS')
            self.assertEqual(commands[-1][commands[-1].index('-ss') + 1], '600')
            self.assertEqual(commands[-1][commands[-1].index('-t') + 1], '1')
            self.assertEqual(cues[-1]['start'], 600)


class QueueCaptionTests(PipelineQueueTests):
    def test_final_snapshot_rejects_stale_then_freezes_matching_correction(self):
        self.run_queue()
        correction = self.job / 'candidate-captions'
        correction.mkdir()
        saved = {'candidateId': '1', 'captionsRevision': 1,
                 'captions': [{'start': 0, 'end': 1, 'text': 'corrected'}]}
        (correction / '1.json').write_text(json.dumps(saved))
        selection = {'candidateId': '1', 'speed': 1.8, 'musicId': 'none', 'backgroundId': 'sky'}
        (self.job / 'selection.json').write_text(json.dumps(selection))
        errors = self.run_queue()
        self.assertTrue(any('Caption correction changed' in error for error in errors))
        self.assertFalse((self.jobs / 'job-1' / 'selection.snapshot.json').exists())
        selection['candidateOverrides'] = [{'id': '1', 'captions': saved['captions'], 'captionsRevision': 1}]
        (self.job / 'selection.json').write_text(json.dumps(selection))
        (self.job / 'status.json').write_text(json.dumps({'id': 'job-1', 'status': 'queued'}))
        self.assertEqual(self.run_queue(), [])
        self.assertEqual(json.loads((self.jobs / 'job-1' / 'selection.snapshot.json').read_text()),
                         dict(selection, musicStartSeconds=0, musicVolume=.25))
        (correction / '1.json').write_text(json.dumps(dict(saved, captionsRevision=2)))
        self.assertEqual(self.run_queue(), [])
        self.assertEqual(json.loads((self.jobs / 'job-1' / 'selection.snapshot.json').read_text()),
                         dict(selection, musicStartSeconds=0, musicVolume=.25))

    def test_cache_regeneration_republishes_old_previews(self):
        self.run_queue()
        owner_id = 'a' * 64
        draft = self.queue / '.drafts' / owner_id
        draft.mkdir(parents=True)
        request = json.loads((self.job / 'request.json').read_text())
        (self.job / 'request.json').write_text(json.dumps(dict(request, owner=owner_id)))
        def runner(identity, mode, update):
            self.assertEqual(mode, 'regenerate')
            local = self.jobs / identity
            candidates = json.loads((local / 'candidates.json').read_text())
            for row in candidates:
                row.update(previewVersion=2, captions=[], captionsRevision=0)
                (local / row['previewFile']).write_bytes(b'body only')
            (local / 'candidates.json').write_text(json.dumps(candidates))
        result = regenerate('job-1', self.queue, self.jobs, runner)
        self.assertEqual(result['previewVersion'], 2)
        self.assertEqual((self.job / 'preview-1.mp4').read_bytes(), b'body only')
        self.assertEqual(json.loads((self.job / 'status.json').read_text())['candidates'][0]['previewVersion'], 2)
        import fcntl
        lock = os.open(draft / '.lock', os.O_RDWR)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaises(BlockingIOError):
                regenerate('job-1', self.queue, self.jobs, runner)
        finally:
            os.close(lock)
        (self.job / 'selection.json').write_text('{}')
        with self.assertRaisesRegex(ValueError, 'after final selection'):
            regenerate('job-1', self.queue, self.jobs, runner)
        for owner in (None, '../owner', 'A' * 64, True):
            (self.job / 'request.json').write_text(json.dumps(dict(request, owner=owner)))
            with self.subTest(owner=owner), self.assertRaisesRegex(ValueError, 'owner'):
                regenerate('job-1', self.queue, self.jobs, runner)
        for identity in (None, '../job-1', '', True):
            with self.subTest(identity=identity), self.assertRaisesRegex(ValueError, 'job ID'):
                regenerate(identity, self.queue, self.jobs, runner)


if __name__ == '__main__':
    unittest.main()
