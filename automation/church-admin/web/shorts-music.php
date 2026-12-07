<?php
require_once __DIR__ . '/admin-auth.php';
require_once __DIR__ . '/shorts-lib.php';
require_once __DIR__ . '/shorts-queue-lib.php';
admin_start();
admin_require();
session_write_close();
$method = $_SERVER['REQUEST_METHOD'] ?? 'GET';
if (!in_array($method, ['GET', 'HEAD'], true)) {
    header('Allow: GET, HEAD');
    admin_fail(405, '허용되지 않는 요청입니다.');
}
$asset = shorts_music_asset($_GET['id'] ?? null);
if ($asset === null) admin_fail(404, '배경음악이 없습니다.');
$file = @fopen($asset['path'], 'rb');
if ($file === false) admin_fail(404, '배경음악이 없습니다.');
$stat = fstat($file);
clearstatcache(true, $asset['path']);
$pathStat = @lstat($asset['path']);
if (!$stat || !$pathStat || ($stat['mode'] & 0170000) !== 0100000
    || ($pathStat['mode'] & 0170000) !== 0100000
    || $stat['ino'] !== $pathStat['ino'] || $stat['dev'] !== $pathStat['dev'] || $stat['size'] < 1) {
    fclose($file);
    admin_fail(404, '배경음악이 없습니다.');
}
$size = $stat['size'];
$range = shorts_range($_SERVER['HTTP_RANGE'] ?? null, $size);
if ($range === false) {
    fclose($file);
    header('Content-Range: bytes */' . $size);
    admin_fail(416, '요청 범위를 읽을 수 없습니다.');
}
[$start, $end] = $range ?? [0, $size - 1];
if ($range !== null) {
    http_response_code(206);
    header("Content-Range: bytes $start-$end/$size");
}
$types = ['mp3'=>'audio/mpeg', 'ogg'=>'audio/ogg', 'wav'=>'audio/wav'];
header('Content-Type: ' . $types[$asset['extension']]);
header('Accept-Ranges: bytes');
header('Content-Length: ' . ($end - $start + 1));
header('Content-Disposition: inline; filename="music.' . $asset['extension'] . '"');
header('X-Accel-Buffering: no');
if ($method === 'HEAD') { fclose($file); exit; }
while (ob_get_level()) ob_end_clean();
if (fseek($file, $start) !== 0) { fclose($file); exit; }
$remaining = $end - $start + 1;
while ($remaining > 0 && !feof($file) && !connection_aborted()) {
    $chunk = fread($file, min(1048576, $remaining));
    if ($chunk === false || $chunk === '') break;
    echo $chunk;
    $remaining -= strlen($chunk);
    flush();
}
fclose($file);
