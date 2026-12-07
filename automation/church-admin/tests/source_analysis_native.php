<?php
[$out,$sourceBase,$sourceListing]=$runLifecycle($queueNodes);
[$out,$sourceBase,$created,$sourceSession]=$runLifecycle($sourceBase,['action'=>'newProject','csrf'=>'abc']);
$sourceDraft=$created['draft']; $sourceProject=$sourceDraft['projectId'];
$sourceSession=['shorts_project_id'=>$sourceProject,'shorts_project_editor'=>true];
$sourcePath=$draftPath.'/projects/'.$sourceProject;
$sourceDraft['title']='다운로드와 분석 분리';
$sourceDraft['backgroundId']='sky';
$sourceDraft['youtubeUrl']='https://www.youtube.com/watch?v=abcdefghijk';
$sourceBase[$sourcePath.'/draft.json']['data']=json_encode($sourceDraft);
$start=['action'=>'downloadSource','csrf'=>'abc','projectId'=>$sourceProject,'projectRevision'=>(string)$sourceDraft['projectRevision']];
[$out,$unchanged]=$runLifecycle($sourceBase,array_merge($start,['action'=>'analyze']),true,'full',$sourceSession);
check(str_contains($out,'|STATUS=409') && $unchanged===$sourceBase,'analysis cannot start before download, zero attempts consumed');
foreach ([['projectRevision'=>null],['projectRevision'=>[]],['projectId'=>'bad'],['csrf'=>'bad']] as $invalid) {
    [$out,$unchanged]=$runLifecycle($sourceBase,array_merge($start,$invalid),true,'full',$sourceSession);
    check(preg_match('/\|STATUS=(403|404|409)/',$out) && $unchanged===$sourceBase,'download missing/invalid input denied');
}
[$out,$unchanged]=$runLifecycle($sourceBase,$start,false,'full',$sourceSession);
check(str_contains($out,'|STATUS=401') && $unchanged===$sourceBase,'download unauthorized denied');
// The native fixture intentionally has no credentials: download still succeeds.
$noAi=$sourceBase; unset($noAi['fixture://queue/capabilities.json']);
[$out,$downloaded,$downloadResponse]=$runLifecycle($noAi,$start,true,'shorts',$sourceSession);
check(str_contains($out,'|STATUS=202'),'download works without any AI configuration: '.$out);
$sourceId=$downloadResponse['id'];
$sourceManifest=json_decode($downloaded['fixture://queue/'.$sourceId.'/request.json']['data'],true);
check($sourceManifest['phase']==='analyze' && $sourceManifest['requestPhase']==='download'
    && !isset($sourceManifest['analysisBatch'],$sourceManifest['sourceJobId']), 'download manifest never authorizes paid analysis');
check($downloadResponse['draft']['analysisUsed']===0,'download consumes zero paid analysis attempts');
[$out,$same,$reused]=$runLifecycle($downloaded,$start,true,'full',$sourceSession);
check(str_contains($out,'|STATUS=200') && $same===$downloaded && $reused['id']===$sourceId,'concurrent download click reuses one source');
$analyze=array_merge($start,['action'=>'analyze','projectRevision'=>(string)$downloadResponse['draft']['projectRevision']]);
[$out,$unchanged]=$runLifecycle($downloaded,$analyze,true,'full',$sourceSession);
check(str_contains($out,'|STATUS=409') && $unchanged===$downloaded,'queued download does not enable analysis');
$ready=$downloaded;
$ready['fixture://queue/'.$sourceId.'/status.json']=['mode'=>0100600,'data'=>json_encode(['status'=>'source_ready','stage'=>'source_ready','progress'=>100])];
$ready['fixture://queue/capabilities.json']=$sourceBase['fixture://queue/capabilities.json'];
[$out,,$readyList]=$runLifecycle($ready,[],true,'full',$sourceSession);
check($readyList['draft']['sourceReady'] && $readyList['currentJob']['status']==='source_ready'
    && $readyList['draft']['analysisUsed']===0,'download completion persists readiness without auto-analysis');
check(!isset($downloadResponse['draft']['reviewPreparation']), 'download remains download-only without opt-in');
[$out,$opted,$optIn]=$runLifecycle($ready,array_merge($analyze,['prepareReview'=>'true']),true,'full',$sourceSession);
check(str_contains($out,'|STATUS=202') && $optIn['draft']['reviewPreparation']['state']==='analysis'
    && $optIn['draft']['reviewPreparation']['id']===$optIn['id'] && $optIn['draft']['autoUploadYoutube']===false,
    'new analysis explicit opt-in persists server preparation and forbids auto upload');
[$scan,$opted]=$runPreparationBridge($opted,'scan');
check(count($scan['items'])===1 && $scan['items'][0]['state']==='analysis', 'browser-closed scan retains analysis state');
$opted['fixture://queue/'.$optIn['id'].'/status.json']=['mode'=>0100600,'data'=>json_encode(['status'=>'awaiting_selection','candidates'=>$candidates])];
foreach (['1','2','3'] as $candidateId) $opted['fixture://queue/'.$optIn['id'].'/preview-'.$candidateId.'.mp4']=['mode'=>0100600,'data'=>'PREVIEW'];
[$scan,$opted]=$runPreparationBridge($opted,'scan');
check($scan['items'][0]['state']==='recommendation','browser-closed analysis advances to one recommendation without a human prerequisite');
$rounds=$ready; $ids=[];
for ($attempt=1;$attempt<=5;$attempt++) {
    [$out,$rounds,$response]=$runLifecycle($rounds,$analyze,true,'full',$sourceSession);
    check(str_contains($out,'|STATUS=202') && $response['draft']['analysisUsed']===$attempt,'accepted analysis batch '.$attempt.': '.$out);
    $batchId=$response['id']; $ids[]=$batchId;
    $manifest=json_decode($rounds['fixture://queue/'.$batchId.'/request.json']['data'],true);
    check($manifest['requestPhase']==='analysis' && $manifest['sourceJobId']===$sourceId
        && $manifest['analysisBatch']===$attempt && $manifest['projectId']===$sourceProject,'immutable analysis identity and cached source reference');
    check(!isset($rounds['fixture://queue/'.$batchId.'/source']), 'analysis never recopies/redownloads source in PHP');
    [$out,$same,$duplicate]=$runLifecycle($rounds,$analyze,true,'full',$sourceSession);
    check(str_contains($out,'|STATUS=200') && $same===$rounds && $duplicate['id']===$batchId,'same revision duplicate does not consume analysis attempt');
    $rounds['fixture://queue/'.$batchId.'/status.json']=['mode'=>0100600,'data'=>json_encode(['status'=>'awaiting_selection','candidates'=>$candidates])];
    foreach (['1','2','3'] as $candidateId) $rounds['fixture://queue/'.$batchId.'/preview-'.$candidateId.'.mp4']=['mode'=>0100600,'data'=>'PREVIEW'];
    if ($attempt===1) {
        $edit=$response['draft']; $edit['selection']=['candidateIds'=>['2'],'speed'=>1.3,'backgroundId'=>'forest','musicId'=>'none','musicStartSeconds'=>0.0,'removeSilence'=>false,'captionsRevision'=>1];
        $rounds[$sourcePath.'/draft.json']['data']=json_encode($edit);
        $rounds['fixture://queue/'.$batchId.'/candidate-captions']=['mode'=>0040700];
        $rounds['fixture://queue/'.$batchId.'/candidate-captions/2.json']=['mode'=>0100600,'data'=>json_encode(['candidateId'=>'2','captionsRevision'=>1,'captions'=>[['start'=>0,'end'=>2,'text'=>'첫 분석 교정 자막']]])];
    }
    $analyze['projectRevision']=(string)$response['draft']['projectRevision'];
}
check(count(array_unique($ids))===5,'five batches use distinct immutable jobs');
[$out,$unchanged]=$runLifecycle($rounds,$analyze,true,'full',$sourceSession);
check(str_contains($out,'|STATUS=409') && $unchanged===$rounds,'sixth accepted analysis forbidden');
[$out,,$listed]=$runLifecycle($rounds,[],true,'full',$sourceSession);
check($listed['draft']['analysisUsed']===5 && array_column($listed['draft']['analysisHistory'],'id')===$ids,'refresh preserves five batches/count');
$select=['action'=>'selectAnalysis','csrf'=>'abc','projectId'=>$sourceProject,
    'projectRevision'=>(string)$listed['draft']['projectRevision'],'id'=>$ids[0]];
[$out,$history,$restored]=$runLifecycle($rounds,$select,true,'full',$sourceSession);
check(str_contains($out,'|STATUS=200') && $restored['draft']['id']===$ids[0]
    && $restored['draft']['selection']['candidateIds']===['2'] && $restored['draft']['selection']['speed']===1.3,
    'history restores saved selection and exact immutable batch');
[$out,,$historyList]=$runLifecycle($history,[],true,'full',$sourceSession);
check($historyList['currentJob']['id']===$ids[0]
    && $historyList['currentJob']['candidates'][1]['captionsRevision']===1
    && $historyList['currentJob']['candidates'][1]['captions'][0]['text']==='첫 분석 교정 자막', 'history retains authoritative per-batch corrected captions');
check($historyList['draft']['analysisUsed']===5,'history cannot refund attempts');
foreach ([null,'../escape',str_repeat('f',32)] as $invalid) {
    [$out,$unchanged]=$runLifecycle($rounds,array_merge($select,['id'=>$invalid]),true,'full',$sourceSession);
    check(str_contains($out,'|STATUS=404') && $unchanged===$rounds,'history invalid/foreign identity denied');
}
check(shorts_draft_fields($restored['draft']) !== null, 'history draft normalization '.json_encode($restored['draft']));
$save=array_merge(shorts_draft_fields($restored['draft']),['action'=>'saveDraft','csrf'=>'abc','projectId'=>$sourceProject,
    'projectRevision'=>(string)$restored['draft']['projectRevision'],'youtubeUrl'=>'https://www.youtube.com/watch?v=bbbbbbbbbbb']);
foreach ($save as $key=>$value) if (is_array($value)) $save[$key]=json_encode($value);
[$out,$changed,$changedResponse]=$runLifecycle($history,$save,true,'full',$sourceSession);
check(str_contains($out,'|STATUS=200') && !isset($changedResponse['draft']['id'],$changedResponse['draft']['sourceJobId'])
    && $changedResponse['draft']['analysisUsed']===5,'source change invalidates readiness, never quotas/history');
[$out,$reset,$resetResponse]=$runLifecycle($history,['action'=>'resetDraft','csrf'=>'abc','projectId'=>$sourceProject,
    'projectRevision'=>(string)$restored['draft']['projectRevision']],true,'full',$sourceSession);
[$out,,$resetList]=$runLifecycle($reset,[],true,'full',$sourceSession);
check($resetList['draft']['analysisUsed']===5 && count($resetList['draft']['analysisHistory'])===5,'reset cannot erase quota or history');
