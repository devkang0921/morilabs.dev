<?php
require __DIR__ . '/admin-auth.php';
require __DIR__ . '/shorts-latest-lib.php';
admin_start();
admin_require();
header('Content-Type: application/json; charset=utf-8');
header('Cache-Control: no-store');
if (($_SERVER['REQUEST_METHOD'] ?? '') !== 'GET') admin_fail(405, '허용되지 않는 요청입니다.');
if ($_GET) admin_fail(400, '채널 또는 URL을 지정할 수 없습니다.');
// Release the session lock before the bounded remote request.
session_write_close();
$xml = shorts_fetch_latest_feed();
$video = $xml === null ? null : shorts_latest_video($xml);
if ($video === null) admin_fail(503, '최신 영상을 불러오지 못했습니다. 링크와 제목을 직접 입력해 주세요.');
// Do not reacquire a session after logout or hold a session lock during network work.
echo json_encode($video, JSON_UNESCAPED_UNICODE);
