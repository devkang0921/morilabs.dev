<?php
require __DIR__ . '/admin-auth.php';
require __DIR__ . '/shorts-lib.php';
require __DIR__ . '/shorts-queue-lib.php';
require __DIR__ . '/shorts-automation-lib.php';
admin_start();
admin_require_automation();
header('Content-Type: application/json; charset=utf-8');
$method = $_SERVER['REQUEST_METHOD'] ?? 'GET';
if (!in_array($method, ['GET','POST'], true)) {
    header('Allow: GET, POST');
    admin_fail(405, '허용되지 않는 요청입니다.');
}
if ($method === 'POST') admin_require_csrf();
$root = SHORTS_AUTOMATION_ROOT;
$storage = is_dir($root) && !is_link($root);
$capabilities = shorts_automation_read(SHORTS_QUEUE_ROOT . '/capabilities.json') ?? [];
$music = shorts_music_catalog($capabilities['music'] ?? []);
$rawConfig = $storage ? shorts_automation_read($root . '/config.json', 16384) : null;
$config = shorts_automation_config($rawConfig, $music);
$state = shorts_automation_state($storage ? shorts_automation_read($root . '/state.json', 32768) : null);
if (!$storage) {
    $state['readiness']['storage'] = false;
    $state['readiness']['ready'] = false;
}
if ($method === 'POST') {
    $raw = $_POST['config'] ?? null;
    $input = is_string($raw) && strlen($raw) <= 16384 ? json_decode($raw, true) : null;
    $config = shorts_automation_config($input, $music);
    if ($config === null) admin_fail(422, '자동화 설정 값이나 음악 사용 범위를 확인해 주세요.');
    if (!$storage || is_link($root . '/.lock')) admin_fail(503, '자동화 저장소가 준비되지 않았습니다.');
    umask(0077);
    $lock = @fopen($root . '/.lock', 'c');
    if (!$lock || !flock($lock, LOCK_EX | LOCK_NB)) admin_fail(503, '자동화 설정이 사용 중입니다. 잠시 후 다시 시도해 주세요.');
    try {
        // Music maintenance holds this same config lock through withdrawal.
        $capabilities = shorts_automation_read(SHORTS_QUEUE_ROOT . '/capabilities.json') ?? [];
        $music = shorts_music_catalog($capabilities['music'] ?? []);
        $config = shorts_automation_config($input, $music);
        if ($config === null) admin_fail(422, '음악 목록이 변경되었습니다. 다시 선택해 주세요.');
        $state = shorts_automation_state(shorts_automation_read($root . '/state.json', 32768));
        if ($config['enabled'] && !$state['readiness']['ready']) {
            admin_fail(409, 'OAuth·Telegram·제작 엔진과 최근 워커 상태가 모두 준비되어야 켤 수 있습니다.');
        }
        shorts_automation_save($root, $config);
    } catch (Throwable $error) {
        admin_fail(503, '자동화 설정을 저장하지 못했습니다.');
    } finally {
        flock($lock, LOCK_UN); fclose($lock);
    }
    $rawConfig = $config;
}
echo json_encode(['config'=>$config ?? shorts_automation_defaults(),
    'storedEnabled'=>is_bool($rawConfig['enabled'] ?? null) ? $rawConfig['enabled'] : (is_file($root . '/config.json') ? null : false),
    'configValid'=>$rawConfig === null ? !is_file($root . '/config.json') : $config !== null,
    'state'=>$state, 'history'=>$storage ? shorts_automation_history(shorts_automation_read($root . '/history.json')) : [],
    'music'=>array_map(fn($track) => ['id'=>$track['id'], 'label'=>$track['label']], $music),
    'backgrounds'=>SHORTS_BACKGROUNDS], JSON_UNESCAPED_UNICODE);
