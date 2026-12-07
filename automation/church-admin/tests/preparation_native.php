<?php
// Actual production PHP bridge helpers + endpoints on the existing isolated memory filesystem.
$runPreparationBridge = function (array $nodes, string $command, array $input = []) use ($sources, $queueLibrary): array {
    $code = '<?php ' . substr($sources['shorts-settings-lib.php'], 5)
        . substr(str_replace("'/home/xn--9d0b27ilqohhkr7l/shorts-review'", "'fixture://review'", $sources['shorts-lib.php']), 5)
        . substr($queueLibrary, 5) . substr($sources['_memory_fs.php'], 5)
        . 'AdminMemoryFiles::$nodes=' . var_export($nodes, true) . ';'
        . 'try {echo json_encode(shorts_review_bridge(SHORTS_QUEUE_ROOT,' . var_export($command, true) . ','
        . var_export($input, true) . ',true));} catch(ShortsReviewException $e){echo json_encode(["error"=>$e->getCode()]);}'
        . 'echo "|NODES=".json_encode(AdminMemoryFiles::$nodes);';
    [$exit, $out, $err] = subprocess($code);
    check($exit === 0 && $err === '', 'bridge native execution: ' . $err);
    return [json_decode(explode('|NODES=', $out)[0], true), json_decode(explode('|NODES=', $out)[1], true)];
};
[$exit,$out,$err] = subprocess(str_replace('PHP_SAPI', "'fpm-fcgi'", $sources['_review_bridge.php']));
check($exit === 0 && $out === '' && $err === '', 'CLI bridge exits before bootstrap for HTTP SAPI');
[$exit,$out,$err] = subprocess($sources['_review_bridge.php']);
check($exit === 1 && json_decode($out,true) === ['error'=>'bridge_rejected'] && $err === '',
    'CLI rejects non-installed path/identity without leaking diagnostics or opening project files');
$prepPost = ['action'=>'startPreparation','csrf'=>'abc','projectId'=>$aiProject,
    'projectRevision'=>(string)$aiDraft['projectRevision'],'id'=>$jobId];
$prepResult = ['backgroundId'=>'sky','musicId'=>'none','musicStartSeconds'=>0,
    'endingTexts'=>['말씀을 붙들고 함께 걸으세요.','주님의 사랑으로 이웃을 품으세요.'],
    'endingBackgroundIds'=>['sky','sky'],'reason'=>'선택된 설교 말씀에 근거했습니다.','model'=>'fixture'];
$completePreparation = function (array $nodes, array $draft) use ($jobPath, $prepResult): array {
    $revision = $draft['reviewPreparation']['preparationId'];
    $nodes[$jobPath . '/ai-design/' . $revision . '/status.json'] = ['mode'=>0100600,
        'data'=>json_encode(['revision'=>$revision,'status'=>'completed','result'=>$prepResult])];
    return $nodes;
};
[$scan, $unchanged] = $runPreparationBridge($aiBase, 'scan');
check($scan === ['items'=>[]] && $unchanged === $aiBase, 'legacy project scan is inert and cannot spend');
[$invalid] = $runPreparationBridge($aiBase, 'reserve', ['projectId'=>$aiProject,'id'=>$jobId]);
check($invalid['error'] === 400, 'bridge requires valid preparation identity');
foreach ([['candidateId'=>'unknown'],['resetEndingStyle'=>'invalid'],['projectRevision'=>'999']] as $invalid) {
    [$out,$unchanged] = $runLifecycle($aiBase,array_merge($prepPost,$invalid),true,'full',$aiSession);
    check(preg_match('/\|STATUS=(409|422)/',$out) && $unchanged === $aiBase, 'invalid preparation cannot mutate');
}
[$out,$unchanged] = $runLifecycle($aiBase,$prepPost,false,'full',$aiSession);
check(str_contains($out,'|STATUS=401') && $unchanged === $aiBase, 'preparation requires authentication');
[$out,$unchanged] = $runLifecycle($aiBase,array_merge($prepPost,['csrf'=>'wrong']),true,'full',$aiSession);
check(str_contains($out,'|STATUS=403') && $unchanged === $aiBase, 'preparation requires CSRF');
[$out,$prepNodes,$response] = $runLifecycle($aiBase,$prepPost,true,'shorts',$aiSession);
check(str_contains($out,'|STATUS=202'), 'explicit preparation accepted: ' . explode('|NODES=', $out)[0]);
$prepDraft = $response['draft'];
$prepIdentity = ['projectId'=>$aiProject,'id'=>$jobId,'preparationId'=>$prepDraft['reviewPreparation']['preparationId']];
check($prepDraft['reviewPreparation']['state'] === 'recommendation', 'general preparation awaits AI ONE recommendation, no human prerequisite');
[$out,$unchanged] = $runLifecycle($prepNodes,['action'=>'finalizeDirect','csrf'=>'abc','projectId'=>$aiProject,
    'projectRevision'=>(string)$prepDraft['projectRevision'],'id'=>$jobId],true,'full',$aiSession);
check(str_contains($out,'|STATUS=409') && $unchanged === $prepNodes, 'pending preparation cannot cross explicit final-render gate');
[$receipt,$designNodes] = $runPreparationBridge($prepNodes,'reserve',$prepIdentity + ['candidateId'=>'1']);
check($receipt['state'] === 'design', 'CLI reserves design with browser closed');
$designDraft = json_decode($designNodes[$aiPath.'/draft.json']['data'],true);
check($designDraft['selection']['candidateIds'] === ['1'] && $designDraft['aiDesignUsed'] === 1,
    'recommended candidate and exactly one design reservation are durable');
check($designDraft['aiDesign']['revision'] === $prepIdentity['preparationId'], 'receipt equals design revision');
[$again,$same] = $runPreparationBridge($designNodes,'reserve',$prepIdentity + ['candidateId'=>'1']);
check($again === $receipt && $same === $designNodes, 'duplicate reserve consumes no second attempt');
[$ready,$readyNodes] = $runPreparationBridge($completePreparation($designNodes,$designDraft),'apply',$prepIdentity);
$readyDraft = json_decode($readyNodes[$aiPath.'/draft.json']['data'],true);
check($ready['state'] === 'ready' && $readyDraft['reviewPreparation']['state'] === 'ready'
    && $readyDraft['endingTexts'] === $prepResult['endingTexts'], 'durable applied readiness without browser polling');
check(array_keys($ready) === ['state','projectId','id','title','preparationId'], 'receipt has safe state/identity/title only');
check($readyDraft['selection']['musicVolume'] == 0 && $readyDraft['selection']['speed'] === $aiDraft['selection']['speed']
    && $readyDraft['introDurationSeconds'] === 7 && $readyDraft['endingFontSizes'] === [72,65]
    && $readyDraft['endingBackgroundIds'] === ['forest','sky'], 'manual volume/fonts/timing/background preserved');
check($readyDraft['endingTextAlign'] === 'left' && $readyDraft['autoUploadYoutube'] === false
    && !isset($readyDraft['selection']['bodyPreviewRevision']) && !isset($readyNodes[$jobPath.'/selection.json']),
    'no automatic final render/upload or forged preview/selection');
[$again,$same] = $runPreparationBridge($readyNodes,'apply',$prepIdentity);
check($again === $ready && $same === $readyNodes, 'duplicate apply is inert');
[$out,$same,$replay] = $runLifecycle($readyNodes,$prepPost,true,'full',$aiSession);
check(str_contains($out,'|STATUS=200') && $same === $readyNodes && $replay['reused'],
    'completed start response replay returns saved result without regenerating: '.explode('|NODES=', $out)[0]);

// Reviewing a completed result must not invalidate it merely by changing wizard steps.
$navigationPost = array_merge($readyDraft, $readyDraft['selection'], [
    'action'=>'saveDraft', 'csrf'=>'abc', 'projectRevision'=>(string)$readyDraft['projectRevision'],
    'step'=>'4'
]);
[$navigationOut,$navigationNodes,$navigationResponse] = $runLifecycle($readyNodes,$navigationPost,true,'full',$aiSession);
check(str_contains($navigationOut,'|STATUS=200'), 'ready project navigation saves successfully');
check($navigationResponse['draft']['reviewPreparation']['state'] === 'ready',
    'step-only navigation preserves completed preparation rather than reporting stale');
[$navigationScan,$navigationAfter] = $runPreparationBridge($navigationNodes,'scan');
check($navigationScan['items'][0]['state'] === 'ready' && $navigationAfter === $navigationNodes,
    'worker scan after navigation preserves readiness without reapplying or spending');
foreach (['missing','invalid'] as $badContext) {
    $unsafeNavigation = $readyNodes;
    $unsafeDraft = $readyDraft;
    if ($badContext === 'missing') unset($unsafeDraft['reviewPreparation']['contextHash']);
    else $unsafeDraft['reviewPreparation']['contextHash'] = str_repeat('0',64);
    $unsafeNavigation[$aiPath.'/draft.json']['data'] = json_encode($unsafeDraft);
    [$unsafeOut,$unsafeNodes,$unsafeResponse] = $runLifecycle($unsafeNavigation,$navigationPost,true,'full',$aiSession);
    check($unsafeResponse['draft']['reviewPreparation']['state'] === 'stale',
        'navigation cannot revive a '.$badContext.' completed context');
}
$changedNavigation = $navigationPost;
$changedNavigation['title'] = '실제로 수정한 제목';
[$editedOut,$editedNodes,$editedResponse] = $runLifecycle($readyNodes,$changedNavigation,true,'full',$aiSession);
check($editedResponse['draft']['reviewPreparation']['state'] === 'stale',
    'real content change still invalidates the old preparation context');

[$out,$currentNodes,$current] = $runLifecycle($aiBase,array_merge($prepPost,['candidateId'=>'2','resetEndingStyle'=>'true']),true,'full',$aiSession);
check(str_contains($out,'|STATUS=202') && $current['draft']['reviewPreparation']['state'] === 'design'
    && $current['draft']['selection']['candidateIds'] === ['2'], 'explicit current candidate goes directly to design');
$currentIdentity = array_merge($prepIdentity,['preparationId'=>$current['draft']['reviewPreparation']['preparationId']]);
[$receipt,$currentNodes] = $runPreparationBridge($completePreparation($currentNodes,$current['draft']),'apply',$currentIdentity);
$currentDraft = json_decode($currentNodes[$aiPath.'/draft.json']['data'],true);
check($receipt['state'] === 'ready' && $currentDraft['endingFontSizes'] === [65,65]
    && $currentDraft['endingBackgroundIds'] === ['sky','sky']
    && $currentDraft['endingFontIds'] === ['nanum-barun-gothic','nanum-barun-gothic'], 'guarded explicit regeneration applies uniform65 common background and Barun Gothic');

foreach (['edit','captions','cancel','delete','source','failure','quota','replacement'] as $case) {
    $fixture = $prepNodes;
    $saved = $prepDraft;
    if ($case === 'edit') { $saved['title'] = '보존할 수동 수정'; $saved['projectRevision']++; }
    elseif ($case === 'captions') {
        $fixture[$jobPath.'/candidate-captions'] = ['mode'=>0040700];
        $fixture[$jobPath.'/candidate-captions/3.json'] = ['mode'=>0100600,'data'=>json_encode([
            'candidateId'=>'3','captionsRevision'=>1,'captions'=>[['start'=>0,'end'=>1,'text'=>'선택되지 않은 장면도 보호']]])];
    } elseif ($case === 'cancel') {
        [$out,$fixture] = $runLifecycle($fixture,['action'=>'cancelPreparation','csrf'=>'abc','projectId'=>$aiProject,
            'projectRevision'=>(string)$saved['projectRevision']],true,'full',$aiSession);
        check(str_contains($out,'|STATUS=200'), 'explicit cancellation accepted');
    } elseif ($case === 'delete') $fixture[$jobPath.'/delete-request.json'] = ['mode'=>0100600,'data'=>'{}'];
    elseif ($case === 'source') $saved['id'] = str_repeat('f',32);
    elseif ($case === 'failure') {
        [$receipt,$fixture] = $runPreparationBridge($fixture,'fail',$prepIdentity + ['error'=>'recommendation_failed']);
        check($receipt['state'] === 'failed','rank failure becomes durable failure receipt');
    } elseif ($case === 'quota') {
        $usage = json_decode($designNodes[$aiPath.'/usage.json']['data'],true);
        $usage['designs'] = array_map(fn($n)=>['id'=>$jobId,'revision'=>md5('paid-'.$n)],range(1,5));
        $fixture[$aiPath.'/usage.json'] = ['mode'=>0100600, 'data'=>json_encode($usage)];
    } elseif ($case === 'replacement') $saved['reviewPreparation']['preparationId'] = md5('replacement');
    if (in_array($case,['edit','source','replacement'],true)) $fixture[$aiPath.'/draft.json']['data'] = json_encode($saved);
    [$receipt,$after] = $runPreparationBridge($fixture,'reserve',$prepIdentity + ['candidateId'=>'1']);
    if ($case === 'replacement') { check($receipt['error'] === 409 && $after === $fixture,'stale rank cannot target replacement'); continue; }
    $expected = in_array($case,['cancel','delete'],true) ? 'cancelled' : (in_array($case,['failure','quota'],true) ? 'failed' : 'stale');
    check($receipt['state'] === $expected, 'safe terminal state: '.$case);
    check(!isset($after[$jobPath.'/ai-design']), 'no paid design for unsafe pending context: '.$case);
}
$corrected = $completePreparation($designNodes,$designDraft);
$corrected[$jobPath.'/candidate-captions'] = ['mode'=>0040700];
$corrected[$jobPath.'/candidate-captions/1.json'] = ['mode'=>0100600,'data'=>json_encode([
    'candidateId'=>'1','captionsRevision'=>1,'captions'=>[['start'=>0,'end'=>1,'text'=>'디자인 대기 중 수정']]])];
[$receipt,$corrected] = $runPreparationBridge($corrected,'apply',$prepIdentity);
check($receipt['state'] === 'stale' && json_decode($corrected[$aiPath.'/draft.json']['data'],true)['endingTexts'] === $aiDraft['endingTexts'],
    'completed design cannot overwrite caption edits while pending');
$spacingCode = $queueLibrary . "\n" . '$body="첫 문장. 둘째 문장!\\n\\n셋째 문장?";'
    . 'echo json_encode([shorts_ai_ending_paragraphs($body),shorts_ai_ending_paragraphs(shorts_ai_ending_paragraphs($body)),shorts_project_default()]);';
[$exit,$out,$err] = subprocess($spacingCode);
$spacing = json_decode($out,true);
check($exit === 0 && $err === '' && $spacing[0] === "첫 문장.\n\n둘째 문장!\n\n셋째 문장?" && $spacing[0] === $spacing[1],
    'AI body sentence spacing is idempotent');
check($spacing[2]['fontId'] === 'nanum-barun-gothic' && $spacing[2]['endingTextAlign'] === 'left', 'new project defaults are explicit without legacy overwrite');
$overlong = $completePreparation($designNodes,$designDraft);
$expandedResult = $prepResult; $expandedResult['endingTexts'][0] = str_repeat('가',296) . '. 나.';
$overlong[$jobPath.'/ai-design/'.$prepIdentity['preparationId'].'/status.json']['data'] = json_encode([
    'revision'=>$prepIdentity['preparationId'],'status'=>'completed','result'=>$expandedResult]);
[$receipt,$overlong] = $runPreparationBridge($overlong,'apply',$prepIdentity);
check($receipt['state'] === 'failed' && json_decode($overlong[$aiPath.'/draft.json']['data'],true)['endingTexts'] === $aiDraft['endingTexts'],
    'post-spacing300 limit fails safely without truncation or false ready');
echo "PASS preparation: explicit opt-in/auth, browser-closed reserve/apply, ONE recommendation, manual final gate, duplicate retry, quota5, all-caption/edit/source/delete/cancel guards, failure, persistence, style reset, Barun default, idempotent sentence spacing and300 limit\n";
