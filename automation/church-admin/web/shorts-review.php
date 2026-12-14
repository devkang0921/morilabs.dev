<?php
require __DIR__ . '/admin-auth.php';
require __DIR__ . '/shorts-lib.php';
admin_start();
admin_require();
if (($_SERVER['REQUEST_METHOD'] ?? '') === 'POST') {
    admin_require_csrf();
    $raw = file_get_contents('php://input', false, null, 0, 4097);
    $data = strlen($raw) <= 4096 ? json_decode($raw, true) : null;
    $id = $data['id'] ?? null;
    if (shorts_is_automation_output($id)) admin_fail(403, '자동화 영상은 수동 제작 삭제 대상이 아닙니다.');
    if (($data['action'] ?? null) !== 'delete' || !is_string($id)
        || !preg_match('/\A[A-Za-z0-9][A-Za-z0-9_-]{0,95}\z/D', $id)) {
        admin_fail(400, '잘못된 삭제 요청입니다.');
    }
    if (is_link(SHORTS_ROOT) || !is_dir(SHORTS_ROOT)) admin_fail(503, '저장소를 사용할 수 없습니다.');
    $marker = SHORTS_ROOT . '/.deleted-' . $id;
    $stat = @lstat($marker);
    if ($stat !== false) {
        if (($stat['mode'] & 0170000) !== 0100000 || $stat['nlink'] !== 1
            || ($stat['mode'] & 0777) !== 0600 || file_get_contents($marker) !== "deleted\n") {
            admin_fail(409, '삭제 기록을 확인할 수 없습니다.');
        }
    } else {
        $temp = tempnam(SHORTS_ROOT, '.delete-tmp-');
        if ($temp === false) admin_fail(503, '삭제 기록을 저장할 수 없습니다.');
        chmod($temp, 0600);
        $written = file_put_contents($temp, "deleted\n") === 8;
        // link publishes atomically without replacing an existing marker.
        $published = $written && @link($temp, $marker);
        unlink($temp);
        if (!$published) admin_fail(409, '삭제 요청을 다시 시도해 주세요.');
    }
    $dir = SHORTS_ROOT . '/' . $id;
    if (is_link($dir)) admin_fail(409, '잘못된 영상 경로입니다.');
    foreach (['preview.mp4', 'final.mp4'] as $name) {
        $path = $dir . '/' . $name;
        $stat = @lstat($path);
        if ($stat === false) continue;
        if (($stat['mode'] & 0170000) !== 0100000 || $stat['nlink'] !== 1) {
            admin_fail(409, '잘못된 영상 파일입니다.');
        }
        if (!unlink($path)) admin_fail(503, '파일 삭제를 다시 시도해 주세요.');
    }
    header('Content-Type: application/json; charset=utf-8');
    echo json_encode(['deleted' => true, 'cleanupPending' => true]);
    exit;
}
if (!in_array($_SERVER['REQUEST_METHOD'] ?? '', ['GET', 'HEAD'], true)) {
    header('Allow: GET, HEAD');
    admin_fail(405, '허용되지 않는 요청입니다.');
}
session_write_close(); // Seeking/download must not lock out other admin requests.
$action = $_GET['action'] ?? 'list';
if ($action === 'list') {
    $items = [];
    $includeAutomation = admin_has_automation_role();
    foreach (@scandir(SHORTS_ROOT) ?: [] as $id) {
        $automated = shorts_is_automation_output($id);
        if ($automated && !$includeAutomation) continue;
        $item = shorts_bundle(SHORTS_ROOT, $id);
        if ($item === null) continue;
        $item['automated'] = $automated;
        $items[] = $item;
    }
    usort($items, fn($a, $b) => shorts_timestamp($b['completedAt']) <=> shorts_timestamp($a['completedAt']));
    // Keep the manual and automatic display windows independent, without deleting media.
    $remaining = ['manual' => 20, 'automatic' => 50];
    $items = array_values(array_filter($items, static function ($item) use (&$remaining) {
        $group = $item['automated'] ? 'automatic' : 'manual';
        return $remaining[$group]-- > 0;
    }));
    header('Content-Type: application/json; charset=utf-8');
    if ($_SERVER['REQUEST_METHOD'] !== 'HEAD') echo json_encode(['items' => $items], JSON_UNESCAPED_UNICODE);
    exit;
}
if ($action !== 'video') admin_fail(400, '잘못된 요청입니다.');
$id = $_GET['id'] ?? null;
if (shorts_is_automation_output($id)) admin_require_automation();
$item = shorts_bundle(SHORTS_ROOT, $id);
if ($item === null) admin_fail(404, '영상이 없거나 보관 기간이 지났습니다.');
$file = @fopen(SHORTS_ROOT . '/' . $id . '/preview.mp4', 'rb');
if (!$file) admin_fail(404, '영상이 없습니다.');
$stat = fstat($file);
$size = $stat['size'];
$range = shorts_range($_SERVER['HTTP_RANGE'] ?? null, $size);
if ($range === false) {
    fclose($file);
    header('Content-Range: bytes */' . $size);
    admin_fail(416, '요청 범위를 읽을 수 없습니다.');
}
[$start, $end] = $range ?? [0, $size - 1];
if (isset($_SERVER['HTTP_RANGE'])) {
    http_response_code(206);
    header("Content-Range: bytes $start-$end/$size");
}
header('Content-Type: video/mp4');
header('Accept-Ranges: bytes');
header('Content-Length: ' . ($end - $start + 1));
header('Content-Disposition: ' . (($_GET['download'] ?? '') === '1' ? 'attachment' : 'inline')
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
