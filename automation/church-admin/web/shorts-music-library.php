<?php
require_once __DIR__ . '/admin-auth.php';
require_once __DIR__ . '/shorts-lib.php';
require_once __DIR__ . '/shorts-queue-lib.php';
require_once __DIR__ . '/shorts-music-maintenance-lib.php';
admin_start();
admin_require();
$method = $_SERVER['REQUEST_METHOD'] ?? 'GET';
if (!in_array($method, ['GET','POST'], true)) {
    header('Allow: GET, POST'); admin_fail(405, '허용되지 않는 요청입니다.');
}
if ($method === 'POST') admin_require_csrf();
session_write_close();
header('Content-Type: application/json; charset=utf-8');
header('Cache-Control: no-store');
$root = SHORTS_QUEUE_ROOT;
if (!is_dir($root) || is_link($root)) admin_fail(503, '음악 보관함이 준비되지 않았습니다.');
$capabilities = shorts_json($root . '/capabilities.json', 1048576) ?? [];
try {
    if ($method === 'GET') {
        $result = shorts_music_maintenance_state($root, $capabilities);
    } else {
        if (!is_string($_POST['action'] ?? null)
            || array_diff(array_keys($_POST), ['action','csrf','revision','musicId'])
            || (in_array($_POST['action'], ['collect','generate'], true) && array_key_exists('musicId', $_POST)))
            admin_fail(422, '음악 요청에 지원하지 않는 항목이 있습니다.');
        $result = shorts_music_maintenance_request($root, $capabilities, $_POST['action'] ?? '',
            $_POST['revision'] ?? null, $_POST['musicId'] ?? null, [$root, SHORTS_ROOT]);
        http_response_code(202);
    }
    echo json_encode($result, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES);
} catch (Throwable $error) {
    $status = in_array($error->getCode(), [404,409,422,503], true) ? $error->getCode() : 503;
    admin_fail($status, in_array($error->getCode(), [404,409,422,503], true)
        ? $error->getMessage() : '음악 작업을 처리하지 못했습니다. 기존 음악은 유지됩니다.');
}
