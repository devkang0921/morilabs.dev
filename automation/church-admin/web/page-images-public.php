<?php
/** Public read-only projection; explicit empty page arrays suppress legacy slots. */
function church_page_image_items($content, string $page, array $legacy = []): array
{
    if (is_string($content)) $content = json_decode($content, true);
    if (!is_array($content)) $content = [];
    $document = $content['page_images'] ?? null;
    if (is_array($document) && ($document['version'] ?? null) === 1
        && is_array($document['pages'] ?? null)
        && array_key_exists($page, $document['pages'])) {
        $items = $document['pages'][$page];
        if (!is_array($items)) return [];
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
