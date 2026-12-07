<?php
require __DIR__ . '/admin-auth.php';
admin_start();
admin_require();
if (!in_array($_SERVER['REQUEST_METHOD'] ?? '', ['GET', 'HEAD'], true)) {
    header('Allow: GET, HEAD');
    admin_fail(405, '허용되지 않는 요청입니다.');
}
session_write_close();
$fonts = [
    'nanum-gothic' => 'NanumGothic.ttf',
    'nanum-myeongjo' => 'NanumMyeongjo.ttf',
    'nanum-square-round' => 'NanumSquareRoundR.ttf',
    'nanum-barun-gothic' => 'NanumBarunGothic.ttf',
    'nanum-square' => 'NanumSquareR.ttf',
    'nanum-gothic-coding' => 'NanumGothicCoding.ttf',
];
$id = $_GET['id'] ?? null;
if (count($_GET) !== 1 || !is_string($id) || !isset($fonts[$id])) admin_fail(404, '글꼴이 없습니다.');
// Browser copies omit legacy TrueType editor tables rejected by browser OTS.
$path = '/home/xn--9d0b27ilqohhkr7l/sermon-shorts-media/fonts/' . $fonts[$id];
if (is_link($path) || !is_file($path) || realpath($path) !== $path) admin_fail(404, '글꼴이 없습니다.');
$file = @fopen($path, 'rb');
if (!$file) admin_fail(404, '글꼴이 없습니다.');
header('Content-Type: font/ttf');
header('X-Content-Type-Options: nosniff');
header('Cache-Control: private, no-store');
header('Content-Length: ' . fstat($file)['size']);
if ($_SERVER['REQUEST_METHOD'] !== 'HEAD') fpassthru($file);
fclose($file);
