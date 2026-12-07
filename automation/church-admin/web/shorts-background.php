<?php
require __DIR__ . '/admin-auth.php';
require __DIR__ . '/shorts-queue-lib.php';
admin_start();
admin_require();
if (!in_array($_SERVER['REQUEST_METHOD'] ?? '', ['GET', 'HEAD'], true)) {
    header('Allow: GET, HEAD');
    admin_fail(405, '허용되지 않는 요청입니다.');
}
session_write_close();
$id = $_GET['id'] ?? null;
if (!is_string($id) || !in_array($id, SHORTS_BACKGROUNDS, true)) {
    admin_fail(404, '배경이 없습니다.');
}
$root = '/home/xn--9d0b27ilqohhkr7l/sermon-shorts-media/backgrounds';
$path = $root . '/' . $id . '.jpg';
if (is_link($path) || !is_file($path) || realpath($path) !== $path) {
    admin_fail(404, '배경이 없습니다.');
}
$file = @fopen($path, 'rb');
if (!$file) admin_fail(404, '배경이 없습니다.');
header('Content-Type: image/jpeg');
header('X-Content-Type-Options: nosniff');
header('Cache-Control: private, no-store');
header('Content-Length: ' . fstat($file)['size']);
if ($_SERVER['REQUEST_METHOD'] !== 'HEAD') fpassthru($file);
fclose($file);
