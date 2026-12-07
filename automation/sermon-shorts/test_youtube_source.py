import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from youtube_source import YouTubeIngestionError, captions, download, download_error


class YoutubeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(self.temp.cleanup)
        self.work = Path(self.temp.name)

    def track(self, language='ko', data=None):
        if data is None:
            data = {'events': [{'tStartMs': 0, 'dDurationMs': 180000,
                                'segs': [{'utf8': language}]}]}
        path = self.work / f'youtube-source.{language}.json3'
        path.write_text(json.dumps(data))
        return path

    def test_missing_and_korean_preferred_then_english(self):
        self.assertIsNone(captions(self.work, 180))
        self.track('en')
        self.track('ko')
        self.assertEqual(captions(self.work, 180)[0]['text'], 'ko')
        self.track('ko', {'events': []})
        self.assertEqual(captions(self.work, 180)[0]['text'], 'en')

    def test_malformed_values_fall_back(self):
        invalid = [[], {'events': None}, {'events': [None]},
                   {'events': [{'segs': [None]}]},
                   {'events': [{'segs': [{'utf8': 42}]}]}]
        for field in ('tStartMs', 'dDurationMs'):
            for value in (None, '1000', True, float('nan'), float('inf'), -1):
                event = {'tStartMs': 0, 'dDurationMs': 180000, 'segs': [{'utf8': 'bad'}]}
                event[field] = value
                invalid.append({'events': [event]})
        for data in invalid:
            with self.subTest(data=data):
                self.track(data=data)
                self.assertIsNone(captions(self.work, 180))
        for duration in (None, '180', True, float('nan'), float('inf'), -1):
            self.track()
            self.assertIsNone(captions(self.work, duration))

    def test_partial_unreadable_and_symlink_captions(self):
        path = self.track(data={'events': [{'tStartMs': 0, 'dDurationMs': 1000,
                                            'segs': [{'utf8': 'too short'}]}]})
        self.assertIsNone(captions(self.work, 180))
        for invalid in ('{', 'null'):
            path.write_text(invalid)
            self.assertIsNone(captions(self.work, 180))
        path.write_bytes(b'\xff')
        self.assertIsNone(captions(self.work, 180))
        path.unlink()
        target = self.work / 'target'
        target.write_text('{}')
        path.symlink_to(target.resolve())
        self.assertIsNone(captions(self.work, 180))

    def run_download(self, subtitle_error=None, media_error=None, metadata_error=None,
                     metadata_value=None, progress=None):
        calls = []
        def run(command, **kwargs):
            calls.append(command)
            if '--dump-single-json' in command:
                if metadata_error:
                    raise metadata_error
                value = {'duration': 180} if metadata_value is None else metadata_value
                return subprocess.CompletedProcess(command, 0, json.dumps(value).encode())
            if '--write-subs' in command:
                language = command[command.index('--sub-langs') + 1]
                if subtitle_error and language == 'ko':
                    raise subtitle_error
                self.track(language)
            else:
                if media_error:
                    raise media_error
                (self.work / 'youtube-source.mp4').write_bytes(b'video')
            return subprocess.CompletedProcess(command, 0)
        # Mock executable trust checks only; no external processes/network.
        with patch('youtube_source.Path') as tool, \
                patch('youtube_source.os.access', return_value=True), \
                patch('youtube_source.subprocess.run', side_effect=run):
            tool.return_value.is_file.return_value = True
            tool.return_value.is_symlink.return_value = False
            tool.return_value.stat.return_value.st_uid = 0
            tool.return_value.stat.return_value.st_mode = 0o755
            download('https://youtu.be/dQw4w9WgXcQ', self.work, progress=progress)
        return calls

    def test_media_and_subtitles_are_independent(self):
        for error in (None, subprocess.CalledProcessError(1, 'subtitles'),
                      subprocess.TimeoutExpired('subtitles', 120), OSError('unavailable')):
            with self.subTest(error=error):
                calls = self.run_download(subtitle_error=error)
                self.assertEqual((self.work / 'source').read_bytes(), b'video')
                media = [c for c in calls if '-f' in c][0]
                self.assertNotIn('--write-subs', media)
                self.assertEqual(len([c for c in calls if '--write-subs' in c]), 2)

    def test_pipeline_uses_captions_before_asr_and_preserves_upload(self):
        from candidate_pipeline import execute
        chosen = [{'id': str(i + 1), 'startSeconds': i * 60, 'durationSeconds': 36}
                  for i in range(3)]
        for source_type, track_data, expected_asr in (
                ('youtube', {'events': [{'tStartMs': 0, 'dDurationMs': 180000,
                                        'segs': [{'utf8': 'caption'}]}]}, False),
                ('youtube', {'events': []}, True),
                ('youtube', {'events': [None]}, True),
                ('upload', {'events': []}, True)):
            with self.subTest(source_type=source_type, track_data=track_data):
                self.track(data=track_data)
                (self.work / 'source').write_bytes(b'media')
                (self.work / 'manifest.json').write_text(json.dumps({
                    'sourceType': source_type, 'backgroundId': 'sky'}))
                with patch('candidate_pipeline.require_configured'), \
                        patch('candidate_pipeline.probe', return_value={
                            'format': {'duration': '180'}, 'streams': [{'codec_type': 'audio'}]}), \
                        patch('candidate_pipeline.transcribe', return_value=[{'start': 0, 'end': 180, 'text': 'ASR'}]) as asr, \
                        patch('candidate_pipeline.choose', return_value=chosen) as choose, \
                        patch('candidate_pipeline.render', side_effect=lambda _, output, **kw:
                              output.write_bytes(b'preview')):
                    execute(self.work, 'analyze')
                self.assertEqual(asr.called, expected_asr)
                self.assertEqual(choose.call_args.args[0][0]['text'],
                                 'ASR' if expected_asr else 'caption')
                self.assertEqual(json.loads((self.work / 'pipeline-state.json').read_text())['status'],
                                 'awaiting_selection')

    def test_metadata_errors_and_caption_download_stage(self):
        for value in ([], {}, {'duration': 0}, {'duration': 180, 'is_live': True}):
            with self.subTest(value=value), self.assertRaises(YouTubeIngestionError) as caught:
                self.run_download(metadata_value=value)
            self.assertEqual(caught.exception.code, 'youtube_invalid_source')
        with self.assertRaises(YouTubeIngestionError) as caught:
            self.run_download(metadata_error=subprocess.CalledProcessError(
                1, 'SECRET', stderr=b"Sign in to confirm you're not a bot"))
        self.assertEqual(caught.exception.code, 'youtube_bot_restricted')
        stages = []
        calls = self.run_download(progress=lambda stage, value: stages.append((stage, value)))
        self.assertEqual(stages, [('reading_captions', None)])
        for command in calls:
            for flag in ('--ignore-config', '--no-playlist', '--no-cookies', '--max-filesize'):
                self.assertIn(flag, command)

    def test_queue_preserves_safe_worker_failure(self):
        import os
        from pipeline_queue import process_analysis
        from ai_provider import save
        request = self.work / 'request'
        local = self.work / 'job'
        request.mkdir()
        local.mkdir()
        state = {'id': 'job', 'status': 'failed', 'stage': 'failed', 'progress': None,
                 'failedStage': 'downloading_source', 'errorCode': 'youtube_bot_restricted',
                 'error': str(YouTubeIngestionError('youtube_bot_restricted'))}
        def runner(job_id, mode, update):
            save(local / 'pipeline-state.json', state)
            update()
            raise subprocess.CalledProcessError(1, 'SECRET')
        request_fd = os.open(request, os.O_RDONLY)
        local_fd = os.open(local, os.O_RDONLY)
        try:
            process_analysis(request_fd, local_fd, 'job', os.getuid(), os.getgid(),
                             os.getuid(), os.getgid(), runner=runner)
        finally:
            os.close(request_fd)
            os.close(local_fd)
        published = json.loads((request / 'status.json').read_text())
        for key, value in state.items():
            self.assertEqual(published[key], value)
        self.assertNotIn('SECRET', json.dumps(published))

    def test_safe_error_classification(self):
        cases = [
            (subprocess.TimeoutExpired('secret command', 120), 'youtube_timeout'),
            (FileNotFoundError('secret path'), 'youtube_tool_config'),
            (PermissionError('secret path'), 'youtube_tool_config'),
        ]
        for diagnostic, code in (
                (b"Sign in to confirm you're not a bot", 'youtube_bot_restricted'),
                ('HTTP Error 429', 'youtube_bot_restricted'),
                ('Private video', 'youtube_unavailable'),
                ('Video unavailable', 'youtube_unavailable'),
                ('Connection timed out', 'youtube_timeout'),
                ('no such option: --no-cookies', 'youtube_tool_config'),
                (None, 'youtube_download_failed'),
                (42, 'youtube_download_failed'),
                ('unexpected failure SECRET', 'youtube_download_failed')):
            cases.append((subprocess.CalledProcessError(1, 'SECRET', stderr=diagnostic), code))
        for error, expected in cases:
            with self.subTest(error=error):
                safe = download_error(error)
                self.assertEqual(safe.code, expected)
                self.assertNotIn('SECRET', str(safe))
                self.assertNotIn('secret', str(safe))
                self.assertNotIn('CalledProcessError', str(safe))

    def test_invalid_link_and_missing_tool(self):
        for url in (None, '', 'https://evil.test/video'):
            with self.subTest(url=url), self.assertRaises(YouTubeIngestionError) as caught:
                download(url, self.work)
            self.assertEqual(caught.exception.code, 'youtube_invalid_source')
        with patch('youtube_source.EXECUTABLE', str(self.work / 'missing')):
            with self.assertRaises(YouTubeIngestionError) as caught:
                download('https://youtu.be/dQw4w9WgXcQ', self.work)
            self.assertEqual(caught.exception.code, 'youtube_tool_config')

    def test_captured_stderr_is_classified_without_disclosing_logs(self):
        from youtube_source import run_download
        def fail(command, **kwargs):
            kwargs['stderr'].write(b"ERROR: Private video SECRET_TOKEN")
            raise subprocess.CalledProcessError(1, command)
        with patch('youtube_source.subprocess.run', side_effect=fail):
            with self.assertRaises(YouTubeIngestionError) as caught:
                run_download(['yt-dlp'], timeout=120)
        self.assertEqual(caught.exception.code, 'youtube_unavailable')
        self.assertNotIn('SECRET_TOKEN', str(caught.exception))

    def test_media_stderr_is_safe_and_classified(self):
        error = subprocess.CalledProcessError(1, 'SECRET',
                                             stderr=b"Sign in to confirm you're not a bot SECRET")
        with self.assertRaises(YouTubeIngestionError) as caught:
            self.run_download(media_error=error)
        self.assertEqual(caught.exception.code, 'youtube_bot_restricted')
        self.assertNotIn('SECRET', str(caught.exception))

    def test_pipeline_failure_propagates_safe_code_and_actual_stage(self):
        from candidate_pipeline import execute
        (self.work / 'manifest.json').write_text(json.dumps({
            'sourceType': 'youtube', 'youtubeUrl': 'https://youtu.be/dQw4w9WgXcQ',
            'backgroundId': 'sky'}))
        with patch('candidate_pipeline.require_configured'), \
                patch('candidate_pipeline.download',
                      side_effect=YouTubeIngestionError('youtube_bot_restricted')):
            with self.assertRaises(YouTubeIngestionError):
                execute(self.work, 'analyze')
        state = json.loads((self.work / 'pipeline-state.json').read_text())
        self.assertEqual(state['status'], 'failed')
        self.assertEqual(state['failedStage'], 'downloading_source')
        self.assertEqual(state['errorCode'], 'youtube_bot_restricted')
        self.assertIsNone(state['progress'])
        self.assertNotIn('CalledProcessError', state['error'])

    def test_media_failure_remains_actionable(self):
        with self.assertRaisesRegex(YouTubeIngestionError, '재시도') as caught:
            self.run_download(media_error=subprocess.CalledProcessError(1, 'media'))
        self.assertNotIn('upload', str(caught.exception))
        self.assertFalse((self.work / 'source').exists())


if __name__ == '__main__':
    unittest.main()
