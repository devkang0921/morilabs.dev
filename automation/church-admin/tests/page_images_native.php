<?php
// Executed entirely in memory by verify_admin.py, including SSH mode.
eval(substr($sources['admin-page-images.php'], 5));
$row = ['content' => json_encode(['img1' => '/assets/images/upload/a.jpg', 'img11' => '/assets/images/upload/b.jpg',
    'img14' => '/assets/images/upload/c.jpg', 'unrelated' => ['preserve' => true]]), 'notice' => 'Y',
    'notice_content' => json_encode(['popup_1' => ['image_url' => '/assets/images/upload/p.jpg', 'use' => 'Y',
    'start_date' => '', 'end_date' => '', 'custom' => 7], 'other' => ['keep' => true]])];
$doc = page_images_document($row);
check(count($doc['pages']['news']) === 1 && count($doc['pages']['prayer']) === 1 && count($doc['pages']['mercy']) === 1, 'page images: migrate exact legacy ranges');
$request = $doc + ['notice' => 'Y', 'deleted' => ['news' => [], 'prayer' => [], 'mercy' => [], 'popup' => []]];
$next = page_images_merge($row, $request, []);
$content = json_decode($next['content'], true);
$notice = json_decode($next['notice_content'], true);
check($content['unrelated']['preserve'] && $notice['other']['keep'] && $notice['popup_1']['custom'] === 7, 'page images: preserve unrelated fields');
check($content['img1'] === '/assets/images/upload/a.jpg', 'page images: preserve old paths');
$bad = static function ($request, $uploads = []) use ($row) {
    try { page_images_merge($row, $request, $uploads); return false; } catch (RuntimeException $error) { return true; }
};
$r = $request; unset($r['pages']['prayer']); check($bad($r), 'page images: reject missing page');
$r = $request; $r['pages']['news'] = []; check($bad($r), 'page images: reject silent record loss');
$r = $request; $r['revision'] = 'stale'; check($bad($r), 'page images: reject stale edits');
$r = $request; $r['pages']['news'][] = $r['pages']['news'][0]; check($bad($r), 'page images: duplicate ids rejected');
$r = $request; $r['pages']['news'][0]['upload'] = true; check($bad($r), 'page images: missing replacement upload rejected');
$r = $request; $r['pages']['popup'][0]['start_date'] = '2026-02-30'; check($bad($r), 'page images: invalid date rejected');
$r = $request; $r['pages']['popup'][0]['start_date'] = '2026-04-01'; $r['pages']['popup'][0]['end_date'] = '2026-01-01'; check($bad($r), 'page images: reversed date rejected');
$r = $request; $r['pages']['news'][0]['image_url'] = 'https://evil.test/payload.svg';
check(json_decode(page_images_merge($row, $r, [])['content'], true)['img1'] === $content['img1'], 'page images: client paths ignored');
$r = $request; $r['pages']['news'] = []; $r['deleted']['news'] = ['legacy-news-1'];
$deleted = page_images_merge($row, $r, []);
check(page_images_document($deleted)['pages']['news'] === [] && json_decode($deleted['content'], true)['img1'] === '', 'page images: explicit deletion clears projection, authoritative empty persists');
$r = $request; $uploads = [];
for ($i = 0; $i < 20; $i++) {
    $r['pages']['news'][] = ['id' => 'new-' . $i, 'upload' => true];
    $uploads['image_new-' . $i] = '/assets/images/upload/test-' . $i . '.jpg';
}
$many = page_images_merge($row, $r, $uploads);
check(count(page_images_document($many)['pages']['news']) === 21, 'page images: beyond old fixed slot count');
$r = $request; $r['pages']['news'][0]['upload'] = true;
$replace = page_images_merge($row, $r, ['image_legacy-news-1' => '/assets/images/upload/replaced.jpg']);
check(page_images_document($replace)['pages']['news'][0]['id'] === 'legacy-news-1'
    && json_decode($replace['content'], true)['img1'] === '/assets/images/upload/replaced.jpg', 'page images: replace preserves stable id');
foreach (['{broken', 'null', '"text"'] as $invalid) {
    try { page_images_document(['content' => $invalid]); check(false, 'page images: corrupt storage rejected'); }
    catch (RuntimeException $error) { check(true, 'page images: corrupt storage rejected'); }
}
check(page_images_document(['content' => '{}', 'notice_content' => '{}'])['pages']['popup'] === [], 'page images: empty storage supported');
