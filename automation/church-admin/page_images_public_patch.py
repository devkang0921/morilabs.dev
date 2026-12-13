"""Patch inspected public readers without replacing their layout or carousel."""
import re


def patch_modal(source):
    source = "<?php require_once dirname(__DIR__) . '/DKEngine/page-images-public.php'; ?>\n" + source
    for page, start, end in [('news', 1, 10), ('prayer', 11, 13), ('mercy', 14, 29)]:
        pattern = (r'for \(\$i = ' + str(start) + r'; \$i <= ' + str(end)
                   + r'; \$i\+\+\) \{\s*if \(!empty\(\$imgs\[\'img\'\.\$i\]\)\) \{.*?\n\s*\}\s*\}')
        replacement = """foreach (church_page_image_items($imgs, '%s') as $i => $item) {
                    echo '<img src="' . htmlspecialchars($item['image_url'], ENT_QUOTES | ENT_SUBSTITUTE, 'UTF-8') . '" alt="Image ' . ($i + 1) . '" style="max-width:100%%; height:auto;">';
                }""" % page
        source, count = re.subn(pattern, lambda match: replacement, source, flags=re.S)
        if count != 1:
            raise ValueError('Public reader anchor changed: ' + page)
    return source


def patch_notice(source):
    old = 'SELECT `notice`, `notice_content` FROM'
    assert source.count(old) == 1
    source = source.replace(old, 'SELECT `content`, `notice`, `notice_content` FROM', 1)
    old = "$popups = json_decode($noticeData['notice_content'], true) ?? [];"
    assert source.count(old) == 1
    source = source.replace(old, """require_once dirname(__DIR__) . '/DKEngine/page-images-public.php';
                $legacyPopups = json_decode($noticeData['notice_content'], true) ?? [];
                $popups = church_page_image_items($noticeData['content'] ?? '', 'popup', $legacyPopups);""", 1)
    return source.replace('htmlspecialchars($img)', "htmlspecialchars($img, ENT_QUOTES | ENT_SUBSTITUTE, 'UTF-8')")
