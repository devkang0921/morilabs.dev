<?php
const CHURCH_GALLERY_TAGS = ['worship'=>'tag-2', 'activity'=>'tag-3', 'interior'=>'tag-1'];

const CHURCH_DEFAULT_GALLERY_TABS = [
    ['id'=>'worship', 'label'=>'예배'], ['id'=>'activity', 'label'=>'활동'], ['id'=>'interior', 'label'=>'교회내부']
];

// Invalid explicit metadata must never trigger a fallback to legacy photos.
function church_validate_gallery_tabs($tabs): ?array
{
    if (!is_array($tabs) || array_values($tabs) !== $tabs) return null;
    $labels = $result = [];
    foreach ($tabs as $tab) {
        if (!is_array($tab) || array_diff_key($tab, ['id'=>true, 'label'=>true, 'hidden'=>true])
            || (array_key_exists('hidden', $tab) && !is_bool($tab['hidden']))
            || !is_string($tab['id'] ?? null)
            || !is_string($tab['label'] ?? null)) return null;
        $id = $tab['id'];
        $label = preg_replace('/^[\s\x{FEFF}]+|[\s\x{FEFF}]+$/u', '', $tab['label']);
        if ((!isset(CHURCH_GALLERY_TAGS[$id]) && !preg_match('/^g_[a-f0-9]{32}$/D', $id))
            || $label === null || !preg_match('/^[^\x00-\x1f\x7f]{1,30}$/uD', $label)
            || isset($result[$id]) || isset($labels[$label])) return null;
        $result[$id] = ['id'=>$id, 'label'=>$label];
        if ($tab['hidden'] ?? false) $result[$id]['hidden'] = true;
        $labels[$label] = true;
    }
    return array_values($result);
}

function church_gallery_tabs($content): array
{
    if (is_string($content)) $content = json_decode($content, true);
    $doc = $content['page_images'] ?? null;
    if (!is_array($doc) || !array_key_exists('galleryTabs', $doc)) return CHURCH_DEFAULT_GALLERY_TABS;
    $tabs = church_validate_gallery_tabs($doc['galleryTabs']) ?? [];
    return array_values(array_filter($tabs, static fn($tab) => empty($tab['hidden'])));
}

function church_gallery_defaults(string $page): array
{
    if (!isset(CHURCH_GALLERY_TAGS[$page])) return [];
    $folder = dirname(__DIR__) . '/assets/images/gallery';
    if (!is_dir($folder)) return [];
    $items = [];
    $prefix = CHURCH_GALLERY_TAGS[$page] . '_';
    $names = scandir($folder);
    if ($names === false) throw new RuntimeException('갤러리 사진을 불러오지 못했습니다.');
    foreach ($names as $name) {
        if (strpos($name, $prefix) !== 0 || !preg_match('/\.(?:jpe?g|png|gif|webp|avif)$/iD', $name)
            || is_link("$folder/$name") || !is_file("$folder/$name")) continue;
        $items[] = ['id'=>'gallery-' . hash('sha256', $name),
                    'image_url'=>'/assets/images/gallery/' . rawurlencode($name)];
    }
    return $items;
}

/** Public read-only projection; explicit empty page arrays suppress legacy slots. */
function church_page_image_items($content, string $page, array $legacy = []): array
{
    if (is_string($content)) $content = json_decode($content, true);
    if (!is_array($content)) $content = [];
    $document = $content['page_images'] ?? null;
    if ((isset(CHURCH_GALLERY_TAGS[$page]) || strpos($page, 'g_') === 0)
        && !in_array($page, array_column(church_gallery_tabs($content), 'id'), true)) return [];
    if (is_array($document) && ($document['version'] ?? null) === 1
        && is_array($document['pages'] ?? null)
        && array_key_exists($page, $document['pages'])) {
        $items = $document['pages'][$page];
        if (!is_array($items)) return [];
    } elseif (isset(CHURCH_GALLERY_TAGS[$page])) {
        return church_gallery_defaults($page);
    } elseif ($page === 'hero') {
        // Keep the pre-editor index.php sequence until the first explicit save.
        $paths = [];
        foreach ([2,3,4,5,6,7,8,9,11,12] as $n) $paths[] = "./assets/images/custom/main2-$n.jpeg?1";
        $paths[] = './assets/images/custom/main-8.jpeg?1';
        foreach (range(11, 62) as $n) $paths[] = "./assets/images/custom/main-$n.jpg?2";
        $items = [];
        foreach ($paths as $i => $url) $items[] = ['id' => 'legacy-hero-' . ($i + 1), 'image_url' => $url];
    } elseif ($page === 'popup') {
        $items = $legacy;
    } else {
        $ranges = ['news' => [1, 10], 'prayer' => [11, 13], 'mercy' => [14, 29]];
        if (!isset($ranges[$page])) return [];
        $items = [];
        for ($i = $ranges[$page][0]; $i <= $ranges[$page][1]; $i++) {
            $items[] = ['image_url' => $content['img' . $i] ?? ''];
        }
    }
    return array_values(array_filter($items, function ($item) {
        if (!is_array($item) || !is_string($item['image_url'] ?? null)) return false;
        $url = $item['image_url'];
        if ($url === '' || preg_match('/[\x00-\x1f\x7f\\\\]/', $url)) return false;
        return preg_match('~^(?:/(?!/)|\./|https?://)~i', $url) === 1;
    }));
}
