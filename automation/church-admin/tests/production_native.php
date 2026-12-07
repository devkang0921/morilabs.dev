<?php
// Final production state and explicit destructive cancellation through real PHP endpoints.
$production = $queueNodes;
$production[$jobPath . '/selection.json'] = ['mode'=>0100600,'data'=>'{}'];
$production[$jobPath . '/status.json']['data'] = '{"status":"rendering","progress":37.5,"stage":"rendering"}';
$cancelPost = ['action'=>'cancelProduction','id'=>$jobId,'csrf'=>'abc'];
foreach ([
    [[], true, 'full', 200], [[], true, 'shorts', 200], [[], false, 'full', 401],
    [['csrf'=>null], true, 'full', 403], [['csrf'=>'wrong'], true, 'full', 403],
    [['id'=>null], true, 'full', 404], [['id'=>[]], true, 'full', 404],
    [['id'=>'../escape'], true, 'full', 404], [['id'=>str_repeat('f',32)], true, 'full', 404],
] as [$patch, $login, $role, $expected]) {
    [$out, $after, $result] = $runLifecycle($production, array_merge($cancelPost,$patch), $login, $role);
    check(str_contains($out, '|STATUS=' . $expected), 'cancel production auth/CSRF/ID ' . $expected);
    $marker = json_decode($after[$jobPath . '/delete-request.json']['data'] ?? 'null', true);
    if ($expected === 200) {
        check($marker['id'] === $jobId && $marker['deleteOutputs'] === true && is_string($marker['requestedAt']), 'explicit destructive marker is durable');
        check(array_keys($marker) === ['id','requestedAt','deleteOutputs'], 'exact worker cancellation contract');
        check($result['deleted'] && $result['cleanupPending'], 'cleanup accepted only after durable intent');
        check($after[$jobPath . '/request.json'] === $production[$jobPath . '/request.json'], 'immutable request and project remain intact');
        [$replay, $repeated] = $runLifecycle($after, $cancelPost, true, $role);
        check($repeated[$jobPath . '/delete-request.json'] === $after[$jobPath . '/delete-request.json'], 'cancel replay is idempotent');
        [$out, , $listed] = $runLifecycle($after, [], true, $role);
        check($listed['currentJob']['status'] === 'canceled' && !$listed['currentJob']['finalProducing'], 'canceled job hidden without marking whole project for deletion');
        check($listed['projects'][0]['status'] === 'canceled', 'canceled production retains editable project');
    } else check($marker === null, 'denied cancel never publishes marker');
}
foreach (['foreign','unowned','analysis','symlink'] as $scenario) {
    $nodes = $production;
    $request = json_decode($nodes[$jobPath . '/request.json']['data'], true);
    if ($scenario === 'foreign') $request['owner'] = str_repeat('f',64);
    if ($scenario === 'unowned') unset($request['owner']);
    if ($scenario === 'analysis') { $request['phase'] = 'analyze'; unset($nodes[$jobPath . '/selection.json']); }
    if ($scenario === 'symlink') $nodes[$jobPath . '/delete-request.json'] = ['mode'=>0120777,'data'=>'outside'];
    $nodes[$jobPath . '/request.json']['data'] = json_encode($request);
    [$out, $after] = $runLifecycle($nodes,$cancelPost);
    $expected = $scenario === 'analysis' ? 409 : ($scenario === 'symlink' ? 503 : 404);
    check(str_contains($out,'|STATUS='.$expected), 'cancel denies '.$scenario);
    check(($after[$jobPath . '/delete-request.json'] ?? null) === ($nodes[$jobPath . '/delete-request.json'] ?? null), 'invalid cancel preserves marker '.$scenario);
}
foreach (['queued','rendering','awaiting_selection','analyzing','completed','failed'] as $phase) {
    foreach ([true,false] as $selected) {
        $nodes = $production;
        if (!$selected) unset($nodes[$jobPath . '/selection.json']);
        $nodes[$jobPath . '/status.json']['data'] = json_encode(['status'=>$phase,'progress'=>48]);
        [$out, , $result] = $runLifecycle($nodes);
        $job = array_values(array_filter($result['items'], fn($item) => $item['id'] === $jobId))[0] ?? $result['currentJob'];
        check($job['finalProducing'] === ($selected && in_array($phase,['queued','rendering','awaiting_selection'],true)), 'final-only state '.$phase.' '.(int)$selected);
        if ($selected && $phase === 'awaiting_selection') check($job['progress'] === null, 'analysis measurement not reused for final handoff');
    }
}
foreach ([null, -1, 101, 'invalid', false, 0, 37.5, 100] as $progress) {
    $nodes = $production;
    $nodes[$jobPath.'/status.json']['data'] = json_encode(['status'=>'rendering','progress'=>$progress]);
    [$out, , $result] = $runLifecycle($nodes);
    $expected = is_numeric($progress) && $progress >= 0 && $progress <= 100 ? $progress : null;
    check($result['currentJob']['progress'] === $expected, 'final progress rejects missing/invalid/out-of-range without fabricated clamp');
}
// Completion won the race: still accept cancel and deny the existing final-preview URL immediately.
$race = $production;
$race[$jobPath . '/status.json']['data'] = '{"status":"completed","results":[{"id":"race_output"}]}';
$race[$jobPath . '/final-preview.mp4'] = ['mode'=>0100600,'data'=>'FINAL'];
[$out, $canceled] = $runLifecycle($race, $cancelPost);
check(str_contains($out,'|STATUS=200'), 'completed race accepts original producing-card cancel');
[$out] = $runLifecycle($canceled, [], true, 'full', [], ['action'=>'finalPreview','id'=>$jobId]);
check(str_contains($out,'|STATUS=404') && !str_contains(explode('|STATUS=',$out)[0],'FINAL'), 'final preview denied after cancellation');
$legacyRace = $race;
$legacyRace[$jobPath.'/delete-request.json'] = ['mode'=>0100600,'data'=>json_encode(['id'=>$jobId,'requestedAt'=>gmdate('Y-m-d\TH:i:s\Z')])];
[$out] = $runLifecycle($legacyRace, [], true, 'full', [], ['action'=>'finalPreview','id'=>$jobId]);
check(str_contains($out,'|STATUS=200') && str_contains(explode('|STATUS=',$out)[0],'FINAL'), 'legacy project marker retains completed final-preview semantics');

// Review publication can happen after cancellation; actual list/video endpoints must deny it.
$reviewLibrary = str_replace(
    ["'/home/xn--9d0b27ilqohhkr7l/shorts-review'", "'/home/xn--9d0b27ilqohhkr7l/shorts-queue'"],
    ["'fixture://review'", "'fixture://queue'"], $sources['shorts-lib.php']);
$reviewEndpoint = preg_replace('/^require __DIR__ .*;$/m', '', $sources['shorts-review.php']);
foreach (['sourceJobId','parentId','results'] as $association) {
    foreach ([null,false,true,'true'] as $deleteOutputs) {
        foreach (['list','video','download'] as $action) {
            $marker = ['id'=>$jobId,'requestedAt'=>gmdate('Y-m-d\TH:i:s\Z')];
            if ($deleteOutputs !== null) $marker['deleteOutputs'] = $deleteOutputs;
            $fixture = ['fixture://queue'=>['mode'=>0040700], $jobPath=>['mode'=>0040700],
                $jobPath.'/delete-request.json'=>['mode'=>0100600,'data'=>json_encode($marker)]];
            if ($association === 'results') $fixture[$jobPath.'/status.json'] = ['mode'=>0100600,'data'=>'{"results":[{"id":"job_123"}]}'];
            $metadataPatch = $association === 'sourceJobId' ? '$metadata["sourceJobId"]="'.$jobId.'";' : '';
            $fixtureCode = 'AdminMemoryFiles::$nodes=array_merge(AdminMemoryFiles::$nodes,'.var_export($fixture,true).');'
                .$metadataPatch.'AdminMemoryFiles::$nodes["fixture://review/job_123/review.json"]["data"]=json_encode($metadata);';
            if ($association === 'parentId') $fixtureCode .= 'AdminMemoryFiles::$nodes["fixture://review/job_123/manifest.json"]=["mode"=>0100600,"data"=>'.var_export(json_encode(['parentId'=>$jobId]),true).'];';
            $get = $action === 'list' ? ['action'=>'list'] : ['action'=>'video','id'=>'job_123'];
            if ($action === 'download') $get['download'] = '1';
            $code = $sources['admin-auth.php'].substr($reviewLibrary,5).substr($sources['_memory_fs.php'],5)
                .'$testLogin=true;$testExpired=false;'.$memorySession.$fixtureCode
                .'$_SERVER=["REQUEST_METHOD"=>"GET"];$_GET='.var_export($get,true).';'.substr($reviewEndpoint,5);
            [$exit,$out,$err] = subprocess($code);
            $denied = $deleteOutputs === true;
            check($exit === 0 && $err === '', 'late review endpoint runtime '.$association.' '.$err);
            if ($action === 'list') check(str_contains($out, '"id":"job_123"') !== $denied, 'list honors only explicit destructive boolean '.$association);
            else check(str_contains($out,'|STATUS='.($denied ? 404 : 200)) && (str_contains($out,'0123456789') !== $denied), 'late media denied; legacy remains readable '.$association);
        }
    }
}
// Reuse an already-published native-format tombstone: remove only exact generated videos, never shared assets.
$code = $reviewLibrary.substr($sources['_memory_fs.php'],5)
    .'AdminMemoryFiles::$nodes=["fixture://review"=>["mode"=>0040700],"fixture://review/job_123"=>["mode"=>0040700],'
    .'"fixture://review/.deleted-job_123"=>["mode"=>0100600,"data"=>"deleted\n"],'
    .'"fixture://review/job_123/preview.mp4"=>["mode"=>0100600,"data"=>"VIDEO"],'
    .'"fixture://review/job_123/final.mp4"=>["mode"=>0100600,"data"=>"VIDEO"],'
    .'"fixture://review/job_123/shared.jpg"=>["mode"=>0100600,"data"=>"SHARED"],'
    .'"fixture://review/other.mp4"=>["mode"=>0100600,"data"=>"OTHER"]];'
    .'shorts_delete_review("fixture://review","job_123");echo json_encode(AdminMemoryFiles::$nodes);';
[$exit,$out,$err] = subprocess($code);
check($exit === 0 && $err === '' && !str_contains($out,'VIDEO') && str_contains($out,'SHARED') && str_contains($out,'OTHER'), 'output cleanup removes own generated video only');
