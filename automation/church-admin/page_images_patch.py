"""Narrow page-image patch usable after the canonical builder or on an audited live copy.
Never replaces statistics, authentication, navigation, or shorts sections.
"""
import re


def patch_admin(admin):
    if 'data-page-images="news"' in admin:
        raise ValueError('Page image patch already installed')
    # Replace only each fixed-slot pane body, stopping at the next sibling pane.
    start = admin.index('<div class="tab-pane fade" id="news" role="tabpanel">')
    end = admin.index('\n</section>', start)
    tail = admin[start:end]
    closing = tail.rfind('</div>')
    closing = tail.rfind('</div>', 0, closing)
    # Original block closes tab-content and outer container after popup pane.
    panes = '\n'.join(
        f'<div class="tab-pane fade" id="{page}" role="tabpanel">'
        f'<div class="content-card" data-page-images="{page}">이미지를 불러오는 중…</div></div>'
        for page in ('news', 'prayer', 'mercy', 'popup'))
    if tail.count('class="tab-pane fade"') != 4:
        raise ValueError('Image pane boundaries changed; manually inspect before patching')
    admin = admin[:start] + panes + '\n' + tail[closing:] + admin[end:]
    # Retain the surrounding callback/statistics; page image loading has its own endpoint.
    start = admin.index('if (data.content && data.content.length > 0)')
    end = admin.index('\n\t\t\t\t\t\t\t\t\t\t\t\t}', start)
    admin = admin[:start] + '// Page images load through admin-page-images.js.' + admin[end:]
    start = admin.index('\t\t// === 3. 데이터 저장 ===')
    end = admin.index('\n\t\tfunction chooseAction()', start)
    admin = admin[:start] + '\t\t// Page image saving is owned by admin-page-images.js.\n' + admin[end:]
    admin = admin.replace('</head>', '<link rel="stylesheet" href="/DKEngine/admin-page-images.css">\n</head>', 1)
    admin = admin.replace('</body>', '<script src="/DKEngine/admin-page-images.js"></script>\n</body>', 1)
    return style_admin_tabs(add_gallery_tab(add_hero_tab(admin)))


def style_admin_tabs(admin):
    icons = {
        'stats': 'bar-chart-line', 'news': 'newspaper', 'prayer': 'heart',
        'popup': 'window-stack', 'mercy': 'heart-fill', 'hero': 'image',
        'gallery': 'images', 'shorts': 'film',
    }
    start = admin.index('<ul class="nav nav-tabs" id="adminTabs"')
    end = admin.index('</ul>', start)
    nav = admin[start:end]
    items = re.findall(r'<li class="nav-item" role="presentation">.*?</li>', nav, re.S)
    if len(items) != len(icons):
        raise ValueError('Unexpected administrator tab count')
    ordered = []
    for key, icon in icons.items():
        matches = [item for item in items if f'id="{key}-tab"' in item]
        if len(matches) != 1 or 'role="tab">' not in matches[0] or '<i ' in matches[0]:
            raise ValueError(f'Unexpected administrator tab: {key}')
        button = matches[0].replace('class="nav-link', 'class="nav-link px-2 px-xl-3', 1)
        ordered.append(button.replace('role="tab">',
            f'role="tab"><i class="bi bi-{icon} me-2" aria-hidden="true"></i>', 1))
    it = iter(ordered)
    nav = re.sub(r'<li class="nav-item" role="presentation">.*?</li>', lambda _: next(it), nav, flags=re.S)
    return admin[:start] + nav + admin[end:]


def patch_ajax(ajax):
    old = "['insert', 'matchedData', 'get_visitor_stats']"
    if ajax.count(old) != 1:
        raise ValueError('AJAX action allowlist changed; inspect before patching')
    ajax = ajax.replace(old, "['insert', 'matchedData', 'get_visitor_stats', 'page_images_load', 'page_images_save']", 1)
    start = ajax.index("if ($_POST['action'] === 'insert') {")
    end = ajax.index("include __DIR__ . '/DK.php';", start)
    validation = ajax[start:end]
    last_brace = validation.rfind('}')
    validation = validation[:last_brace] + "    admin_fail(409, '이전 관리자 화면입니다. 새로고침 후 다시 저장해 주세요.');\n" + validation[last_brace:]
    ajax = ajax[:start] + validation + ajax[end:]
    start = ajax.index("\t\tcase 'insert':")
    end = ajax.index("        case 'matchedData':", start)
    ajax = ajax[:start] + """        case 'insert':
            admin_fail(409, '이전 관리자 화면입니다. 새로고침 후 다시 저장해 주세요.');
            break;
        case 'page_images_load':
        case 'page_images_save':
            require_once __DIR__ . '/admin-page-images.php';
            page_images_endpoint($db);
            break;
""" + ajax[end:]
    return ajax


def add_hero_tab(admin):
    tab = '<button class="nav-link" id="news-tab"'
    pane = '<div class="tab-pane fade" id="news" role="tabpanel">'
    script = '<script src="/DKEngine/admin-page-images.js"></script>'
    if any(admin.count(anchor) != 1 for anchor in (tab, pane, script)) or 'id="hero-tab"' in admin:
        raise ValueError('Unexpected image admin anchors')
    return (admin.replace(tab, '<button class="nav-link" id="hero-tab" data-bs-toggle="tab" '
                          'data-bs-target="#hero" type="button" role="tab">메인 상단 사진</button></li>\n'
                          '<li class="nav-item" role="presentation">' + tab)
            .replace(pane, '<div class="tab-pane fade" id="hero" role="tabpanel" aria-labelledby="hero-tab">'
                           '<div class="content-card" data-page-images="hero">사진을 불러오는 중…</div></div>\n' + pane)
            .replace(script, '<script src="/DKEngine/Sortable.js"></script>\n'
                             '<script src="/DKEngine/admin-page-images.js?v=hero1"></script>')
            .replace('admin-page-images.css"', 'admin-page-images.css?v=hero1"'))


def add_gallery_tab(admin):
    tab = '<button class="nav-link" id="news-tab"'
    pane = '<div class="tab-pane fade" id="news" role="tabpanel">'
    if any(admin.count(anchor) != 1 for anchor in (tab, pane)) or 'id="gallery-tab"' in admin:
        raise ValueError('Unexpected gallery admin anchors')
    gallery = '''<div class="tab-pane fade" id="gallery" role="tabpanel" aria-labelledby="gallery-tab">
<div class="content-card">
<div class="gallery-groups" role="group" aria-label="갤러리 분류"></div>
<div data-page-images="worship"></div>
<div data-page-images="activity" hidden></div>
<div data-page-images="interior" hidden></div>
</div></div>'''
    return (admin.replace(tab, '<button class="nav-link" id="gallery-tab" data-bs-toggle="tab" '
                          'data-bs-target="#gallery" type="button" role="tab">갤러리 사진</button></li>\n'
                          '<li class="nav-item" role="presentation">' + tab)
            .replace(pane, gallery + '\n' + pane).replace('?v=hero1"', '?v=gallery-tabs4"'))
