#!/usr/bin/env python3
"""Focused in-memory native checks, using the established optional SSH PHP runner."""
import argparse
import base64
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument('--ssh', action='store_true')
args = parser.parse_args()
spec = importlib.util.spec_from_file_location('builder', ROOT / 'build_admin_patch.py')
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)
with tempfile.TemporaryDirectory(prefix='page-images-check-', dir=ROOT) as directory:
    temp = Path(directory)
    photos = temp / 'photos'
    photos.mkdir()
    for name in builder.BACKGROUND_IDS:
        (photos / f'{name}.jpg').write_bytes(b'fixture')
    builder.build(ROOT / 'inspection/admin.php', ROOT / 'inspection/ajax.php', temp / 'dist', photos)
    admin = (temp / 'dist/admin.php').read_text()
    ajax = (temp / 'dist/DKEngine/ajax.php').read_text()
    assert 'basename($path)' not in ajax and 'page_images_endpoint($db)' in ajax
    for key in ('hero','news','prayer','mercy','popup','worship','activity','interior'):
        assert admin.count(f'data-page-images="{key}"') == 1
    assert "$('.submit').click" not in admin
    environment = dict(os.environ)
    environment.pop('NODE_OPTIONS', None)
    subprocess.run(['node', '--check', str(ROOT / 'web/admin-page-images.js')], env=environment, check=True)
    # Check every generated inline JS script, replacing only the PHP CSRF literal.
    for index, script in enumerate(re.findall(r'<script(?:\s[^>]*)?>(.*?)</script>', admin, re.S)):
        if not script.strip():
            continue
        source = re.sub(r'<\?.*?\?>', '"fixture-token"', script, flags=re.S)
        path = temp / f'inline-{index}.js'
        path.write_text(source)
        subprocess.run(['node', '--check', str(path)], env=environment, check=True)
    sources = {name: (temp / 'dist/DKEngine' / name).read_text()
               for name in ['admin-auth.php', 'admin-page-images.php', 'page-images-public.php', 'ajax.php']}
    sources['_memory_fs.php'] = (ROOT / 'tests/memory_fs.php').read_text()
    native = (ROOT / 'tests/admin_native.php').read_text()
    subprocess_helper = native[native.index('function subprocess('):native.index('foreach ([', native.index('function subprocess('))]
    session = native[native.index('$memorySession ='):native.index('$cases =')]
    guards = native[native.index('$ajaxEndpoint ='):native.index("eval(substr($sources['_page_images_native.php']")]
    focused = (ROOT / 'tests/page_images_native.php').read_text()[5:]
    encoded = base64.b64encode(json.dumps(sources).encode()).decode()
    program = '<?php $sources=json_decode(base64_decode("' + encoded + '"),true);\n'
    program += '$count=0; function check($ok,$name){global $count;if(!$ok)throw new RuntimeException($name);$count++;}\n'
    program += subprocess_helper + session + guards + focused
    program += '\necho "PASS: $count page image native and actual AJAX guard checks\\n";'
    command = ['php']
    if args.ssh:
        command = ['ssh', '-o', 'BatchMode=yes', '-i', '/Users/devkang/key/ssh-key-2025-04-02.key',
                   'xn--9d0b27ilqohhkr7l@144.24.89.55', 'php']
    result = subprocess.run(command, input=program, text=True, capture_output=True, timeout=25)
    print(result.stdout, end='')
    print(result.stderr, end='')
    if result.returncode:
        raise SystemExit(result.returncode)
    print('PASS: reproducible builder, all inline JS syntax, runtime JS syntax, fixed-slot handler removed')
