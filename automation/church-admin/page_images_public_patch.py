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


def patch_index(source):
    """Replace only the audited static carousel; retain layout and notice query."""
    start = source.index('echo generateMainCarousel([')
    end = source.index(']);', start) + 3
    expected = [f'./assets/images/custom/main2-{i}.jpeg?1' for i in (*range(2, 10), 11, 12)]
    expected.append('./assets/images/custom/main-8.jpeg?1')
    expected.extend(f'./assets/images/custom/main-{i}.jpg?2' for i in range(11, 63))
    if re.findall("'([^']+)'", source[start:end]) != expected or "include('default/notice.php')" not in source[:start]:
        raise ValueError('Homepage photos changed; check prior sequence')
    return source[:start] + """require_once __DIR__ . '/DKEngine/page-images-public.php';
      $heroPhotos = church_page_image_items($noticeData['content'] ?? '', 'hero');
      if ($heroPhotos) echo generateMainCarousel(array_column($heroPhotos, 'image_url'));
      else echo '<div class="bg-dark h-100"></div>';""" + source[end:]
