<?php
require __DIR__ . '/admin-auth.php';
require __DIR__ . '/shorts-settings-lib.php';
require __DIR__ . '/shorts-lib.php';
require __DIR__ . '/shorts-queue-lib.php';
require __DIR__ . '/shorts-projects-lib.php';
require __DIR__ . '/shorts-preparation-lib.php';
require __DIR__ . '/shorts-youtube-lib.php';
admin_start();
admin_require();
header('Content-Type: application/json; charset=utf-8');
$root = SHORTS_QUEUE_ROOT;
if (!is_dir($root) || is_link($root)) admin_fail(503, '제작 대기열이 아직 준비되지 않았습니다.');
$owner = shorts_owner($_SESSION);
$full = admin_has_full_role();
$method = $_SERVER['REQUEST_METHOD'] ?? '';
$action = $method === 'POST' ? ($_POST['action'] ?? 'legacy') : ($_GET['action'] ?? 'list');
umask(0077);
$draftRoot = $root . '/.drafts';
$accountDir = $draftRoot . '/' . $owner;
if ($method === 'POST') admin_require_csrf();
if ($action === 'reeditAutomation') admin_require_automation();
try {
    foreach ([$draftRoot, $accountDir] as $dir) {
        if (is_link($dir) || (!is_dir($dir) && !@mkdir($dir, 0700))) throw new RuntimeException('draft directory');
    }
    // GET migration and POST changes share one lock across both authenticated roles.
    if (is_link($accountDir . '/.lock')) throw new RuntimeException('draft lock');
    $lock = fopen($accountDir . '/.lock', 'c+');
    if (!$lock || !flock($lock, LOCK_EX)) throw new RuntimeException('draft lock');
    shorts_project_migrate($accountDir, $owner);
    shorts_project_prune($accountDir, $root, $owner);
} catch (Throwable $error) { admin_fail(503, '초안 저장소를 사용할 수 없습니다.'); }
// Read after the shared draft lock: a library deletion may have withdrawn a
// track while this request waited. Never accept a pre-lock stale music catalog.
$capabilities = shorts_json($root . '/capabilities.json', 1048576) ?? [];
$aiConfigured = ($capabilities['aiConfigured'] ?? false) === true;
$music = shorts_review_music($root);
$musicReason = count($music) > 1 ? '' : '사용 허가가 확인된 음악이 아직 준비되지 않았습니다. 음악 없이 제작합니다.';
if (count($music) === 1 && is_string($capabilities['musicUnavailableReason'] ?? null)) {
    $musicReason = mb_substr_safe($capabilities['musicUnavailableReason'], 1000);
}
$explicitProject = array_key_exists('projectId', $method === 'POST' ? $_POST : $_GET);
if ($explicitProject && !shorts_queue_id(($method === 'POST' ? $_POST : $_GET)['projectId'])) admin_fail(404, '프로젝트가 없습니다.');
$projectId = ($method === 'POST' ? $_POST['projectId'] ?? null : $_GET['projectId'] ?? null)
    ?? ($_SESSION['shorts_project_id'] ?? null);
$draft = $projectId !== null ? shorts_project_read($accountDir, $projectId) : null;
if ($explicitProject && (!$draft || isset($draft['deleteRequestedAt']) && $action !== 'deleteProject')) admin_fail(404, '프로젝트가 없습니다.');
if (!$draft || isset($draft['deleteRequestedAt']) && $action !== 'deleteProject') {
    $draft = null;
    foreach (@scandir($accountDir . '/projects') ?: [] as $candidate) {
        $existing = shorts_project_read($accountDir, $candidate);
        if ($existing && !isset($existing['deleteRequestedAt'])) { $draft = $existing; break; }
    }
}
$draft = $draft ?? shorts_project_default();
$projectId = $draft['projectId'] ?? null;
$draftDir = $projectId ? shorts_project_path($accountDir, $projectId) : $accountDir;
try {
    $usage = $projectId ? shorts_project_usage($draftDir, $draft, $root, $owner) : ['analyses'=>[], 'designs'=>[]];
} catch (Throwable $error) { admin_fail(409, '프로젝트의 사용 횟수를 확인하지 못했습니다. 관리자에게 문의해 주세요.'); }
shorts_project_usage_fields($draft, $usage);
$newActions = ['rerenderCompleted','sendTelegramReview','startPreparation','cancelPreparation','finalizeDirect','requestAiDesign','applyAiDesign','downloadSource','selectAnalysis'];
if ($method === 'POST' && in_array($action, $newActions, true) && !$explicitProject) admin_fail(422, '프로젝트를 먼저 저장해 주세요.');
if ($explicitProject && $method === 'POST' && in_array($action, array_merge($newActions,
    ['saveDraft','analyze','finalize','finalizeDirect','legacy','resetDraft','deleteProject','retry']), true)) {
    $expected = $_POST['projectRevision'] ?? null;
    $validRevision = is_string($expected) && preg_match('/\A[0-9]+\z/D', $expected);
    $duplicate = $action === 'startPreparation' && $validRevision
        && ($draft['reviewPreparation']['requestRevision'] ?? null) === (int)$expected
        && ($draft['reviewPreparation']['id'] ?? null) === ($_POST['id'] ?? null)
        && ($draft['reviewPreparation']['requestedCandidateId'] ?? null) === ($_POST['candidateId'] ?? null);
    if ($action === 'rerenderCompleted' && $validRevision) {
        $receipt = $draft['rerenderReceipt'] ?? [];
        if (($receipt['requestRevision'] ?? null) === (int)$expected
            && ($receipt['sourceId'] ?? null) === ($_POST['id'] ?? null)
            && shorts_job($root, $receipt['id'] ?? null, $owner)) {
            echo json_encode(['id'=>$receipt['id'], 'reused'=>true, 'draft'=>$draft,
                'projectRevision'=>$draft['projectRevision']], JSON_UNESCAPED_UNICODE); exit;
        }
    }
    if ($action === 'sendTelegramReview' && $validRevision) {
        $duplicate = ($draft['reviewPreparation']['manualReview'] ?? false) === true
            && ($draft['reviewPreparation']['requestRevision'] ?? null) === (int)$expected
            && ($draft['reviewPreparation']['id'] ?? null) === ($_POST['id'] ?? null)
            && ($draft['reviewPreparation']['state'] ?? null) === 'ready';
    }
    if ($validRevision && (int)$expected + 1 === ($draft['projectRevision'] ?? 0)) {
        if ($action === 'requestAiDesign') {
            $ref = shorts_ai_reference($draft['aiDesign'] ?? null);
            $duplicate = $ref && $ref['status'] === 'queued' && $ref['projectRevision'] === $draft['projectRevision']
                && $ref['id'] === ($_POST['id'] ?? null) && $ref['candidateId'] === ($_POST['candidateId'] ?? null)
                && $ref['captionsRevision'] === shorts_captions_revision($_POST['captionsRevision'] ?? null);
        } elseif (in_array($action, ['analyze','downloadSource'], true)) {
            $duplicate = ($draft['lastStart']['action'] ?? null) === $action
                && ($draft['lastStart']['projectRevision'] ?? null) === (int)$expected;
        }
    }
    if (!$validRevision || ((int)$expected !== ($draft['projectRevision'] ?? 0) && !$duplicate))
        admin_fail(409, '다른 화면에서 프로젝트가 변경되었습니다. 새로고침 후 다시 시도해 주세요.');
    if ($duplicate && $action !== 'requestAiDesign') {
        echo json_encode(['id'=>in_array($action, ['startPreparation','sendTelegramReview'], true) ? $draft['reviewPreparation']['id'] : $draft['lastStart']['id'], 'reused'=>true, 'draft'=>$draft, 'projectRevision'=>$draft['projectRevision']], JSON_UNESCAPED_UNICODE); exit;
    }
}
// Historical drafts never gain an intro implicitly.
$draft['sourcePublishedDate'] = $draft['sourcePublishedDate'] ?? '';
$draft['introChurchName'] = $draft['introChurchName'] ?? '라이트하우스 순천 더교회';
$draft['introEnabled'] = ($draft['introEnabled'] ?? false) === true;
if (!array_key_exists('endingEnabled', $draft)) $draft['endingEnabled'] = true;
if (!array_key_exists('storyboardOrder', $draft)) {
    $draft['storyboardOrder'] = $draft['introEnabled'] ? ['intro', 'body'] : ['body'];
    foreach (array_keys($draft['endingTexts'] ?? []) as $index) $draft['storyboardOrder'][] = 'ending-' . $index;
}
// Drafts created before source selection existed are uploads, not new URL drafts.
$draft['sourceType'] = $draft['sourceType'] ?? 'upload';
$draft['sourceUploaded'] = (isset($draft['cloneFromJobId']) && shorts_job($root, $draft['id'] ?? null, $owner) !== null)
        || (!is_link($draftDir . '/source') && is_file($draftDir . '/source') && filesize($draftDir . '/source') > 0);
if ($method !== 'POST') { flock($lock, LOCK_UN); fclose($lock); }
if ($method === 'GET' && $action === 'list') {
    $items = [];
    foreach (new DirectoryIterator($root) as $entry) {
        $id = $entry->getFilename();
        $job = shorts_job($root, $id, $owner, $full);
        if ($job !== null) {
            $state = shorts_job_state($root . '/' . $id, $job);
            $state['canManage'] = ($job['owner'] ?? null) === $owner;
            if (shorts_queue_visible($root . '/' . $id, $state)) $items[] = $state;
        }
    }
    $current = shorts_job($root, $draft['id'] ?? null, $owner);
    $currentState = $current ? shorts_job_state($root . '/' . $current['id'], $current) : null;
    $sourceId = $draft['sourceJobId'] ?? null;
    if (!$sourceId && $current && ($current['requestPhase'] ?? '') !== 'download'
        && in_array($currentState['status'], ['awaiting_selection','completed'], true)) $sourceId = $current['sourceJobId'] ?? $current['id'];
    $source = shorts_job($root, $sourceId, $owner);
    $sourceState = $source ? shorts_job_state($root . '/' . $sourceId, $source) : null;
    $draft['sourceJobId'] = $source ? $sourceId : null;
    $draft['sourceReady'] = $sourceState && in_array($sourceState['status'], ['source_ready','awaiting_selection','completed'], true);
    echo json_encode(['items'=>$items, 'projects'=>shorts_project_list($accountDir, $root, $owner),
        'editorOpen'=>($_SESSION['shorts_project_editor'] ?? false) === true && ($_SESSION['shorts_project_id'] ?? null) === $projectId,
        'currentJob'=>$currentState, 'draft'=>$draft, 'music'=>shorts_music_eligible_catalog($root, $music),
        // Playback metadata is separate from future choices for an excluded saved track.
        'savedMusic'=>array_values(array_filter($music,
            static fn($track) => $track['id'] === ($draft['selection']['musicId'] ?? 'none')))[0] ?? null,
        'youtubeUploadConfigured'=>shorts_youtube_status()['connected'],
        'telegramReviewConfigured'=>($capabilities['telegramReviewConfigured'] ?? false) === true,
        'youtubeCanManage'=>$full, 'aiConfigured'=>$aiConfigured, 'musicUnavailableReason'=>$musicReason], JSON_UNESCAPED_UNICODE);
    exit;
}
if ($method === 'GET' && $action === 'aiDesignStatus') {
    $id = $_GET['id'] ?? null;
    $job = shorts_job($root, $id, $owner);
    $design = $job ? shorts_ai_design($root . '/' . $id, $_GET['revision'] ?? null, $music) : null;
    $project = $design ? shorts_project_read($accountDir, $design['request']['projectId']) : null;
    if (!$design || !$project || !in_array($id, $project['jobIds'] ?? [$project['id'] ?? null], true)
        || isset($project['deleteRequestedAt'])) admin_fail(404, 'AI 요청이 없습니다.');
    unset($design['request']);
    echo json_encode(['id'=>$id] + $design, JSON_UNESCAPED_UNICODE | JSON_INVALID_UTF8_SUBSTITUTE); exit;
}
if ($method === 'GET' && $action === 'bodyPreviewStatus') {
    $id = $_GET['id'] ?? null;
    if (!shorts_job($root, $id, $owner, $full)) admin_fail(404, '작업이 없습니다.');
    $preview = shorts_body_preview($root . '/' . $id, $_GET['revision'] ?? null);
    if (!$preview) admin_fail(404, '미리보기가 없습니다.');
    echo json_encode($preview); exit;
}
if (in_array($method, ['GET','HEAD'], true) && in_array($action, ['preview','bodyPreview','finalPreview'], true)) {
    $id = $_GET['id'] ?? null;
    $job = shorts_job($root, $id, $owner, $full);
    if (!$job) admin_fail(404, '작업이 없습니다.');
    $candidateId = $_GET['candidateId'] ?? null;
    if ($action === 'finalPreview') {
        $deletion = shorts_json($root . '/' . $id . '/delete-request.json') ?? [];
        if (($deletion['id'] ?? null) === $id && ($deletion['deleteOutputs'] ?? false) === true) admin_fail(404, '삭제 중인 작업입니다.');
        $state = shorts_job_state($root . '/' . $id, $job);
        $path = $root . '/' . $id . '/final-preview.mp4';
        if ($state['status'] !== 'completed' || is_link($path) || !is_file($path) || filesize($path) < 1) admin_fail(404, '완성 영상이 아직 준비되지 않았습니다.');
        $candidateId = 'final';
    } elseif ($action === 'bodyPreview') {
        $preview = shorts_body_preview($root . '/' . $id, $_GET['revision'] ?? null);
        if (!$preview || $preview['status'] !== 'completed') admin_fail(409, '렌더링이 완료되지 않았습니다.');
        $path = $root . '/' . $id . '/body-previews/' . $preview['revision'] . '/preview.mp4';
        $candidateId = 'body';
    } else {
        if (!in_array($candidateId, ['1','2','3'], true)) admin_fail(404, '미리보기가 없습니다.');
        $state = shorts_job_state($root . '/' . $id, $job);
        if (!in_array($candidateId, array_column($state['candidates'], 'id'), true)) admin_fail(404, '미리보기가 아직 준비되지 않았습니다.');
        $path = $root . '/' . $id . '/preview-' . $candidateId . '.mp4';
    }
    $file = @fopen($path, 'rb');
    if (!$file) admin_fail(404, '미리보기가 없습니다.');
    $size = fstat($file)['size'];
    $range = shorts_range($_SERVER['HTTP_RANGE'] ?? null, $size);
    if ($range === false) { fclose($file); header('Content-Range: bytes */' . $size); admin_fail(416, '요청 범위를 읽을 수 없습니다.'); }
    [$start, $end] = $range ?? [0, $size - 1];
    if ($range !== null) { http_response_code(206); header("Content-Range: bytes $start-$end/$size"); }
    header('Content-Type: video/mp4');
    header('Accept-Ranges: bytes');
    header('Content-Length: ' . ($end - $start + 1));
    header('Content-Disposition: inline; filename="preview-' . $candidateId . '.mp4"');
    header('X-Accel-Buffering: no');
    session_write_close();
    if ($method === 'HEAD') { fclose($file); exit; }
    while (ob_get_level()) ob_end_clean();
    fseek($file, $start);
    $remaining = $end - $start + 1;
    while ($remaining > 0 && !feof($file) && !connection_aborted()) {
        $chunk = fread($file, min(1048576, $remaining));
        if ($chunk === false || $chunk === '') break;
        echo $chunk; $remaining -= strlen($chunk); flush();
    }
    fclose($file); exit;
}
if ($method !== 'POST') admin_fail(405, '허용되지 않는 요청입니다.');
admin_require_csrf();
if (!in_array($action, ['rerenderCompleted','sendTelegramReview','startPreparation','cancelPreparation','requestAiDesign','applyAiDesign','downloadSource','selectAnalysis','saveDraft','analyze','finalize','finalizeDirect','resetDraft','legacy','bodyPreview','saveCandidateCaptions','dismiss','retry','newProject','openProject','closeProject','deleteProject','reedit','reeditAutomation','cancelProduction'], true)) admin_fail(400, '잘못된 요청입니다.');
try {
    if (in_array($action, ['finalize','finalizeDirect'], true)
        && in_array($draft['reviewPreparation']['state'] ?? '', ['analysis','recommendation','design'], true))
        admin_fail(409, '검수 준비 완료 후 내용을 확인하고 최종 제작을 눌러 주세요.');
    if ($action === 'cancelPreparation') {
        if (shorts_review_preparation($draft)) shorts_review_finish($draftDir, $draft, 'cancelled');
        echo json_encode(['draft'=>$draft], JSON_UNESCAPED_UNICODE); exit;
    }
    if ($action === 'sendTelegramReview') {
        if (($capabilities['telegramReviewConfigured'] ?? false) !== true)
            admin_fail(503, '텔레그램 영상 검수가 연결되지 않았습니다.');
        $id = $_POST['id'] ?? null;
        $job = shorts_job($root, $id, $owner);
        if (!$job || ($draft['id'] ?? null) !== $id || ($job['projectId'] ?? null) !== $projectId)
            admin_fail(404, '작업이 없습니다.');
        $state = shorts_job_state($root . '/' . $id, $job);
        if ($state['status'] !== 'awaiting_selection' || count($state['candidates']) !== 3
            || file_exists($root . '/' . $id . '/selection.json')
            || is_link($root . '/' . $id . '/selection.json')
            || file_exists($root . '/' . $id . '/delete-request.json')
            || file_exists($root . '/' . $id . '/cancel.json'))
            admin_fail(409, '분석이 완료된 편집 작업에서만 보낼 수 있습니다.');
        if (in_array($draft['reviewPreparation']['state'] ?? '', ['analysis','recommendation','design'], true))
            admin_fail(409, 'AI 준비가 완료될 때까지 기다려 주세요.');
        if (!shorts_final_saved_selection($draft, $state, $music))
            admin_fail(422, '장면과 음악·디자인 설정을 먼저 저장해 주세요.');
        $upload = $draft['autoUploadYoutube'] ?? false;
        shorts_review_begin($draft, $id, $draft['projectRevision'], $state['candidates']);
        $draft['autoUploadYoutube'] = $upload;
        $draft['reviewPreparation']['state'] = 'ready';
        $draft['reviewPreparation']['manualReview'] = true;
        $draft['reviewPreparation']['contextHash'] = shorts_review_context($draft);
        shorts_atomic($root . '/' . $id . '/telegram-review-request.json', [
            'projectId'=>$projectId, 'id'=>$id,
            'preparationId'=>$draft['reviewPreparation']['preparationId']]);
        shorts_project_save($draftDir, $draft);
        http_response_code(202);
        echo json_encode(['draft'=>$draft], JSON_UNESCAPED_UNICODE); exit;
    }
    if ($action === 'startPreparation') {
        $id = $_POST['id'] ?? null;
        $job = shorts_job($root, $id, $owner);
        if (!$job || ($draft['id'] ?? null) !== $id) admin_fail(404, '작업이 없습니다.');
        $state = shorts_job_state($root . '/' . $id, $job);
        if ($state['status'] !== 'awaiting_selection' || count($state['candidates']) !== 3
            || file_exists($root . '/' . $id . '/selection.json') || is_link($root . '/' . $id . '/selection.json')
            || file_exists($root . '/' . $id . '/delete-request.json')) admin_fail(409, '분석 완료 후 검수 준비를 시작해 주세요.');
        if (in_array($draft['reviewPreparation']['state'] ?? '', ['analysis','recommendation','design'], true)) {
            echo json_encode(['draft'=>$draft, 'reused'=>true], JSON_UNESCAPED_UNICODE); exit;
        }
        if (!$aiConfigured) admin_fail(503, 'AI 설정이 준비되지 않았습니다.');
        if (count($usage['designs']) >= 5) admin_fail(409, '이 프로젝트의 AI 적용 한도(5회)에 도달했습니다.');
        $candidateId = $_POST['candidateId'] ?? null;
        if ($candidateId !== null && !in_array($candidateId, array_column($state['candidates'], 'id'), true))
            admin_fail(422, '선택한 장면이 유효하지 않습니다.');
        if (isset($_POST['resetEndingStyle']) && !in_array($_POST['resetEndingStyle'], ['true','false'], true))
            admin_fail(422, '엔딩 스타일 설정이 유효하지 않습니다.');
        shorts_review_begin($draft, $id, $draft['projectRevision'], $state['candidates']);
        $draft['reviewPreparation']['resetEndingStyle'] = ($_POST['resetEndingStyle'] ?? 'false') === 'true';
        $draft['reviewPreparation']['requestedCandidateId'] = $candidateId;
        shorts_project_save($draftDir, $draft);
        if ($candidateId !== null) shorts_review_reserve($root, $owner, $draftDir, $draft, $usage, $candidateId, $aiConfigured);
        http_response_code(202); echo json_encode(['draft'=>$draft], JSON_UNESCAPED_UNICODE); exit;
    }
    if ($action === 'selectAnalysis') {
        $id = $_POST['id'] ?? null;
        if (!shorts_queue_id($id) || !in_array($id, array_column($usage['analyses'], 'id'), true)) admin_fail(404, '분석 이력이 없습니다.');
        $job = shorts_job($root, $id, $owner);
        if (!$job) admin_fail(404, '분석 이력이 없습니다.');
        shorts_project_snapshot($draftDir, $draft);
        $saved = shorts_json($draftDir . '/history/' . $id . '.json');
        $identity = array_intersect_key($draft, array_flip(['projectId','projectRevision','createdAt','jobIds']));
        $draft = array_merge($saved ?? shorts_draft_fields($job) ?? shorts_project_default(), $identity);
        $draft['id'] = $id;
        $draft['sourceJobId'] = $job['sourceJobId'] ?? $id;
        $draft['sourceReady'] = true;
        $draft['step'] = 3;
        if (isset($draft['aiDesign'])) $draft['aiDesign']['status'] = 'stale';
        shorts_project_usage_fields($draft, $usage);
        shorts_project_save($draftDir, $draft);
        echo json_encode(['draft'=>$draft], JSON_UNESCAPED_UNICODE); exit;
    }
    if (in_array($action, ['requestAiDesign','applyAiDesign'], true)) {
        $id = $_POST['id'] ?? null;
        if (!shorts_queue_id($id)) admin_fail(404, '작업이 없습니다.');
        if ($action === 'requestAiDesign') {
            if (in_array($draft['reviewPreparation']['state'] ?? '', ['analysis','recommendation','design'], true))
                admin_fail(409, '서버에서 검수 준비 중입니다. 완료 또는 중단 후 다시 요청해 주세요.');
            $expectedRevision = $_POST['projectRevision'] ?? null;
            $pending = shorts_ai_reference($draft['aiDesign'] ?? null);
            $validRevision = is_string($expectedRevision) && preg_match('/\A[0-9]+\z/D', $expectedRevision);
            $replayed = $validRevision && $pending && $pending['status'] === 'queued'
                && $pending['id'] === $id && $pending['projectRevision'] === $draft['projectRevision']
                && $pending['projectRevision'] === (int)$expectedRevision + 1
                && $pending['candidateId'] === ($_POST['candidateId'] ?? null)
                && $pending['captionsRevision'] === shorts_captions_revision($_POST['captionsRevision'] ?? null);
            if (!$validRevision || (!$replayed && (int)$expectedRevision !== ($draft['projectRevision'] ?? 0)))
                admin_fail(409, '다른 화면에서 프로젝트가 변경되었습니다. 다시 열어 주세요.');
            $context = shorts_ai_project_context($root, $owner, $draft, $id);
            if (($_POST['candidateId'] ?? null) !== $context['candidateId']
                || shorts_captions_revision($_POST['captionsRevision'] ?? null) !== $context['captionsRevision'])
                admin_fail(409, '선택한 장면 또는 자막이 변경되었습니다. 다시 확인해 주세요.');
            $result = shorts_ai_project_request($root, $owner, $draftDir, $draft, $usage, $id, $aiConfigured);
            http_response_code(202);
        } else {
            if (($draft['reviewPreparation']['state'] ?? '') === 'design')
                admin_fail(409, '서버에서 자동 저장 중입니다. 잠시 후 새로고침해 주세요.');
            $result = shorts_ai_project_apply($root, $owner, $draftDir, $draft, $id, $_POST['revision'] ?? null);
        }
        echo json_encode($result, JSON_UNESCAPED_UNICODE); exit;
    }
    if ($action === 'cancelProduction') {
        $id = $_POST['id'] ?? null;
        // Destructive cancellation never inherits the full-admin legacy-owner bypass.
        $job = shorts_job($root, $id, $owner);
        if (!$job) admin_fail(404, '작업이 없습니다.');
        $path = $root . '/' . $id;
        $state = shorts_job_state($path, $job);
        if ($state['productionPhase'] !== 'final') admin_fail(409, '최종 제작 작업만 삭제할 수 있습니다.');
        $marker = shorts_json($path . '/delete-request.json') ?? [];
        shorts_atomic($path . '/delete-request.json', ['id'=>$id,
            'requestedAt'=>$marker['requestedAt'] ?? gmdate('Y-m-d\TH:i:s\Z'), 'deleteOutputs'=>true]);
        // Intent is durable before any output disappears. The worker owns job-cache cleanup.
        foreach (@scandir(SHORTS_ROOT) ?: [] as $reviewId) {
            if (shorts_id($reviewId) && shorts_review_job(SHORTS_ROOT, $reviewId, $root) === $id) {
                try { shorts_delete_review(SHORTS_ROOT, $reviewId); }
                catch (Throwable $error) { /* Durable intent denies reads; worker retries output cleanup. */ }
            }
        }
        echo json_encode(['deleted'=>true, 'cleanupPending'=>true]); exit;
    }
    $reeditJob = null;
    if ($action === 'openProject' && $explicitProject && $projectId) {
        $existingJob = shorts_job($root, $draft['id'] ?? null, $owner);
        if ($existingJob && shorts_job_state($root . '/' . $existingJob['id'], $existingJob)['status'] === 'completed') {
            $reeditJob = $existingJob;
            $action = 'reedit';
        }
    }
    if ($action === 'newProject' || $action === 'openProject' || $action === 'closeProject') {
        if ($action === 'newProject') $draft = shorts_project_create($accountDir, [], $root, $owner);
        if ($action === 'openProject' && (!$explicitProject || !$projectId)) admin_fail(404, '프로젝트가 없습니다.');
        $_SESSION['shorts_project_id'] = $draft['projectId'] ?? null;
        $_SESSION['shorts_project_editor'] = $action !== 'closeProject';
        echo json_encode(['draft'=>$draft], JSON_UNESCAPED_UNICODE); exit;
    }
    if ($action === 'deleteProject') {
        if (!$explicitProject || !$projectId) admin_fail(404, '프로젝트가 없습니다.');
        $pending = shorts_project_delete($accountDir, $root, $owner, $draft);
        if (($_SESSION['shorts_project_id'] ?? null) === $projectId) {
            $_SESSION['shorts_project_editor'] = false;
            unset($_SESSION['shorts_project_id']);
        }
        http_response_code($pending ? 202 : 200);
        echo json_encode(['cleanupPending'=>$pending, 'projectId'=>$projectId]); exit;
    }
    if ($action === 'rerenderCompleted') {
        $sourceId = $_POST['id'] ?? null;
        $sourceJob = shorts_job($root, $sourceId, $owner);
        if (!$sourceJob || ($draft['id'] ?? null) !== $sourceId) admin_fail(404, '완성된 작업이 없습니다.');
        $sourcePath = $root . '/' . $sourceId;
        $state = shorts_job_state($sourcePath, $sourceJob);
        if ($state['status'] !== 'completed' || file_exists($sourcePath . '/delete-request.json')
            || is_link($sourcePath . '/delete-request.json')) admin_fail(409, '완료된 작업만 다시 제작할 수 있습니다.');
        $selection = shorts_final_saved_selection($draft, $state, $music);
        $fields = shorts_draft_fields($draft);
        if (!$selection || !$fields) admin_fail(422, '저장된 장면·자막·디자인·음악을 확인해 주세요.');
        // Consent belongs to this render only. Never duplicate a previous automatic upload.
        $selection['autoUploadYoutube'] = false;
        $id = bin2hex(random_bytes(16));
        $staging = $root . '/.staging-' . $id;
        if (!mkdir($staging, 0700)) throw new RuntimeException('staging');
        $request = array_merge($fields, ['id'=>$id, 'owner'=>$owner, 'projectId'=>$projectId,
            'phase'=>'analyze', 'cloneFromJobId'=>$sourceId, 'autoUploadYoutube'=>false,
            'createdAt'=>gmdate('Y-m-d\TH:i:s\Z'), 'sourceType'=>$sourceJob['sourceType'] ?? 'youtube']);
        if (isset($sourceJob['youtubeUrl'])) $request['youtubeUrl'] = $sourceJob['youtubeUrl'];
        // Worker rejects selection.json on an unmaterialized clone. The existing CLI scan
        // publishes this immutable intent only after cache cloning reaches awaiting_selection.
        shorts_atomic($staging . '/request.json', $request);
        shorts_atomic($staging . '/rerender-intent.json', ['selection'=>$selection, 'sourceId'=>$sourceId]);
        shorts_project_snapshot($draftDir, $draft);
        $draft['id'] = $id;
        $draft['jobIds'][] = $id;
        $draft['jobIds'] = array_values(array_unique($draft['jobIds']));
        $draft['autoUploadYoutube'] = false;
        $draft['step'] = 4;
        unset($draft['aiDesign'], $draft['reviewPreparation']);
        $draft['rerenderReceipt'] = ['id'=>$id, 'sourceId'=>$sourceId, 'requestRevision'=>(int)$_POST['projectRevision']];
        shorts_project_save($draftDir, $draft);
        if (!rename($staging, $root . '/' . $id)) throw new RuntimeException('publish');
        http_response_code(202); echo json_encode(['id'=>$id, 'status'=>'queued', 'draft'=>$draft,
            'projectRevision'=>$draft['projectRevision']], JSON_UNESCAPED_UNICODE); exit;
    }
    if ($action === 'reedit' || $action === 'reeditAutomation') {
        $automation = $action === 'reeditAutomation';
        if ($automation) {
            $reviewId = null;
            $oldId = $_POST['sourceId'] ?? null;
            if (!is_string($oldId) || !preg_match('/\Aa070feed[a-f0-9]{24}\z/D', $oldId))
                admin_fail(422, '자동 제작 영상 번호를 확인해 주세요.');
            // Only the worker's small public-to-site projection. Never traverse the private queue.
            $exports = $root . '/.automation-edits';
            $oldPath = $exports . '/' . $oldId;
            $missing = '아직 편집 자료가 없습니다. 잠시 후 다시 시도하거나 관리자에게 문의해 주세요.';
            if (is_link($exports) || !is_dir($exports) || is_link($oldPath) || !is_dir($oldPath)) admin_fail(409, $missing);
            $oldJob = @shorts_json($oldPath . '/request.json');
            $status = @shorts_json($oldPath . '/status.json');
            $oldSelection = @shorts_json($oldPath . '/selection.json');
            if (($oldJob['id'] ?? null) !== $oldId || ($oldJob['owner'] ?? null) !== $owner
                || ($oldJob['phase'] ?? null) !== 'analyze' || ($oldJob['sourceType'] ?? null) !== 'youtube'
                || !is_string($oldJob['sourceVideoId'] ?? null)
                || shorts_youtube_url($oldJob['youtubeUrl'] ?? null) !== 'https://www.youtube.com/watch?v=' . $oldJob['sourceVideoId']
                || ($status['id'] ?? null) !== $oldId || ($status['status'] ?? null) !== 'completed'
                || !is_array($oldSelection['design'] ?? null) || ($oldSelection['autoUploadYoutube'] ?? null) !== false)
                admin_fail(409, $missing);
            $unavailable = 0;
            $cloneHistory = [$oldId => ['batch'=>1]];
        } else {
            $reviewId = $_POST['reviewId'] ?? null;
            if (!$reeditJob && (!is_string($reviewId) || !shorts_id($reviewId))) admin_fail(422, '완성 영상을 확인해 주세요.');
            $oldJob = $reeditJob ?? shorts_review_source_job($root, $reviewId, $owner);
            if (!$oldJob) admin_fail(404, '보관된 원본 작업을 찾지 못했습니다.');
            $oldId = $oldJob['id'];
            $oldPath = $root . '/' . $oldId;
            $retained = shorts_project_retained_completion($root, $oldId);
            if (!$retained && (file_exists($oldPath . '/delete-request.json') || is_link($oldPath . '/delete-request.json'))) admin_fail(409, '삭제 중인 원본입니다.');
            if (!$retained && shorts_job_state($oldPath, $oldJob)['status'] !== 'completed') admin_fail(409, '완료된 작업만 복사할 수 있습니다.');
            $unavailable = 0;
            $cloneHistory = shorts_project_clone_history($accountDir, $root, $owner, $oldJob, $unavailable);
            $oldSelection = shorts_json($oldPath . '/selection.json') ?? [];
        }
        $design = $oldSelection['design'] ?? [];
        if (!is_array($design)) admin_fail(422, '저장된 디자인을 확인해 주세요.');
        // Published repairs can correct the title after the immutable parent selection.
        if (is_string($reviewId) && shorts_bundle(SHORTS_ROOT, $reviewId)) {
            $completedMeta = shorts_json(SHORTS_ROOT . '/' . $reviewId . '/review.json', 16384) ?? [];
            $completedTitle = $completedMeta['title'] ?? null;
            if (is_string($completedTitle) && trim($completedTitle) !== ''
                && count(preg_split('//u', $completedTitle, -1, PREG_SPLIT_NO_EMPTY) ?: []) <= 100) {
                $design['title'] = $completedTitle;
                $oldSelection['design'] = $design;
            }
        }
        unset($design['sourceType'], $design['youtubeUrl']);
        $settings = array_merge($oldJob, $design);
        // Legacy automation exports may only carry the raw YouTube title. Never
        // normalize saved projects, overwrite a distinct design title or change the source.
        if ($automation) {
            $raw = $oldJob['title'] ?? $design['title'] ?? null;
            if (is_string($raw) && preg_match('/\A([0-9]{2})([0-9]{2})([0-9]{2})\s+(\S.*)\z/us', trim($raw), $parts)
                && checkdate((int)$parts[2], (int)$parts[3], 2000 + (int)$parts[1])) {
                if ($settings['title'] === $raw) $settings['title'] = $parts[4];
                if (($settings['sourcePublishedDate'] ?? '') === '') {
                    $settings['sourcePublishedDate'] = "20{$parts[1]}-{$parts[2]}-{$parts[3]}";
                }
            }
        }
        $copy = shorts_draft_fields($settings);
        if (!$copy) admin_fail(422, '저장된 원본 설정을 확인해 주세요.');
        unset($oldSelection['bodyPreviewRevision']);
        $selection = shorts_selection($oldSelection, $music);
        // A missing music catalog entry must not prevent reuse of the original design.
        if (!$selection && isset($oldSelection['musicId'])) {
            $oldSelection['musicId'] = 'none';
            $selection = shorts_selection($oldSelection, $music);
        }
        if ($automation && (!$selection || count($selection['candidateIds']) !== 1)) admin_fail(409, $missing);
        if ($selection) $copy['selection'] = $selection;
        $copy['autoUploadYoutube'] = false;
        $copy['step'] = 3;
        $copy['cloneFromJobId'] = $oldId;
        if ($automation) $copy['cloneFromAutomation'] = true;
        $copy['unavailableAnalyses'] = $unavailable;
        $copy['sourceUploaded'] = ($copy['sourceType'] ?? '') === 'upload';
        $copy = shorts_project_create($accountDir, $copy, $root, $owner);
        $copyPath = shorts_project_path($accountDir, $copy['projectId']);
        $cloneUsage = ['analyses'=>[], 'designs'=>[]];
        $publications = [];
        $copy['jobIds'] = [];
        foreach ($cloneHistory as $sourceId => $entry) {
            $cloneId = bin2hex(random_bytes(16));
            $settings = $sourceId === $oldId ? $copy
                : array_merge(shorts_draft_fields($entry['job']), $entry['draft'] ?? []);
            // Editing snapshots retain design/selection, but never old identity, paid work or preview state.
            $snapshot = shorts_draft_fields($settings);
            $priorSelection = $settings['selection'] ?? [];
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
            if ($automation) {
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
                $id = $cloneId;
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
        $_SESSION['shorts_project_id'] = $copy['projectId'];
        $_SESSION['shorts_project_editor'] = true;
        http_response_code(202); echo json_encode(['draft'=>$copy, 'id'=>$id], JSON_UNESCAPED_UNICODE); exit;
    }
    if ($action === 'dismiss' || $action === 'retry') {
        $oldId = $_POST['id'] ?? null;
        $oldJob = shorts_job($root, $oldId, $owner);
        if (!$oldJob) admin_fail(404, '작업이 없습니다.');
        if ($action === 'retry' && $explicitProject && ($draft['id'] ?? null) !== $oldId) admin_fail(409, '해당 프로젝트를 먼저 열어 주세요.');
        $oldPath = $root . '/' . $oldId;
        if ($action === 'retry' && (file_exists($oldPath . '/delete-request.json') || is_link($oldPath . '/delete-request.json'))) admin_fail(409, '삭제 중인 작업은 다시 분석할 수 없습니다.');
        $oldState = shorts_job_state($oldPath, $oldJob);
        if ($action === 'dismiss') {
            if ($oldState['status'] !== 'completed') admin_fail(409, '완료된 작업만 목록에서 숨길 수 있습니다.');
            if (!file_exists($oldPath . '/dismissed.json')) {
                shorts_atomic($oldPath . '/dismissed.json', ['id'=>$oldId, 'dismissedAt'=>gmdate('Y-m-d\TH:i:s\Z'), 'reason'=>'manual']);
            }
            echo json_encode(['ok'=>true]); exit;
        }
        if ($oldState['status'] !== 'failed' || ($draft['id'] ?? null) !== $oldId)
            admin_fail(409, '현재 프로젝트의 실패한 작업만 다시 요청할 수 있습니다.');
        // Compatibility alias: old clients cannot bypass the explicit paid-analysis
        // gate, cache reuse, or the new durable project limits.
        $cachedId = $oldJob['sourceJobId'] ?? $draft['sourceJobId'] ?? null;
        $cached = shorts_job($root, $cachedId, $owner);
        $cachedState = $cached ? shorts_job_state($root . '/' . $cachedId, $cached) : null;
        if ($cachedState && in_array($cachedState['status'], ['source_ready','awaiting_selection','completed'], true)) {
            $draft['sourceJobId'] = $cachedId;
            $action = 'analyze';
        } else {
            $action = 'downloadSource';
        }
    }
    if ($action === 'saveCandidateCaptions') {
        $id = $_POST['id'] ?? null;
        $job = shorts_job($root, $id, $owner);
        if (!$job || ($draft['id'] ?? null) !== $id) admin_fail(404, '작업이 없습니다.');
        $path = $root . '/' . $id;
        $state = shorts_job_state($path, $job);
        if ($state['status'] !== 'awaiting_selection' || count($state['candidates']) !== 3
            || file_exists($path . '/selection.json') || is_link($path . '/selection.json')) admin_fail(409, '제작 중에는 자막을 수정할 수 없습니다.');
        $candidateId = $_POST['candidateId'] ?? null;
        $index = array_search($candidateId, array_column($state['candidates'], 'id'), true);
        if ($index === false) admin_fail(422, '장면을 확인해 주세요.');
        $candidate = $state['candidates'][$index];
        $captions = shorts_captions($_POST['captions'] ?? null, $candidate['durationSeconds']);
        $revision = shorts_captions_revision($_POST['captionsRevision'] ?? null);
        if ($captions === null || $revision === null) admin_fail(422, '자막 시간·내용을 확인해 주세요.');
        if ($revision !== $candidate['captionsRevision']) admin_fail(409, '다른 화면에서 자막이 변경되었습니다. 새로고침 후 다시 수정해 주세요.');
        if ($revision >= 999999999) admin_fail(409, '자막 저장 한도에 도달했습니다.');
        $base = $path . '/candidate-captions';
        if (is_link($base) || (!is_dir($base) && !mkdir($base, 0700))) admin_fail(503, '자막 저장소 오류');
        $saved = ['candidateId'=>$candidateId, 'captions'=>$captions, 'captionsRevision'=>$revision + 1];
        shorts_atomic($base . '/' . $candidateId . '.json', $saved);
        echo json_encode($saved, JSON_UNESCAPED_UNICODE); exit;
    }
    if ($action === 'bodyPreview') {
        $id = $_POST['id'] ?? null;
        $job = shorts_job($root, $id, $owner);
        if (!$job || ($draft['id'] ?? null) !== $id) admin_fail(404, '작업이 없습니다.');
        $path = $root . '/' . $id;
        $state = shorts_job_state($path, $job);
        $selection = shorts_selection($_POST, $music);
        if (!$selection || count($selection['candidateIds']) !== 1 || !isset($selection['removeSilence'])) admin_fail(422, '본문 설정을 확인해 주세요.');
        if ($state['status'] !== 'awaiting_selection' || count($state['candidates']) !== 3) admin_fail(409, '장면 준비를 기다려 주세요.');
        $candidateIndex = array_search($selection['candidateIds'][0], array_column($state['candidates'], 'id'), true);
        if ($candidateIndex === false || ($selection['captionsRevision'] ?? 0) !== $state['candidates'][$candidateIndex]['captionsRevision'])
            admin_fail(409, '자막이 변경되었습니다. 새로고침 후 미리보기를 제작해 주세요.');
        $overrides = shorts_candidate_overrides($state['candidates'], $selection['candidateIds'][0]);
        $base = $path . '/body-previews';
        if (is_link($base) || (!is_dir($base) && !mkdir($base, 0700))) admin_fail(503, '미리보기 저장소 오류');
        if (count(shorts_ai_directories($base)) >= 20) admin_fail(409, '미리보기 요청 한도(20회)에 도달했습니다.');
        $revision = bin2hex(random_bytes(16));
        $dir = $base . '/' . $revision;
        if (!mkdir($dir, 0700)) admin_fail(503, '미리보기 저장소 오류');
        shorts_atomic($dir . '/request.json', ['revision'=>$revision,
            'candidateId'=>$selection['candidateIds'][0], 'speed'=>$selection['speed'],
            'removeSilence'=>$selection['removeSilence'], 'backgroundId'=>$selection['backgroundId'], 'musicId'=>$selection['musicId'],
            'musicStartSeconds'=>$selection['musicStartSeconds'], 'musicVolume'=>$selection['musicVolume'], 'candidateOverrides'=>$overrides]);
        http_response_code(202); echo json_encode(['revision'=>$revision, 'status'=>'queued']); exit;
    }
    if ($action === 'resetDraft') {
        if (!$projectId) { echo json_encode(['ok'=>true]); exit; }
        shorts_project_snapshot($draftDir, $draft);
        if (is_link($draftDir . '/source')) throw new RuntimeException('unsafe');
        if (is_file($draftDir . '/source')) unlink($draftDir . '/source');
        $draft = array_merge(shorts_project_default(), array_intersect_key($draft,
            array_flip(['projectId','projectRevision','createdAt','jobIds'])));
        shorts_project_save($draftDir, $draft);
        echo json_encode(['ok'=>true, 'projectRevision'=>$draft['projectRevision']]); exit;
    }
    if ($action === 'saveDraft' || $action === 'legacy') {
        $fields = shorts_draft_fields($_POST);
        if (!$fields) admin_fail(422, '제목(100자), 업로드 날짜(YYYY-MM-DD), 엔딩 제목(100자)·본문(300자, 최대 10장), 배경 또는 단계를 확인해 주세요.');
        if (!$projectId) {
            $draft = shorts_project_create($accountDir, [], $root, $owner);
            $projectId = $draft['projectId'];
            $draftDir = shorts_project_path($accountDir, $projectId);
        }
        $file = $_FILES['source'] ?? null;
        if ($file !== null && (!is_array($file) || !isset($file['error']) || is_array($file['error']))) admin_fail(422, '잘못된 업로드입니다.');
        if ($file && $file['error'] !== UPLOAD_ERR_NO_FILE) {
            if ($file['error'] !== UPLOAD_ERR_OK || !is_string($file['tmp_name'] ?? null)
                || !is_uploaded_file($file['tmp_name']) || ($file['size'] ?? 0) <= 0
                || $file['size'] > 2147483648) admin_fail(422, '원본 업로드에 실패했습니다. 파일은 최대 2GiB입니다.');
            $mime = (new finfo(FILEINFO_MIME_TYPE))->file($file['tmp_name']);
            if (!in_array($mime, ['video/mp4','video/quicktime','video/x-matroska','video/webm'], true)) admin_fail(422, 'MP4, MOV, MKV, WebM 영상만 지원합니다.');
            $temp = $draftDir . '/.source-' . bin2hex(random_bytes(8));
            if (!move_uploaded_file($file['tmp_name'], $temp)) throw new RuntimeException('upload');
            chmod($temp, 0600);
            if (is_link($draftDir . '/source') || !rename($temp, $draftDir . '/source')) { @unlink($temp); throw new RuntimeException('source'); }
            $draft = array_intersect_key($draft, array_flip(['projectId','projectRevision','createdAt','jobIds'])); // Keep project identity when replacing source.
            $draft['sourceUploaded'] = true;
            $draft['sourceName'] = mb_substr_safe(basename(is_string($file['name'] ?? null) ? $file['name'] : '원본 영상'), 200);
        }
        // Editing the source invalidates readiness, not immutable history or usage.
        $previousFields = shorts_draft_fields($draft) ?? $draft;
        $sourceChanged = $file && $file['error'] !== UPLOAD_ERR_NO_FILE;
        foreach (['sourceType','youtubeUrl'] as $key) {
            if (($previousFields[$key] ?? null) !== $fields[$key]) $sourceChanged = true;
        }
        if ($sourceChanged) {
            shorts_project_snapshot($draftDir, $draft);
            unset($draft['id'], $draft['selection'], $draft['sourceJobId'], $draft['sourceReady'], $draft['aiDesign'], $draft['lastStart']);
        }
        $draft = array_merge($draft, $fields);
        if ($sourceChanged || ($_POST['candidateIds'] ?? null) === '[]' || ($_POST['candidateIds'] ?? null) === []) {
            unset($draft['selection']);
        } elseif (array_key_exists('candidateIds', $_POST) || (isset($_POST['candidateId']) && $_POST['candidateId'] !== '')) {
            $selectionInput = $_POST;
            $selectionInput['backgroundId'] = $_POST['selectionBackgroundId'] ?? $_POST['backgroundId'] ?? null;
            $selection = shorts_selection($selectionInput, $music);
            if (!$selection) admin_fail(422, '장면·속도·배경·음악 선택을 확인해 주세요.');
            $draft['selection'] = $selection;
        }
        shorts_project_save($draftDir, $draft);
        if ($action === 'saveDraft') { echo json_encode(['draft'=>$draft], JSON_UNESCAPED_UNICODE); exit; }
    }
    if (in_array($action, ['downloadSource','analyze','legacy'], true)) {
        if (!is_bool($draft['endingEnabled'] ?? null)) admin_fail(422, '엔딩 사용 설정을 확인해 주세요.');
        $youtube = ($draft['sourceType'] ?? 'upload') === 'youtube';
        if (trim($draft['title']) === '' || ($youtube ? shorts_youtube_url($draft['youtubeUrl'] ?? null) === null : !$draft['sourceUploaded'])) {
            admin_fail(422, '제목과 서버에 저장된 원본 또는 공개 YouTube 영상 링크가 필요합니다.');
        }
        $download = $action === 'downloadSource';
        if (isset($_POST['prepareReview']) && !in_array($_POST['prepareReview'], ['true','false'], true))
            admin_fail(422, '검수 준비 설정이 유효하지 않습니다.');
        $prepareReview = $action === 'analyze' && $explicitProject && ($_POST['prepareReview'] ?? 'false') === 'true';
        if ($download && !empty($draft['cloneFromJobId']) && !empty($draft['id'])) {
            admin_fail(409, '기존 원본과 분석 결과를 복원하는 작업입니다. 다시 다운로드하지 않습니다. 복원 완료 후 AI 분석을 추가할 수 있습니다.');
        }
        $sourceId = $draft['sourceJobId'] ?? null;
        $previous = shorts_job($root, $draft['id'] ?? null, $owner);
        $previousState = $previous ? shorts_job_state($root . '/' . $previous['id'], $previous) : null;
        // Legacy analyzed jobs are valid reusable sources; never rerun them implicitly.
        if (!$sourceId && $previous && in_array($previousState['status'], ['awaiting_selection','completed'], true))
            $sourceId = $previous['sourceJobId'] ?? $previous['id'];
        $source = shorts_job($root, $sourceId, $owner);
        $sourceState = $source ? shorts_job_state($root . '/' . $sourceId, $source) : null;
        $ready = $sourceState && in_array($sourceState['status'], ['source_ready','awaiting_selection','completed'], true);
        if ($download && $source && $sourceState['status'] !== 'failed') {
            echo json_encode(['id'=>$sourceId, 'reused'=>true, 'draft'=>$draft, 'projectRevision'=>$draft['projectRevision']], JSON_UNESCAPED_UNICODE); exit;
        }
        if ($action === 'analyze') {
            if (!$explicitProject && $previous && in_array($previousState['status'], ['awaiting_selection','rendering','completed'], true)) {
                echo json_encode(['id'=>$previous['id'], 'projectRevision'=>$draft['projectRevision']]); exit;
            }
            if ($previous && ($previous['requestPhase'] ?? '') !== 'download'
                && in_array($previousState['status'], ['queued','analyzing'], true)) {
                echo json_encode(['id'=>$previous['id'], 'reused'=>true, 'draft'=>$draft, 'projectRevision'=>$draft['projectRevision']], JSON_UNESCAPED_UNICODE); exit;
            }
            foreach ($usage['analyses'] as $entry) {
                if ($entry['id'] === ($draft['id'] ?? null)) continue;
                $running = shorts_job($root, $entry['id'], $owner);
                if ($running && in_array(shorts_job_state($root . '/' . $entry['id'], $running)['status'], ['queued','analyzing'], true))
                    admin_fail(409, '이 프로젝트의 AI 분석이 이미 진행 중입니다. 분석 이력에서 진행 중인 작업을 확인해 주세요.');
            }
            if (!$ready) admin_fail(409, '영상 다운로드가 완료된 후 AI 분석을 시작해 주세요.');
            if (!$aiConfigured) admin_fail(503, 'AI 인증 또는 전사 설정이 준비되지 않았습니다.');
            if (count($usage['analyses']) >= 5) admin_fail(409, '이 프로젝트의 AI 분석 한도(5회)에 도달했습니다.');
        }
        shorts_project_snapshot($draftDir, $draft);
        $startRevision = $draft['projectRevision'];
        $id = bin2hex(random_bytes(16));
        $staging = $root . '/.upload-' . $id . '-' . bin2hex(random_bytes(8));
        if (!mkdir($staging, 0700)) throw new RuntimeException('mkdir');
        try {
            if (!$youtube && $action !== 'analyze') {
                if (!copy($draftDir . '/source', $staging . '/source')) throw new RuntimeException('copy');
                chmod($staging . '/source', 0600);
            }
            $request = ['id'=>$id, 'owner'=>$owner, 'projectId'=>$draft['projectId'], 'phase'=>'analyze', 'title'=>$draft['title'],
                'sourcePublishedDate'=>$draft['sourcePublishedDate'], 'introChurchName'=>$draft['introChurchName'],
                'sourceType'=>$youtube ? 'youtube' : 'upload', 'youtubeUrl'=>$youtube ? $draft['youtubeUrl'] : '',
                'endingTexts'=>$draft['endingTexts'],
                'storyboardOrder'=>$draft['storyboardOrder'],
                'endingBackgroundIds'=>$draft['endingBackgroundIds'] ?? array_fill(0, count($draft['endingTexts']), null),
                'fontId'=>$draft['fontId'] ?? 'nanum-gothic',
                'introFontId'=>$draft['introFontId'] ?? null,
                'introFontSize'=>$draft['introFontSize'] ?? 90,
                'introBackgroundId'=>$draft['introBackgroundId'] ?? null,
                'endingFontIds'=>$draft['endingFontIds'] ?? array_fill(0, count($draft['endingTexts']), null),
                'endingFontSizes'=>$draft['endingFontSizes'] ?? array_fill(0, count($draft['endingTexts']), 76),
                'endingTextAlign'=>$draft['endingTextAlign'] ?? 'center',
                'introDurationSeconds'=>$draft['introDurationSeconds'] ?? shorts_default_slide_duration(true, $draft['introTransition'] ?? $draft['transitionEffect'] ?? 'none'),
                'endingDurationSeconds'=>$draft['endingDurationSeconds'] ?? shorts_default_slide_duration(false, $draft['transitionEffect'] ?? 'none'),
                'endingDurations'=>$draft['endingDurations'] ?? array_fill(0, count($draft['endingTexts']), null),
                'transitionEffect'=>$draft['transitionEffect'] ?? 'none',
                'introTransition'=>$draft['introTransition'] ?? null,
                'endingTransitions'=>$draft['endingTransitions'] ?? array_fill(0, count($draft['endingTexts']), null),
                'backgroundId'=>$draft['backgroundId'], 'introEnabled'=>$draft['introEnabled'], 'endingEnabled'=>$draft['endingEnabled'] ?? true];
            if (array_key_exists('endingTitles', $draft)) $request['endingTitles'] = $draft['endingTitles'];
            if ($action !== 'legacy') {
                $request['requestPhase'] = $download ? 'download' : 'analysis';
                if (!$download) {
                    $request['sourceJobId'] = $sourceId;
                    $request['analysisBatch'] = count($usage['analyses']) + 1;
                }
            }
            if ($action === 'legacy') {
                $start = filter_var($_POST['startSeconds'] ?? null, FILTER_VALIDATE_FLOAT);
                $duration = filter_var($_POST['durationSeconds'] ?? null, FILTER_VALIDATE_FLOAT);
                if ($start === false || $start === null || !is_finite($start) || $start < 0 || $start > 86400
                    || $duration === false || $duration === null || !is_finite($duration) || $duration < 31 || $duration > 51) {
                    throw new InvalidArgumentException('시작 초와 본편 길이(31~51초)를 확인해 주세요.');
                }
                unset($request['phase']); $request['startSeconds']=$start; $request['durationSeconds']=$duration;
            }
            shorts_atomic($staging . '/request.json', $request);
            if ($action === 'analyze') {
                $usage['analyses'][] = ['id'=>$id, 'sourceJobId'=>$sourceId, 'batch'=>count($usage['analyses']) + 1, 'createdAt'=>gmdate('Y-m-d\TH:i:s\Z')];
                shorts_atomic($draftDir . '/usage.json', $usage);
            }
            unset($draft['selection'], $draft['aiDesign']);
            $draft['jobIds'] = array_values(array_unique(array_merge($draft['jobIds'] ?? [], [$id])));
            $draft['sourceJobId'] = $download ? $id : $sourceId;
            $draft['sourceReady'] = !$download && $ready;
            $draft['lastStart'] = ['action'=>$action, 'id'=>$id, 'projectRevision'=>$startRevision];
            $draft['id'] = $id; $draft['step'] = $action === 'legacy' ? 4 : 3;
            shorts_project_usage_fields($draft, $usage);
            unset($draft['reviewPreparation']);
            if ($prepareReview) shorts_review_begin($draft, $id, $startRevision);
            shorts_project_save($draftDir, $draft);
            // Counters/context are durable before any paid worker can see this batch.
            if (!rename($staging, $root . '/' . $id)) throw new RuntimeException('publish');
        } catch (Throwable $error) {
            @unlink($staging . '/source'); @unlink($staging . '/request.json'); @rmdir($staging); throw $error;
        }
        http_response_code(202); echo json_encode(['id'=>$id, 'status'=>'queued', 'draft'=>$draft, 'projectRevision'=>$draft['projectRevision']], JSON_UNESCAPED_UNICODE); exit;
    }
    $id = $_POST['id'] ?? null;
    $job = shorts_job($root, $id, $owner);
    $selection = shorts_selection($_POST, $music);
    if (!$selection) admin_fail(422, '장면·속도·배경·음악 선택을 확인해 주세요.');
    if (!$job || ($draft['id'] ?? null) !== $id) admin_fail(404, '제작 요청이 없습니다.');
    $path = $root . '/' . $id;
    $state = shorts_job_state($path, $job);
    if ($state['rerenderPending']) {
        echo json_encode(['id'=>$id, 'status'=>'queued', 'reused'=>true]); exit;
    }
    if (count($selection['candidateIds']) !== 1) admin_fail(422, '새 제작은 장면 하나만 선택해 주세요.');
    $candidateIndex = array_search($selection['candidateIds'][0], array_column($state['candidates'], 'id'), true);
    if ($candidateIndex === false || ($selection['captionsRevision'] ?? 0) !== $state['candidates'][$candidateIndex]['captionsRevision'])
        admin_fail(409, '자막이 변경되었습니다. 새로고침 후 미리보기를 다시 제작해 주세요.');
    $overrides = shorts_candidate_overrides($state['candidates'], $selection['candidateIds'][0]);
    if ($overrides) $selection['candidateOverrides'] = $overrides;
    if ($action === 'finalizeDirect') {
        $saved = shorts_selection($draft['selection'], $music);
        if (!$saved || $saved['candidateIds'] !== $selection['candidateIds']
            || ($saved['captionsRevision'] ?? 0) !== $state['candidates'][$candidateIndex]['captionsRevision'])
            admin_fail(409, '저장된 장면과 자막을 다시 확인해 주세요.');
        // Direct final uses the last revision-locked persisted settings, not POST values.
        $suppliedPreview = $selection['bodyPreviewRevision'] ?? null;
        $selection = $saved;
        unset($selection['bodyPreviewRevision']);
        if ($suppliedPreview !== null) $selection['bodyPreviewRevision'] = $suppliedPreview;
    }
    if ($action !== 'finalizeDirect' || isset($selection['bodyPreviewRevision'])) {
        $preview = shorts_body_preview($path, $selection['bodyPreviewRevision'] ?? null);
        if (!$preview || !shorts_body_matches($preview, $selection)) admin_fail(409, '현재 설정의 본문 미리보기를 먼저 렌더링해 주세요.');
    }
    if ($action === 'finalizeDirect') {
        $previewRevision = $selection['bodyPreviewRevision'] ?? null;
        $selection = shorts_final_saved_selection($draft, $state, $music);
        if (!$selection) admin_fail(409, '저장된 장면과 자막을 다시 확인해 주세요.');
        if ($previewRevision !== null) $selection['bodyPreviewRevision'] = $previewRevision;
    } else {
        $selection['autoUploadYoutube'] = ($draft['autoUploadYoutube'] ?? false) === true;
        $selection['candidateId'] = $selection['candidateIds'][0];
        unset($selection['candidateIds']);
        $selection['design'] = shorts_final_design($draft);
    }
    $existing = shorts_json($path . '/selection.json');
    if ($existing !== null) {
        if (($existing['autoUploadYoutube'] ?? false) !== $selection['autoUploadYoutube']
            || shorts_selection($existing, $music) != shorts_selection($selection, $music)
            || (isset($existing['design']) && $existing['design'] != $selection['design'])) admin_fail(409, '이미 최종 제작을 시작했습니다.');
    } else {
        if ($state['status'] !== 'awaiting_selection' || count($state['candidates']) !== 3) admin_fail(409, '실제 미리보기 3개가 준비된 뒤 선택해 주세요.');
        shorts_atomic($path . '/selection.json', $selection);
    }
    $draft['selection'] = $selection; $draft['step'] = 4;
    shorts_project_save($draftDir, $draft);
    http_response_code(202); echo json_encode(['id'=>$id, 'status'=>'queued', 'projectRevision'=>$draft['projectRevision']]);
} catch (ShortsReviewException $error) {
    admin_fail($error->getCode(), $error->getMessage());
} catch (InvalidArgumentException $error) {
    admin_fail(422, $error->getMessage());
} catch (Throwable $error) {
    admin_fail(503, '제작 요청을 저장하지 못했습니다. 잠시 후 다시 시도해 주세요.');
}
