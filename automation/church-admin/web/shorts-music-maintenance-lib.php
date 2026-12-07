<?php
// Preflight only: a backend must repeat a complete reference scan under this same lock.
// Physical deletion remains unavailable until all publishers share the lock protocol.
function shorts_music_reference_state(array $roots, string $musicId): string {
    $stack = $roots; $visited = 0;
    while ($stack) {
        $path = array_pop($stack);
        if (++$visited > 30000 || is_link($path) || !is_dir($path)) return 'unknown';
        $entries = @scandir($path);
        if ($entries === false) return 'unknown';
        foreach ($entries as $name) {
            if ($name === '.' || $name === '..' || $name === 'music-maintenance') continue;
            $file = $path . '/' . $name;
            if (is_link($file)) return 'unknown';
            if (is_dir($file)) { $stack[] = $file; continue; }
            if (!str_ends_with($name, '.json')) continue;
            if (++$visited > 30000) return 'unknown';
            $data = shorts_json($file, 1048576);
            if ($data === null) return 'unknown';
            $values = [$data];
            while ($values) {
                $value = array_pop($values);
                foreach ($value as $key => $item) {
                    if ($key === 'musicId' && $item === $musicId) return 'used';
                    if (is_array($item)) $values[] = $item;
                }
            }
        }
    }
    return 'unused';
}
function shorts_music_maintenance_state(string $root, array $capabilities): array {
    $base = $root . '/music-maintenance';
    $active = !is_link($base) ? shorts_json($base . '/active.json', 4096) : null;
    $status = null;
    if (is_array($active) && shorts_queue_id($active['revision'] ?? null)
        && in_array($active['action'] ?? null, ['collect','delete','generate'], true)) {
        $path = $base . '/' . $active['revision'];
        $stored = !is_link($path) ? shorts_json($path . '/status.json', 4096) : null;
        $phase = $stored['status'] ?? 'queued';
        if (!in_array($phase, ['queued','processing','completed','failed'], true)) $phase = 'failed';
        $status = ['revision'=>$active['revision'],'action'=>$active['action'],'status'=>$phase];
        if ($phase === 'failed') $status['error'] = is_string($stored['error'] ?? null)
            && strlen($stored['error']) <= 1200 ? mb_substr_safe($stored['error'], 300)
            : '음악 작업을 완료하지 못했습니다. 기존 음악과 선택은 유지됩니다.';
    }
    return ['configured'=>($capabilities['musicMaintenanceConfigured'] ?? false) === true,
        'generationConfigured'=>($capabilities['musicGenerationConfigured'] ?? false) === true,
        // Deliberate hard gate, not a toggle: parent enables only after every writer shares the deletion lock.
        'deletionConfigured'=>($capabilities['musicDeleteConfigured'] ?? false) === true, 'operation'=>$status,
        'items'=>shorts_music_eligible_catalog($root, shorts_music_catalog($capabilities['music'] ?? []))];
}
function shorts_music_maintenance_request(string $root, array $capabilities, string $action, $revision, $musicId = null, array $referenceRoots = []): array {
    if (!in_array($action, ['collect','delete','generate'], true) || !shorts_queue_id($revision)
        || ($action === 'generate' && $musicId !== null))
        throw new RuntimeException('음악 요청이 유효하지 않습니다.', 422);
    if ($action === 'generate' && ($capabilities['musicGenerationConfigured'] ?? false) !== true)
        throw new RuntimeException('AI 음악 생성은 서버 준비 후 사용할 수 있습니다.', 503);
    $catalog = shorts_music_catalog($capabilities['music'] ?? []);
    if ($action === 'delete' && (!is_string($musicId) || $musicId === 'none' || !in_array($musicId, array_column($catalog, 'id'), true)))
        throw new RuntimeException('삭제할 음악이 없습니다.', 404);
    if ($action === 'collect' && ($capabilities['musicMaintenanceConfigured'] ?? false) !== true)
        throw new RuntimeException('음악 추가 다운로드 기능은 서버 준비 후 사용할 수 있습니다.', 503);
    $base = $root . '/music-maintenance';
    if (is_link($base) || is_link($base . '/.lock')) throw new RuntimeException('음악 보관함을 확인할 수 없습니다.', 409);
    if (!is_dir($base) && !mkdir($base, 0700)) throw new RuntimeException('음악 보관함을 확인할 수 없습니다.', 503);
    $lock = fopen($base . '/.lock', 'c+');
    if (!$lock || !flock($lock, LOCK_EX)) throw new RuntimeException('다른 음악 작업이 진행 중입니다.', 409);
    try {
        if ($action === 'delete') {
            $state = $referenceRoots ? shorts_music_reference_state($referenceRoots, $musicId) : 'unknown';
            if ($state === 'used') throw new RuntimeException('이 음악은 프로젝트·분석 이력 또는 영상에서 사용 중이므로 삭제할 수 없습니다.', 409);
            if ($state === 'unknown') throw new RuntimeException('모든 프로젝트와 영상의 사용 여부를 확인할 수 없어 안전하게 삭제를 차단했습니다.', 409);
            if (($capabilities['musicDeleteConfigured'] ?? false) !== true)
                throw new RuntimeException('안전한 음악 삭제 기능은 서버의 전체 저장 경로 잠금 확인 후 사용할 수 있습니다.', 503);
        }
        $state = shorts_music_maintenance_state($root, $capabilities);
        $active = $state['operation'];
        if ($active && ($active['revision'] === $revision || in_array($active['status'], ['queued','processing'], true))) return $state;
        $dir = $base . '/' . $revision;
        if (file_exists($dir) || is_link($dir)) throw new RuntimeException('이미 처리한 음악 요청입니다. 목록을 새로고침해 주세요.', 409);
        if (!mkdir($dir, 0700)) throw new RuntimeException('음악 요청을 저장하지 못했습니다.', 503);
        $request = ['revision'=>$revision,'action'=>$action];
        if ($action === 'collect') $request['limit'] = 3;
        elseif ($action === 'generate') $request['limit'] = 1;
        else $request['musicId'] = $musicId;
        shorts_atomic($dir . '/request.json', $request);
        shorts_atomic($base . '/active.json', $request);
        return shorts_music_maintenance_state($root, $capabilities);
    } finally {
        flock($lock, LOCK_UN); fclose($lock);
    }
}
