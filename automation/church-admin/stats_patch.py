"""Upgrade only the statistics pane and its existing authenticated AJAX case."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent / 'statistics'
ASSETS = (ROOT / 'frontend/admin-stats.js', ROOT / 'frontend/admin-stats.css',
          ROOT / 'backend/admin-stats.php', ROOT / 'backend/index-clicks.php',
          ROOT / 'frontend/index-clicks.js')


def patch(admin, ajax):
    pane = '<div class="tab-pane fade show active" id="stats" role="tabpanel">'
    start = admin.index(pane) + len(pane)
    end = admin.index('<div class="tab-pane fade"', start)
    if 'id="monthlyChart"' not in admin[start:end]:
        raise ValueError('Unexpected visitor statistics layout')
    admin = (admin[:start] + '\n<div id="admin-stats"></div>\n</div>\n' + admin[end:])
    start = admin.index('let monthlyChartInstance=')
    end = admin.index('// === 2. 이미지 UI', start)
    admin = admin[:start] + admin[end:]
    admin = admin.replace('</head>', '''<link rel="stylesheet" href="/DKEngine/admin-stats.css?v=2">
<script src="/DKEngine/admin-stats.js?v=2"></script>
</head>''', 1)
    start = ajax.index("case 'get_visitor_stats':")
    end = ajax.index('default:', start)
    ajax = ajax[:start] + '''case 'get_visitor_stats':
            session_write_close();
            header('Cache-Control: private, no-store');
            header('Content-Type: application/json; charset=utf-8');
            require_once __DIR__ . '/admin-stats.php';
            echo json_encode(admin_visitor_stats($db, $_POST['period'] ?? '7'), JSON_INVALID_UTF8_SUBSTITUTE);
            break;

        ''' + ajax[end:]
    admin = admin.replace('gallery-tabs4','gallery-tabs4-stats1').replace("./DKEngine/ajax.php'", "/DKEngine/ajax.php?v=2'")
    return admin, ajax


def patch_index(index):
    anchor = "<?php include('default/footer.php')?>"
    if index.count(anchor) != 1 or '/DKEngine/index-clicks.js' in index:
        raise ValueError('Unexpected index layout')
    return index.replace(anchor, '<script defer src="/DKEngine/index-clicks.js"></script>\n' + anchor)
