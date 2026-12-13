"""Strict source date snapshots and generated intro-footer ASS, without media downloads."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import test_candidate_pipeline as queue_tests
import test_render_execution as render_tests
from candidate_pipeline import execute, validate_selection
from ending_slide import normalize_source_published_date, normalize_storyboard_snapshot, write_ass
from queue_worker import process_queue, validate_request
from review_handoff import persist_completion


class SourceDateTests(unittest.TestCase):
    def test_date_contract_at_request_snapshot_and_final_design_boundaries(self):
        request = {'id': 'job-1', 'phase': 'analyze', 'title': 'Title'}
        selection = {'candidateIds': ['1', '3'], 'speed': 1,
                     'backgroundId': 'sky', 'musicId': 'none'}
        candidates = [{'id': '1'}, {'id': '3'}]
        for fields, expected in (({}, ''), ({'sourcePublishedDate': ''}, ''),
                                 ({'sourcePublishedDate': '2024-02-29'}, '2024-02-29'),
                                 ({'sourcePublishedDate': '0001-01-01'}, '0001-01-01'),
                                 ({'sourcePublishedDate': '9999-12-31'}, '9999-12-31')):
            with self.subTest(fields=fields):
                self.assertEqual(normalize_source_published_date(fields), expected)
                self.assertEqual(normalize_storyboard_snapshot(fields)['sourcePublishedDate'], expected)
                self.assertEqual(validate_request(dict(request, **fields), 'job-1')
                                 ['sourcePublishedDate'], expected)
                result = validate_selection(dict(selection, design=dict(title='Final', **fields)), candidates)
                self.assertEqual(result['design']['sourcePublishedDate'], expected)
        for value in (None, False, 20240101, [], {}, ' ', '2024-2-09', '2024-02-9',
                      '2023-02-29', '1900-02-29', '2024-04-31', '0000-01-01',
                      '2024-00-01', '2024-13-01', '2024-01-00', '2024-01-32',
                      '2024-02-29\n', ' 2024-02-29', '2024-02-29T00:00:00Z',
                      '２０２４-０２-２９', r'{\pos(0,0)}'):
            fields = {'sourcePublishedDate': value}
            with self.subTest(value=value):
                for check in (lambda: normalize_storyboard_snapshot(fields),
                              lambda: validate_request(dict(request, **fields), 'job-1'),
                              lambda: validate_selection(dict(selection, design=dict(title='Final', **fields)), candidates)):
                    with self.assertRaisesRegex(ValueError, 'sourcePublishedDate'):
                        check()

    def test_editable_church_header(self):
        from ending_slide import normalize_intro_church, intro_footer_events
        self.assertEqual(normalize_intro_church({}), '라이트하우스 순천 더교회')
        for name in ('', '순천 더교회', '새 교회', '가' * 30):
            fields = {'introChurchName': name}
            self.assertEqual(normalize_storyboard_snapshot(fields)['introChurchName'], name)
            result = validate_selection({'candidateId': '1', 'speed': 1.2,
                'backgroundId': 'sky', 'musicId': 'none',
                'design': dict(title='Title', **fields)}, [{'id': '1'}])
            self.assertEqual(result['design']['introChurchName'], name)
        for name in (None, False, [], '가' * 31, '교회\n이름'):
            with self.assertRaises(ValueError):
                normalize_intro_church({'introChurchName': name})
        events = intro_footer_events('2026-11-29', '새 교회')
        self.assertIn(r'\pos(96,170)\fs48', events)
        self.assertIn('새 교회', events)
        self.assertIn(r'\pos(984,170)\fs48', events)
        self.assertNotIn('순천 더교회', events)
        self.assertIn(r'\pos(80,70)', events)
        self.assertIn(r'\pos(80,220)', events)

    def test_candidates_and_final_preserve_or_override_date(self):
        for initial in ({}, {'sourcePublishedDate': ''}, {'sourcePublishedDate': '2024-02-29'}):
            with self.subTest(initial=initial), tempfile.TemporaryDirectory(dir=Path(__file__).parent) as directory:
                job = Path(directory)
                manifest = dict(initial, backgroundId='sky', title='Title', introEnabled=True,
                                clip={'source': str(job / 'source')})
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
                    expected = initial.get('sourcePublishedDate', '')
                    candidates = json.loads((job / 'candidates.json').read_text())
                    self.assertEqual([c['sourcePublishedDate'] for c in candidates], [expected] * 3)
                    self.assertEqual([call.args[0]['sourcePublishedDate'] for call in renderer.call_args_list],
                                     [expected] * 3)
                    selection = {'candidateId': '1', 'speed': 1, 'backgroundId': 'sky', 'musicId': 'none'}
                    for design in (None, {'title': 'Final', 'sourcePublishedDate': '2025-12-07'},
                                   {'title': 'Final', 'sourcePublishedDate': ''}):
                        final_selection = dict(selection)
                        if design is not None:
                            final_selection['design'] = design
                        (job / 'selection.snapshot.json').write_text(json.dumps(final_selection))
                        execute(job, 'final')
                        self.assertEqual(renderer.call_args.args[0]['sourcePublishedDate'],
                                         expected if design is None else design['sourcePublishedDate'])

    def test_multiselect_private_snapshots_and_each_final_override(self):
        fixture = queue_tests.PipelineQueueTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.request['sourcePublishedDate'] = '2024-02-29'
        (fixture.job / 'request.json').write_text(json.dumps(fixture.request))
        self.assertEqual(fixture.run_queue(), [])
        manifest = json.loads((fixture.jobs / 'job-1' / 'manifest.json').read_text())
        self.assertEqual(manifest['sourcePublishedDate'], '2024-02-29')
        selection = {'candidateIds': ['1', '2', '3'], 'speed': 1,
                     'backgroundId': 'sky', 'musicId': 'none',
                     'design': {'title': 'Final', 'introEnabled': True,
                                'sourcePublishedDate': '2025-12-07'}}
        (fixture.job / 'selection.json').write_text(json.dumps(selection))
        rendered = []

        def renderer(job, output, progress):
            rendered.append(job)
            output.write_bytes(b'verified test output')
            persist_completion(output, job['title'])
            snapshot = json.loads((output.parent / 'selection.snapshot.json').read_text())
            self.assertEqual(snapshot['design']['sourcePublishedDate'], '2025-12-07')
            original = json.loads((output.parent / 'manifest.json').read_text())
            self.assertEqual(original['sourcePublishedDate'], '2024-02-29')

        def pipeline(identity, mode, update):
            execute(fixture.jobs / identity, mode)
            update()

        with patch('candidate_pipeline.render', side_effect=renderer):
            self.assertEqual(process_queue(fixture.queue, fixture.jobs, pipeline_runner=pipeline), [])
        self.assertEqual([job['candidateId'] for job in rendered], ['1', '2', '3'])
        self.assertEqual([job['sourcePublishedDate'] for job in rendered], ['2025-12-07'] * 3)

    def test_ass_geometry_font_and_escaping(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as directory:
            path = Path(directory) / 'intro.ass'
            write_ass(path, r'Title {\pos(0,0)}', intro=True, font_id='nanum-myeongjo',
                      font_size=100, source_published_date='2024-02-29')
            ass = path.read_text()
            self.assertIn('Style: Default,NanumMyeongjo,100,&H00FFFFFF', ass)
            self.assertIn('Title ｛＼pos(0,0)｝', ass.replace(r'\N', ' '))
            for y in (70, 220):
                self.assertIn(r'\pos(80,' + str(y) + r')\bord0\shad0\p1', ass)
            self.assertIn('m 0 0 l 920 0 920 1 0 1', ass)
            self.assertIn(r'{\an1\pos(96,170)\fs48\bord0\shad0}라이트하우스 순천 더교회', ass)
            self.assertIn(r'{\an3\pos(984,170)\fs48\bord0\shad0}2024.02.29', ass)
            write_ass(path, 'Title', intro=True)
            self.assertIn('순천 더교회', path.read_text())
            self.assertNotIn(r'\pos(984,170)', path.read_text())
            write_ass(path, 'Title', source_published_date='2024-02-29')
            self.assertNotIn('순천 더교회', path.read_text())


class FooterRenderTests(render_tests.RenderExecutionTests):
    def encoder(self, cmd, cwd, **kwargs):
        self.generated_ass = {path.name: path.read_text() for path in Path(cwd).glob('*.ass')}
        return super().encoder(cmd, cwd, **kwargs)

    def test_final_pipeline_generates_footer_ass_with_design_date(self):
        self.job.update(introEnabled=True, title='Original', sourcePublishedDate='2024-02-29')
        self.output.parent.mkdir()
        (self.output.parent / 'manifest.json').write_text(json.dumps(self.job))
        (self.output.parent / 'candidates.json').write_text(json.dumps(
            [{'id': '1', 'startSeconds': 0, 'durationSeconds': 31}]))
        selection = {'candidateId': '1', 'speed': 1, 'backgroundId': 'sky', 'musicId': 'none',
                     'design': {'title': 'Final title\r\n\r\nSecond line', 'introEnabled': True,
                                'introDurationSeconds': 1,
                                'sourcePublishedDate': '2025-12-07'}}
        (self.output.parent / 'selection.snapshot.json').write_text(json.dumps(selection))
        info = copy.deepcopy(self.info)
        info['format']['duration'] = '32'

        from render import render

        def inspect(path):
            return self.info if Path(path) == self.source else info

        # Exercise the real renderer with the existing synchronous encoder stand-in.
        with patch('render.probe', side_effect=inspect), \
                patch('render.subprocess.run', side_effect=self.encoder), \
                patch('render.korean_font', return_value=self.source), \
                patch('render.Path.home', return_value=self.root), \
                patch('candidate_pipeline.render', side_effect=lambda job, output, progress: render(job, output)):
            execute(self.output.parent, 'final')
        ass = self.generated_ass['intro.ass']
        self.assertIn(r'Final title\N\NSecond line', ass)
        self.assertIn('순천 더교회', ass)
        self.assertIn('2025.12.07', ass)
        self.assertNotIn('2024.02.29', ass)
        body = self.generated_ass['title.ass']
        self.assertIn(r'{\an1\pos(96,170)\fs48\bord0\shad0}라이트하우스 순천 더교회', body)
        self.assertIn(r'{\an3\pos(984,170)\fs48\bord0\shad0}2025.12.07', body)
        self.assertIn(r'\pos(540,388)', body)
        self.assertNotIn('2024.02.29', body)
        metrics = json.loads(self.output.with_suffix('.metrics.json').read_text())
        self.assertEqual(metrics['sourcePublishedDate'], '2025-12-07')

    def test_final_design_preserves_manual_intro_lines_and_escapes_ass(self):
        from candidate_pipeline import validate_selection
        from ending_slide import wrap_text
        raw = '첫 줄\r\n\r\n둘째 줄\r{\\pos(0,0)}'
        selection = {'candidateId': '1', 'speed': 1, 'backgroundId': 'sky', 'musicId': 'none',
                     'design': {'title': raw, 'introEnabled': True, 'introDurationSeconds': 1}}
        design = validate_selection(selection, [{'id': '1'}])['design']
        self.assertEqual(design['title'], raw)
        self.job.update(design)
        info = copy.deepcopy(self.info)
        info['format']['duration'] = '32'
        self.run_render(info)
        ass = self.generated_ass['intro.ass']
        self.assertIn(r'첫 줄\N\N둘째 줄\N｛＼pos(0,0)｝', ass)
        self.assertNotIn(r'{\pos(0,0)}', ass)
        self.assertNotIn('\r', ass)
        self.assertEqual(wrap_text(''), '')
        self.assertEqual(wrap_text('\r\n\r'), '\n\n')
        self.assertEqual(wrap_text('하나\n둘\n셋'), '하나\n둘\n셋')
        self.assertEqual(wrap_text('가나다\n라마', line_units=4), '가나\n다\n라마')

    def test_blank_title_and_missing_date_still_generate_church_footer(self):
        self.job['introEnabled'] = True
        info = copy.deepcopy(self.info)
        info['format']['duration'] = '32'
        self.run_render(info)
        self.assertIn('순천 더교회', self.generated_ass['intro.ass'])
        self.assertNotIn(r'\pos(984,170)', self.generated_ass['intro.ass'])

    def test_disabled_intro_never_generates_footer(self):
        self.job.update(title='Title', introEnabled=False, sourcePublishedDate='2024-02-29')
        self.run_render()
        self.assertNotIn('intro.ass', self.generated_ass)
        self.assertIn('라이트하우스 순천 더교회', self.generated_ass['title.ass'])

    def test_body_header_without_title_fits_saved_name_and_respects_blank(self):
        self.job.update(title='', introEnabled=False, sourcePublishedDate='2024-02-29')
        for name in ('새 교회', '가' * 30, ''):
            self.job['introChurchName'] = name
            self.output = self.root / f'church-{len(name)}' / 'preview.mp4'
            self.run_render()
            body = self.generated_ass['title.ass']
            self.assertNotIn('라이트하우스', body)
            self.assertIn(r'\pos(984,170)\fs48\bord0\shad0}2024.02.29', body)
            self.assertEqual(r'\pos(96,170)\fs48' in body, bool(name))
            self.assertEqual(r'\fscx' in body, len(name) == 30)
            self.assertIn(name, body)

    def test_invalid_date_fails_before_encoder_even_when_intro_disabled(self):
        self.job.update(introEnabled=False, sourcePublishedDate='2023-02-29')
        with self.assertRaisesRegex(ValueError, 'sourcePublishedDate'):
            self.run_render()
        self.assertEqual(self.command, [])


if __name__ == '__main__':
    unittest.main()
