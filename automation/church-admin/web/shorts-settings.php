<?php
require __DIR__ . '/admin-auth.php';
require __DIR__ . '/shorts-settings-lib.php';
admin_start();
admin_require();
$path = '/home/xn--9d0b27ilqohhkr7l/admin-auth/shorts-settings.json';
$method = $_SERVER['REQUEST_METHOD'] ?? '';
if ($method === 'POST') {
    admin_require_csrf();
    $text = shorts_ending_text($_POST['endingText'] ?? null);
    if ($text === null) admin_fail(422, '엔딩 멘트는 제어문자 없이 300자 이내로 입력해 주세요.');
    $temp = tempnam(dirname($path), '.settings-');
    if ($temp === false) admin_fail(503, '설정을 저장하지 못했습니다.');
    chmod($temp, 0600);
    $json = json_encode(['endingText' => $text], JSON_UNESCAPED_UNICODE | JSON_THROW_ON_ERROR);
    if (file_put_contents($temp, $json, LOCK_EX) !== strlen($json) || !rename($temp, $path)) {
        @unlink($temp);
        admin_fail(503, '설정을 저장하지 못했습니다.');
    }
} elseif ($method === 'GET') {
    $text = '';
    if (file_exists($path) || is_link($path)) {
        if (is_link($path) || !is_file($path) || filesize($path) > 4096) admin_fail(503, '엔딩 설정 파일이 올바르지 않습니다.');
        $data = json_decode(file_get_contents($path), true);
        $text = shorts_ending_text(is_array($data) ? ($data['endingText'] ?? null) : null);
        if ($text === null) admin_fail(503, '엔딩 설정 파일이 올바르지 않습니다.');
    }
} else {
    header('Allow: GET, POST');
    admin_fail(405, '허용되지 않는 요청입니다.');
}
header('Content-Type: application/json; charset=utf-8');
echo json_encode(['endingText' => $text], JSON_UNESCAPED_UNICODE);
