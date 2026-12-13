<?php
// Shared HTTP/CLI implementation. Callers hold the existing owner workspace lock.
class ShortsReviewException extends RuntimeException {}
function shorts_review_fail(int $status, string $message): void {
    throw new ShortsReviewException($message, $status);
}
function shorts_ai_project_context(string $root, string $owner, array $draft, $id): array {
    $job = shorts_job($root, $id, $owner);
    if (!$job || ($draft['id'] ?? null) !== $id) shorts_review_fail(404, '작업이 없습니다.');
    $path = $root . '/' . $id;
    $state = shorts_job_state($path, $job);
    if ($state['status'] !== 'awaiting_selection' || count($state['candidates']) !== 3
        || file_exists($path . '/selection.json') || is_link($path . '/selection.json')
        || file_exists($path . '/delete-request.json') || is_link($path . '/delete-request.json')) shorts_review_fail(409, '장면 선택 상태에서만 AI를 적용할 수 있습니다.');
    $music = shorts_review_music($root);
    $selection = shorts_selection($draft['selection'] ?? [], $music);
    if (!$selection || count($selection['candidateIds']) !== 1) shorts_review_fail(422, '장면 하나를 먼저 선택하고 저장해 주세요.');
    $candidateId = $selection['candidateIds'][0];
    $index = array_search($candidateId, array_column($state['candidates'], 'id'), true);
    $captionsRevision = $index === false ? null : $state['candidates'][$index]['captionsRevision'];
    if ($captionsRevision === null || ($selection['captionsRevision'] ?? 0) !== $captionsRevision)
        shorts_review_fail(409, '자막이 변경되었습니다. 새로고침 후 다시 요청해 주세요.');
    return compact('path','job','state','selection','candidateId','captionsRevision','music');
}
function shorts_ai_ending_paragraphs(string $text): string {
    // Only generated ending bodies call this; never timed captions or manually entered text.
    return trim(preg_replace('/([.!?。！？][”’」』)]*)\s+(?=\S)/u', "$1\n\n", $text));
}
function shorts_ai_project_apply(string $root, string $owner, string $draftDir, array &$draft, string $id, $revision, bool $preserveTiming = false, bool $persist = true): array {
    extract(shorts_ai_project_context($root, $owner, $draft, $id));
    $projectId = $draft['projectId'];
    $design = shorts_ai_design($path, $revision, $music);
    $ref = shorts_ai_reference($draft['aiDesign'] ?? null);
    if (!$design || !$ref || $ref['revision'] !== $design['revision'] || $ref['status'] !== 'queued'
        || $ref['id'] !== $id || $design['request']['projectId'] !== $projectId
        || $design['request']['projectRevision'] !== $draft['projectRevision']
        || $design['request']['candidateId'] !== $candidateId
        || $design['request']['captionsRevision'] !== $captionsRevision
        || $design['request']['candidateOverrides'] !== shorts_candidate_overrides($state['candidates'], $candidateId))
        shorts_review_fail(409, 'AI 요청 이후 프로젝트·장면·자막이 변경되어 적용하지 않았습니다. 기존 편집을 유지합니다.');
    if ($design['status'] !== 'completed') shorts_review_fail(409, $design['error'] ?? 'AI 응답을 기다리고 있습니다.');
    $updated = shorts_ai_apply($draft, $design['result']);
    if ($preserveTiming) {
        foreach (['introDurationSeconds','endingDurationSeconds','transitionEffect','transitionDurationSeconds'] as $key) {
            if (array_key_exists($key, $draft)) $updated[$key] = $draft[$key];
        }
        foreach (['speed','musicVolume','musicStartSeconds'] as $key) {
            if (array_key_exists($key, $draft['selection'])) $updated['selection'][$key] = $draft['selection'][$key];
        }
        if (!shorts_selection($updated['selection'], $music))
            $updated['selection']['musicId'] = $draft['selection']['musicId'];
    }
    $resetStyle = ($draft['reviewPreparation']['resetEndingStyle'] ?? false) === true
        && ($draft['reviewPreparation']['preparationId'] ?? null) === $design['revision'];
    $updated['endingTextAlign'] = 'left';
    foreach ($updated['endingTexts'] as $index => $text) {
        $updated['endingTexts'][$index] = shorts_ai_ending_paragraphs($text);
        $title = $updated['endingTitles'][$index] ?? '';
        $combined = ($title === '' ? '' : $title . "\n\n") . $updated['endingTexts'][$index];
        if (mb_strlen($combined, 'UTF-8') > 300) shorts_review_fail(422, 'AI 엔딩이 문장 간격을 포함한 300자 제한을 초과했습니다. 기존 설정을 유지합니다.');
        if ($resetStyle) $updated['endingFontIds'][$index] = 'nanum-barun-gothic';
        $updated['endingFontSizes'][$index] = $resetStyle ? 76 : ($draft['endingFontSizes'][$index] ?? 76);
        $updated['endingBackgroundIds'][$index] = $resetStyle ? $design['result']['backgroundId']
            : ($draft['endingBackgroundIds'][$index] ?? $design['result']['backgroundId']);
    }
    if (!shorts_draft_fields($updated) || !shorts_selection($updated['selection'], $music)) shorts_review_fail(422, 'AI 결과가 유효하지 않습니다. 기존 설정을 유지합니다.');
    $draft = $updated;
    if ($persist) shorts_project_save($draftDir, $draft);
    return ['draft'=>$draft, 'reason'=>$design['result']['reason']];
}
function shorts_ai_project_request(string $root, string $owner, string $draftDir, array &$draft, array &$usage, string $id, bool $aiConfigured, ?string $revision = null): array {
    extract(shorts_ai_project_context($root, $owner, $draft, $id));
    $projectId = $draft['projectId'];
    $base = $path . '/ai-design';
    if (is_link($base)) throw new RuntimeException('AI path');
    foreach (shorts_ai_directories($base) as $existing) {
        $active = shorts_ai_design($path, basename($existing), $music);
        if (!$active || !in_array($active['status'], ['queued','processing'], true)) continue;
        $ref = shorts_ai_reference($draft['aiDesign'] ?? null);
        if ($ref && ($revision === null || $revision === $active['revision'])
            && $ref['status'] === 'queued' && $ref['revision'] === $active['revision']
            && $active['request']['projectId'] === $projectId && $active['request']['projectRevision'] === $draft['projectRevision']
            && $active['request']['candidateId'] === $candidateId && $active['request']['captionsRevision'] === $captionsRevision) {
            return ['draft'=>$draft, 'reused'=>true];
        }
        shorts_review_fail(409, '이 작업의 AI 요청이 진행 중입니다. 완료 후 다시 요청해 주세요.');
    }
    foreach ($usage['designs'] as $entry) {
        if ($entry['id'] === $id) continue;
        $running = shorts_ai_design($root . '/' . $entry['id'], $entry['revision'], $music);
        if ($running && in_array($running['status'], ['queued','processing'], true))
            shorts_review_fail(409, '이 프로젝트의 다른 분석에 AI 적용이 진행 중입니다. 완료 후 다시 요청해 주세요.');
    }
    if (!$aiConfigured) shorts_review_fail(503, 'AI 설정이 준비되지 않았습니다.');
    if (count($usage['designs']) >= 5) shorts_review_fail(409, '이 프로젝트의 AI 적용 한도(5회)에 도달했습니다.');
    if (count(shorts_ai_directories($base)) >= 20) shorts_review_fail(409, 'AI 작업 요청 한도에 도달했습니다.');
    if (!is_dir($base) && !mkdir($base, 0700)) throw new RuntimeException('AI path');
    $revision = $revision ?? bin2hex(random_bytes(16));
    if (!shorts_queue_id($revision)) throw new RuntimeException('AI revision');
    if (in_array($revision, array_column($usage['designs'], 'revision'), true)) shorts_review_fail(409, '이 준비 요청은 이미 예약되었습니다. 다시 준비해 주세요.');
    $dir = $base . '/' . $revision;
    if (!mkdir($dir, 0700)) throw new RuntimeException('AI path');
    $request = ['revision'=>$revision, 'candidateId'=>$candidateId, 'captionsRevision'=>$captionsRevision,
        'candidateOverrides'=>shorts_candidate_overrides($state['candidates'], $candidateId),
        'projectId'=>$projectId, 'projectRevision'=>$draft['projectRevision'] + 1];
    $usage['designs'][] = ['id'=>$id, 'revision'=>$revision];
    shorts_atomic($draftDir . '/usage.json', $usage);
    shorts_project_usage_fields($draft, $usage);
    $draft['aiDesign'] = ['id'=>$id, 'revision'=>$revision, 'candidateId'=>$candidateId,
        'captionsRevision'=>$captionsRevision, 'projectRevision'=>$request['projectRevision'], 'status'=>'queued'];
    if (is_array($draft['reviewPreparation'] ?? null) && $draft['reviewPreparation']['preparationId'] === $revision) {
        $draft['reviewPreparation']['state'] = 'design';
        $draft['reviewPreparation']['projectRevision'] = $request['projectRevision'];
        $draft['reviewPreparation']['contextHash'] = shorts_review_context($draft);
        $draft['reviewPreparation']['candidatesHash'] = shorts_review_candidates_hash($state['candidates']);
    }
    shorts_project_save($draftDir, $draft);
    // Publish last: a worker cannot consume an unreserved request.
    shorts_atomic($dir . '/request.json', $request);
    return ['draft'=>$draft];
}

function shorts_review_music(string $root): array {
    $capabilities = shorts_json($root . '/capabilities.json', 1048576) ?? [];
    // Public capabilities contain future-eligible tracks only. Keep verified saved
    // tracks available for historic snapshots and approval, even after exclusion.
    $raw = is_array($capabilities['music'] ?? null) ? $capabilities['music'] : [];
    $metadata = shorts_json(SHORTS_MUSIC_ROOT . '/metadata.json') ?? [];
    foreach (is_array($metadata['tracks'] ?? null) ? $metadata['tracks'] : [] as $track) {
        if (!is_array($track) || !is_string($track['id'] ?? null)) continue;
        $asset = shorts_music_asset($track['id']);
        if ($asset !== null) { $track['durationSeconds'] = $asset['durationSeconds']; $raw[] = $track; }
    }
    return shorts_music_catalog($raw);
}
function shorts_review_context(array $draft): string {
    return hash('sha256', json_encode([shorts_draft_fields($draft), $draft['selection'] ?? null,
        $draft['id'] ?? null, $draft['sourceJobId'] ?? null, $draft['cloneFromJobId'] ?? null,
        $draft['sourceName'] ?? null], JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES));
}
function shorts_review_candidates_hash(array $candidates): string {
    return hash('sha256', json_encode($candidates, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES));
}
function shorts_review_preparation(array $draft): ?array {
    $prep = $draft['reviewPreparation'] ?? null;
    if (!is_array($prep) || ($prep['optIn'] ?? false) !== true
        || !shorts_queue_id($prep['preparationId'] ?? null) || !shorts_queue_id($prep['id'] ?? null)
        || !in_array($prep['state'] ?? null, ['analysis','recommendation','design','ready','failed','stale','cancelled'], true)) return null;
    return $prep;
}
function shorts_review_receipt(array $draft): array {
    $prep = shorts_review_preparation($draft);
    return ['state'=>$prep['state'], 'projectId'=>$draft['projectId'], 'id'=>$prep['id'],
        'title'=>$draft['title'] ?? '', 'preparationId'=>$prep['preparationId']];
}
function shorts_review_begin(array &$draft, string $id, int $requestRevision, array $candidates = []): void {
    $draft['autoUploadYoutube'] = false;
    $draft['reviewPreparation'] = ['optIn'=>true, 'preparationId'=>bin2hex(random_bytes(16)),
        'id'=>$id, 'state'=>$candidates ? 'recommendation' : 'analysis',
        'requestRevision'=>$requestRevision, 'projectRevision'=>($draft['projectRevision'] ?? 0) + 1,
        'contextHash'=>shorts_review_context($draft),
        'candidatesHash'=>$candidates ? shorts_review_candidates_hash($candidates) : null];
}
function shorts_review_finish(string $dir, array &$draft, string $state, string $error = ''): void {
    $draft['reviewPreparation']['state'] = $state;
    $draft['reviewPreparation']['error'] = $error;
    $draft['reviewPreparation']['projectRevision'] = ($draft['projectRevision'] ?? 0) + 1;
    $draft['reviewPreparation']['contextHash'] = shorts_review_context($draft);
    shorts_project_save($dir, $draft);
}
function shorts_review_refresh(string $root, string $owner, string $dir, array &$draft): void {
    $prep = shorts_review_preparation($draft);
    if (!$prep || in_array($prep['state'], ['failed','stale','cancelled'], true)) return;
    $job = shorts_job($root, $prep['id'], $owner);
    $path = $root . '/' . $prep['id'];
    if (isset($draft['deleteRequestedAt']) || !$job || file_exists($path . '/delete-request.json')
        || is_link($path . '/delete-request.json') || file_exists($path . '/cancel.json')) {
        shorts_review_finish($dir, $draft, 'cancelled'); return;
    }
    if ($draft['id'] !== $prep['id'] || ($prep['projectRevision'] ?? null) !== ($draft['projectRevision'] ?? null)
        || !hash_equals($prep['contextHash'] ?? '', shorts_review_context($draft))) {
        shorts_review_finish($dir, $draft, 'stale', '프로젝트가 변경되어 자동 적용을 중단했습니다.'); return;
    }
    $state = shorts_job_state($path, $job);
    if (in_array($state['status'], ['failed','deleted','cancelled'], true)) {
        shorts_review_finish($dir, $draft, $state['status'] === 'failed' ? 'failed' : 'cancelled', '분석 작업을 완료하지 못했습니다.'); return;
    }
    if ($prep['state'] === 'ready' && $state['status'] !== 'awaiting_selection') return;
    if ($state['status'] !== 'awaiting_selection' || count($state['candidates']) !== 3) {
        if ($prep['state'] !== 'analysis' || !in_array($state['status'], ['queued','analyzing'], true))
            shorts_review_finish($dir, $draft, 'stale', '분석 상태가 변경되어 자동 적용을 중단했습니다.');
        return;
    }
    $hash = shorts_review_candidates_hash($state['candidates']);
    if ($prep['candidatesHash'] !== null && !hash_equals($prep['candidatesHash'], $hash)) {
        shorts_review_finish($dir, $draft, 'stale', '장면 또는 자막이 변경되어 자동 적용을 중단했습니다.'); return;
    }
    if ($prep['state'] === 'analysis') {
        $draft['reviewPreparation']['candidatesHash'] = $hash;
        shorts_review_finish($dir, $draft, 'recommendation');
    } elseif ($prep['state'] === 'design') {
        $design = shorts_ai_design($path, $prep['preparationId'], shorts_review_music($root));
        if (!$design || $design['status'] === 'failed')
            shorts_review_finish($dir, $draft, 'failed', 'AI 엔딩 준비를 완료하지 못했습니다.');
    }
}
function shorts_review_reserve(string $root, string $owner, string $dir, array &$draft, array &$usage, $candidateId, bool $aiConfigured): void {
    $prep = shorts_review_preparation($draft);
    if (!$prep || $prep['state'] !== 'recommendation') return;
    $job = shorts_job($root, $prep['id'], $owner);
    if (!$job) shorts_review_fail(404, '작업이 없습니다.');
    $state = shorts_job_state($root . '/' . $prep['id'], $job);
    $index = array_search($candidateId, array_column($state['candidates'], 'id'), true);
    if (!is_string($candidateId) || $index === false) shorts_review_fail(422, '추천 장면이 유효하지 않습니다.');
    $selection = array_merge(['speed'=>1.0, 'musicId'=>'none', 'backgroundId'=>$draft['backgroundId'] ?? 'sky'],
        $draft['selection'] ?? [], ['candidateIds'=>[$candidateId], 'captionsRevision'=>$state['candidates'][$index]['captionsRevision']]);
    unset($selection['bodyPreviewRevision']);
    $selection = shorts_selection($selection, shorts_review_music($root));
    if (!$selection) shorts_review_fail(422, '장면 설정을 확인해 주세요.');
    $before = $draft;
    $draft['selection'] = $selection;
    // The recommendation is saved with the design reservation, not as a render request.
    try {
        shorts_ai_project_request($root, $owner, $dir, $draft, $usage, $prep['id'], $aiConfigured, $prep['preparationId']);
    } catch (ShortsReviewException $error) {
        $draft = $before;
        shorts_review_finish($dir, $draft, 'failed', $error->getMessage());
    }
}
function shorts_review_apply(string $root, string $owner, string $dir, array &$draft): void {
    $prep = shorts_review_preparation($draft);
    if (!$prep || $prep['state'] !== 'design') return;
    $design = shorts_ai_design($root . '/' . $prep['id'], $prep['preparationId'], shorts_review_music($root));
    if (!$design || $design['status'] !== 'completed') return;
    try {
        // Apply and receipt are one durable draft write. There is no intermediate false-ready state.
        shorts_ai_project_apply($root, $owner, $dir, $draft, $prep['id'], $prep['preparationId'], true, false);
        $draft['autoUploadYoutube'] = false;
        shorts_review_finish($dir, $draft, 'ready');
    } catch (ShortsReviewException $error) {
        shorts_review_finish($dir, $draft, $error->getCode() === 409 ? 'stale' : 'failed', $error->getMessage());
    }
}
// Final rerenders are durable, cache-only jobs, not AI/review preparation. Called
// under the owner lock by the existing always-on bridge scan, even with no browser.
function shorts_rerender_refresh(string $root, string $owner, array $draft): void {
    foreach ($draft['jobIds'] ?? [] as $id) {
        if (!shorts_queue_id($id)) continue;
        $path = $root . '/' . $id;
        $staging = $root . '/.staging-' . $id;
        // Recover the narrow crash window between durable project receipt and publication.
        if (!file_exists($path) && !is_link($path) && !is_link($staging) && is_dir($staging)
            && ($draft['rerenderReceipt']['id'] ?? null) === $id) {
            $request = shorts_json($staging . '/request.json');
            if (($request['owner'] ?? null) === $owner && ($request['projectId'] ?? null) === $draft['projectId']
                && shorts_json($staging . '/rerender-intent.json')) {
                if (!rename($staging, $path)) throw new RuntimeException('publish');
            }
        }
        $job = shorts_job($root, $id, $owner);
        if (!$job || ($job['projectId'] ?? null) !== $draft['projectId']
            || file_exists($path . '/selection.json') || is_link($path . '/selection.json')
            || file_exists($path . '/delete-request.json') || is_link($path . '/delete-request.json')
            || isset($draft['deleteRequestedAt'])) continue;
        $intent = shorts_json($path . '/rerender-intent.json');
        if (!$intent || ($intent['sourceId'] ?? null) !== ($job['cloneFromJobId'] ?? null)) continue;
        $state = shorts_job_state($path, $job);
        if ($state['status'] !== 'awaiting_selection' || count($state['candidates']) !== 3) continue;
        $selection = $intent['selection'] ?? null;
        if (!is_array($selection) || !shorts_selection($selection, shorts_review_music($root))
            || ($selection['autoUploadYoutube'] ?? null) !== false || !is_array($selection['design'] ?? null)) continue;
        // Cache cloning can restore the original frozen captions. Restore the current
        // saved correction snapshot before authorizing this distinct final render.
        $overrides = $selection['candidateOverrides'] ?? [];
        if (count($overrides) !== 1 || ($overrides[0]['id'] ?? null) !== ($selection['candidateId'] ?? null)
            || !in_array($selection['candidateId'], array_column($state['candidates'], 'id'), true)) continue;
        $captionsDir = $path . '/candidate-captions';
        if (is_link($captionsDir)) continue;
        if (!is_dir($captionsDir) && !mkdir($captionsDir, 0700)) throw new RuntimeException('captions');
        shorts_atomic($captionsDir . '/' . $selection['candidateId'] . '.json', [
            'candidateId'=>$selection['candidateId'], 'captions'=>$overrides[0]['captions'],
            'captionsRevision'=>$overrides[0]['captionsRevision']]);
        shorts_atomic($path . '/selection.json', $selection);
    }
}
function shorts_review_bridge(string $root, string $command, array $input, bool $aiConfigured): array {
    if (!in_array($command, ['scan','reserve','apply','fail'], true)) shorts_review_fail(400, 'invalid_command');
    if ($command !== 'scan' && (!shorts_queue_id($input['projectId'] ?? null) || !shorts_queue_id($input['id'] ?? null)
        || !shorts_queue_id($input['preparationId'] ?? null))) shorts_review_fail(400, 'invalid_identity');
    if ($command === 'fail' && !in_array($input['error'] ?? null, ['recommendation_failed','design_failed'], true))
        shorts_review_fail(400, 'invalid_error');
    // This is the same explicitly shared shorts workspace as the authenticated HTTP API, never all-owner access.
    $owner = shorts_workspace_owner();
    $base = $root . '/.drafts/' . $owner;
    if (is_link($root . '/.drafts') || is_link($base) || is_link($base . '/projects') || !is_dir($base . '/projects')) {
        if ($command === 'scan') return ['items'=>[]];
        shorts_review_fail(404, 'workspace_missing');
    }
    if (is_link($base . '/.lock')) shorts_review_fail(409, 'unsafe_lock');
    $lock = fopen($base . '/.lock', 'c+');
    if (!$lock || !flock($lock, LOCK_EX)) throw new RuntimeException('draft lock');
    try {
        $ids = $command === 'scan' ? (@scandir($base . '/projects') ?: []) : [$input['projectId']];
        $items = [];
        foreach ($ids as $projectId) {
            $draft = shorts_project_read($base, $projectId);
            if ($draft && $command === 'scan') shorts_rerender_refresh($root, $owner, $draft);
            if (!$draft || !shorts_review_preparation($draft)) {
                if ($command !== 'scan') shorts_review_fail(404, 'preparation_missing');
                continue;
            }
            $prep = $draft['reviewPreparation'];
            if ($command !== 'scan' && ($prep['id'] !== $input['id'] || $prep['preparationId'] !== $input['preparationId']))
                shorts_review_fail(409, 'preparation_replaced');
            $dir = $base . '/projects/' . $projectId;
            shorts_review_refresh($root, $owner, $dir, $draft);
            if ($command === 'reserve' && $draft['reviewPreparation']['state'] === 'recommendation') {
                $usage = shorts_project_usage($dir, $draft, $root, $owner);
                shorts_review_reserve($root, $owner, $dir, $draft, $usage, $input['candidateId'] ?? null, $aiConfigured);
            } elseif ($command === 'apply') {
                shorts_review_apply($root, $owner, $dir, $draft);
            } elseif ($command === 'fail' && in_array($draft['reviewPreparation']['state'], ['analysis','recommendation','design'], true)) {
                shorts_review_finish($dir, $draft, 'failed', $input['error'] === 'recommendation_failed'
                    ? 'AI 추천 장면을 선택하지 못했습니다. 다시 준비해 주세요.' : 'AI 엔딩 준비에 실패했습니다. 다시 준비해 주세요.');
            }
            $receipt = shorts_review_receipt($draft);
            if ($command === 'scan' && (count($items) >= 256
                || strlen(json_encode(['items'=>array_merge($items, [$receipt])], JSON_UNESCAPED_UNICODE)) > 60000)) break;
            $items[] = $receipt;
        }
        return $command === 'scan' ? ['items'=>$items] : $items[0];
    } finally {
        flock($lock, LOCK_UN); fclose($lock);
    }
}
