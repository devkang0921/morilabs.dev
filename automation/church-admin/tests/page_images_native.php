<?php
// Executed entirely in memory by verify_admin.py, including SSH mode.
eval(substr($sources['page-images-public.php'], 5));
eval(substr($sources['admin-page-images.php'], 5));
$row = ['content' => json_encode(['img1' => '/assets/images/upload/a.jpg', 'img11' => '/assets/images/upload/b.jpg',
    'img14' => '/assets/images/upload/c.jpg', 'unrelated' => ['preserve' => true]]), 'notice' => 'Y',
    'notice_content' => json_encode(['popup_1' => ['image_url' => '/assets/images/upload/p.jpg', 'use' => 'Y',
    'start_date' => '', 'end_date' => '', 'custom' => 7], 'other' => ['keep' => true]])];
$doc = page_images_document($row);
check(count($doc['pages']['news']) === 1 && count($doc['pages']['prayer']) === 1 && count($doc['pages']['mercy']) === 1, 'page images: migrate exact legacy ranges');
$request = $doc + ['deletedGalleryTabs'=>[], 'notice' => 'Y', 'deleted' => ['worship'=>[], 'activity'=>[], 'interior'=>[], 'hero' => [], 'news' => [], 'prayer' => [], 'mercy' => [], 'popup' => []]];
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
$hero = $doc['pages']['hero'];
check(count($hero) === 63 && $hero[0]['image_url'] === './assets/images/custom/main2-2.jpeg?1', 'hero legacy index ordering');
$r = $request;
$r['pages']['hero'] = array_reverse($hero);
$r['pages']['hero'][0]['upload'] = true;
$r['pages']['hero'][] = ['id'=>'new-hero', 'upload'=>true];
$updated = page_images_merge($row, $r, ['image_legacy-hero-63'=>'/assets/images/upload/a.jpg', 'image_new-hero'=>'/assets/images/upload/b.jpg']);
$display = church_page_image_items($updated['content'], 'hero');
check(count($display) === 64 && $display[0]['image_url'] === '/assets/images/upload/a.jpg' && $display[1] === $hero[61] && $display[63]['id'] === 'new-hero', 'hero replace, reorder, add and public read');
check(page_images_document($updated)['pages']['news'] === $doc['pages']['news'], 'hero independent of news');
$r = $request; unset($r['galleryTabs'], $r['deletedGalleryTabs'], $r['pages']['hero'], $r['deleted']['hero']);
check(page_images_document(page_images_merge($row,$r,[]))['pages']['hero'] === $hero, 'older admin preserves hero');
$r = $request; $r['pages']['hero'] = []; check($bad($r), 'hero missing not deleted');
$r['deleted']['hero'] = array_column($hero, 'id');
check(church_page_image_items(page_images_merge($row,$r,[])['content'],'hero') === [], 'hero explicit empty persists');

foreach (CHURCH_GALLERY_TAGS as $group => $tag) {
    $g = $request;
    $g['pages'][$group] = [['id'=>'a','upload'=>true],['id'=>'b','upload'=>true]];
    $one = page_images_merge($row,$g,['image_a'=>'/assets/images/upload/a.jpg','image_b'=>'/assets/images/upload/b.jpg']);
    $g = page_images_document($one) + ['deletedGalleryTabs'=>[], 'notice'=>'Y','deleted'=>$request['deleted']];
    $g['pages'][$group] = [['id'=>'b','upload'=>true],['id'=>'a']];
    $two = page_images_merge($one,$g,['image_b'=>'/assets/images/upload/new.jpg']);
    check(array_column(church_page_image_items($two['content'],$group),'image_url') === ['/assets/images/upload/new.jpg','/assets/images/upload/a.jpg'], 'gallery replace and reorder');
    $g = page_images_document($two) + ['deletedGalleryTabs'=>[], 'notice'=>'Y','deleted'=>$request['deleted']];
    $g['pages'][$group] = [];
    $g['deleted'][$group] = ['a','b'];
    $three = page_images_merge($two,$g,[]);
    check(church_page_image_items($three['content'],$group) === [], 'gallery clear');
    check(page_images_document($three)['pages']['hero'] === $hero,'gallery independent');
}

$sort = page_images_document($two) + ['deletedGalleryTabs'=>[], 'notice'=>'Y', 'deleted'=>$request['deleted']];
$sort['galleryTabs'] = array_reverse($sort['galleryTabs']);
$sorted = page_images_merge($two, $sort, []);
check(church_gallery_tabs($sorted['content']) === $sort['galleryTabs'], 'public gallery respects tab order');
check(page_images_document($sorted)['pages']['interior'] === $sort['pages']['interior'], 'reordering tabs preserves photos');

$sort['galleryTabs'][0]['hidden'] = true;
$hidden = page_images_merge($two, $sort, []);
check(church_gallery_tabs($hidden['content']) === array_slice($sort['galleryTabs'], 1), 'hidden tab omitted in public gallery');
check(church_page_image_items($hidden['content'], 'interior') === [], 'hidden tab photos omitted');
check(page_images_document($hidden)['galleryTabs'] === $sort['galleryTabs'], 'admin retains hidden tab');
check(page_images_document($hidden)['pages']['interior'] === $sort['pages']['interior'], 'hidden photos retained');
$show = page_images_document($hidden) + ['deletedGalleryTabs'=>[], 'notice'=>'Y','deleted'=>$request['deleted']];
$show['galleryTabs'][0]['hidden'] = false;
$visible = page_images_merge($hidden, $show, []);
check(church_gallery_tabs($visible['content']) === church_gallery_tabs($sorted['content']), 'unhide in original order');
check(count(church_page_image_items($visible['content'], 'interior')) === 2, 'unhide restores photos');
$show['galleryTabs'][0]['hidden'] = 'false';
check(church_validate_gallery_tabs($show['galleryTabs']) === null, 'reject nonboolean hidden');

// Move a photo out of a tab, then delete the source tab and its remaining photo in one save.
$newTab = 'g_' . str_repeat('f', 32);
$edit = page_images_document($two);
$edit['galleryTabs'] = [['id'=>$newTab, 'label'=>'새 사진']];
$edit['deletedGalleryTabs'] = array_keys(CHURCH_GALLERY_TAGS);
$edit['deleted'] = $request['deleted'] + [$newTab=>[]];
$edit['deleted']['interior'] = ['b'];
$edit['pages'][$newTab] = [['id'=>'a']];
foreach ($edit['deletedGalleryTabs'] as $key) unset($edit['pages'][$key]);
$edit['notice']='Y';
foreach (['missingPhoto','missingTab','duplicate','doubleDelete'] as $case) {
    $invalid = $edit;
    if ($case === 'missingPhoto') $invalid['deleted']['interior'] = [];
    if ($case === 'missingTab') array_pop($invalid['deletedGalleryTabs']);
    if ($case === 'duplicate') $invalid['galleryTabs'][] = $invalid['galleryTabs'][0];
    if ($case === 'doubleDelete') $invalid['deleted']['interior'][] = 'a';
    $blocked = false;
    try { page_images_merge($two,$invalid,[]); } catch (RuntimeException $e) { $blocked=true; }
    check($blocked, 'gallery reject '.$case);
}
$moved = page_images_merge($two,$edit,[]);
check(church_gallery_tabs($moved['content']) === $edit['galleryTabs'], 'custom gallery persisted');
check(array_column(church_page_image_items($moved['content'],$newTab),'id') === ['a'], 'only moved photo remains');
check(church_page_image_items($moved['content'],'interior') === [], 'removed tab hidden');
$empty = page_images_document($moved);
$empty['galleryTabs']=[];
$empty['deletedGalleryTabs']=[$newTab];
$empty['notice']='Y';
$empty['deleted']=array_fill_keys(array_keys($empty['pages']),[]);
$empty['deleted'][$newTab]=['a'];
unset($empty['pages'][$newTab]);
$cleared = page_images_merge($moved,$empty,[]);
check(church_gallery_tabs($cleared['content'])===[], 'last tab deletion persists');
