<?php
const SHORTS_QUEUE_ROOT = '/home/xn--9d0b27ilqohhkr7l/shorts-queue';
const SHORTS_MUSIC_ROOT = '/home/xn--9d0b27ilqohhkr7l/sermon-shorts-media/music';
function shorts_workspace_owner(): string {
    return hash('sha256', 'church-shorts-shared-v1');
}
function shorts_owner(array $session): string {
    // All authenticated church roles collaborate in one manual shorts workspace.
    if (in_array($session['admin_role'] ?? '', ['full', 'shorts', 'automation'], true)
        && is_string($session['admin_uid'] ?? null) && $session['admin_uid'] !== '') {
        return shorts_workspace_owner();
    }
    return hash('sha256', ($session['admin_role'] ?? '') . "\0" . ($session['admin_uid'] ?? ''));
}
function shorts_queue_id($id): bool {
    return is_string($id) && preg_match('/\A[a-f0-9]{32}\z/D', $id) === 1;
}
function shorts_json(string $path, int $maximum = 2097152): ?array {
    if (is_link($path) || !is_file($path) || filesize($path) > $maximum) return null;
    $data = json_decode(file_get_contents($path), true);
    return is_array($data) ? $data : null;
}
function shorts_atomic(string $path, array $data): void {
    if (is_link($path)) throw new RuntimeException('unsafe destination');
    $temp = $path . '.' . bin2hex(random_bytes(8)) . '.tmp';
    $json = json_encode($data, JSON_UNESCAPED_UNICODE | JSON_THROW_ON_ERROR);
    $file = fopen($temp, 'x+b');
    if (!$file) throw new RuntimeException('create');
    try {
        if (!flock($file, LOCK_EX) || fwrite($file, $json) !== strlen($json) || !fflush($file)) throw new RuntimeException('write');
        chmod($temp, 0600);
        if (!rename($temp, $path)) throw new RuntimeException('rename');
    } finally { fclose($file); if (is_file($temp)) unlink($temp); }
}
function shorts_youtube_url($value): ?string {
    if (!is_string($value) || strlen($value) > 2048) return null;
    $parts = parse_url($value);
    if (!$parts || !in_array($parts['scheme'] ?? '', ['https','http'], true)
        || isset($parts['user']) || isset($parts['pass']) || isset($parts['port'])) return null;
    $host = strtolower($parts['host'] ?? '');
    $path = $parts['path'] ?? '';
    parse_str($parts['query'] ?? '', $query);
    if (isset($query['list'])) return null;
    $id = null;
    if ($host === 'youtu.be' && preg_match('~\A/([A-Za-z0-9_-]{11})/?\z~D', $path, $match)) $id = $match[1];
    if (in_array($host, ['youtube.com','www.youtube.com','m.youtube.com'], true)) {
        if ($path === '/watch') $id = $query['v'] ?? null;
        elseif (preg_match('~\A/shorts/([A-Za-z0-9_-]{11})/?\z~D', $path, $match)) $id = $match[1];
    }
    if (!is_string($id) || !preg_match('/\A[A-Za-z0-9_-]{11}\z/D', $id)) return null;
    return 'https://www.youtube.com/watch?v=' . $id;
}
function shorts_slide_duration($value, bool $multipart = false): ?float {
    if ($multipart && is_string($value) && is_numeric($value)) $value = (float)$value;
    if ((!is_int($value) && !is_float($value)) || !is_finite((float)$value) || $value < 0.8 || $value > 15) return null;
    return (float)$value;
}

function shorts_default_slide_duration(bool $intro, string $effect): float {
    return $intro ? 2.0 + ($effect === 'none' ? 0.0 : 0.8) : 5.0;
}

function shorts_draft_fields(array $input): ?array {
    $title = $input['title'] ?? null;
    if (is_string($title)) $title = str_replace(["\r\n", "\r"], "\n", $title);
    $introChurchName = array_key_exists('introChurchName', $input) ? $input['introChurchName'] : '라이트하우스 순천 더교회';
    if (!is_string($introChurchName) || !preg_match('//u', $introChurchName)
        || mb_strlen($introChurchName, 'UTF-8') > 30 || preg_match('/[\x00-\x1f\x7f]/', $introChurchName)) return null;
    $introChurchName = trim($introChurchName);
    $sourcePublishedDate = array_key_exists('sourcePublishedDate', $input) ? $input['sourcePublishedDate'] : '';
    if (!is_string($sourcePublishedDate)) return null;
    if ($sourcePublishedDate !== '' && (!preg_match('/\A([0-9]{4})-([0-9]{2})-([0-9]{2})\z/D', $sourcePublishedDate, $date)
        || !checkdate((int)$date[2], (int)$date[3], (int)$date[1]))) return null;
    $backgroundId = array_key_exists('backgroundId', $input) ? $input['backgroundId'] : 'sky';
    $introEnabled = $input['introEnabled'] ?? false;
    if (!in_array($introEnabled, [true, false, 'true', 'false'], true)) return null;
    if (array_key_exists('introEnabled', $input) && $input['introEnabled'] === null) return null;
    $introEnabled = $introEnabled === true || $introEnabled === 'true';
    $endingTextAlign = $input['endingTextAlign'] ?? 'center';
    if (!in_array($endingTextAlign, ['left','center'], true)) return null;
    $endingEnabled = array_key_exists('endingEnabled', $input) ? $input['endingEnabled'] : true;
    if (!in_array($endingEnabled, [true, false, 'true', 'false'], true)) return null;
    $endingEnabled = $endingEnabled === true || $endingEnabled === 'true';
    $texts = $input['endingTexts'] ?? null;
    if (is_string($texts)) $texts = json_decode($texts, true);
    $step = filter_var($input['step'] ?? 1, FILTER_VALIDATE_INT);
    if (!is_string($title) || !preg_match('//u', $title) || preg_match_all('/./us', $title) > 100
        || preg_match('/[\x00-\x09\x0b-\x1f\x7f]/', $title) || !in_array($backgroundId, SHORTS_BACKGROUNDS, true)
        || !is_array($texts) || !array_is_list($texts) || count($texts) > 10
        || $step === false || $step < 1 || $step > 4) return null;
    $canonicalOrder = $introEnabled ? ['intro', 'body'] : ['body'];
    foreach (array_keys($texts) as $index) $canonicalOrder[] = 'ending-' . $index;
    $storyboardOrder = array_key_exists('storyboardOrder', $input) ? $input['storyboardOrder'] : $canonicalOrder;
    if (is_string($storyboardOrder)) $storyboardOrder = json_decode($storyboardOrder);
    if (!is_array($storyboardOrder) || !array_is_list($storyboardOrder)
        || count($storyboardOrder) !== count($canonicalOrder)) return null;
    $seen = [];
    foreach ($storyboardOrder as $token) {
        if (!is_string($token) || !in_array($token, $canonicalOrder, true) || isset($seen[$token])) return null;
        $seen[$token] = true;
    }
    $fontId = array_key_exists('fontId', $input) ? $input['fontId'] : 'nanum-gothic';
    if (!in_array($fontId, ['nanum-gothic', 'nanum-myeongjo', 'nanum-square-round', 'nanum-barun-gothic', 'nanum-square', 'nanum-gothic-coding'], true)) return null;
    $endingBackgroundIds = array_key_exists('endingBackgroundIds', $input)
        ? $input['endingBackgroundIds'] : array_fill(0, count($texts), null);
    if (is_string($endingBackgroundIds)) $endingBackgroundIds = json_decode($endingBackgroundIds);
    if (!is_array($endingBackgroundIds) || !array_is_list($endingBackgroundIds)
        || count($endingBackgroundIds) !== count($texts)) return null;
    foreach ($endingBackgroundIds as $id) {
        if ($id !== null && !in_array($id, SHORTS_BACKGROUNDS, true)) return null;
    }
    $fonts = ['nanum-gothic', 'nanum-myeongjo', 'nanum-square-round', 'nanum-barun-gothic', 'nanum-square', 'nanum-gothic-coding'];
    $introFontId = $input['introFontId'] ?? null;
    $introBackgroundId = $input['introBackgroundId'] ?? null;
    // Multipart nullable scalar IDs use an empty string; stored JSON uses null.
    if ($introFontId === '') $introFontId = null;
    if ($introBackgroundId === '') $introBackgroundId = null;
    if ($introFontId !== null && !in_array($introFontId, $fonts, true)) return null;
    if ($introBackgroundId !== null && !in_array($introBackgroundId, SHORTS_BACKGROUNDS, true)) return null;
    $introFontSize = array_key_exists('introFontSize', $input) ? $input['introFontSize'] : 90;
    if (is_string($introFontSize) && preg_match('/\A[0-9]+\z/D', $introFontSize)) $introFontSize = (int)$introFontSize;
    if (!is_int($introFontSize) || $introFontSize < 32 || $introFontSize > 200) return null;
    $bodyTitleFontSize = $input['bodyTitleFontSize'] ?? null;
    if ($bodyTitleFontSize === '') $bodyTitleFontSize = null;
    $bodyCaptionFontSize = $input['bodyCaptionFontSize'] ?? 78;
    foreach (['bodyTitleFontSize'=>[24,180], 'bodyCaptionFontSize'=>[32,120]] as $key => [$minimum,$maximum]) {
        $value = $$key;
        if ($key === 'bodyTitleFontSize' && $value === null) continue;
        if (is_string($value) && preg_match('/\A[0-9]+\z/D', $value)) $value = (int)$value;
        if (!is_int($value) || $value < $minimum || $value > $maximum) return null;
        $$key = $value;
    }
    $styles = [];
    foreach (['endingFontIds'=>null, 'endingFontSizes'=>76] as $key => $default) {
        $values = array_key_exists($key, $input) ? $input[$key] : array_fill(0, count($texts), $default);
        if (is_string($values)) $values = json_decode($values);
        if (!is_array($values) || !array_is_list($values) || count($values) !== count($texts)) return null;
        foreach ($values as $value) {
            if ($value === null) continue;
            if ($key === 'endingFontIds' ? !in_array($value, $fonts, true)
                : (!is_int($value) || $value < 32 || $value > 120)) return null;
        }
        $styles[$key] = $values;
    }
    $timing = [];
    $effects = ['none', 'fade', 'slideleft', 'slideright', 'slideup', 'slidedown', 'wipeleft', 'wiperight'];
    $timing['transitionEffect'] = array_key_exists('transitionEffect', $input) ? $input['transitionEffect'] : 'none';
    if (!in_array($timing['transitionEffect'], $effects, true)) return null;
    $timing['introTransition'] = $input['introTransition'] ?? null;
    if ($timing['introTransition'] === '') $timing['introTransition'] = null;
    if ($timing['introTransition'] !== null && !in_array($timing['introTransition'], $effects, true)) return null;
    $defaults = [
        'introDurationSeconds'=>shorts_default_slide_duration(true, $timing['introTransition'] ?? $timing['transitionEffect']),
        'endingDurationSeconds'=>shorts_default_slide_duration(false, $timing['transitionEffect'])
    ];
    foreach ($defaults as $key => $default) {
        $value = $input[$key] ?? $default;
        $timing[$key] = shorts_slide_duration($value, true);
        if ($timing[$key] === null) return null;
    }
    foreach (['endingDurations', 'endingTransitions'] as $key) {
        $values = array_key_exists($key, $input) ? $input[$key] : array_fill(0, count($texts), null);
        if (is_string($values)) $values = json_decode($values);
        if (!is_array($values) || !array_is_list($values) || count($values) !== count($texts)) return null;
        foreach ($values as $value) {
            if ($value === null) continue;
            if ($key === 'endingDurations' ? shorts_slide_duration($value) === null : !in_array($value, $effects, true)) return null;
        }
        $timing[$key] = $values;
    }
    if (!isset($input['endingDurationSeconds'])) {
        foreach ($timing['endingTransitions'] as $index => $effect) {
            if ($timing['endingDurations'][$index] === null && $effect !== null && $effect !== $timing['transitionEffect']) {
                $timing['endingDurations'][$index] = shorts_default_slide_duration(false, $effect);
            }
        }
    }
    $clean = [];
    foreach ($texts as $text) {
        $text = shorts_ending_text($text);
        if ($text === null) return null;
        $clean[] = $text;
    }
    $endingTitles = [];
    if (array_key_exists('endingTitles', $input)) {
        $titles = $input['endingTitles'];
        if (is_string($titles)) $titles = json_decode($titles);
        if (!is_array($titles) || !array_is_list($titles) || count($titles) !== count($texts)) return null;
        foreach ($titles as $index => $value) {
            $titles[$index] = shorts_ending_title($value);
            if ($titles[$index] === null) return null;
        }
        $endingTitles = ['endingTitles'=>$titles];
    }
    $sourceType = $input['sourceType'] ?? 'upload';
    if (!in_array($sourceType, ['upload','youtube'], true)) return null;
    $youtubeUrl = $sourceType === 'youtube' ? shorts_youtube_url($input['youtubeUrl'] ?? '') : '';
    // An empty link is valid as an unfinished draft, but cannot be analyzed.
    if ($sourceType === 'youtube' && ($input['youtubeUrl'] ?? '') === '') $youtubeUrl = '';
    if ($youtubeUrl === null) return null;
    $autoUpload = $input['autoUploadYoutube'] ?? false;
    if (!in_array($autoUpload, [true, false, 'true', 'false'], true)) return null;
    return ['autoUploadYoutube'=>in_array($autoUpload, [true, 'true'], true), 'title' => trim($title), 'sourcePublishedDate' => $sourcePublishedDate, 'introChurchName' => $introChurchName, 'endingTexts' => $clean, 'backgroundId' => $backgroundId,
        'storyboardOrder' => $storyboardOrder, 'introEnabled' => $introEnabled, 'endingEnabled' => $endingEnabled, 'fontId' => $fontId, 'endingBackgroundIds' => $endingBackgroundIds,
        'introFontId'=>$introFontId, 'introFontSize'=>$introFontSize, 'introBackgroundId'=>$introBackgroundId,
        'bodyTitleFontSize'=>$bodyTitleFontSize, 'bodyCaptionFontSize'=>$bodyCaptionFontSize,
        'endingFontIds'=>$styles['endingFontIds'], 'endingFontSizes'=>$styles['endingFontSizes'], 'endingTextAlign'=>$endingTextAlign,
        'step' => $step, 'sourceType'=>$sourceType, 'youtubeUrl'=>$youtubeUrl] + $timing + $endingTitles;
}
function shorts_music_id($id): bool {
    return is_string($id) && strlen($id) <= 100
        && preg_match('/\A(?:cc0-[a-z0-9]+(?:-[a-z0-9]+)*|ai-lyria-[a-f0-9]{32})\z/D', $id) === 1;
}
function shorts_music_generated_provenance(array $track): bool {
    $id = $track['id'] ?? null;
    if (!is_string($id) || !preg_match('/\Aai-lyria-([a-f0-9]{32})\z/D', $id, $match)) return false;
    $provenance = $track['provenance'] ?? null;
    return is_array($provenance) && count($provenance) === 6
        && ($provenance['type'] ?? null) === 'ai-generated'
        && ($provenance['provider'] ?? null) === 'openrouter'
        && ($provenance['model'] ?? null) === 'google/lyria-3-pro-preview'
        && ($provenance['revision'] ?? null) === $match[1]
        && is_string($provenance['promptSha256'] ?? null)
        && preg_match('/\A[a-f0-9]{64}\z/D', $provenance['promptSha256']) === 1
        && ($provenance['termsUrls'] ?? null) === ['https://openrouter.ai/terms','https://ai.google.dev/gemini-api/terms']
        && ($track['licenseEvidence'] ?? null) === $id . '.license.html'
        && is_string($track['licenseEvidenceSha256'] ?? null)
        && preg_match('/\A[a-f0-9]{64}\z/D', $track['licenseEvidenceSha256']) === 1;
}
function shorts_music_license_valid(array $track): bool {
    if (($track['attributionRequired'] ?? null) !== false) return false;
    if (is_string($track['id'] ?? null) && str_starts_with($track['id'], 'cc0-')) {
        return ($track['license'] ?? null) === 'CC0-1.0'
            && ($track['licenseUrl'] ?? null) === 'https://creativecommons.org/publicdomain/zero/1.0/';
    }
    return ($track['license'] ?? null) === 'LicenseRef-Google-Lyria'
        && ($track['licenseUrl'] ?? null) === 'https://ai.google.dev/gemini-api/terms'
        && shorts_music_generated_provenance($track);
}
function shorts_music_asset($id): ?array {
    if (!is_string($id) || (!preg_match('/\Acc0-[a-z0-9-]{1,60}\z/', $id)
        && !preg_match('/\Aai-lyria-[a-f0-9]{32}\z/D', $id))) return null;
    // Every ancestor and the final basename must be a real, non-symlink private path.
    for ($dir = SHORTS_MUSIC_ROOT; $dir !== dirname($dir); $dir = dirname($dir)) {
        if (is_link($dir)) return null;
    }
    if (!is_dir(SHORTS_MUSIC_ROOT)) return null;
    $metadata = shorts_json(SHORTS_MUSIC_ROOT . '/metadata.json') ?? [];
    $report = shorts_json(SHORTS_MUSIC_ROOT . '/decode-report.json') ?? [];
    foreach (is_array($metadata['tracks'] ?? null) ? $metadata['tracks'] : [] as $track) {
        if (!is_array($track) || ($track['id'] ?? null) !== $id
            || !shorts_music_license_valid($track)
            || !is_string($track['sha256'] ?? null) || !preg_match('/\A[a-f0-9]{64}\z/', $track['sha256'])
            || !is_string($track['file'] ?? null) || !preg_match('/\A[a-zA-Z0-9][a-zA-Z0-9_-]*\.(mp3|ogg|wav)\z/', $track['file'])) continue;
        $verified = $report['verified'][$id] ?? null;
        if (!is_array($verified) || ($verified['fileSha256'] ?? null) !== $track['sha256']
            || !shorts_positive_duration($verified['durationSeconds'] ?? null)) return null;
        $path = SHORTS_MUSIC_ROOT . '/' . $track['file'];
        if (is_link($path) || !is_file($path) || filesize($path) < 1) return null;
        if (str_starts_with($id, 'ai-lyria-')) {
            $evidence = SHORTS_MUSIC_ROOT . '/' . $track['licenseEvidence'];
            if ($track['file'] !== $id . '.wav' || $verified['durationSeconds'] > 300
                || is_link($evidence) || !is_file($evidence) || filesize($evidence) < 1 || filesize($evidence) > 1048576
                || !hash_equals($track['licenseEvidenceSha256'], hash_file('sha256', $evidence) ?: '')
                || !hash_equals($track['sha256'], hash_file('sha256', $path) ?: '')) return null;
        }
        return ['path'=>$path, 'extension'=>pathinfo($track['file'], PATHINFO_EXTENSION),
            'durationSeconds'=>(float)$verified['durationSeconds']];
    }
    return null;
}
// A missing ledger means no exclusions; malformed or unsafe ledgers fail closed.
// Readers do not acquire the library lock: writers publish complete atomic replacements.
function shorts_music_exclusions(string $root): ?array {
    $dir = $root . '/music-maintenance';
    $path = $dir . '/excluded.json';
    if (is_link($root) || is_link($dir) || is_link($path)) return null;
    if (!file_exists($path)) return [];
    if (!is_file($path) || filesize($path) > 1048576) return null;
    $ledger = json_decode(file_get_contents($path));
    // Decode objects distinctly: excluded:{} is invalid, not an empty list.
    if (!is_object($ledger) || count(get_object_vars($ledger)) !== 2 || ($ledger->version ?? null) !== 1
        || !is_array($ledger->excluded ?? null)) return null;
    $ids = $ledger->excluded;
    foreach ($ids as $id) if (!shorts_music_id($id)) return null;
    $sorted = array_values(array_unique($ids));
    sort($sorted, SORT_STRING);
    return $ids === $sorted ? $ids : null;
}
function shorts_music_eligible_catalog(string $root, array $catalog): array {
    $excluded = shorts_music_exclusions($root);
    return array_values(array_filter($catalog, static fn($track) => $track['id'] === 'none'
        || ($excluded !== null && !in_array($track['id'], $excluded, true))));
}
function shorts_music_suitability(array $track): ?array {
    $parts = [];
    foreach (['description','category','genre','mood'] as $key) {
        if (is_string($track[$key] ?? null)) $parts[] = $track[$key];
    }
    $text = implode(' ', $parts);
    if (!preg_match('/\b(piano|ambient)\b/i', $text)
        || !preg_match('/\b(warm|gentle|hopeful|uplifting|peaceful|soothing|calm(?:ing)?|tender|bright|optimistic)\b/i', $text)
        || preg_match('/\b(sad|sorrow|melanchol[a-z]*|dark|ominous|tense|tension|dramatic|aggressive|epic|horror|funeral|mourning|vocals?|singing(?![- ]bowl\b)|choir|drums?|percussion|rock|metal|8-bit|chiptune|retro)\b/i', $text)) return null;
    preg_match_all('/\b(\d{2,3})\s*bpm\b/i', $text, $tempos);
    foreach ($tempos[1] as $tempo) if ((int)$tempo > 120) return null;
    foreach (['tempoBpm','bpm'] as $key) {
        if (array_key_exists($key, $track) && ((!is_int($track[$key]) && !is_float($track[$key]))
            || !is_finite((float)$track[$key]) || $track[$key] > 120)) return null;
    }
    return [str_starts_with($track['id'], 'cc0-jb-') ? 0 : 1,
        preg_match('/\b(modern|contemporary)\b/i', $text) ? 0 : 1,
        preg_match('/\b(warm|hopeful|uplifting)\b/i', $text) ? 0 : 1,
        preg_match('/\b(piano)\b/i', $text) ? 0 : 1, $track['id']];
}
function shorts_music_automatic_catalog(string $root, array $catalog): array {
    $metadata = shorts_json(SHORTS_MUSIC_ROOT . '/metadata.json') ?? [];
    $ranked = [];
    foreach (shorts_music_eligible_catalog($root, $catalog) as $entry) {
        if ($entry['id'] === 'none') continue;
        foreach (is_array($metadata['tracks'] ?? null) ? $metadata['tracks'] : [] as $track) {
            if (!is_array($track) || ($track['id'] ?? null) !== $entry['id']) continue;
            $rank = shorts_music_suitability($track);
            if ($rank !== null && shorts_music_asset($entry['id']) !== null) {
                $ranked[] = ['entry'=>$entry, 'rank'=>$rank];
            }
            break;
        }
    }
    usort($ranked, static fn($a, $b) => $a['rank'] <=> $b['rank']);
    return array_column($ranked, 'entry');
}
function shorts_music_start($value): ?float {
    if ((!is_int($value) && !is_float($value) && !is_string($value)) || !is_numeric($value)) return null;
    $seconds = (float)$value;
    return is_finite($seconds) && $seconds >= 0 && $seconds <= 86400 ? $seconds : null;
}
function shorts_music_volume($value): ?float {
    if ((!is_int($value) && !is_float($value) && !is_string($value)) || !is_numeric($value)) return null;
    $volume = (float)$value;
    return is_finite($volume) && $volume >= 0 && $volume <= 1 ? $volume : null;
}
function shorts_positive_duration($value): bool {
    return (is_int($value) || is_float($value)) && is_finite((float)$value) && $value > 0;
}
function shorts_loudness_db($value): ?float {
    return (is_int($value) || is_float($value)) && is_finite((float)$value) ? (float)$value : null;
}
function shorts_music_catalog($raw): array {
    $music = [['id'=>'none','label'=>'음악 없음']];
    if (!is_array($raw)) return $music;
    $seen = ['none'=>true];
    foreach (array_slice($raw, 0, 500) as $track) {
        if (!is_array($track) || !shorts_music_id($track['id'] ?? null) || isset($seen[$track['id']])
            || !is_string($track['label'] ?? null) || strlen($track['label']) > 500
            || !shorts_music_license_valid($track)) continue;
        $seen[$track['id']] = true;
        $item = ['id'=>$track['id'],'label'=>$track['label'],'attribution'=>'','license'=>$track['license'],
            'attributionRequired'=>false,'licenseUrl'=>$track['licenseUrl']];
        if (str_starts_with($track['id'], 'ai-lyria-')) {
            $item['provenance'] = $track['provenance'];
            $item['licenseEvidence'] = $track['licenseEvidence'];
            $item['licenseEvidenceSha256'] = $track['licenseEvidenceSha256'];
        }
        if (shorts_positive_duration($track['durationSeconds'] ?? null)) $item['durationSeconds'] = (float)$track['durationSeconds'];
        $loudness = shorts_loudness_db($track['loudnessDb'] ?? null);
        if ($loudness !== null) $item['loudnessDb'] = $loudness;
        $music[] = $item;
    }
    return $music;
}
function shorts_speed($value): ?float {
    if ((!is_string($value) && !is_int($value) && !is_float($value)) || !is_numeric($value)) return null;
    $speed = (float)$value;
    return is_finite($speed) && $speed >= 1 && $speed <= 1.8 && abs($speed * 10 - round($speed * 10)) < 0.000001 ? $speed : null;
}
function shorts_captions($value, float $duration): ?array {
    if (is_string($value)) {
        if (substr(ltrim($value), 0, 1) !== '[') return null;
        $value = json_decode($value, true);
    }
    if (!is_finite($duration) || $duration <= 0 || !is_array($value) || !array_is_list($value) || count($value) > 512) return null;
    $result = []; $previous = -1; $length = 0;
    foreach ($value as $cue) {
        if (!is_array($cue)) return null;
        $start = $cue['start'] ?? null; $end = $cue['end'] ?? null; $text = $cue['text'] ?? null;
        if ((!is_int($start) && !is_float($start)) || (!is_int($end) && !is_float($end))
            || !is_finite((float)$start) || !is_finite((float)$end) || $start < 0 || $start < $previous
            || $end <= $start || $end > $duration || !is_string($text) || preg_match('/[^\s\p{Z}]/u', $text) !== 1) return null;
        $textLength = preg_match_all('/./us', $text);
        if ($textLength === false || $textLength > 2000) return null;
        $length += $textLength;
        if ($length > 100000) return null;
        $result[] = ['start'=>(float)$start, 'end'=>(float)$end, 'text'=>$text]; $previous = $start;
    }
    return $result;
}
function shorts_captions_revision($value): ?int {
    if (is_string($value) && preg_match('/\A(?:0|[1-9][0-9]{0,8})\z/D', $value)) $value = (int)$value;
    return is_int($value) && $value >= 0 && $value < 1000000000 ? $value : null;
}
function shorts_candidate_overrides(array $candidates, string $id): array {
    foreach ($candidates as $candidate) {
        if ($candidate['id'] === $id
            && ($candidate['captionsRevision'] > 0 || ($candidate['captionsStored'] ?? false) === true)) return [[
            'id'=>$id, 'captions'=>$candidate['captions'], 'captionsRevision'=>$candidate['captionsRevision']]];
    }
    return [];
}
function shorts_selection(array $input, array $music): ?array {
    $speed = shorts_speed($input['speed'] ?? null);
    $musicStart = shorts_music_start(array_key_exists('musicStartSeconds', $input) ? $input['musicStartSeconds'] : 0);
    $musicVolume = shorts_music_volume(array_key_exists('musicVolume', $input) ? $input['musicVolume'] : 0.25);
    $ids = array_key_exists('candidateIds', $input) ? $input['candidateIds'] : [$input['candidateId'] ?? null];
    if (is_string($ids)) $ids = json_decode($ids, true);
    if (!is_array($ids) || !array_is_list($ids) || count($ids) < 1 || count($ids) > 3) return null;
    foreach ($ids as $id) if (!in_array($id, ['1', '2', '3'], true)) return null;
    if (count(array_unique($ids)) !== count($ids)) return null;
    sort($ids, SORT_STRING);
    if ($speed === null
        || !in_array($input['backgroundId'] ?? null, SHORTS_BACKGROUNDS, true)
        || !in_array($input['musicId'] ?? null, array_column($music, 'id'), true)
        || $musicStart === null || $musicVolume === null) return null;
    foreach ($music as $track) {
        if ($track['id'] === $input['musicId'] && $track['id'] !== 'none'
            && shorts_positive_duration($track['durationSeconds'] ?? null) && $musicStart >= $track['durationSeconds']) return null;
    }
    $selection = ['candidateIds' => $ids, 'speed' => $speed,
        'backgroundId' => $input['backgroundId'], 'musicId' => $input['musicId'],
        'musicStartSeconds' => $musicStart, 'musicVolume' => $musicVolume];
    if (array_key_exists('removeSilence', $input)) {
        if (!in_array($input['removeSilence'], [true, false, 'true', 'false'], true)) return null;
        $selection['removeSilence'] = in_array($input['removeSilence'], [true, 'true'], true);
    }
    if (array_key_exists('captionsRevision', $input)) {
        $revision = shorts_captions_revision($input['captionsRevision']);
        if ($revision === null) return null;
        $selection['captionsRevision'] = $revision;
    }
    if (array_key_exists('bodyPreviewRevision', $input)) {
        if (!shorts_queue_id($input['bodyPreviewRevision'])) return null;
        $selection['bodyPreviewRevision'] = $input['bodyPreviewRevision'];
    }
    return $selection;
}
// Shared by direct browser finalization and the immutable Telegram review bridge.
function shorts_final_design(array $draft): ?array {
    $design = shorts_draft_fields($draft);
    return $design === null ? null : array_intersect_key($design, array_flip([
        'title','sourcePublishedDate','introChurchName','endingTexts','endingTitles','endingBackgroundIds','fontId','backgroundId','introEnabled','endingEnabled',
        'introFontId','introFontSize','introBackgroundId','endingFontIds','endingFontSizes','endingTextAlign',
        'bodyTitleFontSize','bodyCaptionFontSize','storyboardOrder','introDurationSeconds','endingDurationSeconds','endingDurations',
        'transitionEffect','introTransition','endingTransitions'
    ]));
}
function shorts_final_saved_selection(array $draft, array $state, array $music): ?array {
    $selection = shorts_selection(is_array($draft['selection'] ?? null) ? $draft['selection'] : [], $music);
    $design = shorts_final_design($draft);
    if (!$selection || count($selection['candidateIds']) !== 1 || !$design || count($state['candidates'] ?? []) !== 3) return null;
    $candidateId = $selection['candidateIds'][0];
    $candidate = null;
    foreach ($state['candidates'] as $item) if ($item['id'] === $candidateId) $candidate = $item;
    if (!$candidate || ($selection['captionsRevision'] ?? 0) !== $candidate['captionsRevision']) return null;
    $selection['autoUploadYoutube'] = ($draft['autoUploadYoutube'] ?? false) === true;
    $selection['captionsRevision'] = $candidate['captionsRevision'];
    // Always include authoritative captions, even revision zero, for an exact review.
    $selection['candidateOverrides'] = [['id'=>$candidateId, 'captions'=>$candidate['captions'],
        'captionsRevision'=>$candidate['captionsRevision']]];
    $selection['candidateId'] = $candidateId;
    unset($selection['candidateIds'], $selection['bodyPreviewRevision']);
    $selection['design'] = $design;
    return $selection;
}
function shorts_ending_suggestions($raw): ?array {
    if (!is_array($raw) || !array_is_list($raw) || count($raw) < 2 || count($raw) > 3) return null;
    foreach ($raw as $text) {
        if (!is_string($text) || !preg_match('//u', $text) || trim($text) === '' || preg_match_all('/./us', $text) > 300
            || !preg_match('/[가-힣]/u', $text) || preg_match('/[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]/', $text)) return null;
    }
    return $raw;
}
function shorts_candidates($raw): array {
    if (!is_array($raw) || !array_is_list($raw) || count($raw) !== 3) return [];
    $result = []; $starts = [];
    foreach ($raw as $candidate) {
        if (!is_array($candidate)) return [];
        $id = $candidate['id'] ?? null;
        $start = $candidate['startSeconds'] ?? null;
        $duration = $candidate['durationSeconds'] ?? null;
        if (!in_array($id, ['1','2','3'], true) || isset($result[$id])
            || ($candidate['previewFile'] ?? '') !== 'preview-' . $id . '.mp4'
            || !is_numeric($start) || !is_finite((float)$start) || $start < 0
            || !is_numeric($duration) || !is_finite((float)$duration) || $duration < 36 || $duration > 120
            || in_array((float)$start, $starts, true)
            || !in_array($candidate['backgroundId'] ?? null, SHORTS_BACKGROUNDS, true)
            || shorts_speed($candidate['speed'] ?? null) === null
            || !is_string($candidate['musicId'] ?? null)
            || ($candidate['musicId'] !== 'none' && !shorts_music_id($candidate['musicId']))) return [];
        $captions = shorts_captions($candidate['captions'] ?? [], (float)$duration);
        if ($captions === null) return [];
        $starts[] = (float)$start;
        $result[$id] = ['id'=>$id, 'startSeconds'=>(float)$start, 'durationSeconds'=>(float)$duration,
            'previewFile'=>'preview-' . $id . '.mp4', 'backgroundId'=>$candidate['backgroundId'],
            'speed'=>$candidate['speed'], 'musicId'=>$candidate['musicId'], 'captions'=>$captions,
            'captionsRevision'=>0, 'previewVersion'=>$candidate['previewVersion'] ?? 1];
        $timed = shorts_captions($candidate['timedCaptions'] ?? null, (float)$duration);
        if ($timed !== null && $timed && shorts_captions($candidate['timedCaptionsSource'] ?? null, (float)$duration) === $captions
            && preg_replace('/\s+/u', '', implode('', array_column($timed, 'text')))
                === preg_replace('/\s+/u', '', implode('', array_column($captions, 'text')))) {
            $result[$id]['timedCaptions'] = $timed;
            $result[$id]['timedCaptionsSource'] = $captions;
        }
        $loudness = shorts_loudness_db($candidate['speechLoudnessDb'] ?? null);
        if ($loudness !== null) $result[$id]['speechLoudnessDb'] = $loudness;
        $suggestions = shorts_ending_suggestions($candidate['endingSuggestions'] ?? null);
        if ($suggestions !== null) $result[$id]['endingSuggestions'] = $suggestions;
        $result[$id]['endingSuggestionsState'] = $suggestions === null ? 'missing' : 'ready';
        $result[$id]['endingSuggestionsRetryable'] = $suggestions === null
            && ($candidate['endingSuggestionsRetryable'] ?? false) === true;
    }
    return array_values($result);
}
function shorts_job(string $root, $id, string $owner, bool $full = false): ?array {
    if (!shorts_queue_id($id) || is_link($root . '/' . $id) || !is_dir($root . '/' . $id)) return null;
    $request = shorts_json($root . '/' . $id . '/request.json');
    if (!$request || ($request['id'] ?? null) !== $id) return null;
    // New jobs are private to their owner; only full admins may inspect unowned legacy jobs.
    if (($request['owner'] ?? null) !== $owner && !( !isset($request['owner']) && $full)) return null;
    return $request;
}
function shorts_job_state(string $path, array $request): array {
    $saved = shorts_json($path . '/status.json') ?? [];
    $statuses = ['queued','analyzing','source_ready','awaiting_selection','rendering','completed','failed'];
    $status = in_array($saved['status'] ?? null, $statuses, true) ? $saved['status'] : 'queued';
    $progress = $saved['progress'] ?? null;
    $state = ['id'=>$request['id'], 'title'=>$request['title'] ?? '', 'status'=>$status,
        'stage'=>is_string($saved['stage'] ?? null) ? mb_substr_safe($saved['stage'], 200) : '',
        'progress'=>is_numeric($progress) && is_finite((float)$progress) && $progress >= 0 && $progress <= 100 ? (float)$progress : null,
        'candidates'=>shorts_candidates($saved['candidates'] ?? null)];
    if (in_array($request['requestPhase'] ?? null, ['download','analysis'], true)) $state['requestPhase'] = $request['requestPhase'];
    if (shorts_queue_id($request['sourceJobId'] ?? null)) $state['sourceJobId'] = $request['sourceJobId'];
    // Rerender intent is final-production consent before cache materialization.
    $intent = shorts_json($path . '/rerender-intent.json');
    $state['rerenderPending'] = is_array($intent) && ($intent['sourceId'] ?? null) === ($request['cloneFromJobId'] ?? null)
        && in_array($status, ['queued','analyzing','awaiting_selection','rendering'], true);
    $final = $state['rerenderPending'] || ($request['phase'] ?? '') !== 'analyze' || shorts_json($path . '/selection.json') !== null;
    $state['productionPhase'] = $final ? 'final' : 'analysis';
    $state['finalProducing'] = $final && in_array($status, ['queued','rendering','awaiting_selection'], true);
    // Analysis percentages are not final-render measurements during the handoff.
    if ($state['finalProducing']) {
        $reported = $saved['progress'] ?? null;
        if ($status === 'awaiting_selection' || !is_numeric($reported) || !is_finite((float)$reported)
            || (float)$reported < 0 || (float)$reported > 100) $state['progress'] = null;
    }
    if (file_exists($path . '/delete-request.json') || is_link($path . '/delete-request.json')) {
        $state['finalProducing'] = false;
        $deletion = shorts_json($path . '/delete-request.json') ?? [];
        if (($deletion['id'] ?? null) === $request['id'] && ($deletion['deleteOutputs'] ?? false) === true) {
            $state['status'] = 'canceled'; $state['progress'] = null; $state['stage'] = '';
        }
    }
    if (is_string($saved['error'] ?? null)) $state['error'] = mb_substr_safe($saved['error'], 1000);
    foreach ($state['candidates'] as &$candidate) {
        $file = $path . '/' . $candidate['previewFile'];
        if (is_link($file) || !is_file($file) || filesize($file) < 1) { $state['candidates'] = []; break; }
        $base = $path . '/candidate-captions';
        $file = $base . '/' . $candidate['id'] . '.json';
        if (is_link($base) || is_link($file)) { $state['candidates'] = []; break; }
        if (file_exists($file)) {
            $correction = shorts_json($file, 1048576);
            $captions = shorts_captions($correction['captions'] ?? null, $candidate['durationSeconds']);
            $revision = shorts_captions_revision($correction['captionsRevision'] ?? null);
            if (($correction['candidateId'] ?? null) !== $candidate['id'] || $captions === null || $revision === null) { $state['candidates'] = []; break; }
            $candidate['captions'] = $captions; $candidate['captionsRevision'] = $revision;
            $candidate['captionsStored'] = true;
        }
    }
    unset($candidate);
    $state['autoUploadYoutube'] = ($saved['autoUploadYoutube'] ?? false) === true;
    if (is_array($saved['youtubeUpload'] ?? null)) {
        $upload = $saved['youtubeUpload'];
        $state['youtubeUpload'] = ['status'=>in_array($upload['status'] ?? null,
            ['pending','uploading','uploaded','failed','not_configured','disabled'], true) ? $upload['status'] : 'pending'];
        if (is_string($upload['error'] ?? null)) $state['youtubeUpload']['error'] = mb_substr_safe($upload['error'], 1000);
        if (is_string($upload['videoId'] ?? null) && preg_match('/\A[A-Za-z0-9_-]{11}\z/D', $upload['videoId'])) $state['youtubeUpload']['videoId'] = $upload['videoId'];
    }
    return $state;
}
// Only persisted timestamps count; never derive completion age from now or file mtime.
function shorts_queue_visible(string $path, array $state, ?int $now = null): bool {
    if ($state['status'] !== 'completed') return true;
    if (file_exists($path . '/dismissed.json') || is_link($path . '/dismissed.json')) return false;
    $saved = shorts_json($path . '/status.json') ?? [];
    $value = array_key_exists('completedAt', $saved) ? $saved['completedAt'] : ($saved['updatedAt'] ?? null);
    $timestamp = null;
    if (is_string($value) && preg_match('/\A\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})\z/D', $value)) {
        $parsed = date_parse($value);
        if (!$parsed['warning_count'] && !$parsed['error_count']) $timestamp = strtotime($value);
    }
    return $timestamp === null || $timestamp === false || ($now ?? time()) - $timestamp < 86400;
}
function mb_substr_safe(string $value, int $limit): string {
    return preg_match('//u', $value) ? implode('', array_slice(preg_split('//u', $value, -1, PREG_SPLIT_NO_EMPTY), 0, $limit)) : '';
}
const SHORTS_BACKGROUNDS = [
    'lighting-001',
    'lighting-002',
    'lighting-003',
    'lighting-004',
    'lighting-005',
    'lighting-006',
    'lighting-007',
    'sky', 'mountains', 'forest', 'river', 'sea', 'light', 'prayer', 'bible',
    'sky-003',
    'sky-004',
    'sky-005',
    'sky-007',
    'sky-008',
    'sky-009',
    'sky-011',
    'sky-012',
    'sky-013',
    'sky-014',
    'sky-015',
    'sky-020',
    'sky-021',
    'sky-023',
    'sky-024',
    'sky-026',
    'sky-027',
    'sky-028',
    'sky-029',
    'sky-030',
    'sky-031',
    'sky-032',
    'mountains-002',
    'mountains-005',
    'mountains-006',
    'mountains-007',
    'mountains-008',
    'mountains-009',
    'mountains-027',
    'mountains-028',
    'mountains-030',
    'mountains-031',
    'forest-001',
    'forest-002',
    'forest-003',
    'forest-006',
    'forest-007',
    'forest-008',
    'forest-010',
    'forest-014',
    'forest-015',
    'forest-016',
    'forest-017',
    'forest-018',
    'forest-019',
    'forest-020',
    'forest-021',
    'forest-022',
    'forest-024',
    'forest-025',
    'forest-026',
    'forest-027',
    'forest-028',
    'forest-029',
    'forest-030',
    'forest-031',
    'forest-032',
    'river-023',
    'river-024',
    'river-025',
    'river-027',
    'sea-002',
    'sea-003',
    'sea-005',
    'sea-007',
    'sea-008',
    'sea-009',
    'sea-010',
    'sea-017',
    'sea-018',
    'sea-021',
    'sea-024',
    'sea-026',
    'sea-027',
    'light-001',
    'light-002',
    'light-003',
    'light-004',
    'light-006',
    'light-007',
    'light-008',
    'light-018',
    'light-020',
    'light-021',
    'light-023',
    'light-024',
    'light-026',
    'light-027',
];

function shorts_body_preview(string $path, $revision): ?array {
    if (!shorts_queue_id($revision) || is_link($path . '/body-previews')) return null;
    $dir = $path . '/body-previews/' . $revision;
    if (is_link($dir) || !is_dir($dir)) return null;
    $request = shorts_json($dir . '/request.json');
    if (!$request || ($request['revision'] ?? null) !== $revision) return null;
    $status = shorts_json($dir . '/status.json') ?? [];
    $state = ($status['revision'] ?? null) === $revision ? ($status['status'] ?? 'queued') : 'queued';
    if (!in_array($state, ['queued','rendering','completed','failed'], true)) $state = 'failed';
    if ($state === 'completed' && (is_link($dir . '/preview.mp4') || !is_file($dir . '/preview.mp4') || filesize($dir . '/preview.mp4') < 1)) $state = 'failed';
    return ['request'=>$request, 'revision'=>$revision, 'status'=>$state,
        'bodyDurationSeconds'=>$state === 'completed' && shorts_positive_duration($status['bodyDurationSeconds'] ?? null)
            ? (float)$status['bodyDurationSeconds'] : null,
        'error'=>is_string($status['error'] ?? null) ? mb_substr_safe($status['error'], 1000) : ''];
}
function shorts_body_matches(array $preview, array $selection): bool {
    $request = $preview['request'];
    return $preview['status'] === 'completed'
        && ($request['candidateId'] ?? null) === ($selection['candidateIds'][0] ?? null)
        && (float)($request['speed'] ?? 0) === $selection['speed']
        && ($request['removeSilence'] ?? null) === ($selection['removeSilence'] ?? null)
        && ($request['backgroundId'] ?? null) === $selection['backgroundId']
        && ($request['musicId'] ?? null) === $selection['musicId']
        && shorts_music_start(array_key_exists('musicStartSeconds', $request) ? $request['musicStartSeconds'] : 0) !== null
        && shorts_music_start(array_key_exists('musicStartSeconds', $request) ? $request['musicStartSeconds'] : 0)
            === shorts_music_start(array_key_exists('musicStartSeconds', $selection) ? $selection['musicStartSeconds'] : 0)
        && shorts_music_volume(array_key_exists('musicVolume', $request) ? $request['musicVolume'] : 0.25) !== null
        && shorts_music_volume(array_key_exists('musicVolume', $request) ? $request['musicVolume'] : 0.25)
            === shorts_music_volume(array_key_exists('musicVolume', $selection) ? $selection['musicVolume'] : 0.25)
        && ($request['candidateOverrides'] ?? []) == ($selection['candidateOverrides'] ?? []);
}
