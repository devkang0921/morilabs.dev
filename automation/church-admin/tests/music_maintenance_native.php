<?php
// Isolated preflight/queue tests; no collector, audio deletion, external files or URLs.
$runMaintenance = function (array $nodes, array $input) use ($sources, $queueLibrary): array {
    $code = '<?php ' . substr(str_replace("'/home/xn--9d0b27ilqohhkr7l/shorts-review'", "'fixture://review'", $sources['shorts-lib.php']),5)
        . substr($queueLibrary,5) . substr($sources['shorts-music-maintenance-lib.php'],5)
        . substr($sources['_memory_fs.php'],5) . 'AdminMemoryFiles::$nodes='.var_export($nodes,true).';'
        . '$input='.var_export($input,true).';'
        . 'try {echo json_encode(shorts_music_maintenance_request(SHORTS_QUEUE_ROOT,$input["capabilities"],$input["action"],$input["revision"],$input["musicId"]??null,$input["roots"]??[]));}'
        . 'catch(Throwable $error){echo json_encode(["error"=>$error->getMessage(),"status"=>$error->getCode()]);}'
        . 'echo "|NODES=".json_encode(AdminMemoryFiles::$nodes);';
    [$exit,$out,$err]=subprocess($code);
    check($exit===0 && $err==='', 'music maintenance native: '.$err);
    return [json_decode(explode('|NODES=',$out)[0],true),json_decode(explode('|NODES=',$out)[1],true)];
};
$maintenanceNodes=['fixture://queue'=>['mode'=>0040700], 'fixture://review'=>['mode'=>0040700]];
$maintenanceCapabilities=['musicMaintenanceConfigured'=>true,'music'=>[['id'=>'cc0-test','label'=>'검증 음악','license'=>'CC0-1.0',
    'durationSeconds'=>100,'attributionRequired'=>false,'licenseUrl'=>'https://creativecommons.org/publicdomain/zero/1.0/']]];
$maintenanceInput=['capabilities'=>$maintenanceCapabilities,'action'=>'collect','revision'=>str_repeat('1',32)];
[$result,$nodes]=$runMaintenance($maintenanceNodes,$maintenanceInput);
check($result['operation']['status']==='queued' && $result['configured']===true && $result['deletionConfigured']===false,
    'bounded collection published only with explicit installed capability; deletion remains fail-closed');
$request=json_decode($nodes['fixture://queue/music-maintenance/'.str_repeat('1',32).'/request.json']['data'],true);
check($request===['revision'=>str_repeat('1',32),'action'=>'collect','limit'=>3], 'collector receives no client URL, shell or arbitrary arguments');
$excludedNodes = $nodes;
$excludedNodes['fixture://queue/music-maintenance/excluded.json'] = ['mode'=>0100600,
    'data'=>json_encode(['version'=>1,'excluded'=>['cc0-test']])];
[$excludedList,$same] = $runMaintenance($excludedNodes,$maintenanceInput);
check(array_column($excludedList['items'],'id') === ['none'] && $same === $excludedNodes,
    'web library refresh filters exclusions even before capabilities republish');
$excludedNodes['fixture://queue/music-maintenance/excluded.json']['data'] = '{bad';
[$excludedList,$same] = $runMaintenance($excludedNodes,$maintenanceInput);
check(array_column($excludedList['items'],'id') === ['none'] && $same === $excludedNodes,
    'web library invalid exclusion ledger fails closed without mutation');
[$duplicate,$same]=$runMaintenance($nodes,$maintenanceInput);
check($duplicate===$result && $same===$nodes,'same music request id is idempotent');
[$duplicate,$same]=$runMaintenance($nodes,array_merge($maintenanceInput,['revision'=>str_repeat('2',32)]));
check($duplicate===$result && $same===$nodes,'concurrent double-click cannot publish another active request');
[$disabled,$same]=$runMaintenance($maintenanceNodes,array_replace_recursive($maintenanceInput,['capabilities'=>['musicMaintenanceConfigured'=>false]]));
check($disabled['status']===503 && $same===$maintenanceNodes,'missing backend capability cannot schedule downloads');
foreach (['used','unused','malformed','missing','symlink'] as $case) {
    $fixture=$maintenanceNodes;
    $roots=['fixture://queue','fixture://review'];
    if ($case==='used') $fixture['fixture://review/immutable.json']=['mode'=>0100600,'data'=>'{"design":{"selection":{"musicId":"cc0-test"}}}'];
    if ($case==='malformed') $fixture['fixture://queue/draft.json']=['mode'=>0100600,'data'=>'{bad'];
    if ($case==='missing') $roots[]='fixture://missing';
    if ($case==='symlink') $fixture['fixture://queue/link']=['mode'=>0120777,'target'=>'fixture://review'];
    [$result,$after]=$runMaintenance($fixture,['capabilities'=>$maintenanceCapabilities,'action'=>'delete','revision'=>str_repeat('3',32),
        'musicId'=>'cc0-test','roots'=>$roots]);
    check($result['status']===($case==='unused'?503:409),'music deletion safely blocked: '.$case);
    check(!isset($after['fixture://queue/music-maintenance/active.json']),'no false queued/deleted receipt: '.$case);
}
$enabledDelete = $maintenanceCapabilities;
$enabledDelete['musicDeleteConfigured'] = true;
[$deleteReady,$deleteNodes]=$runMaintenance($maintenanceNodes,['capabilities'=>$enabledDelete,
    'action'=>'delete','revision'=>str_repeat('5',32),'musicId'=>'cc0-test',
    'roots'=>['fixture://queue','fixture://review']]);
check($deleteReady['deletionConfigured']===true && $deleteReady['operation']['status']==='queued',
    'installed locked worker permits unused-track deletion request');
$deleteRequest=json_decode($deleteNodes['fixture://queue/music-maintenance/'.str_repeat('5',32).'/request.json']['data'],true);
check($deleteRequest===['revision'=>str_repeat('5',32),'action'=>'delete','musicId'=>'cc0-test'],
    'worker receives one allowlisted music id, never a path');
// Fail-closed deletion remains safe even if a draft becomes a reference before publication.
$maintenanceNodes['fixture://queue/new-draft.json']=['mode'=>0100600,'data'=>'{"selection":{"musicId":"cc0-test"}}'];
[$result]=$runMaintenance($maintenanceNodes,['capabilities'=>$maintenanceCapabilities,'action'=>'delete','revision'=>str_repeat('4',32),
    'musicId'=>'cc0-test','roots'=>['fixture://queue','fixture://review']]);
check($result['status']===409,'save-before-delete reference recheck blocks deletion; no deletion enabled until real shared-writer locking verified');
// Exercise the actual authenticated endpoint, not only its helper.
$maintenanceEndpoint = preg_replace('/^require_once __DIR__ .*;$/m', '', $sources['shorts-music-library.php']);
$runMaintenanceApi = function (array $post, bool $login=true, string $method='POST', ?array $caps=null)
    use ($sources,$queueLibrary,$memorySession,$maintenanceEndpoint,$enabledDelete): array {
    $nodes = ['fixture://queue'=>['mode'=>0040700], 'fixture://review'=>['mode'=>0040700],
        'fixture://queue/capabilities.json'=>['mode'=>0100600,'data'=>json_encode($caps ?? $enabledDelete)]];
    $code = $sources['admin-auth.php']
        . substr(str_replace("'/home/xn--9d0b27ilqohhkr7l/shorts-review'", "'fixture://review'", $sources['shorts-lib.php']),5)
        . substr($queueLibrary,5) . substr($sources['shorts-music-maintenance-lib.php'],5)
        . substr($sources['_memory_fs.php'],5) . '$testLogin='.var_export($login,true).';$testExpired=false;'.$memorySession
        . 'AdminMemoryFiles::$nodes='.var_export($nodes,true).';'
        . 'register_shutdown_function(function(){echo "|NODES=".json_encode(AdminMemoryFiles::$nodes);});'
        . '$_SERVER='.var_export(['REQUEST_METHOD'=>$method],true).';$_POST='.var_export($post,true).';'
        . substr($maintenanceEndpoint,5);
    [$exit,$out,$err] = subprocess($code);
    check($exit===0 && $err==='', 'music API native execution: '.$err);
    check(!str_contains(explode('|STATUS=',$out)[0], 'fixture://'), 'music API never leaks private paths');
    return [$out,json_decode(explode('|NODES=',$out)[1],true)];
};
foreach ([
    [[],false,'GET',401], [[],true,'POST',403],
    [['csrf'=>'wrong'],true,'POST',403], [[],true,'PATCH',405],
    [['csrf'=>'abc','action'=>'delete','revision'=>str_repeat('6',32),'musicId'=>'../bad'],true,'POST',404],
    [['csrf'=>'abc','action'=>'collect'],true,'POST',422],
    [['csrf'=>'abc','action'=>'unknown','revision'=>str_repeat('6',32)],true,'POST',422]
] as [$post,$login,$method,$expected]) {
    [$out,$nodes] = $runMaintenanceApi($post,$login,$method);
    check(str_contains($out,'|STATUS='.$expected) && !isset($nodes['fixture://queue/music-maintenance/active.json']),
        'music API missing/invalid/auth/CSRF input safely rejected '.$expected.' '.json_encode($post).' '.explode('|NODES=',$out)[0]);
}
[$out] = $runMaintenanceApi([],true,'GET');
$list = json_decode(explode('|STATUS=',$out)[0],true);
check($list['configured']===true && $list['deletionConfigured']===true && count($list['items'])===2,
    'GET reports actual catalogue and proven delete availability');
[$out] = $runMaintenanceApi([],true,'GET',[]);
$list = json_decode(explode('|STATUS=',$out)[0],true);
check($list['configured']===false && $list['deletionConfigured']===false && count($list['items'])===1,
    'missing catalogue returns explicit none and disabled maintenance');
foreach (['collect','delete'] as $action) {
    $post = ['csrf'=>'abc','action'=>$action,'revision'=>str_repeat('7',32)];
    if ($action === 'delete') $post['musicId'] = 'cc0-test';
    [$out,$nodes] = $runMaintenanceApi($post);
    check(str_contains($out,'|STATUS=202') && isset($nodes['fixture://queue/music-maintenance/active.json']),
        'authenticated explicit '.$action.' queues only a bounded maintenance request');
}
// Generation is a separate strict readiness capability and one immutable bounded request.
$generationCaps = $maintenanceCapabilities;
$generationCaps['musicMaintenanceConfigured'] = false;
$generationCaps['musicGenerationConfigured'] = true;
$generationInput = ['capabilities'=>$generationCaps,'action'=>'generate','revision'=>str_repeat('a',32)];
[$generated,$generationNodes] = $runMaintenance(['fixture://queue'=>['mode'=>0040700]],$generationInput);
check($generated['configured'] === false && $generated['generationConfigured'] === true
    && $generated['operation']['action'] === 'generate' && $generated['operation']['status'] === 'queued',
    'generation readiness independent of collector and projected as strict boolean');
$generationRequest = json_decode($generationNodes['fixture://queue/music-maintenance/'.str_repeat('a',32).'/request.json']['data'],true);
check($generationRequest === ['revision'=>str_repeat('a',32),'action'=>'generate','limit'=>1],
    'fixed one-song generation request accepts no model, prompt or URL');
[$duplicate,$same] = $runMaintenance($generationNodes,$generationInput);
check($duplicate === $generated && $same === $generationNodes,'generation revision retry is idempotent');
[$duplicate,$same] = $runMaintenance($generationNodes,array_merge($generationInput,['revision'=>str_repeat('b',32)]));
check($duplicate === $generated && $same === $generationNodes,'pending generation blocks another paid operation');
$collectInput = $maintenanceInput; $collectInput['capabilities']['musicGenerationConfigured'] = true;
[$duplicate,$same] = $runMaintenance($generationNodes,$collectInput);
check($duplicate['operation']['action'] === 'generate' && $same === $generationNodes,'pending generation and collect share lock');
foreach ([null,false,1,'true',[]] as $notReady) {
    $input = $generationInput; $input['capabilities']['musicGenerationConfigured'] = $notReady;
    [$disabled,$same] = $runMaintenance($maintenanceNodes,$input);
    check($disabled['status'] === 503 && $same === $maintenanceNodes,'missing/invalid generation readiness fails closed');
}
$post = ['csrf'=>'abc','action'=>'generate','revision'=>str_repeat('a',32)];
foreach ([['url'=>'https://example.invalid/audio'],['model'=>'other'],['prompt'=>'custom'],['limit'=>'2'],
    ['musicId'=>'cc0-test'],['revision'=>'../bad'],['revision'=>[]],['csrf'=>'wrong']] as $extra) {
    [$out,$nodes] = $runMaintenanceApi(array_merge($post,$extra),true,'POST',$generationCaps);
    check(str_contains($out,'|STATUS='.(isset($extra['csrf']) ? 403 : 422))
        && !isset($nodes['fixture://queue/music-maintenance/active.json']), 'generation API rejects arbitrary/missing/invalid inputs');
}
[$out,$nodes] = $runMaintenanceApi($post,false,'POST',$generationCaps);
check(str_contains($out,'|STATUS=401') && !isset($nodes['fixture://queue/music-maintenance/active.json']), 'generation requires authentication');
[$out,$nodes] = $runMaintenanceApi($post,true,'POST',$generationCaps);
check(str_contains($out,'|STATUS=202'), 'authenticated confirmed generation only queues fixture operation');
check(json_decode($nodes['fixture://queue/music-maintenance/'.str_repeat('a',32).'/request.json']['data'],true) === $generationRequest,
    'actual endpoint publishes exact bounded generation contract');
echo "PASS Lyria maintenance: auth/CSRF/readiness/invalid inputs, fixed limit1, idempotent revision, shared pending lock; no live provider calls\n";
echo "PASS music maintenance: endpoint auth/CSRF/normal/missing/invalid/catalogue, explicit backend capability, fixed bounded collect, duplicate/concurrent active reservation, used/unused/malformed/missing/symlink fail-closed deletion\n";
