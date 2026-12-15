<?php
// Exercise real terminating PHP endpoint code against the existing memory filesystem.
[$out, $migrated, $listing] = $runLifecycle($queueNodes);
$legacyId = substr(hash('sha256', 'legacy-project:' . $owner), 0, 32);
check(count($listing['projects']) === 1 && $listing['projects'][0]['projectId'] === $legacyId, 'legacy draft becomes exactly one project');
check(!$listing['editorOpen'] && $listing['draft']['projectId'] === $legacyId, 'first visit lands on saved projects');
check($migrated[$migratedDraftPath . '/source']['data'] === $queueNodes[$draftPath . '/source']['data'], 'migration preserves uploaded original');
check(!isset($migrated[$draftPath . '/draft.json']) && !isset($migrated[$draftPath . '/source']), 'legacy copies removed only after durable migration');
[$out, $migratedAgain, $listingAgain] = $runLifecycle($migrated);
check($migratedAgain === $migrated && $listingAgain['draft'] === $listing['draft'], 'migration is idempotent');

[$out, $two, $created, $session] = $runLifecycle($migrated, ['action'=>'newProject','csrf'=>'abc']);
$project = $created['draft']; $projectId = $project['projectId'];
$newDraftPath = $draftPath . '/projects/' . $projectId;
check($projectId !== $legacyId && !isset($project['id']), 'new draft is independent before analysis');
check($session['shorts_project_id'] === $projectId && $session['shorts_project_editor'], 'new project opens editor session');
$save = ['action'=>'saveDraft','csrf'=>'abc','projectId'=>$projectId,'projectRevision'=>(string)$project['projectRevision'],
    'title'=>'분석 전 보관', 'sourceType'=>'youtube','youtubeUrl'=>'','endingTexts'=>json_encode(['새 프로젝트 엔딩']),
    'endingTitles'=>json_encode(['새 프로젝트 제목']),
    'storyboardOrder'=>json_encode(['intro','body','ending-0']), 'introEnabled'=>'true', 'step'=>'2'];
[$out, $saved, $savedResult] = $runLifecycle($two, $save, true, 'full', $session);
check(str_contains($out, '|STATUS=200') && $savedResult['draft']['title'] === '분석 전 보관', 'draft persists without analysis or source URL');
check($saved[$migratedDraftPath . '/draft.json'] === $migrated[$migratedDraftPath . '/draft.json'], 'saving new project cannot overwrite migrated project');
check(count(array_filter(array_keys($saved), fn($path) => str_ends_with($path, '/request.json'))) === count(array_filter(array_keys($migrated), fn($path) => str_ends_with($path, '/request.json'))), 'saving project never enqueues paid work');
[$out, , $refreshed] = $runLifecycle($saved, [], true, 'shorts', $session);
check($refreshed['editorOpen'] && $refreshed['draft']['projectId'] === $projectId && $refreshed['draft']['step'] === 2, 'refresh and shared shorts role restore selected editor');
check(count($refreshed['projects']) === 2, 'full and shorts roles share multiple projects');
check($refreshed['draft']['endingTitles'] === ['새 프로젝트 제목'] && $refreshed['draft']['endingTexts'] === ['새 프로젝트 엔딩'], 'title/body persist independently through project refresh');

[$out, $stale] = $runLifecycle($saved, $save, true, 'shorts', $session);
check(str_contains($out, '|STATUS=409') && $stale === $saved, 'concurrent stale save rejects without overwrite');
foreach ([null, [], '', '../escape', str_repeat('f', 32)] as $invalidId) {
    [$out, $unchanged] = $runLifecycle($saved, array_merge($save, ['projectId'=>$invalidId]), true, 'full', $session);
    check(str_contains($out, '|STATUS=404') && $unchanged === $saved, 'invalid or foreign project cannot fall back to selected project');
}
foreach ([null, '', '1.0', [], '-1'] as $invalidVersion) {
    [$out, $unchanged] = $runLifecycle($saved, array_merge($save, ['projectRevision'=>$invalidVersion]), true, 'full', $session);
    check(str_contains($out, '|STATUS=409') && $unchanged === $saved, 'invalid revision does not write');
}
foreach ([['csrf'=>'wrong'], ['csrf'=>null]] as $invalidCsrf) {
    [$out, $unchanged] = $runLifecycle($saved, array_merge($save, $invalidCsrf), true, 'full', $session);
    check(str_contains($out, '|STATUS=403') && $unchanged === $saved, 'project save retains CSRF protection');
}
[$out, $unchanged] = $runLifecycle($saved, ['action'=>'newProject','csrf'=>'abc'], false);
check(str_contains($out, '|STATUS=401') && $unchanged === $saved, 'project creation requires authentication');
[$out, $same, $opened, $legacySession] = $runLifecycle($saved, ['action'=>'openProject','csrf'=>'abc','projectId'=>$legacyId], true, 'full', $session);
check($opened['draft']['projectId'] === $legacyId, 'switch opens exactly the requested project');
// A delayed save from another tab targets its original project even after session selection changes.
$save['projectRevision'] = (string)$savedResult['draft']['projectRevision'];
$save['title'] = '이전 탭 저장';
[$out, $afterSwitch] = $runLifecycle($saved, $save, true, 'full', $legacySession);
check(str_contains($out, '|STATUS=200') && $afterSwitch[$migratedDraftPath.'/draft.json'] === $saved[$migratedDraftPath.'/draft.json'], 'delayed save cannot overwrite newly selected project');
[$out, , $closed, $closedSession] = $runLifecycle($afterSwitch, ['action'=>'closeProject','csrf'=>'abc','projectId'=>$legacyId], true, 'full', $legacySession);
[$out, , $closedReload] = $runLifecycle($afterSwitch, [], true, 'shorts', $closedSession);
check(!$closedReload['editorOpen'], 'back-to-list survives refresh');

// A draft-only upload is PHP-owned; only its exact source can be removed.
$draftOnly = $saved;
$draftOnly[$newDraftPath.'/source'] = ['mode'=>0100600,'data'=>'NEW-ONLY'];
$delete = ['action'=>'deleteProject','csrf'=>'abc','projectId'=>$projectId,'projectRevision'=>(string)$savedResult['draft']['projectRevision']];
[$out, $removed, $deleted] = $runLifecycle($draftOnly, $delete);
check(str_contains($out, '|STATUS=200') && !$deleted['cleanupPending'] && !isset($removed[$newDraftPath.'/source']), 'draft-only original deleted synchronously');
$tombstone = json_decode($removed[$newDraftPath.'/draft.json']['data'], true);
check(!isset($tombstone['endingTexts']) && !isset($tombstone['selection']), 'deleted draft drops design and content');
check($removed[$migratedDraftPath.'/source'] === $migrated[$migratedDraftPath.'/source'], 'draft deletion leaves other project original intact');
[$out] = $runLifecycle($removed, array_merge($save, ['projectRevision'=>(string)$tombstone['projectRevision']]));
check(str_contains($out, '|STATUS=404'), 'deleted project cannot be resurrected by stale autosave');
$unsafe = $draftOnly; $unsafe[$newDraftPath.'/source']['mode'] = 0120777;
[$out, $unsafeAfter] = $runLifecycle($unsafe, $delete);
check(str_contains($out, '|STATUS=503') && $unsafeAfter[$newDraftPath.'/source'] === $unsafe[$newDraftPath.'/source'], 'draft delete refuses symlink traversal');
[$out, , $unsafeListing] = $runLifecycle($unsafeAfter);
check(count(array_filter($unsafeListing['projects'], fn($item) => $item['projectId'] === $projectId && $item['status'] === 'deleting')) === 1, 'failed local cleanup remains visible until completed');

$deleteLegacy = ['action'=>'deleteProject','csrf'=>'abc','projectId'=>$legacyId,'projectRevision'=>(string)$listing['draft']['projectRevision']];
[$out, $pending, $requested] = $runLifecycle($saved, $deleteLegacy);
$markerPath = $jobPath . '/delete-request.json';
$marker = json_decode($pending[$markerPath]['data'], true);
check(str_contains($out, '|STATUS=202') && $requested['cleanupPending'] && $marker['id'] === $jobId && shorts_timestamp($marker['requestedAt']) !== null, 'generated job deletion writes persistent validated worker marker');
foreach (['request.json','status.json','preview-1.mp4'] as $file) check($pending[$jobPath.'/'.$file] === $saved[$jobPath.'/'.$file], 'PHP leaves worker-owned artifact untouched: '.$file);
[$out, , $pendingListing] = $runLifecycle($pending);
check(count(array_filter($pendingListing['projects'], fn($item) => $item['projectId'] === $legacyId && $item['status'] === 'deleting')) === 1, 'asynchronous deletion remains visible');
$pendingDraft = json_decode($pending[$migratedDraftPath.'/draft.json']['data'], true);
[$out, $repeated] = $runLifecycle($pending, array_merge($deleteLegacy, ['projectRevision'=>(string)$pendingDraft['projectRevision']]));
check($repeated[$markerPath] === $pending[$markerPath], 'repeat delete never replaces worker marker');
$pending[$jobPath.'/status.json']['data'] = '{"status":"deleted"}';
[$out, , $finishedListing] = $runLifecycle($pending);
check(count(array_filter($finishedListing['projects'], fn($item) => $item['projectId'] === $legacyId && $item['status'] === 'deleted')) === 1, 'worker deleted state completes UI tombstone');

// Reedit reads owned legacy results mapping and seeds a new independent cache-only request.
$reviewId = 'completed-child';
$review = $saved;
$review['fixture://review'] = ['mode'=>0040700];
$review['fixture://review/'.$reviewId] = ['mode'=>0040700];
$review['fixture://review/'.$reviewId.'/review.json'] = ['mode'=>0100600,'data'=>json_encode(['id'=>$reviewId,'title'=>'완성본','completedAt'=>'2025-01-01T00:00:00Z'])];
$review['fixture://review/'.$reviewId.'/preview.mp4'] = ['mode'=>0100600,'data'=>'COMPLETED-VIDEO'];
$review[$jobPath.'/request.json']['data'] = json_encode(array_merge($fields,['id'=>$jobId,'owner'=>$owner,'phase'=>'analyze']));
$review[$jobPath.'/status.json']['data'] = json_encode(['status'=>'completed','results'=>[['id'=>$reviewId]]]);
$review[$jobPath.'/selection.json'] = ['mode'=>0100600,'data'=>json_encode(array_merge($selection,['musicVolume'=>0,'design'=>array_merge($fields,['title'=>'복사할 디자인','endingEnabled'=>false,'endingTitles'=>['복사 제목','']]),'autoUploadYoutube'=>true]))];
// Only automation admins may import the worker's site-readable projection.
$sourceId = 'a070feed'.str_repeat('a',24);
$autoPost = ['action'=>'reeditAutomation','sourceId'=>$sourceId,'csrf'=>'abc'];
$exports = 'fixture://queue/.automation-edits';
$export = $exports.'/'.$sourceId;
$autoFixture = $saved;
$autoFixture[$exports] = $autoFixture[$export] = ['mode'=>0040750];
$autoRequest = ['id'=>$sourceId,'owner'=>$owner,'phase'=>'analyze','sourceType'=>'youtube',
    'sourceVideoId'=>'abcdefghijk','youtubeUrl'=>'https://www.youtube.com/watch?v=abcdefghijk'];
$autoSelection = array_merge($selection,['musicVolume'=>0,'autoUploadYoutube'=>false,'captionsRevision'=>3,
    'design'=>['title'=>'자동 말씀','backgroundId'=>'forest','introEnabled'=>false,'endingEnabled'=>true,
        'endingTexts'=>['마침'],'endingBackgroundIds'=>['sky'],'endingTitles'=>['은혜']]]);
foreach (['request'=>$autoRequest,'status'=>['id'=>$sourceId,'status'=>'completed'],'selection'=>$autoSelection] as $name=>$data)
    $autoFixture[$export.'/'.$name.'.json'] = ['mode'=>0100640,'data'=>json_encode($data)];
foreach (['full','shorts'] as $deniedRole) {
    [$out] = $runLifecycle($autoFixture,$autoPost,true,$deniedRole);
    check(str_contains($out,'|STATUS=403'), 'automation clone rejects '.$deniedRole);
}
foreach ([[$saved,[],409],[$autoFixture,['csrf'=>'bad'],403],[$autoFixture,['sourceId'=>'../'.$sourceId],422],
    [array_replace($autoFixture,[$export.'/status.json'=>['mode'=>0100640,'data'=>'{}']]),[],409]] as [$fixture,$override,$expected]) {
    [$out] = $runLifecycle($fixture,$override+$autoPost,true,'automation');
    check(str_contains($out,'|STATUS='.$expected),'missing, malformed or unauthorized automation export rejected');
}
[$out,$copied,$result] = $runLifecycle($autoFixture,$autoPost,true,'automation');
check(str_contains($out,'|STATUS=202'),'automation clone accepted');
$destination = 'fixture://queue/'.$result['id'];
$requestCopy = json_decode($copied[$destination.'/request.json']['data'],true);
check($requestCopy['phase']==='analyze' && $requestCopy['cloneFromAutomation']===true && $requestCopy['cloneFromJobId']===$sourceId
    && $requestCopy['owner']===$owner && !$requestCopy['autoUploadYoutube'] && !isset($requestCopy['requestPhase'])
    && !isset($copied[$destination.'/selection.json']), 'manual cache-only clone without finalization');
check($result['draft']['selection']['candidateIds']===['2'] && $result['draft']['selection']['musicVolume']==0
    && $result['draft']['selection']['captionsRevision']===3 && $result['draft']['endingTitles']===['은혜']
    && $result['draft']['title']==='자동 말씀' && !$result['draft']['introEnabled'], 'automation selection and design restored');
foreach (['request','status','selection'] as $name) check($copied[$export.'/'.$name.'.json']===$autoFixture[$export.'/'.$name.'.json'], 'export unchanged');

foreach ([
    ['261213 기적을 체험하는 삶', [], '기적을 체험하는 삶', '2026-12-13'],
    ['260229 잘못된 날짜', [], '260229 잘못된 날짜', ''],
    ['240229 원본', ['title'=>'내 제목'], '내 제목', '2024-02-29'],
    ['261213 원본', ['title'=>'261220 내 제목','sourcePublishedDate'=>'2027-01-01'], '261220 내 제목', '2027-01-01'],
] as [$rawTitle,$edits,$expectedTitle,$expectedDate]) {
    $fixture = $autoFixture;
    $fixture[$export.'/request.json']['data'] = json_encode(['title'=>$rawTitle]+$autoRequest);
    $sourceSelection = $autoSelection;
    $sourceSelection['design'] = $edits + ['title'=>$rawTitle] + $sourceSelection['design'];
    $fixture[$export.'/selection.json']['data'] = json_encode($sourceSelection);
    [$out,$files,$import] = $runLifecycle($fixture,$autoPost,true,'automation');
    check(str_contains($out,'|STATUS=202'), 'dated automation clone accepted');
    $request = json_decode($files['fixture://queue/'.$import['id'].'/request.json']['data'],true);
    foreach ([$import['draft'],$request] as $entry) {
        check($entry['title']===$expectedTitle && $entry['sourcePublishedDate']===$expectedDate,
            'automation import splits valid date only and retains custom design');
    }
    check($fixture[$export.'/request.json']===$files[$export.'/request.json'], 'raw source title unchanged');
}

$reedit = ['action'=>'reedit','reviewId'=>$reviewId,'csrf'=>'abc'];
[$out, $cloned, $cloneResult, $cloneSession] = $runLifecycle($review, $reedit, true, 'shorts');
check(str_contains($out, '|STATUS=202'), 'completed result reedit accepts shared shorts role');
$cloneDraft = $cloneResult['draft']; $cloneId = $cloneResult['id'];
$cloneRequest = json_decode($cloned['fixture://queue/'.$cloneId.'/request.json']['data'], true);
check($cloneId !== $jobId && $cloneDraft['projectId'] !== $legacyId && $cloneDraft['projectId'] !== $projectId, 'reedit always creates independent project and job identity');
check($cloneRequest['cloneFromJobId'] === $jobId && $cloneRequest['projectId'] === $cloneDraft['projectId'] && $cloneRequest['owner'] === $owner, 'cache clone includes explicit old job/new project/owner association');
check($cloneDraft['title'] === '완성본' && !$cloneDraft['endingEnabled'] && isset($cloneDraft['selection']) && !isset($cloneDraft['selection']['bodyPreviewRevision']), 'reedit preserves prior design and selection without old preview revision');
check($cloneDraft['selection']['musicVolume'] == 0, 'reedit preserves manually muted volume');
check($cloneDraft['endingTitles'] === ['복사 제목',''] && $cloneRequest['endingTitles'] === ['복사 제목',''], 'reedit draft and cache-only request preserve explicit titles');
check(!$cloneRequest['autoUploadYoutube'] && !$cloneDraft['autoUploadYoutube'] && !isset($cloned['fixture://queue/'.$cloneId.'/selection.json']) && !isset($cloned['fixture://queue/'.$cloneId.'/source']), 'reedit has no automatic paid finalization, upload, or source upload');
foreach (['request.json','status.json','selection.json'] as $file) check($cloned[$jobPath.'/'.$file] === $review[$jobPath.'/'.$file], 'reedit preserves original completed job '.$file);
check($cloned['fixture://review/'.$reviewId.'/preview.mp4'] === $review['fixture://review/'.$reviewId.'/preview.mp4'], 'reedit preserves completed review media');
[$out, , $cloneReload] = $runLifecycle($cloned, [], true, 'full', $cloneSession);
check($cloneReload['editorOpen'] && $cloneReload['draft']['projectId'] === $cloneDraft['projectId'], 'reedit selected editor persists on refresh');
$readyClone = $cloned;
$readyClone['fixture://queue/'.$cloneId.'/status.json'] = ['mode'=>0100600,'data'=>json_encode(['status'=>'awaiting_selection'])];
[$out, , $readyReload] = $runLifecycle($readyClone, [], true, 'full', $cloneSession);
check($readyReload['draft']['sourceReady'] === true && $readyReload['draft']['sourceJobId'] === $cloneId, 'restored clone reuses its independent cached source for further analysis');
$downloadClone = array_merge($fields, ['action'=>'downloadSource','csrf'=>'abc','projectId'=>$cloneDraft['projectId'],
    'projectRevision'=>(string)$cloneDraft['projectRevision']]);
[$out] = $runLifecycle($cloned, $downloadClone, true, 'full', $cloneSession);
check(str_contains($out, '|STATUS=409'), 'restoring clone cannot trigger another source download');
foreach (['missing','invalid','foreign','deleting','not-completed'] as $case) {
    $fixture = $review; $post = $reedit; $expected = 404;
    if ($case === 'missing') unset($post['reviewId']);
    if ($case === 'invalid') $post['reviewId'] = '../escape';
    if (in_array($case,['missing','invalid'],true)) $expected = 422;
    if ($case === 'foreign') $fixture[$jobPath.'/request.json']['data'] = json_encode(array_merge($fields,['id'=>$jobId,'owner'=>str_repeat('f',64),'phase'=>'analyze']));
    if ($case === 'deleting') { $fixture[$markerPath] = ['mode'=>0100600,'data'=>json_encode($marker)]; $expected = 409; }
    if ($case === 'not-completed') { $fixture[$jobPath.'/status.json']['data'] = json_encode(['status'=>'failed','results'=>[['id'=>$reviewId]]]); $expected = 409; }
    [$out, $unchanged] = $runLifecycle($fixture,$post);
    check(str_contains($out,'|STATUS='.$expected) && $unchanged === $fixture, 'reedit boundary '.$case);
}

// Two original analyses must become two independent immutable cache-only clone requests.
$multi = $review;
$secondId = str_repeat('b', 32);
$secondPath = 'fixture://queue/' . $secondId;
$multi[$secondPath] = ['mode'=>0040700];
$multi[$secondPath.'/request.json'] = ['mode'=>0100600,'data'=>json_encode(array_merge($fields,
    ['id'=>$secondId,'owner'=>$owner,'projectId'=>$legacyId,'phase'=>'analyze']))];
$multi[$secondPath.'/status.json'] = ['mode'=>0100600,'data'=>'{"status":"awaiting_selection"}'];
$multiDraft = json_decode($multi[$migratedDraftPath.'/draft.json']['data'], true);
$multiDraft['jobIds'] = [$secondId, $jobId];
$multi[$migratedDraftPath.'/draft.json']['data'] = json_encode($multiDraft);
$multi[$migratedDraftPath.'/usage.json'] = ['mode'=>0100600,'data'=>json_encode(['analyses'=>[
    ['id'=>$secondId,'batch'=>1], ['id'=>$jobId,'batch'=>2]],'designs'=>[]])];
$multi[$migratedDraftPath.'/history'] = ['mode'=>0040700];
$multi[$migratedDraftPath.'/history/'.$secondId.'.json'] = ['mode'=>0100600,'data'=>json_encode(array_merge($fields,
    ['id'=>$secondId,'title'=>'첫 분석 디자인','selection'=>array_merge($selection,['musicVolume'=>0])]))];
[$out, $multiCloned, $multiResult, $multiSession] = $runLifecycle($multi, $reedit);
check(str_contains($out, '|STATUS=202') && count($multiResult['draft']['jobIds']) === 2, 'reedit clones every original analysis, not just the completed selection');
$history = $multiResult['draft']['analysisHistory'];
check($multiResult['draft']['analysisUsed'] === 0 && $multiResult['draft']['aiDesignUsed'] === 0
    && array_column($history, 'batch') === [1,2], 'imported rounds preserve order without spending either budget');
foreach ($history as $index => $entry) {
    $request = json_decode($multiCloned['fixture://queue/'.$entry['id'].'/request.json']['data'], true);
    check($request['cloneFromJobId'] === [$secondId,$jobId][$index] && !isset($request['requestPhase'])
        && $request['phase'] === 'analyze' && !$request['autoUploadYoutube'], 'each cloned batch uses only immutable cache-only worker contract');
}
check($multiResult['id'] === $history[1]['id'], 'completed selected analysis maps to matching cloned batch');
[$out, , $firstRestored] = $runLifecycle($multiCloned, ['action'=>'selectAnalysis','csrf'=>'abc',
    'projectId'=>$multiResult['draft']['projectId'],'projectRevision'=>(string)$multiResult['draft']['projectRevision'],
    'id'=>$history[0]['id']], true, 'full', $multiSession);
check($firstRestored['draft']['title'] === '첫 분석 디자인' && $firstRestored['draft']['selection']['musicVolume'] == 0,
    'cloned analysis switching restores batch-specific design and muted selection');
foreach ($multi as $path => $node) check($multiCloned[$path] === $node, 'history clone leaves every original node unchanged');
foreach (['missing','foreign','deleting'] as $case) {
    $invalid = $multi;
    if ($case === 'missing') unset($invalid[$secondPath.'/request.json']);
    if ($case === 'foreign') $invalid[$secondPath.'/request.json']['data'] = json_encode(array_merge($fields,
        ['id'=>$secondId,'owner'=>str_repeat('f',64),'phase'=>'analyze']));
    if ($case === 'deleting') $invalid[$secondPath.'/delete-request.json'] = ['mode'=>0100600,'data'=>'{}'];
    [$out, $unchanged] = $runLifecycle($invalid, $reedit);
    check(str_contains($out, '|STATUS=409') && $unchanged === $invalid, 'incomplete or deleting original history fails closed: '.$case);
}

// Explicit re-edit can read an archived completed source without reviving its project.
$archived = $multi;
$archivedDraft = json_decode($archived[$migratedDraftPath.'/draft.json']['data'], true);
$archivedDraft['deleteRequestedAt'] = '2026-01-01T00:00:00Z';
$archived[$migratedDraftPath.'/draft.json']['data'] = json_encode($archivedDraft);
$archived[$jobPath.'/delete-request.json'] = ['mode'=>0100600,'data'=>json_encode(['id'=>$jobId,'requestedAt'=>'2026-01-01T00:00:00Z'])];
$archived[$jobPath.'/status.json']['data'] = json_encode(['status'=>'deleted','protectedCompleted'=>true,'results'=>[['id'=>$reviewId]]]);
unset($archived[$secondPath.'/request.json']);
$archived[$secondPath.'/status.json']['data'] = '{"status":"deleted"}';
[$out, $archivedClone, $archivedResult] = $runLifecycle($archived, $reedit);
check(str_contains($out, '|STATUS=202') && count($archivedResult['draft']['jobIds']) === 1
    && $archivedResult['draft']['unavailableAnalyses'] === 1,
    'archived completed source restores; actually deleted analysis is not fabricated');
check($archivedClone[$jobPath.'/delete-request.json'] === $archived[$jobPath.'/delete-request.json'],
    'reedit never clears original deletion marker');
$archived[$jobPath.'/delete-request.json']['data'] = json_encode(['id'=>$jobId,'requestedAt'=>'2026-01-01T00:00:00Z','deleteOutputs'=>true]);
[$out, $unchanged] = $runLifecycle($archived, $reedit);
check((str_contains($out, '|STATUS=409') || str_contains($out, '|STATUS=404')) && $unchanged === $archived, 'destructive deletion still blocks cache resurrection');

$emptyProjects = $migrated;
foreach (array_keys($emptyProjects) as $path) {
    if (str_starts_with($path, $draftPath . '/projects/')) unset($emptyProjects[$path]);
}
foreach ([['action'=>'openProject'], ['action'=>'deleteProject'], ['action'=>'unknown'],
    ['action'=>'reedit'], ['action'=>'saveDraft','title'=>str_repeat('a',101)]] as $missing) {
    [$out, $afterMissing] = $runLifecycle($emptyProjects, array_merge($missing,['csrf'=>'abc']));
    check($afterMissing === $emptyProjects, 'invalid legacy or missing project action never creates an unrelated project');
}

// Project retention is separate from queue dismissal and the latest-20 review policy.
[$out, , $completedProjects] = $runLifecycle($review);
$completedProject = array_values(array_filter($completedProjects['projects'], fn($p) => $p['projectId'] === $legacyId));
check(count($completedProject) === 1 && $completedProject[0]['step'] === 4 && $completedProject[0]['status'] === 'completed', 'completed project remains visible at STEP04');
[$out, $reopened, $reopenedResult] = $runLifecycle($review, ['action'=>'openProject','csrf'=>'abc','projectId'=>$legacyId]);
check(str_contains($out, '|STATUS=202') && $reopenedResult['draft']['cloneFromJobId'] === $jobId, 'completed project opens independent cache-only editing copy');
check($reopened[$jobPath.'/selection.json'] === $review[$jobPath.'/selection.json'], 'completed reopen preserves original selection');
foreach ([1=>1, 2=>3, 3=>2, 4=>4] as $internal=>$display) {
    $phaseFixture = $saved;
    $phaseDraft = json_decode($phaseFixture[$newDraftPath.'/draft.json']['data'], true);
    $phaseDraft['step'] = $internal;
    $phaseFixture[$newDraftPath.'/draft.json']['data'] = json_encode($phaseDraft);
    [$out, , $phaseList] = $runLifecycle($phaseFixture);
    $item = array_values(array_filter($phaseList['projects'], fn($p) => $p['projectId'] === $projectId))[0];
    check($item['step'] === $display, 'project step maps actual wizard order '.$internal);
}
$capacity = $emptyProjects;
for ($i=1; $i<=30; $i++) {
    $id = sprintf('%032x', $i);
    $path = $draftPath.'/projects/'.$id;
    $capacity[$path] = ['mode'=>0040700];
    $capacity[$path.'/draft.json'] = ['mode'=>0100600, 'data'=>json_encode([
        'projectId'=>$id, 'projectRevision'=>1, 'title'=>'보관 '.$i, 'step'=>1,
        'createdAt'=>sprintf('2025-01-%02dT00:00:00Z',$i), 'updatedAt'=>'2026-01-01T00:00:00Z'])];
}
[$out, $atLimit, $atLimitList] = $runLifecycle($capacity);
check(count($atLimitList['projects']) === 30 && $atLimit === $capacity, 'exactly30 projects unchanged');
[$out, $overLimit, $createdAtLimit] = $runLifecycle($capacity, ['action'=>'newProject','csrf'=>'abc']);
$oldestPath = $draftPath.'/projects/'.sprintf('%032x',1).'/draft.json';
check(isset(json_decode($overLimit[$oldestPath]['data'],true)['deleteRequestedAt']), '31st project removes oldest creation not recent update');
[$out, , $limitList] = $runLifecycle($overLimit);
check(count(array_filter($limitList['projects'],fn($p)=>!in_array($p['status'],['deleted','deleting'],true)))===30, 'new project leaves30 retained projects');
check(!isset($createdAtLimit['draft']['deleteRequestedAt']), 'new project protected when pruning');
$capacity[$oldestPath]['data'] = json_encode(array_merge(json_decode($capacity[$oldestPath]['data'],true), ['id'=>$jobId,'jobIds'=>[$jobId]]));
[$out, $queuedPrune] = $runLifecycle($capacity, ['action'=>'newProject','csrf'=>'abc']);
check(isset($queuedPrune[$jobPath.'/delete-request.json']), 'overflow job cleanup uses persistent worker marker');
check($queuedPrune[$jobPath.'/preview-1.mp4'] === $capacity[$jobPath.'/preview-1.mp4'], 'overflow PHP does not unlink worker media');

// Same video, different titles and URL formats. A derivative is not a third round.
$videoFixture = $saved;
$videoPost = array_merge($save, ['step'=>'3','restoreVideo'=>'1','youtubeUrl'=>'https://youtu.be/abcdefghijk?t=12']);
$videoSources = [];
foreach (['1','2','3','4','5','6'] as $digit) {
    $vid = str_repeat($digit,32);
    $dir = 'fixture://queue/'.$vid;
    $videoSources[] = $vid;
    $manifest = ['id'=>$vid,'phase'=>'analyze','owner'=>$digit==='5' ? 'private' : $owner,
        'sourceType'=>'youtube','title'=>$digit==='4' ? $videoPost['title'] : '기존 제목',
        'youtubeUrl'=>'https://www.youtube.com/watch?v='.($digit==='4' ? 'Abcdefghijk' : 'abcdefghijk')];
    if ($digit==='3') $manifest['cloneFromJobId'] = $videoSources[0];
    $videoFixture[$dir] = ['mode'=>0040700];
    $videoFixture[$dir.'/request.json'] = ['mode'=>0100600,'data'=>json_encode($manifest)];
    $videoFixture[$dir.'/status.json'] = ['mode'=>0100600,'data'=>json_encode(['status'=>'awaiting_selection','candidates'=>$candidates])];
    if ($digit==='6') $videoFixture[$dir.'/delete-request.json'] = ['mode'=>0100600,'data'=>'{}'];
    foreach (['1','2','3'] as $number) $videoFixture[$dir.'/preview-'.$number.'.mp4'] = ['mode'=>0100600,'data'=>'preview'];
}
[$out,$restored,$videoResult,$videoSession] = $runLifecycle($videoFixture,$videoPost);
$videoDraft = $videoResult['draft'];
check(array_column($videoDraft['analysisHistory'],'cloneFromJobId') === array_slice($videoSources,0,2)
    && $videoDraft['title']===$videoPost['title'] && $videoDraft['analysisUsed']===0,'canonical video only, two distinct free rounds, no overwritten title');
// Match the editor's explicit project query, not the first directory in random ID order.
[$out,,$queuedList] = $runLifecycle($restored,[],true,'full',$videoSession,['projectId'=>$videoDraft['projectId']]);
check(($queuedList['currentJob']['id'] ?? null) === $videoDraft['id'], 'polling targets the restored clone');
check(count($queuedList['currentJob']['restorePreview']['candidates'])===3 && $queuedList['currentJob']['candidates']===[], 'queued preview never becomes editable clone data');
[$out,$again,$resumed] = $runLifecycle($restored,['action'=>'openProject','csrf'=>'abc','projectId'=>$videoDraft['projectId']]);
check($resumed['draft']['analysisHistory']===$videoDraft['analysisHistory'] && $resumed['draft']['id']===$videoDraft['id'],'resume does not reimport or switch rounds');
[$out,$removed] = $runLifecycle($again,['action'=>'deleteProject','csrf'=>'abc','projectId'=>$videoDraft['projectId'],'projectRevision'=>(string)$resumed['draft']['projectRevision']]);
check(isset($removed['fixture://queue/'.$videoDraft['id'].'/delete-request.json']) && !isset($removed['fixture://queue/'.$videoSources[1].'/delete-request.json']), 'deletion affects only this project cache: '.explode('|NODES=', $out)[0].' '.json_encode(array_values(preg_grep('/delete-request/',array_keys($removed)))));

[$out,,$manualOnly] = $runLifecycle($autoFixture,$videoPost);
check(empty($manualOnly['draft']['id']), 'manual role cannot discover private automation exports');
[$out,$autoCache,$autoMatch] = $runLifecycle($autoFixture,$videoPost,true,'automation');
$autoCacheRequest = json_decode($autoCache['fixture://queue/'.$autoMatch['draft']['id'].'/request.json']['data'],true);
check($autoCacheRequest['cloneFromAutomation'] && $autoCacheRequest['analysisBatch']===1
    && !$autoCacheRequest['autoUploadYoutube'] && !isset($autoCacheRequest['requestPhase']), 'automation URL cache match is clone only');
