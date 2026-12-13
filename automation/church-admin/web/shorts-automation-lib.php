<?php
const SHORTS_AUTOMATION_ROOT = '/home/xn--9d0b27ilqohhkr7l/shorts-automation';
function shorts_automation_defaults(): array {
    return ['version'=>1, 'enabled'=>false, 'pollIntervalMinutes'=>10,
        'daysOfWeek'=>[0,1,2,3,4,5,6], 'settings'=>[
            'speed'=>1, 'musicId'=>'none', 'musicStartSeconds'=>0, 'musicVolume'=>0.25,
            'backgroundId'=>'sky', 'introEnabled'=>true, 'endingEnabled'=>true, 'removeSilence'=>false]];
}
function shorts_automation_keys(array $input, array $keys): bool {
    $actual = array_keys($input); sort($actual); sort($keys);
    return $actual === $keys;
}
function shorts_automation_config($input, array $music): ?array {
    if (!is_array($input) || !shorts_automation_keys($input, array_keys(shorts_automation_defaults()))
        || $input['version'] !== 1 || !is_bool($input['enabled'])
        || !is_int($input['pollIntervalMinutes']) || $input['pollIntervalMinutes'] < 1 || $input['pollIntervalMinutes'] > 60
        || !is_array($input['daysOfWeek']) || !array_is_list($input['daysOfWeek'])
        || count($input['daysOfWeek']) < 1 || count($input['daysOfWeek']) > 7
        || count(array_unique($input['daysOfWeek'], SORT_REGULAR)) !== count($input['daysOfWeek'])) return null;
    foreach ($input['daysOfWeek'] as $day) if (!is_int($day) || $day < 0 || $day > 6) return null;
    $settings = $input['settings'];
    if (!is_array($settings) || !shorts_automation_keys($settings, array_keys(shorts_automation_defaults()['settings']))) return null;
    foreach (['introEnabled', 'endingEnabled', 'removeSilence'] as $key) if (!is_bool($settings[$key])) return null;
    foreach (['speed', 'musicStartSeconds', 'musicVolume'] as $key) {
        if ((!is_int($settings[$key]) && !is_float($settings[$key])) || !is_finite((float)$settings[$key])) return null;
    }
    if (shorts_speed($settings['speed']) === null || shorts_music_start($settings['musicStartSeconds']) === null
        || $settings['musicStartSeconds'] > 3600 || shorts_music_volume($settings['musicVolume']) === null
        || !in_array($settings['backgroundId'], SHORTS_BACKGROUNDS, true)
        || !in_array($settings['musicId'], array_column($music, 'id'), true)) return null;
    foreach ($music as $track) {
        if ($track['id'] === $settings['musicId'] && $track['id'] !== 'none'
            && shorts_positive_duration($track['durationSeconds'] ?? null)
            && $settings['musicStartSeconds'] >= $track['durationSeconds']) return null;
    }
    return $input;
}
function shorts_automation_read(string $path, int $limit = 1048576): ?array {
    if (is_link($path) || !is_file($path)) return null;
    $raw = @file_get_contents($path, false, null, 0, $limit + 1);
    if (!is_string($raw) || strlen($raw) > $limit) return null;
    $data = json_decode($raw, true);
    return is_array($data) ? $data : null;
}
function shorts_automation_state(?array $raw, ?int $now = null): array {
    $now = $now ?? time();
    $updated = shorts_timestamp($raw['updatedAt'] ?? null);
    $fresh = ($raw['version'] ?? null) === 1 && $updated !== null && $updated <= $now && $now - $updated <= 900;
    $readiness = [];
    foreach (['oauth','telegram','pipeline','discovery','storage'] as $key) {
        $readiness[$key] = $fresh && ($raw['readiness'][$key] ?? false) === true;
    }
    $telegram = ($raw['delivery'] ?? null) === 'telegram';
    $required = $readiness;
    if ($telegram) unset($required['oauth']);
    $readiness['ready'] = !in_array(false, $required, true) && ($raw['readiness']['ready'] ?? false) === true;
    $statuses = ['disabled','not_ready','idle','running','failed','completed'];
    // Project only safe enums, booleans, IDs and validated dates. Worker diagnostic text stays private.
    $state = ['version'=>1, 'updatedAt'=>$updated !== null ? $raw['updatedAt'] : null,
        'fresh'=>$fresh, 'readiness'=>$readiness,
        'status'=>$fresh && in_array($raw['status'] ?? null, $statuses, true) ? $raw['status'] : 'not_ready'];
    if ($telegram) $state['delivery'] = 'telegram';
    foreach (['lastPollAt','lastCompletedAt'] as $key) {
        $state[$key] = shorts_timestamp($raw[$key] ?? null) !== null ? $raw[$key] : null;
    }
    $state['activeSourceVideoId'] = shorts_automation_video_id($raw['activeSourceVideoId'] ?? null);
    $state['stage'] = in_array($raw['stage'] ?? null,
        ['discovery','download','captions','selection','design','render','upload','notification'], true) ? $raw['stage'] : null;
    return $state;
}
function shorts_automation_video_id($id): ?string {
    return is_string($id) && preg_match('/\A[A-Za-z0-9_-]{11}\z/D', $id) ? $id : null;
}
function shorts_automation_review_url($url): ?string {
    if (!is_string($url) || strlen($url) > 2048) return null;
    $parts = parse_url($url);
    if (!is_array($parts) || ($parts['path'] ?? '') !== '/DKEngine/shorts-review.php') return null;
    parse_str($parts['query'] ?? '', $query);
    if (!shorts_automation_keys($query, ['action','id']) || $query['action'] !== 'video'
        || !shorts_is_automation_output($query['id'])) return null;
    // Always use this authenticated origin, never a worker-provided host or scheme.
    return '/DKEngine/shorts-review.php?action=video&id=' . $query['id'];
}
function shorts_automation_history(?array $raw): array {
    if ($raw === null || !array_is_list($raw)) return [];
    $items = [];
    foreach ($raw as $item) {
        if (!is_array($item)) continue;
        $telegram = ($item['delivery'] ?? null) === 'telegram';
        $youtubeId = $telegram ? null : shorts_automation_video_id($item['youtubeVideoId'] ?? null);
        if (($item['status'] ?? '') !== 'completed'
            || !shorts_automation_video_id($item['sourceVideoId'] ?? null)
            || (!$telegram && $youtubeId === null)
            || shorts_timestamp($item['completedAt'] ?? null) === null
            || !is_string($item['title'] ?? null) || strlen($item['title']) > 2000) continue;
        $id = $item['id'] ?? null;
        if (!is_string($id) || !preg_match('/\A[A-Za-z0-9_-]{1,128}\z/D', $id)) continue;
        $entry = ['id'=>$id, 'title'=>$item['title'], 'status'=>'completed',
            'sourceVideoId'=>$item['sourceVideoId'], 'youtubeVideoId'=>$youtubeId,
            'startedAt'=>shorts_timestamp($item['startedAt'] ?? null) !== null ? $item['startedAt'] : null,
            'completedAt'=>$item['completedAt'],
            'sourceUrl'=>'https://www.youtube.com/watch?v=' . $item['sourceVideoId'],
            'youtubeUrl'=>$telegram ? null : 'https://www.youtube.com/watch?v=' . $youtubeId,
            'reviewUrl'=>shorts_automation_review_url($item['reviewUrl'] ?? null)];
        if ($telegram) $entry['delivery'] = 'telegram';
        $items[] = $entry;
    }
    usort($items, fn($a, $b) => strcmp($b['completedAt'], $a['completedAt']));
    return array_slice($items, 0, 50);
}
function shorts_automation_save(string $root, array $config): void {
    // Caller holds the permanent .lock inode. Never replace or remove that lock.
    if (is_link($root . '/config.json')) throw new RuntimeException('unsafe config');
    $temp = $root . '/.config-' . bin2hex(random_bytes(12));
    $file = @fopen($temp, 'x');
    if (!$file) throw new RuntimeException('config unavailable');
    try {
        $json = json_encode($config, JSON_THROW_ON_ERROR | JSON_UNESCAPED_UNICODE) . "\n";
        if (!chmod($temp, 0600) || fwrite($file, $json) !== strlen($json) || !fflush($file)) {
            throw new RuntimeException('config write failed');
        }
        fclose($file); $file = null;
        if (!rename($temp, $root . '/config.json')) throw new RuntimeException('config rename failed');
    } finally {
        if (is_resource($file)) fclose($file);
        if (is_file($temp)) unlink($temp);
    }
}
