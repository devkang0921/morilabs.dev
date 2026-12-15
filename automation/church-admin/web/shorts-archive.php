<?php
// A separate, rotatable share link. Individual video links do not grant archive access.
require __DIR__ . '/shorts-lib.php';
header('Cache-Control: private, no-store');
header('Referrer-Policy: no-referrer');
header('X-Robots-Tag: noindex, nofollow, noarchive');
header('X-Content-Type-Options: nosniff');
header("Content-Security-Policy: default-src 'none'; media-src 'self'; style-src 'unsafe-inline'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'");
$root = dirname(SHORTS_ROOT) . '/shorts-automation';
$adminList = $_SERVER['REQUEST_METHOD'] === 'POST';
if ($adminList) {
    require __DIR__ . '/admin-auth.php';
    admin_start();
    admin_require_automation();
    admin_require_csrf();
    session_write_close();
    header('Referrer-Policy: no-referrer');
}
$keyFile = $root . '/archive.key';
$key = !is_link($root) && !is_link($keyFile) && is_file($keyFile)
    ? trim((string)@file_get_contents($keyFile, false, null, 0, 64)) : '';
if (!preg_match('/\A[a-f0-9]{48}\z/', $key) || (!$adminList && (
    !in_array($_SERVER['REQUEST_METHOD'], ['GET', 'HEAD'], true)
    || !is_string($_GET['key'] ?? null) || !hash_equals($key, $_GET['key'])))) {
    http_response_code(404);
    exit;
}
$ids = shorts_review_json($root . '/telegram-archive.json');
$items = [];
foreach ($ids as $id) {
    if (!is_string($id) || !preg_match('/\Aa070feed[a-f0-9]{24}\z/', $id) || isset($items[$id])) continue;
    $dir = SHORTS_ROOT . '/' . $id;
    $marker = $dir . '/public-video.json';
    if (is_link($dir) || is_link($marker) || !is_file($marker) || filesize($marker) > 512) continue;
    $record = shorts_review_json($marker);
    $token = $record['token'] ?? null;
    if (!is_string($token) || !preg_match('/\A[a-f0-9]{48}\z/', $token)
        || !is_string($record['sha256'] ?? null) || !preg_match('/\A[a-f0-9]{64}\z/', $record['sha256'])) continue;
    $meta = shorts_bundle(SHORTS_ROOT, $id);
    if (!$meta) continue;
    $size = filesize($dir . '/preview.mp4');
    if (!$size || $size >= 49000000) continue;
    $date = (new DateTimeImmutable($meta['completedAt']))->setTimezone(new DateTimeZone('Asia/Seoul'));
    $items[$id] = [
        'title' => trim($meta['title']) ?: '말씀 쇼츠',
        'completed' => $date->getTimestamp(),
        'date' => $date->format('Y.m.d'),
        'size' => number_format($size / 1000000, 1),
        'url' => "shorts-public.php?id=$id&key=$token",
    ];
}
uasort($items, static fn($a, $b) => $b['completed'] <=> $a['completed']);
if ($adminList) {
    header('Content-Type: application/json; charset=UTF-8');
    echo json_encode(['link' => "/DKEngine/shorts-archive.php?key=$key", 'items' => array_values($items)],
        JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE | JSON_INVALID_UTF8_SUBSTITUTE);
    exit;
}
foreach ($items as $id => $row) {
    foreach (['title', 'url'] as $field) {
        $items[$id][$field] = htmlspecialchars($row[$field], ENT_QUOTES | ENT_SUBSTITUTE, 'UTF-8');
    }
}
header('Content-Type: text/html; charset=UTF-8');
if ($_SERVER['REQUEST_METHOD'] === 'HEAD') exit;
$latest = reset($items);
?>
<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>말씀 쇼츠 보관함 · 라이트하우스 순천 더교회</title>
<style>
* {box-sizing:border-box}
body {margin:0;background:#f5f7f8;color:#172d36;font:16px/1.5 system-ui,sans-serif;letter-spacing:-.035em;word-break:keep-all;overflow-wrap:anywhere}
main {max-width:800px;margin:auto;padding:32px 20px 64px}
header,h2,.download,article,nav {display:flex;align-items:center;gap:10px}
header {font-size:15px;font-weight:700;color:#276860}
h1 {font-size:clamp(27px,5vw,36px);letter-spacing:-.06em;margin:6px 0 22px}
section {display:grid;grid-template-columns:240px 1fr;gap:34px;align-items:center;background:#122e37;color:white;padding:24px;border-radius:24px;box-shadow:0 12px 30px #14394414}
video {display:block;width:100%;aspect-ratio:9/16;background:#000;border-radius:14px}
small {color:#8ce5ce;font-weight:700;letter-spacing:.04em}
strong {display:block;font-size:26px;line-height:1.35;margin:12px 0}
time,span {font-size:14px;color:#556773;font-variant-numeric:tabular-nums}
section time,section span {color:#c0d1d6}
a {text-decoration:none;color:#156559;font-weight:700;padding:10px 12px;border-radius:10px;background:#e6f5f1;white-space:nowrap}
a:hover {filter:brightness(.95)}
.download {justify-content:center;background:#94ecd4;color:#0b3833;margin-top:26px;min-height:52px}
h2 {margin:36px 0 14px;font-size:20px}
h2 span {margin-left:auto;font-weight:500}
article {justify-content:space-between;padding:18px;background:white;border:1px solid #e0e7ea;border-radius:14px;margin-bottom:10px}
article b {display:block;margin-bottom:4px;font-size:17px}
nav {font-size:14px;gap:6px}
@media(max-width:600px){main{padding:20px 16px 40px}section{grid-template-columns:1fr;padding:16px;gap:16px}video{width:min(100%,31svh);margin:auto}strong{font-size:21px;margin:5px 0}.download{margin-top:15px}article{align-items:stretch;flex-direction:column}nav a{flex:1;text-align:center}}
</style>
</head>
<body><main>
<header><svg width="24" height="24" viewBox="0 0 24 24" aria-hidden="true"><rect width="24" height="24" rx="7" fill="currentColor"/><path d="M9 6.5v11l9-5.5z" fill="white"/></svg>라이트하우스 순천 더교회</header>
<h1>말씀 쇼츠 보관함</h1>
<?php if (!$latest): ?>
<p>아직 공유된 영상이 없습니다.</p>
<?php else: ?>
<section>
<video playsinline controls preload="metadata" aria-label="최신 말씀 쇼츠" src="<?= $latest['url'] ?>&amp;stream=1#t=0.5"></video>
<div><small>최신 영상</small><strong><?= $latest['title'] ?></strong>
<time><?= $latest['date'] ?></time> <span>· MP4 · <?= $latest['size'] ?> MB</span>
<a class="download" href="<?= $latest['url'] ?>&amp;download=1" download><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4"/></svg>최신 영상 다운로드</a></div>
</section>
<?php if (count($items)>1): ?>
<h2>지난 영상 <span><?= count($items)-1 ?>편 · 최신순</span></h2>
<?php foreach (array_slice($items, 1) as $item): ?>
<article><div><b><?= $item['title'] ?></b><time><?= $item['date'] ?></time> <span>· <?= $item['size'] ?> MB</span></div>
<nav><a href="<?= $item['url'] ?>">영상 보기</a><a href="<?= $item['url'] ?>&amp;download=1" download>다운로드</a></nav></article>
<?php endforeach; endif; endif; ?>
</main></body></html>
