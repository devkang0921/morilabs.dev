<?php
// Project paths are always account-scoped; callers hold the shared account lock.
function shorts_project_default(): array {
    return ['title'=>'', 'endingTexts'=>[], 'fontId'=>'nanum-barun-gothic', 'endingTextAlign'=>'left', 'backgroundId'=>null, 'introEnabled'=>true,
        'endingEnabled'=>true, 'storyboardOrder'=>['intro','body'], 'step'=>1, 'sourceType'=>'youtube'];
}
function shorts_project_path(string $base, $id): ?string {
    if (!shorts_queue_id($id) || is_link($base . '/projects')) return null;
    $path = $base . '/projects/' . $id;
    return !is_link($path) && is_dir($path) ? $path : null;
}
function shorts_project_read(string $base, $id): ?array {
    $path = shorts_project_path($base, $id);
    $draft = $path ? shorts_json($path . '/draft.json') : null;
    if (!$draft || ($draft['projectId'] ?? null) !== $id) return null;
    $reference = shorts_ai_reference($draft['aiDesign'] ?? null);
    unset($draft['aiDesign']);
    if ($reference) $draft['aiDesign'] = $reference;
    return $draft;
}
function shorts_project_save(string $path, array &$draft): void {
    // Completed preparation stays valid when only the viewing step changes.
    // Pending results and real content edits retain the strict revision guard.
    $prep = $draft['reviewPreparation'] ?? null;
    if (is_array($prep) && ($prep['state'] ?? '') === 'ready'
        && function_exists('shorts_review_context')) {
        $previous = shorts_json($path . '/draft.json');
        $savedPrep = $previous['reviewPreparation'] ?? null;
        if (is_array($savedPrep) && $savedPrep === $prep
            && ($previous['projectRevision'] ?? null) === ($draft['projectRevision'] ?? null)) {
            $comparison = $draft;
            $comparison['step'] = $previous['step'] ?? 1;
            if (is_string($prep['contextHash'] ?? null)
                && hash_equals($prep['contextHash'], shorts_review_context($comparison))) {
                $draft['reviewPreparation']['projectRevision'] = ($draft['projectRevision'] ?? 0) + 1;
                $draft['reviewPreparation']['contextHash'] = shorts_review_context($draft);
            }
        }
    }
    $draft['projectRevision'] = ($draft['projectRevision'] ?? 0) + 1;
    $reference = shorts_ai_reference($draft['aiDesign'] ?? null);
    if ($reference && $reference['status'] === 'queued'
        && $reference['projectRevision'] !== $draft['projectRevision']) {
        $draft['aiDesign']['status'] = 'stale';
    }
    if (is_array($draft['reviewPreparation'] ?? null)
        && in_array($draft['reviewPreparation']['state'] ?? '', ['analysis','recommendation','design','ready'], true)
        && ($draft['reviewPreparation']['projectRevision'] ?? null) !== $draft['projectRevision']) {
        $draft['reviewPreparation']['state'] = 'stale';
        $draft['reviewPreparation']['error'] = '프로젝트가 변경되어 자동 적용을 중단했습니다. 기존 편집을 유지합니다.';
    }
    $draft['updatedAt'] = gmdate('Y-m-d\TH:i:s\Z');
    shorts_atomic($path . '/draft.json', $draft);
}
function shorts_project_create(string $base, array $draft = [], ?string $root = null, ?string $owner = null): array {
    $id = bin2hex(random_bytes(16));
    $path = $base . '/projects/' . $id;
    if (!mkdir($path, 0700)) throw new RuntimeException('project create');
    $draft = array_merge(shorts_project_default(), $draft);
    $draft['projectId'] = $id;
    $draft['projectRevision'] = 0;
    $draft['createdAt'] = gmdate('Y-m-d\TH:i:s\Z');
    shorts_project_save($path, $draft);
    if ($root !== null && $owner !== null) shorts_project_prune($base, $root, $owner, $id);
    return $draft;
}
function shorts_project_migrate(string $base, string $owner): void {
    $projects = $base . '/projects';
    if (is_link($projects) || (!is_dir($projects) && !mkdir($projects, 0700))) throw new RuntimeException('projects path');
    $legacy = shorts_json($base . '/draft.json');
    if (!$legacy) return;
    // Deterministic destination makes interrupted migrations repeatable without duplicates.
    $id = substr(hash('sha256', 'legacy-project:' . $owner), 0, 32);
    $path = $projects . '/' . $id;
    if (is_link($path) || (!is_dir($path) && !mkdir($path, 0700))) throw new RuntimeException('migration path');
    if (!shorts_project_read($base, $id)) {
        $source = $base . '/source';
        if (is_link($source)) throw new RuntimeException('legacy source');
        if (is_file($source)) {
            if (is_link($path . '/source') || !copy($source, $path . '/source')) throw new RuntimeException('migration source');
            chmod($path . '/source', 0600);
        }
        $legacy['projectId'] = $id;
        $legacy['projectRevision'] = 0;
        $legacy['jobIds'] = shorts_queue_id($legacy['id'] ?? null) ? [$legacy['id']] : [];
        $legacy['createdAt'] = gmdate('Y-m-d\TH:i:s\Z');
        shorts_project_save($path, $legacy);
    }
    // Only remove the legacy copies after the complete new draft is durable.
    if (is_file($base . '/source') && !unlink($base . '/source')) throw new RuntimeException('migration cleanup');
    if (!unlink($base . '/draft.json')) throw new RuntimeException('migration cleanup');
}
function shorts_project_list(string $base, string $root, string $owner): array {
    $items = [];
    foreach (@scandir($base . '/projects') ?: [] as $id) {
        $draft = shorts_project_read($base, $id);
        if (!$draft) continue;
        $state = null;
        $job = shorts_job($root, $draft['id'] ?? null, $owner);
        if ($job) $state = shorts_job_state($root . '/' . $job['id'], $job);
        $deleting = isset($draft['deleteRequestedAt']);
        $pending = $deleting && ($draft['deleteCleanupComplete'] ?? false) !== true;
        $deleteError = '';
        if ($deleting) {
            foreach ($draft['jobIds'] ?? [] as $jobId) {
                $job = shorts_job($root, $jobId, $owner);
                if (!$job) continue;
                $status = shorts_json($root . '/' . $jobId . '/status.json') ?? [];
                if (($status['status'] ?? '') !== 'deleted') $pending = true;
                if (($status['status'] ?? '') === 'failed' && is_string($status['error'] ?? null)) $deleteError = $status['error'];
            }
        }
        $step = [1=>1, 2=>3, 3=>2, 4=>4][$draft['step'] ?? 1] ?? 1;
        if (in_array($state['status'] ?? '', ['queued','analyzing'], true)) $step = 2;
        if (($state['status'] ?? '') === 'awaiting_selection') {
            $step = isset($draft['selection']) ? max(3, $step) : 2;
        }
        if (in_array($state['status'] ?? '', ['rendering','completed'], true)) $step = 4;
        $items[] = ['projectId'=>$id, 'title'=>$draft['title'] ?: '제목 없는 프로젝트',
            'updatedAt'=>$draft['updatedAt'] ?? '', 'step'=>$step,
            'status'=>$deleting ? ($pending ? 'deleting' : 'deleted') : ($state['status'] ?? 'draft'),
            'preparationState'=>$draft['reviewPreparation']['state'] ?? null,
            'error'=>$deleteError, 'projectRevision'=>$draft['projectRevision'] ?? 0];
    }
    usort($items, fn($a, $b) => strcmp($b['updatedAt'], $a['updatedAt']));
    return $items;
}
function shorts_project_delete(string $base, string $root, string $owner, array &$draft): bool {
    $path = shorts_project_path($base, $draft['projectId']);
    if (!$path) throw new RuntimeException('project path');
    $jobs = $draft['jobIds'] ?? [];
    if (shorts_queue_id($draft['id'] ?? null)) $jobs[] = $draft['id'];
    // Recover associations if a request published just before its draft save failed.
    foreach (@scandir($root) ?: [] as $id) {
        $job = shorts_job($root, $id, $owner);
        if ($job && ($job['projectId'] ?? null) === $draft['projectId']) $jobs[] = $id;
    }
    $jobs = array_values(array_unique($jobs));
    foreach ($jobs as $id) {
        $job = shorts_job($root, $id, $owner);
        if (!$job) continue;
        if (isset($job['projectId']) && $job['projectId'] !== $draft['projectId']) throw new RuntimeException('project association');
    }
    $draft['jobIds'] = $jobs;
    $draft['deleteRequestedAt'] = $draft['deleteRequestedAt'] ?? gmdate('Y-m-d\TH:i:s\Z');
    shorts_project_save($path, $draft);
    foreach ($jobs as $id) {
        if (!shorts_job($root, $id, $owner)) continue;
        $marker = $root . '/' . $id . '/delete-request.json';
        if (is_link($marker)) throw new RuntimeException('delete marker');
        if (!file_exists($marker)) shorts_atomic($marker, ['id'=>$id, 'requestedAt'=>$draft['deleteRequestedAt']]);
    }
    // PHP owns only this draft's uploaded source. Never traverse job caches or symlinks.
    if (is_link($path . '/source')) throw new RuntimeException('draft source');
    if (is_file($path . '/source') && !unlink($path . '/source')) throw new RuntimeException('draft source delete');
    $draft = array_intersect_key($draft, array_flip(['projectId','projectRevision','createdAt','updatedAt','deleteRequestedAt','jobIds']));
    $draft['title'] = ''; // Drop design/content once the cleanup intent is durable.
    $draft['deleteCleanupComplete'] = true;
    shorts_project_save($path, $draft);
    return count($jobs) > 0;
}
// Resolve the owning project's durable analysis order, never the currently open project.
function shorts_project_retained_completion(string $root, string $id): bool {
    $deletion = shorts_json($root . '/' . $id . '/delete-request.json');
    $state = shorts_json($root . '/' . $id . '/status.json');
    return is_array($deletion) && ($deletion['id'] ?? null) === $id
        && ($deletion['deleteOutputs'] ?? false) === false
        && ($state['protectedCompleted'] ?? false) === true;
}
function shorts_project_clone_history(string $base, string $root, string $owner, array $selected, int &$unavailable = 0): array {
    $original = null;
    foreach (@scandir($base . '/projects') ?: [] as $projectId) {
        $candidate = shorts_project_read($base, $projectId);
        if (!$candidate) continue;
        if (($selected['projectId'] ?? null) === $projectId
            || (!isset($selected['projectId']) && in_array($selected['id'],
                array_merge($candidate['jobIds'] ?? [], [$candidate['id'] ?? null]), true))) {
            $original = $candidate;
            break;
        }
    }
    $path = $original ? shorts_project_path($base, $original['projectId']) : null;
    $entries = $original ? shorts_project_usage($path, $original, $root, $owner)['analyses'] : [];
    if (!$entries) $entries = [['id'=>$selected['id'], 'batch'=>1]];
    if (!in_array($selected['id'], array_column($entries, 'id'), true)) admin_fail(409, '원본 분석 이력을 확인해 주세요.');
    $history = [];
    foreach ($entries as $index => $entry) {
        $id = $entry['id'] ?? null;
        $job = shorts_job($root, $id, $owner);
        // Deleted batches are unavailable, not forever-restoring work. Never recreate them.
        $rawState = is_string($id) && shorts_queue_id($id) ? shorts_json($root . '/' . $id . '/status.json') : null;
        if (!$job && ($rawState['status'] ?? null) === 'deleted') { $unavailable++; continue; }
        $retained = $job && shorts_project_retained_completion($root, $id);
        if (!$job || isset($history[$id])
            || ($original && isset($job['projectId']) && $job['projectId'] !== $original['projectId'])
            || (!$retained && (file_exists($root . '/' . $id . '/delete-request.json')
                || is_link($root . '/' . $id . '/delete-request.json')
                || !in_array(shorts_job_state($root . '/' . $id, $job)['status'], ['awaiting_selection','completed'], true)))) {
            admin_fail(409, '원본 분석 이력이 준비되지 않았거나 삭제 중입니다.');
        }
        $saved = $path ? shorts_json($path . '/history/' . $id . '.json') : null;
        if ($original && ($original['id'] ?? null) === $id) $saved = $original;
        $history[$id] = ['job'=>$job, 'draft'=>$saved, 'batch'=>$entry['batch'] ?? $index + 1];
    }
    return $history;
}
function shorts_review_source_job(string $root, string $reviewId, string $owner): ?array {
    if (!shorts_bundle(SHORTS_ROOT, $reviewId)) return null;
    $meta = shorts_json(SHORTS_ROOT . '/' . $reviewId . '/review.json', 16384) ?? [];
    $manifest = shorts_json(SHORTS_ROOT . '/' . $reviewId . '/manifest.json') ?? [];
    foreach ([$meta['sourceJobId'] ?? null, $manifest['parentId'] ?? null] as $id) {
        $job = shorts_job($root, $id, $owner);
        if ($job) return $job;
    }
    foreach (@scandir($root) ?: [] as $id) {
        $job = shorts_job($root, $id, $owner);
        if (!$job) continue;
        $state = shorts_json($root . '/' . $id . '/status.json') ?? [];
        foreach ($state['results'] ?? [] as $result) {
            if (is_array($result) && ($result['id'] ?? null) === $reviewId) return $job;
        }
        if ($id === $reviewId) return $job;
    }
    return null;
}

function shorts_ai_directories(string $base): array {
    if (is_link($base) || !is_dir($base)) return [];
    $paths = [];
    foreach (@scandir($base) ?: [] as $revision) {
        if (shorts_queue_id($revision) && !is_link($base . '/' . $revision) && is_dir($base . '/' . $revision)) $paths[] = $base . '/' . $revision;
    }
    return $paths;
}
// Durable attempt ledger is separate from replaceable/resettable editor state.
function shorts_project_usage(string $path, array $draft, string $root, string $owner): array {
    $usage = shorts_json($path . '/usage.json');
    if ($usage !== null) {
        if (!is_array($usage['analyses'] ?? null) || !array_is_list($usage['analyses'])
            || !is_array($usage['designs'] ?? null) || !array_is_list($usage['designs'])) throw new RuntimeException('usage');
        return $usage;
    }
    if (file_exists($path . '/usage.json') || is_link($path . '/usage.json')) throw new RuntimeException('usage');
    $usage = ['analyses'=>[], 'designs'=>[]];
    foreach (array_unique(array_merge($draft['jobIds'] ?? [], isset($draft['id']) ? [$draft['id']] : [])) as $id) {
        $job = shorts_job($root, $id, $owner);
        if (!$job || ($job['requestPhase'] ?? '') === 'download') continue;
        $usage['analyses'][] = ['id'=>$id, 'sourceJobId'=>$job['sourceJobId'] ?? $id,
            'cloneFromJobId'=>$job['cloneFromJobId'] ?? null, 'batch'=>count($usage['analyses']) + 1, 'createdAt'=>$job['createdAt'] ?? $draft['createdAt'] ?? ''];
        foreach (shorts_ai_directories($root . '/' . $id . '/ai-design') as $dir) {
            $request = shorts_json($dir . '/request.json');
            if ($request && ($request['projectId'] ?? null) === $draft['projectId']) {
                $usage['designs'][] = ['id'=>$id, 'revision'=>$request['revision']];
            }
        }
    }
    return $usage;
}
function shorts_project_usage_fields(array &$draft, array $usage): void {
    $draft['analysisUsed'] = shorts_paid_analysis_count($usage);
    $draft['aiDesignUsed'] = count($usage['designs']);
    $draft['analysisHistory'] = $usage['analyses'];
}
function shorts_project_snapshot(string $path, array $draft): void {
    if (!shorts_queue_id($draft['id'] ?? null)) return;
    $dir = $path . '/history';
    if (is_link($dir) || (!is_dir($dir) && !mkdir($dir, 0700))) throw new RuntimeException('history');
    // Store editing state only; usage and current optimistic revision never roll back.
    unset($draft['projectRevision'], $draft['analysisUsed'], $draft['aiDesignUsed'], $draft['analysisHistory'], $draft['jobIds']);
    if (isset($draft['aiDesign'])) $draft['aiDesign']['status'] = 'stale';
    shorts_atomic($dir . '/' . $draft['id'] . '.json', $draft);
}

// Server-owned reference. Client draft saves must never create or revive an AI request.
function shorts_ai_reference($value): ?array {
    if (!is_array($value) || !shorts_queue_id($value['id'] ?? null)
        || !shorts_queue_id($value['revision'] ?? null)
        || !in_array($value['candidateId'] ?? null, ['1','2','3'], true)
        || !is_int($value['captionsRevision'] ?? null) || $value['captionsRevision'] < 0
        || !is_int($value['projectRevision'] ?? null) || $value['projectRevision'] < 0
        || !in_array($value['status'] ?? null, ['queued','applied','stale'], true)) return null;
    return array_intersect_key($value, array_flip([
        'id','revision','candidateId','captionsRevision','projectRevision','status'
    ]));
}
function shorts_ai_result($value, array $music): ?array {
    if (!is_array($value) || !in_array($value['backgroundId'] ?? null, SHORTS_BACKGROUNDS, true)
        || !is_string($value['musicId'] ?? null)
        || (!is_int($value['musicStartSeconds'] ?? null) && !is_float($value['musicStartSeconds'] ?? null))) return null;
    $index = array_search($value['musicId'], array_column($music, 'id'), true);
    $start = shorts_music_start($value['musicStartSeconds']);
    if ($index === false || $start === null) return null;
    if ($value['musicId'] === 'none') {
        if ($start !== 0.0) return null;
    } elseif (!shorts_positive_duration($music[$index]['durationSeconds'] ?? null)
        || $start >= $music[$index]['durationSeconds']) return null;
    $texts = $value['endingTexts'] ?? null;
    $photos = $value['endingBackgroundIds'] ?? null;
    if (!is_array($texts) || !array_is_list($texts) || count($texts) < 2 || count($texts) > 3
        || !is_array($photos) || !array_is_list($photos) || count($photos) !== count($texts)) return null;
    foreach ($texts as $index => $text) {
        if (!is_string($text) || preg_match('/[가-힣ㄱ-ㅎㅏ-ㅣ]/u', $text) !== 1
            || preg_match_all('/./us', $text) > 300 || shorts_ending_text($text) === null
            || shorts_ending_title(shorts_ending_parts($text)['title']) === null
            || !in_array($photos[$index], SHORTS_BACKGROUNDS, true)) return null;
        $texts[$index] = trim($text);
    }
    if (!is_string($value['reason'] ?? null) || preg_match_all('/./us', $value['reason']) === false
        || preg_match_all('/./us', $value['reason']) > 500
        || !is_string($value['model'] ?? null)
        || preg_match('/\A[a-zA-Z0-9][a-zA-Z0-9.\/:_-]{0,99}\z/D', $value['model']) !== 1) return null;
    return ['backgroundId'=>$value['backgroundId'], 'musicId'=>$value['musicId'], 'musicStartSeconds'=>$start,
        'endingTexts'=>$texts, 'endingBackgroundIds'=>$photos, 'reason'=>$value['reason'], 'model'=>$value['model']];
}
function shorts_ai_design(string $path, $revision, array $music): ?array {
    if (!shorts_queue_id($revision) || is_link($path . '/ai-design')) return null;
    $dir = $path . '/ai-design/' . $revision;
    if (is_link($dir) || !is_dir($dir)) return null;
    $request = shorts_json($dir . '/request.json');
    if (!$request || ($request['revision'] ?? null) !== $revision
        || !shorts_queue_id($request['projectId'] ?? null)
        || !in_array($request['candidateId'] ?? null, ['1','2','3'], true)
        || !is_int($request['captionsRevision'] ?? null) || $request['captionsRevision'] < 0
        || !is_int($request['projectRevision'] ?? null) || $request['projectRevision'] < 0
        || !is_array($request['candidateOverrides'] ?? null) || !array_is_list($request['candidateOverrides'])) return null;
    $raw = shorts_json($dir . '/status.json');
    $status = $raw === null && !file_exists($dir . '/status.json') && !is_link($dir . '/status.json') ? 'queued' : ($raw['status'] ?? 'failed');
    if ($raw !== null && ($raw['revision'] ?? null) !== $revision) $status = 'failed';
    if (!in_array($status, ['queued','processing','completed','failed'], true)) $status = 'failed';
    $result = $status === 'completed' ? shorts_ai_result($raw['result'] ?? null, $music) : null;
    if ($status === 'completed' && !$result) $status = 'failed';
    $response = ['request'=>$request, 'revision'=>$revision, 'status'=>$status];
    if ($result) $response['result'] = $result;
    // Translate only fixed, authored codes; never relay worker diagnostics or prompts.
    if ($status === 'failed') {
        $knownErrors = [
            '설교 전체 문맥이 AI 디자인 입력 한도를 초과했습니다. 문맥을 임의로 생략하지 않았습니다.'
                => 'AI 자동화 실패 · 설교 문맥의 입력 한도를 초과해 요청하지 못했습니다. 기존 배경·음악·엔딩은 유지됩니다.',
        ];
        $error = $raw['error'] ?? null;
        $response['error'] = is_string($error) && isset($knownErrors[$error]) ? $knownErrors[$error]
            : 'AI 결과를 확인하지 못했습니다. 기존 설정은 유지되었습니다. 다시 요청해 주세요.';
    }
    return $response;
}
function shorts_ai_apply(array $draft, array $result): array {
    $draft['backgroundId'] = $result['backgroundId'];
    $draft['introBackgroundId'] = $result['backgroundId'];
    $endingParts = array_map('shorts_ending_parts', $result['endingTexts']);
    $draft['endingTitles'] = array_column($endingParts, 'title');
    $draft['endingTexts'] = array_column($endingParts, 'body');
    $draft['endingBackgroundIds'] = $result['endingBackgroundIds'];
    $draft['endingEnabled'] = true;
    $count = count($result['endingTexts']);
    foreach (['endingFontIds'=>null, 'endingFontSizes'=>54, 'endingDurations'=>null, 'endingTransitions'=>null] as $key => $default) {
        $draft[$key] = array_slice(array_pad($draft[$key] ?? [], $count, $default), 0, $count);
    }
    $valid = array_merge(($draft['introEnabled'] ?? true) ? ['intro','body'] : ['body'],
        array_map(fn($index) => 'ending-' . $index, range(0, $count - 1)));
    $order = array_values(array_filter($draft['storyboardOrder'] ?? [], fn($token) => in_array($token, $valid, true)));
    $draft['storyboardOrder'] = array_merge($order, array_values(array_diff($valid, $order)));
    $selection = $draft['selection'];
    if (($selection['backgroundId'] ?? null) !== $result['backgroundId']
        || ($selection['musicId'] ?? null) !== $result['musicId']
        || shorts_music_start($selection['musicStartSeconds'] ?? 0) !== $result['musicStartSeconds']) {
        unset($selection['bodyPreviewRevision']);
    }
    foreach (['backgroundId','musicId','musicStartSeconds'] as $key) $selection[$key] = $result[$key];
    $draft['selection'] = $selection;
    $draft['aiDesign']['status'] = 'applied';
    return $draft;
}

// Caller holds the account lock. Tombstones are retained for worker cleanup and stale-save denial.
function shorts_project_prune(string $base, string $root, string $owner, ?string $keepId = null): void {
    $drafts = [];
    foreach (@scandir($base . '/projects') ?: [] as $id) {
        $draft = shorts_project_read($base, $id);
        if ($draft && !isset($draft['deleteRequestedAt'])) $drafts[] = $draft;
    }
    usort($drafts, function ($a, $b) {
        $order = strcmp($a['createdAt'] ?? $a['updatedAt'] ?? '', $b['createdAt'] ?? $b['updatedAt'] ?? '');
        return $order ?: strcmp($a['projectId'], $b['projectId']);
    });
    $excess = count($drafts) - 30;
    foreach ($drafts as $draft) {
        if ($excess <= 0) break;
        if ($draft['projectId'] === $keepId) continue;
        shorts_project_delete($base, $root, $owner, $draft);
        $excess--;
    }
}

function shorts_paid_analysis_count(array $usage): int {
    return count(array_filter($usage['analyses'], static fn($entry) => !shorts_queue_id($entry['cloneFromJobId'] ?? null)));
}

// Validate the public automation projection only. Private media and the ledger stay worker-side.
function shorts_automation_source(string $root, string $owner, string $id): ?array {
    $exports = $root . '/.automation-edits';
    $path = $exports . '/' . $id;
    if (!preg_match('/\Aa070feed[a-f0-9]{24}\z/D', $id) || is_link($exports) || !is_dir($exports)
        || is_link($path) || !is_dir($path)) return null;
    $job = shorts_json($path . '/request.json');
    $status = shorts_json($path . '/status.json');
    $selection = shorts_json($path . '/selection.json');
    if (($job['id'] ?? null) !== $id || ($job['owner'] ?? null) !== $owner
        || ($job['phase'] ?? null) !== 'analyze' || ($job['sourceType'] ?? null) !== 'youtube'
        || !is_string($job['sourceVideoId'] ?? null)
        || shorts_youtube_url($job['youtubeUrl'] ?? null) !== 'https://www.youtube.com/watch?v=' . $job['sourceVideoId']
        || ($status['id'] ?? null) !== $id || ($status['status'] ?? null) !== 'completed'
        || !is_array($selection['design'] ?? null) || ($selection['autoUploadYoutube'] ?? null) !== false) return null;
    return ['job'=>$job, 'selection'=>$selection, 'status'=>$status];
}

function shorts_cache_source(string $root, string $owner, $id, string $url): ?array {
    $job = shorts_job($root, $id, $owner);
    if (!$job || ($job['phase'] ?? '') !== 'analyze' || ($job['requestPhase'] ?? '') === 'download'
        || ($job['sourceType'] ?? '') !== 'youtube' || shorts_youtube_url($job['youtubeUrl'] ?? null) !== $url) return null;
    $path = $root . '/' . $id;
    $state = shorts_json($path . '/status.json');
    if (is_link($path . '/delete-request.json')) return null;
    if (file_exists($path . '/delete-request.json')) {
        if (!shorts_project_retained_completion($root, $id)) return null;
    } elseif (!in_array($state['status'] ?? '', ['awaiting_selection','completed'], true)) return null;
    return $job;
}

// Collapse descendants of a single analysis, not independent rounds of the same video.
function shorts_analysis_origin(string $root, string $owner, array $job): string {
    $seen = [];
    while (shorts_queue_id($job['cloneFromJobId'] ?? null)) {
        $parent = $job['cloneFromJobId'];
        if (isset($seen[$parent])) break;
        $seen[$parent] = true;
        $job = shorts_job($root, $parent, $owner);
        if (!$job) return $parent;
    }
    return $job['id'];
}

// Called under the workspace lock on STEP02 entry, never from list/poll requests.
function shorts_restore_video(string $root, string $owner, string $path, array &$draft, array &$usage, array $music): void {
    $url = shorts_youtube_url($draft['youtubeUrl'] ?? null);
    if (!$url || ($draft['sourceType'] ?? '') !== 'youtube' || ($draft['step'] ?? null) !== 3
        || !isset($draft['projectId']) || !trim($draft['title'] ?? '') || !shorts_draft_fields($draft)) return;
    $current = shorts_job($root, $draft['id'] ?? null, $owner);
    if ($current && ($current['requestPhase'] ?? '') === 'download') {
        if (!in_array(shorts_job_state($root . '/' . $current['id'], $current)['status'], ['source_ready','failed'], true)) return;
        $current = null;
    }
    $known = [];
    $local = null;
    foreach ($usage['analyses'] as $entry) {
        $job = shorts_job($root, $entry['id'], $owner);
        if (!$job || shorts_youtube_url($job['youtubeUrl'] ?? null) !== $url) continue;
        $known[shorts_analysis_origin($root, $owner, $job)] = true;
        if (shorts_cache_source($root, $owner, $job['id'], $url)
            || (isset($job['cloneFromJobId']) && in_array(shorts_job_state($root . '/' . $job['id'], $job)['status'], ['queued','analyzing'], true))) $local = $job;
    }
    $rounds = [];
    foreach (scandir($root) ?: [] as $id) {
        $job = shorts_cache_source($root, $owner, $id, $url);
        if (!$job) continue;
        $origin = shorts_analysis_origin($root, $owner, $job);
        if (isset($known[$origin]) || isset($rounds[$origin]) && $origin !== $id) continue;
        $rounds[$origin] = ['job'=>$job];
    }
    $exports = $root . '/.automation-edits';
    if (admin_has_automation_role() && !is_link($exports) && is_dir($exports)) {
        foreach (scandir($exports) ?: [] as $id) {
            if (isset($known[$id]) || isset($rounds[$id])) continue;
            $export = shorts_automation_source($root, $owner, $id);
            if ($export && shorts_youtube_url($export['job']['youtubeUrl']) === $url)
                $rounds[$id] = ['job'=>$export['job'], 'automation'=>true];
        }
    }
    if (!$current && $local && empty($draft['selection'])) {
        $draft['id'] = $local['id'];
        $draft['sourceJobId'] = $local['sourceJobId'] ?? $local['id'];
        if (isset($local['cloneFromJobId'])) $draft['cloneFromJobId'] = $local['cloneFromJobId'];
        $draft['sourceReady'] = (bool)shorts_cache_source($root, $owner, $local['id'], $url);
        $current = $local;
        if (!$rounds) shorts_project_save($path, $draft);
    }
    if (!$rounds) return;
    usort($rounds, static fn($a,$b) => ($a['job']['analysisBatch'] ?? 1) <=> ($b['job']['analysisBatch'] ?? 1));
    $history = [];
    foreach ($rounds as $entry) {
        $entry['batch'] = count($usage['analyses']) + count($history) + 1;
        $history[$entry['job']['id']] = $entry;
    }
    $activate = !$current && empty($draft['selection']) ? array_key_last($history) : null;
    shorts_publish_clones($root, $owner, $path, $draft, $usage, $history, $activate, $music, true);
}

function shorts_publish_clones(string $root, string $owner, string $copyPath, array &$copy, array &$cloneUsage,
    array $cloneHistory, ?string $oldId, array $music, bool $import = false): void {
    $unavailable = $copy['unavailableAnalyses'] ?? 0;
    $publications = [];
    $copy['jobIds'] ??= [];
    foreach ($cloneHistory as $sourceId => $entry) {
        $cloneId = bin2hex(random_bytes(16));
        $settings = ($import || $sourceId === $oldId) ? $copy
            : array_merge(shorts_draft_fields($entry['job']), $entry['draft'] ?? []);
        // Editing snapshots retain design/selection, but never old identity, paid work or preview state.
        $snapshot = shorts_draft_fields($settings);
        $priorSelection = $import ? [] : ($settings['selection'] ?? []);
        unset($priorSelection['bodyPreviewRevision']);
        // Cache clones preserve correction files and their revisions unchanged.
        $restoredSelection = shorts_selection($priorSelection, $music);
        if ($restoredSelection) $snapshot['selection'] = $restoredSelection;
        $snapshot = array_merge($snapshot, ['id'=>$cloneId, 'projectId'=>$copy['projectId'],
            'cloneFromJobId'=>$sourceId, 'sourceJobId'=>$cloneId, 'autoUploadYoutube'=>false,
            'unavailableAnalyses'=>$unavailable, 'step'=>3]);
        $staging = $root . '/.upload-' . $cloneId . '-' . bin2hex(random_bytes(8));
        if (!mkdir($staging, 0700)) throw new RuntimeException('clone staging');
        // Deliberately no requestPhase: this is cache-only, not a paid analysis request.
        $request = array_merge(shorts_draft_fields($snapshot), ['id'=>$cloneId, 'owner'=>$owner,
            'projectId'=>$copy['projectId'], 'phase'=>'analyze', 'cloneFromJobId'=>$sourceId,
            'analysisBatch'=>$entry['batch'], 'autoUploadYoutube'=>false]);
        if (!empty($entry['automation'])) {
            $request['analysisBatch'] = 1;
            $request['cloneFromAutomation'] = true;
            $snapshot['cloneFromAutomation'] = true;
        }
        shorts_atomic($staging . '/request.json', $request);
        shorts_project_snapshot($copyPath, $snapshot);
        $publications[$staging] = $root . '/' . $cloneId;
        $copy['jobIds'][] = $cloneId;
        $cloneUsage['analyses'][] = ['id'=>$cloneId, 'sourceJobId'=>$cloneId,
            'cloneFromJobId'=>$sourceId, 'batch'=>$entry['batch'], 'createdAt'=>gmdate('Y-m-d\TH:i:s\Z')];
        if ($sourceId === $oldId) {
            $copy['cloneFromJobId'] = $sourceId;
            $copy['sourceReady'] = false;
            if (!empty($entry['automation'])) $copy['cloneFromAutomation'] = true;
            $copy['id'] = $cloneId;
            $copy['sourceJobId'] = $cloneId;
            if ($restoredSelection) $copy['selection'] = $restoredSelection;
        }
    }
    // Persist the complete new identity/history before publishing any immutable worker requests.
    shorts_atomic($copyPath . '/usage.json', $cloneUsage);
    shorts_project_usage_fields($copy, $cloneUsage);
    shorts_project_save($copyPath, $copy);
    foreach ($publications as $staging => $path) {
        if (!rename($staging, $path)) throw new RuntimeException('clone publish');
    }
}
