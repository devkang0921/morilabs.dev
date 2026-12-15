#!/usr/bin/env python3
"""Build/structural checks locally, then native PHP checks via stdin (local PHP or SSH).
The SSH mode runs php only; it creates no remote files and never loads the production DB.
"""
import argparse
import base64
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('builder', ROOT / 'build_admin_patch.py')
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)
parser = argparse.ArgumentParser()
parser.add_argument('--ssh', action='store_true')
args = parser.parse_args()

with tempfile.TemporaryDirectory(prefix='admin-check-', dir=ROOT) as temp:
    temp = Path(temp)
    output = temp / 'dist'
    # Copy fixtures are never deployment assets; final builds use the fixed sibling path.
    photos = temp / 'photos'
    photos.mkdir()
    for name in builder.BACKGROUND_IDS:
        (photos / f'{name}.jpg').write_bytes(f'copy-fixture-{name}'.encode())
    try:
        builder.build(ROOT / 'inspection/admin.php', ROOT / 'inspection/ajax.php',
                      temp / 'missing-photos', temp / 'absent')
        raise AssertionError('Missing photos accepted')
    except ValueError as error:
        assert 'background photo unavailable' in str(error)
        assert not (temp / 'missing-photos').exists()
    builder.build(ROOT / 'inspection/admin.php', ROOT / 'inspection/ajax.php', output, photos)
    assert not (output / 'DKEngine/shorts-backgrounds').exists()
    assert (output / 'DKEngine/shorts-background.php').is_file()
    assert (output / 'DKEngine/shorts-music.php').is_file()
    assert not (output / 'DKEngine/music').exists()
    assert "SHORTS_BACKGROUNDS" in (output / 'DKEngine/shorts-queue-lib.php').read_text()
    admin = (output / 'admin.php').read_text()
    ajax = (output / 'DKEngine/ajax.php').read_text()
    assert all(token not in admin for token in ['correctPasswords', 'inputPassword', '$pw_data', "prompt("])
    assert 'admin_page_gate($db)' in admin
    assert admin.index('admin_page_gate($db)') < admin.index('<!doctype html>')
    assert all(tab in admin for tab in ['id="stats-tab"', 'id="news-tab"', 'id="prayer-tab"', 'id="popup-tab"', 'id="mercy-tab"', 'id="shorts-tab"'])
    assert "$_POST['password']" not in ajax
    assert 'SELECT *' not in ajax and ' LIKE ' not in ajax
    assert ajax.index('admin_require_full();') < ajax.index("include __DIR__ . '/DK.php';")
    assert ajax.index('admin_require_csrf();') < ajax.index("case 'insert':")
    assert 'SELECT content, notice, notice_content FROM data WHERE uid = :uid' in ajax
    assert '${p.request_url}' not in admin and '${src}' not in admin
    assert 'id="admin-stats"' in admin and 'monthlyChartInstance' not in admin
    assert 'admin_visitor_stats($db' in ajax and 'admin-stats.php' in ajax
    stats_js = (output / 'DKEngine/admin-stats.js').read_text()
    assert 'innerHTML' not in stats_js and 'textContent' in stats_js
    assert all((output / 'DKEngine' / ('admin-stats.' + ext)).is_file() for ext in ('php', 'css'))
    assert "pathinfo($file['name']" not in ajax
    altered = temp / 'altered.php'
    altered.write_text((ROOT / 'inspection/admin.php').read_text() + '\n')
    try:
        builder.build(altered, ROOT / 'inspection/ajax.php', temp / 'invalid')
        raise AssertionError('Modified upstream was accepted')
    except ValueError as error:
        assert 'upstream source changed' in str(error)
        assert not (temp / 'invalid').exists()
    try:
        builder.build(ROOT / 'inspection/admin.php', ROOT / 'inspection/ajax.php', output)
        raise AssertionError('Output overwrite was accepted')
    except ValueError as error:
        assert 'already exists' in str(error)
    sources = {path.name: path.read_text() for path in output.rglob('*.php')}
    sources['_page_images_native.php'] = (ROOT / 'tests/page_images_native.php').read_text()
    assert 'data-page-images="news"' in admin and 'admin-page-images.js' in admin
    assert "basename($path)" not in ajax and "page_images_endpoint($db)" in ajax
    assert (output / 'DKEngine/admin-page-images.css').is_file()
    sources['_memory_fs.php'] = (ROOT / 'tests/memory_fs.php').read_text()
    sources['_wizard_native.php'] = (ROOT / 'tests/wizard_native.php').read_text()
    sources['_projects_native.php'] = (ROOT / 'tests/projects_native.php').read_text()
    sources['_ai_design_native.php'] = (ROOT / 'tests/ai_design_native.php').read_text()
    sources['_preparation_native.php'] = (ROOT / 'tests/preparation_native.php').read_text()
    sources['_telegram_native.php'] = (ROOT / 'tests/telegram_native.php').read_text()
    sources['_music_maintenance_native.php'] = (ROOT / 'tests/music_maintenance_native.php').read_text()
    sources['_review_bridge.php'] = (ROOT / 'cli/review-bridge.php').read_text()
    sources['_source_analysis_native.php'] = (ROOT / 'tests/source_analysis_native.php').read_text()
    sources['_latest30_native.php'] = (ROOT / 'tests/latest30_native.php').read_text()
    sources['_production_native.php'] = (ROOT / 'tests/production_native.php').read_text()
    sources['_music_native.php'] = (ROOT / 'tests/music_native.php').read_text()
    sources['_youtube_native.php'] = (ROOT / 'tests/youtube_native.php').read_text()
    sources['_automation_native.php'] = (ROOT / 'tests/automation_native.php').read_text()
    encoded = base64.b64encode(json.dumps(sources).encode()).decode()
    test = (ROOT / 'tests/admin_native.php').read_text().removeprefix('<?php')
    program = '<?php\n$sources=json_decode(base64_decode("' + encoded + '"),true);\n' + test
    if args.ssh:
        command = ['ssh', '-o', 'BatchMode=yes', '-i', '/Users/devkang/key/ssh-key-2025-04-02.key',
                   'xn--9d0b27ilqohhkr7l@144.24.89.55', 'php']
    else:
        command = [shutil.which('php') or 'php']
    result = subprocess.run(command, input=program, text=True, capture_output=True)
    print(result.stdout, end='')
    if result.stderr:
        print(result.stderr, end='')
    if result.returncode:
        raise SystemExit(result.returncode)
    print('PASS: patcher source guards, no overwrite, existing tabs, secret-free AJAX projection, auth/CSRF ordering, DOM escaping')
