#!/usr/bin/env python3
"""Build a separate deployable tree; never edits the input or connects to production."""
import argparse
import hashlib
from pathlib import Path
import shutil

BASE = Path(__file__).resolve().parent
HASHES = {
    'admin': '18e601134f19f85ab322cc498fb320e699258fe3fd7d631504aeb1be136f98a3',
    'ajax': '367f7e3e55960c2fbca273748af3b2b370db0f9ab4bf9cb87afb4f164cadaa0c',
}


def replace_once(source, old, new):
    if source.count(old) != 1:
        raise ValueError(f'Unexpected source anchor: {old[:80]!r}')
    return source.replace(old, new, 1)


BACKGROUND_IDS = (
    'lighting-001',
    'lighting-002',
    'lighting-003',
    'lighting-004',
    'lighting-005',
    'lighting-006',
    'lighting-007',
    'sky', 'mountains', 'forest', 'river', 'sea', 'light', 'prayer', 'bible',
    'sky-003',
    'sky-004',
    'sky-005',
    'sky-007',
    'sky-008',
    'sky-009',
    'sky-011',
    'sky-012',
    'sky-013',
    'sky-014',
    'sky-015',
    'sky-020',
    'sky-021',
    'sky-023',
    'sky-024',
    'sky-026',
    'sky-027',
    'sky-028',
    'sky-029',
    'sky-030',
    'sky-031',
    'sky-032',
    'mountains-002',
    'mountains-005',
    'mountains-006',
    'mountains-007',
    'mountains-008',
    'mountains-009',
    'mountains-027',
    'mountains-028',
    'mountains-030',
    'mountains-031',
    'forest-001',
    'forest-002',
    'forest-003',
    'forest-006',
    'forest-007',
    'forest-008',
    'forest-010',
    'forest-014',
    'forest-015',
    'forest-016',
    'forest-017',
    'forest-018',
    'forest-019',
    'forest-020',
    'forest-021',
    'forest-022',
    'forest-024',
    'forest-025',
    'forest-026',
    'forest-027',
    'forest-028',
    'forest-029',
    'forest-030',
    'forest-031',
    'forest-032',
    'river-023',
    'river-024',
    'river-025',
    'river-027',
    'sea-002',
    'sea-003',
    'sea-005',
    'sea-007',
    'sea-008',
    'sea-009',
    'sea-010',
    'sea-017',
    'sea-018',
    'sea-021',
    'sea-024',
    'sea-026',
    'sea-027',
    'light-001',
    'light-002',
    'light-003',
    'light-004',
    'light-006',
    'light-007',
    'light-008',
    'light-018',
    'light-020',
    'light-021',
    'light-023',
    'light-024',
    'light-026',
    'light-027',
)
BACKGROUND_DIR = Path('/Users/devkang/Documents/sermon-shorts-media/backgrounds')


def build(admin_path, ajax_path, output, background_dir=BACKGROUND_DIR):
    sources = {}
    for name, path in [('admin', admin_path), ('ajax', ajax_path)]:
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != HASHES[name]:
            raise ValueError(f'{name}: upstream source changed; inspect/rebase before building')
        sources[name] = raw.decode('utf-8')
    if output.exists():
        raise ValueError('Output already exists; use a fresh output directory')
    backgrounds = [background_dir / f'{name}.jpg' for name in BACKGROUND_IDS]
    for asset in backgrounds:
        if asset.is_symlink() or not asset.is_file() or asset.stat().st_size == 0:
            raise ValueError(f'Required trusted background photo unavailable: {asset}')
    admin = sources['admin']
    # Aspect ratios are informational, not upload warnings.
    ratio_warning = "${!isRecommended ? `<div class=\"ratio-warning small text-center\">⚠️ 4:5 비율이 아닙니다. 이미지가 작게 표시될 수 있습니다.</div>` : ''}"
    admin = admin.replace(ratio_warning, '')
    admin = replace_once(admin, '<i class="bi bi-gear-fill me-2 text-muted"></i>순천더교회',
                         '<span class="me-2" style="display:inline-block;width:44px;height:34px;vertical-align:middle;overflow:hidden">'
                         '<img src="/assets/images/custom/thechurch-logo-v2.png" width="80" height="45" '
                         'style="display:block;max-width:none;transform:translate(-19px,-5px)" alt=""></span>순천더교회')
    admin = replace_once(admin, "<?php $pw_data = json_encode($db->select(\"SELECT `sub_title` FROM `data`\"));?>",
        "<?php require __DIR__ . '/DKEngine/admin-auth.php'; admin_page_gate($db); ?>")
    start = admin.index('\t\t<script>')
    end = admin.index('\t\t</script>', start) + len('\t\t</script>')
    old_script = admin[start:end]
    # Preserve the original initialization callback, but run after DOM construction.
    callback_start = old_script.index('var matchedData = JSON.parse(response);')
    callback_end = old_script.index('loadStatistics();', callback_start) + len('loadStatistics();')
    callback = old_script[callback_start:callback_end]
    initialization = """<script>
window.adminCsrf = <?=json_encode($_SESSION['csrf'], JSON_HEX_TAG | JSON_HEX_AMP | JSON_HEX_APOS | JSON_HEX_QUOT)?>;
function adminEscape(value) {
    return String(value).replace(/[&<>\"']/g, ch => ({'&':'&amp;','<':'&lt;','>':'&gt;','\"':'&quot;',"'":'&#39;'}[ch]));
}
$.ajaxSetup({headers: {'X-CSRF-Token': window.adminCsrf}});
$(document).ajaxError(function(event, xhr) {
    if (xhr.status === 401) alert('로그인이 만료되었습니다. 페이지를 새로고침해 주세요.');
});
$(function() {
    $.ajax({url: './DKEngine/ajax.php', method: 'POST', data: {action: 'matchedData'},
        dataType: 'text', success: function(response) {
CALLBACK
        }, error: function() { alert('관리자 데이터를 불러오지 못했습니다. 새로고침해 주세요.'); }
    });
});
</script>""".replace('CALLBACK', callback)
    admin = admin[:start] + initialization + admin[end:]
    admin = replace_once(admin, '<body id="protected-content" style="display: none;">', '<body id="protected-content">')
    admin = admin.replace("url: './DKEngine/ajax'", "url: './DKEngine/ajax.php'")
    admin = replace_once(admin, '<div>\n\t\t\t\t\t\t<a href="./" class="btn btn-outline-secondary btn-sm me-2 px-3">홈페이지</a>',
        '<div class="admin-actions">\n'
        '<a href="./" class="btn btn-outline-secondary btn-sm"><i class="bi bi-house-door" aria-hidden="true"></i>홈페이지</a>')
    admin = replace_once(admin, '<button class="btn btn-primary btn-sm submit px-4">변경사항 저장</button>',
        '<button class="btn btn-primary btn-sm submit"><i class="bi bi-floppy" aria-hidden="true"></i>변경사항 저장</button>\n'
        '<form method="post" action="/admin">'
        '<input type="hidden" name="admin_action" value="logout">'
        '<input type="hidden" name="csrf" value="<?=htmlspecialchars($_SESSION[\'csrf\'], ENT_QUOTES, \'UTF-8\')?>">'
        '<button class="btn btn-sm admin-logout" type="submit"><i class="bi bi-box-arrow-right" aria-hidden="true"></i>로그아웃</button></form>')
    anchor = '<li class="nav-item ms-auto d-flex align-items-center">'
    admin = replace_once(admin, anchor,
        '<li class="nav-item" role="presentation"><button class="nav-link" id="shorts-tab" '
        'data-bs-toggle="tab" data-bs-target="#shorts" type="button" role="tab">쇼츠 제작</button></li>\n' + anchor)
    anchor = '<div class="tab-content" id="adminTabsContent">'
    admin = replace_once(admin, anchor, anchor + '\n' + (BASE / 'web/shorts-panel.html').read_text())
    # Visitor URLs are attacker-controlled; never interpolate them unescaped into HTML.
    assert admin.count('${p.request_url}') == 2
    admin = admin.replace('${p.request_url}', '${adminEscape(p.request_url)}')
    admin = replace_once(admin, '<img src="${src}" alt="Preview">', '<img src="${adminEscape(src)}" alt="Preview">')
    admin = replace_once(admin, '</body>', '<script src="/DKEngine/shorts-admin.js"></script>\n</body>')
    ajax = sources['ajax']
    ajax = replace_once(ajax, "include('DK.php');", """require __DIR__ . '/admin-auth.php';
admin_start();
admin_require_full();
if (($_SERVER['REQUEST_METHOD'] ?? '') !== 'POST') {
    header('Allow: POST');
    admin_fail(405, '허용되지 않는 요청입니다.');
}
admin_require_csrf();
if (!in_array($_POST['action'] ?? null, ['insert', 'matchedData', 'get_visitor_stats'], true)) {
    admin_fail(400, '잘못된 요청입니다.');
}
if ($_POST['action'] === 'insert') {
    foreach ($_FILES as $file) {
        if (!is_array($file) || !isset($file['error']) || is_array($file['error'])) admin_fail(422, '잘못된 파일입니다.');
        if ($file['error'] === UPLOAD_ERR_NO_FILE) continue;
        if ($file['error'] !== UPLOAD_ERR_OK || !is_uploaded_file($file['tmp_name'])) admin_fail(422, '파일 업로드에 실패했습니다.');
        admin_upload_extension($file);
    }
    $noticeRaw = $_POST['notice_content'] ?? '{}';
    if (!is_string($noticeRaw)) admin_fail(422, '잘못된 팝업 설정입니다.');
    $noticeData = json_decode($noticeRaw, true);
    if (!is_array($noticeData) || !in_array($_POST['notice'] ?? 'N', ['Y', 'N'], true)) admin_fail(422, '잘못된 팝업 설정입니다.');
    foreach ($noticeData as $popup) {
        if (!is_array($popup)) admin_fail(422, '잘못된 팝업 설정입니다.');
    }
}
include __DIR__ . '/DK.php';""")
    start = ajax.index("\t\tcase 'matchedData':")
    end = ajax.index("\t\tcase 'get_visitor_stats':", start)
    ajax = ajax[:start] + """        case 'matchedData':
            // Session selects the row. Explicit projection cannot disclose sub_title.
            $matchedData = $db->select(
                'SELECT content, notice, notice_content FROM data WHERE uid = :uid',
                ['uid' => $_SESSION['admin_uid']]
            );
            echo json_encode($matchedData);
            break;

""" + ajax[end:]
    old = "pathinfo($file['name'], PATHINFO_EXTENSION)"
    assert ajax.count(old) == 2
    ajax = ajax.replace(old, 'admin_upload_extension($file)')
    import importlib.util
    patch_spec = importlib.util.spec_from_file_location('page_images_patch', BASE / 'page_images_patch.py')
    page_patch = importlib.util.module_from_spec(patch_spec)
    patch_spec.loader.exec_module(page_patch)
    admin = page_patch.patch_admin(admin)
    ajax = page_patch.patch_ajax(ajax)
    stats_spec = importlib.util.spec_from_file_location('stats_patch', BASE / 'stats_patch.py')
    stats = importlib.util.module_from_spec(stats_spec)
    stats_spec.loader.exec_module(stats)
    admin, ajax = stats.patch(admin, ajax)
    output.mkdir(parents=True)
    (output / 'DKEngine').mkdir()
    for asset in stats.ASSETS:
        shutil.copyfile(asset, output / 'DKEngine' / asset.name)
    (output / 'admin.php').write_text(admin)
    (output / 'DKEngine/ajax.php').write_text(ajax)
    for source in (BASE / 'web').iterdir():
        if source.suffix in {'.php', '.js', '.html', '.css'}:
            shutil.copyfile(source, output / 'DKEngine' / source.name)
    print(f'Built {output}: exact source hashes matched; source inputs untouched; {len(backgrounds)} external background photos verified; no media copied')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--admin', type=Path, required=True)
    parser.add_argument('--ajax', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    build(args.admin, args.ajax, args.output)
