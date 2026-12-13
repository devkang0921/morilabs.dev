<?php
// Capability for one explicitly shared automatic final only. Never start an admin session.
require __DIR__ . '/shorts-lib.php';
header('Cache-Control: private, no-store');
header('X-Robots-Tag: noindex, nofollow, noarchive');
header('Referrer-Policy: no-referrer');
header('X-Content-Type-Options: nosniff');
function unavailable(): never { http_response_code(404); exit; }
$id = $_GET['id'] ?? null;
$key = $_GET['key'] ?? null;
if (!in_array($_SERVER['REQUEST_METHOD'], ['GET','HEAD'], true)
    || !is_string($id) || !preg_match('/\Aa070feed[a-f0-9]{24}\z/', $id)
    || !is_string($key) || !preg_match('/\A[a-f0-9]{48}\z/', $key)) unavailable();
$dir = SHORTS_ROOT . '/' . $id;
$marker = $dir . '/public-video.json';
foreach ([SHORTS_ROOT, $dir] as $path) if (is_link($path) || !is_dir($path)) unavailable();
if (is_link($marker) || !is_file($marker) || filesize($marker) > 512) unavailable();
$record = json_decode((string)@file_get_contents($marker), true);
if (!is_string($record['token'] ?? null) || !hash_equals($record['token'], $key)
    || !is_string($record['sha256'] ?? null) || !shorts_bundle(SHORTS_ROOT, $id)) unavailable();
$file = @fopen($dir . '/preview.mp4', 'rb');
if (!$file) unavailable();
$stat = fstat($file);
$size = $stat['size'];
if ($stat['nlink'] !== 1 || ($stat['mode'] & 0170000) !== 0100000 || $size >= 49000000) unavailable();
$hash = hash_init('sha256');
if (hash_update_stream($hash, $file) !== $size || !hash_equals($record['sha256'],hash_final($hash))) unavailable();
$download = ($_GET['download'] ?? '') === '1';
if (!$download && ($_GET['stream'] ?? '') !== '1') {
    fclose($file);
    header('Content-Type: text/html; charset=UTF-8');
    header("Content-Security-Policy: default-src 'none'; media-src 'self'; style-src 'unsafe-inline'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'");
    if ($_SERVER['REQUEST_METHOD'] === 'HEAD') exit;
    $query = htmlspecialchars(http_build_query(['id'=>$id, 'key'=>$key]), ENT_QUOTES, 'UTF-8');
    ?>
<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>말씀 쇼츠 · 순천 더교회</title>
<style>
* { box-sizing:border-box }
body {
    margin:0; min-height:100vh; min-height:100svh; display:grid; place-items:center;
    padding:20px 16px; background:radial-gradient(ellipse at top,#233c46,#0b131b 75%);
    color:#f5fbfb; font-family:system-ui,sans-serif;
}
main { width:min(100%,420px); text-align:center }
h1 { margin:0 0 16px; font-size:18px; font-weight:600; letter-spacing:-.03em }
video {
    display:block; width:100%; max-height:calc(100vh - 170px); max-height:max(240px,100svh - 170px);
    aspect-ratio:9/16; object-fit:contain; background:#000; border-radius:18px;
    box-shadow:0 14px 42px #0005;
}
a {
    display:flex; align-items:center; justify-content:center; gap:8px; min-height:52px;
    margin-top:16px; border-radius:14px; color:#082c2b; background:#95ead5;
    font-weight:700; text-decoration:none;
}
a:hover { background:#bcf5e7 }
a:focus-visible { outline:3px solid white; outline-offset:4px }
</style>
</head>
<body>
<main>
    <h1>순천 더교회 · 말씀 쇼츠</h1>
    <video controls playsinline preload="metadata" src="?<?= $query ?>&amp;stream=1" aria-label="말씀 쇼츠"></video>
    <a href="?<?= $query ?>&amp;download=1" download>
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <path d="M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4"/>
        </svg>
        영상 다운로드
    </a>
</main>
</body>
</html>
<?php
    exit;
}
$range = shorts_range($_SERVER['HTTP_RANGE'] ?? null, $size);
if ($range === false) {
    http_response_code(416);
    header('Content-Range: bytes */' . $size);
    exit;
}
[$start, $end] = $range ?? [0, $size - 1];
if (isset($_SERVER['HTTP_RANGE'])) {
    http_response_code(206);
    header("Content-Range: bytes $start-$end/$size");
}
header('Content-Type: video/mp4');
header('Accept-Ranges: bytes');
header('Content-Length: ' . ($end - $start + 1));
header('Content-Disposition: ' . ($download ? 'attachment' : 'inline')
    . '; filename="' . $id . '.mp4"');
header('X-Accel-Buffering: no');
if ($_SERVER['REQUEST_METHOD'] === 'HEAD') { fclose($file); exit; }
while (ob_get_level()) ob_end_clean();
fseek($file, $start);
$remaining = $end - $start + 1;
while ($remaining > 0 && !feof($file) && !connection_aborted()) {
    $chunk = fread($file, min(1048576, $remaining));
    if ($chunk === false || $chunk === '') break;
    echo $chunk;
    $remaining -= strlen($chunk);
    flush();
}
fclose($file);
