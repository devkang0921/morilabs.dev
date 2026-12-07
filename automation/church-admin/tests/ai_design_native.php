<?php
// Real endpoint requests via the existing isolated, read-only-remote memory filesystem harness.
if (!function_exists('shorts_ai_result')) eval(substr($sources['shorts-projects-lib.php'], 5));
[$out, $aiBase, $aiListing] = $runLifecycle($queueNodes);
$aiDraft = $aiListing['draft'];
$aiProject = $aiDraft['projectId'];
$aiPath = $draftPath . '/projects/' . $aiProject;
$aiSession = ['shorts_project_id'=>$aiProject, 'shorts_project_editor'=>true];
$aiDraft['introEnabled'] = false;
$aiDraft['introFontId'] = 'nanum-myeongjo';
$aiDraft['introDurationSeconds'] = 7;
$aiDraft['endingEnabled'] = false;
$aiDraft['endingTexts'] = ['기존 엔딩'];
$aiDraft['endingBackgroundIds'] = ['forest'];
$aiDraft['endingFontIds'] = ['nanum-myeongjo'];
$aiDraft['endingFontSizes'] = [72];
$aiDraft['endingDurations'] = [6];
$aiDraft['endingTransitions'] = ['slideleft'];
$aiDraft['storyboardOrder'] = ['body'];
$aiDraft['selection']['captionsRevision'] = 0;
$aiDraft['selection']['musicVolume'] = 0.0;
$aiBase[$aiPath.'/draft.json']['data'] = json_encode($aiDraft);
$aiRequest = ['action'=>'requestAiDesign','csrf'=>'abc','projectId'=>$aiProject,
    'projectRevision'=>(string)$aiDraft['projectRevision'],'id'=>$jobId,'candidateId'=>'2','captionsRevision'=>'0'];
foreach ([['id'=>'../escape'],['id'=>str_repeat('f',32)],['candidateId'=>[]],['candidateId'=>'3'],
    ['captionsRevision'=>'1'],['captionsRevision'=>null],['projectRevision'=>null],['projectRevision'=>[]],
    ['projectId'=>str_repeat('f',32)],['csrf'=>'bad']] as $invalid) {
    [$out,$unchanged] = $runLifecycle($aiBase,array_merge($aiRequest,$invalid),true,'full',$aiSession);
    check(preg_match('/\|STATUS=(403|404|409)/',$out) && $unchanged === $aiBase,
        'AI invalid context cannot mutate: '.json_encode($invalid).' '.explode('|NODES=', $out)[0]);
}
[$out,$unchanged] = $runLifecycle($aiBase,$aiRequest,false,'full',$aiSession);
check(str_contains($out,'|STATUS=401') && $unchanged === $aiBase,'AI unauthenticated request denied');
$editedBase=$aiBase; $editedDraft=$aiDraft; $editedDraft['selection']['captionsRevision']=2;
$editedBase[$aiPath.'/draft.json']['data']=json_encode($editedDraft);
$editedBase[$jobPath.'/candidate-captions']=['mode'=>0040700];
$editedBase[$jobPath.'/candidate-captions/2.json']=['mode'=>0100600,'data'=>json_encode(['candidateId'=>'2',
    'captionsRevision'=>2,'captions'=>[['start'=>0,'end'=>1,'text'=>'저장한 교정 말씀']]])];
[$out,$editedPending,$editedResponse]=$runLifecycle($editedBase,array_merge($aiRequest,['captionsRevision'=>'2']),true,'full',$aiSession);
$editedRequest=json_decode($editedPending[$jobPath.'/ai-design/'.$editedResponse['draft']['aiDesign']['revision'].'/request.json']['data'],true);
check(str_contains($out,'|STATUS=202') && $editedRequest['candidateOverrides'][0]['id']==='2'
    && $editedRequest['candidateOverrides'][0]['captionsRevision']===2
    && $editedRequest['candidateOverrides'][0]['captions'][0]['text']==='저장한 교정 말씀', 'AI snapshots authoritative corrected candidate, not posted overrides');
[$out,$pending,$accepted] = $runLifecycle($aiBase,$aiRequest,true,'shorts',$aiSession);
check(str_contains($out,'|STATUS=202'),'AI normal request accepted: '.$out);
$aiRef = $accepted['draft']['aiDesign'];
$aiDir = $jobPath . '/ai-design/' . $aiRef['revision'];
$immutable = json_decode($pending[$aiDir.'/request.json']['data'],true);
check(array_keys($immutable) === ['revision','candidateId','captionsRevision','candidateOverrides','projectId','projectRevision'], 'locked immutable worker request keys');
check($immutable['candidateOverrides'] === [] && $immutable['projectRevision'] === $accepted['draft']['projectRevision'], 'AI authoritative unedited candidate and pending revision');
check($accepted['draft']['aiDesignUsed'] === 1 && $accepted['draft']['endingTexts'] === ['기존 엔딩'], 'AI request consumes one attempt but no settings');
[$out,$same,$duplicate] = $runLifecycle($pending,$aiRequest,true,'full',$aiSession);
check(str_contains($out,'|STATUS=202') && $same === $pending && $duplicate['reused'], 'concurrent same old revision request reuses pending, never counts twice: '.explode('|NODES=', $out)[0]);
[$out,,$reload] = $runLifecycle($pending,[],true,'full',$aiSession);
check($reload['draft']['aiDesign'] === $aiRef && $reload['draft']['aiDesignUsed'] === 1, 'pending reference and usage survive refresh');
$statusGet=['action'=>'aiDesignStatus','id'=>$jobId,'revision'=>$aiRef['revision']];
[$out,$unchanged,$statusResponse]=$runLifecycle($pending,[],true,'full',$aiSession,$statusGet);
check(str_contains($out,'|STATUS=200') && $statusResponse['status']==='queued' && !isset($statusResponse['result'],$statusResponse['request'])
    && $unchanged===$pending, 'missing worker status polls as queued, no paths/request snapshot exposed');
foreach ([['revision'=>null],['revision'=>'../escape'],['id'=>str_repeat('f',32)]] as $invalid) {
    [$out,$unchanged]=$runLifecycle($pending,[],true,'full',$aiSession,array_merge($statusGet,$invalid));
    check(str_contains($out,'|STATUS=404') && $unchanged===$pending,'invalid/missing/foreign status query denied');
}
[$out,$unchanged]=$runLifecycle($pending,[],false,'full',[],$statusGet);
check(str_contains($out,'|STATUS=401') && $unchanged===$pending,'AI polling requires authentication');
$result = ['backgroundId'=>'sky','musicId'=>'none','musicStartSeconds'=>0,
    'endingTexts'=>['사랑으로 함께 걸으세요.','은혜를 이웃과 나누세요.'], 'endingBackgroundIds'=>['forest','sky'],
    'reason'=>'원본 설교를 반영했습니다.', 'model'=>'gpt-4.1'];
$complete = $pending;
$complete[$aiDir.'/status.json'] = ['mode'=>0100600,'data'=>json_encode(['revision'=>$aiRef['revision'],'status'=>'completed','result'=>$result])];
$apply = ['action'=>'applyAiDesign','csrf'=>'abc','projectId'=>$aiProject,
    'projectRevision'=>(string)$aiRef['projectRevision'],'id'=>$jobId,'revision'=>$aiRef['revision']];
[$out,$applied,$response] = $runLifecycle($complete,$apply,true,'full',$aiSession);
check(str_contains($out,'|STATUS=200'),'AI completed apply accepted: '.$out);
$designed = $response['draft'];
check($designed['endingTexts'] === $result['endingTexts'] && $designed['endingEnabled'] === true
    && $designed['endingBackgroundIds'] === ['forest','sky'] && $designed['endingTextAlign'] === 'left', 'AI endings enabled, explicit manual photos retained and new alignment applied');
check($designed['title'] === $aiDraft['title'] && !$designed['introEnabled']
    && $designed['introFontId'] === 'nanum-myeongjo' && $designed['introDurationSeconds'] === 7
    && $designed['selection']['speed'] === $aiDraft['selection']['speed'], 'AI preserves title, speed, intro toggle/font/time');
check($designed['endingFontSizes'] === [72,65] && $designed['endingDurations'] === [6,null]
    && $designed['storyboardOrder'] === ['body','ending-0','ending-1'], 'AI retains styles and existing relative order');
check(!isset($designed['selection']['bodyPreviewRevision']) && $designed['aiDesign']['status'] === 'applied', 'AI invalidates affected body preview and stores applied marker');
[$out,$unchanged] = $runLifecycle($applied,$apply,true,'full',$aiSession);
check(str_contains($out,'|STATUS=409') && $unchanged === $applied,'completed result cannot apply again');
check($designed['selection']['musicVolume'] == 0.0, 'AI preserves manually muted volume');
foreach ([0, 0.625, 1] as $volume) {
    $manualVolumeDraft = $aiDraft; $manualVolumeDraft['selection']['musicVolume'] = $volume;
    $volumeDesign = shorts_ai_apply($manualVolumeDraft, array_merge($result, ['musicVolume'=>0.9]));
    check($volumeDesign['selection']['musicVolume'] === $volume, 'AI cannot overwrite manual volume');
}
$sameBody=$accepted['draft'];
$unchangedDesign=array_merge($result,['backgroundId'=>$sameBody['selection']['backgroundId'],
    'musicId'=>$sameBody['selection']['musicId'],'musicStartSeconds'=>shorts_music_start($sameBody['selection']['musicStartSeconds']??0)]);
$onlyEndings=shorts_ai_apply($sameBody,$unchangedDesign);
check(($onlyEndings['selection']['bodyPreviewRevision']??null)===($sameBody['selection']['bodyPreviewRevision']??null),
    'ending-only changes preserve compatible measured body preview');
$legacyHeadings = shorts_ai_apply($sameBody, array_merge($result, ['endingTexts'=>["AI 제목\n\n본문\n\n둘째 문단", "첫줄\n둘째줄\n\n본문"]]));
check($legacyHeadings['endingTitles'] === ['AI 제목','']
    && $legacyHeadings['endingTexts'] === ["본문\n\n둘째 문단", "첫줄\n둘째줄\n\n본문"], 'AI string outputs adapt via legacy splitter once');
$validMusic = [['id'=>'none'],['id'=>'licensed','durationSeconds'=>20.0]];
check(shorts_ai_result(array_merge($result,['musicId'=>'licensed','musicStartSeconds'=>19.5]),$validMusic) !== null, 'AI usable music segment');
foreach ([['musicId'=>'unknown'],['musicId'=>'licensed','musicStartSeconds'=>20],['musicStartSeconds'=>-1],
    ['musicStartSeconds'=>'0'],['musicStartSeconds'=>INF],['backgroundId'=>'../private'],['endingTexts'=>['one','two']],
    ['endingTexts'=>['가']],['endingTexts'=>['가','나','다','라']],['endingTexts'=>['가',str_repeat('나',301)]],
    ['endingTexts'=>['가',' ']],['endingBackgroundIds'=>['sky']],['endingBackgroundIds'=>['sky','unknown']],
    ['reason'=>str_repeat('가',501)],['model'=>'<script>']] as $invalid) {
    $badResult = array_merge($result,$invalid);
    check(shorts_ai_result($badResult,$validMusic) === null,'AI rejects invalid catalog/segment/text result');
    if (!is_finite($badResult['musicStartSeconds'])) continue;
    $bad = $complete;
    $bad[$aiDir.'/status.json']['data'] = json_encode(['revision'=>$aiRef['revision'],'status'=>'completed','result'=>$badResult]);
    [$out,$unchanged] = $runLifecycle($bad,$apply,true,'full',$aiSession);
    check(str_contains($out,'|STATUS=409') && $unchanged === $bad,'invalid worker output leaves all draft fields unchanged');
}
foreach (['queued','processing','failed'] as $status) {
    $bad=$complete; $bad[$aiDir.'/status.json']['data']=json_encode(['revision'=>$aiRef['revision'],'status'=>$status,'error'=>'SECRET /private/prompt']);
    [$out,$unchanged] = $runLifecycle($bad,$apply,true,'full',$aiSession);
    check(str_contains($out,'|STATUS=409') && !str_contains(explode('|NODES=',$out)[0],'SECRET') && $unchanged===$bad,'non-completed result never applies or leaks diagnostics');
}
$boundedFailure = $complete;
$boundedFailure[$aiDir.'/status.json']['data'] = json_encode(['revision'=>$aiRef['revision'], 'status'=>'failed',
    'error'=>'설교 전체 문맥이 AI 디자인 입력 한도를 초과했습니다. 문맥을 임의로 생략하지 않았습니다.']);
[$out, $unchanged] = $runLifecycle($boundedFailure, $apply, true, 'full', $aiSession);
check(str_contains($out, '|STATUS=409') && str_contains($out, '입력 한도'), 'known input-budget failure has useful safe explanation');
check($unchanged === $boundedFailure, 'input-budget failure preserves the original design');
foreach (['project','candidate','caption','overrides','final','delete'] as $change) {
    $changed=$complete; $next=$accepted['draft'];
    if ($change==='project') $next['projectRevision']++;
    if ($change==='candidate') $next['selection']['candidateIds']=['1'];
    if ($change==='caption' || $change==='overrides') {
        $changed[$jobPath.'/candidate-captions']=['mode'=>0040700];
        $changed[$jobPath.'/candidate-captions/2.json']=['mode'=>0100600,'data'=>json_encode(
            ['candidateId'=>'2','captionsRevision'=>$change==='caption'?1:0,'captions'=>[['start'=>0,'end'=>1,'text'=>'변경 자막']]])];
    }
    if ($change==='final') $changed[$jobPath.'/selection.json']=['mode'=>0100600,'data'=>'{}'];
    if ($change==='delete') $changed[$jobPath.'/delete-request.json']=['mode'=>0100600,'data'=>'{}'];
    $changed[$aiPath.'/draft.json']['data']=json_encode($next);
    [$out,$unchanged]=$runLifecycle($changed,$apply,true,'full',$aiSession);
    check(str_contains($out,'|STATUS=409') && $unchanged===$changed,'AI stale '.$change.' is rejected without overwrite');
}
// Five accepted designs are durable even after terminal failures; sixth never publishes.
$rounds=$aiBase; $nextRequest=$aiRequest;
for ($attempt=1;$attempt<=5;$attempt++) {
    [$out,$rounds,$response]=$runLifecycle($rounds,$nextRequest,true,'full',$aiSession);
    check(str_contains($out,'|STATUS=202') && $response['draft']['aiDesignUsed']===$attempt,'AI accepted attempt '.$attempt);
    $ref=$response['draft']['aiDesign'];
    $rounds[$jobPath.'/ai-design/'.$ref['revision'].'/status.json']=['mode'=>0100600,'data'=>json_encode(['revision'=>$ref['revision'],'status'=>'failed'])];
    $nextRequest['projectRevision']=(string)$response['draft']['projectRevision'];
}
[$out,$unchanged]=$runLifecycle($rounds,$nextRequest,true,'full',$aiSession);
check(str_contains($out,'|STATUS=409') && $unchanged===$rounds,'sixth design denied with durable 5/5 ledger');
[$out,,$counted]=$runLifecycle($rounds,[],true,'full',$aiSession);
check($counted['draft']['aiDesignUsed']===5,'refresh cannot reset AI attempts');
