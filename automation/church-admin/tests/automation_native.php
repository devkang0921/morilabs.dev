<?php
$automationLibrary = str_replace("'/home/xn--9d0b27ilqohhkr7l/shorts-automation'", "'fixture://automation'", $sources['shorts-automation-lib.php']);
eval(substr($automationLibrary, 5));
$autoMusic = [['id'=>'none','label'=>'None']];
$defaults = shorts_automation_defaults();
check(shorts_automation_config($defaults, $autoMusic) === $defaults, 'automation defaults valid and disabled');
check($defaults['enabled'] === false && $defaults['pollIntervalMinutes'] === 10 && count($defaults['daysOfWeek']) === 7, 'default safe all-days ten minutes');
foreach ([null, [], array_merge($defaults, ['secret'=>'never']), array_merge($defaults, ['enabled'=>'true']),
    array_merge($defaults, ['daysOfWeek'=>[]]), array_merge($defaults, ['daysOfWeek'=>[0,0]]),
    array_merge($defaults, ['daysOfWeek'=>[7]]), array_merge($defaults, ['daysOfWeek'=>['0']]),
    array_merge($defaults, ['pollIntervalMinutes'=>0]), array_merge($defaults, ['pollIntervalMinutes'=>61]),
    array_merge($defaults, ['pollIntervalMinutes'=>1.1])] as $invalid) {
    check(shorts_automation_config($invalid, $autoMusic) === null, 'strict automation schema');
}
foreach (['speed'=>[0.9,1.05,1.9,'1',true], 'musicStartSeconds'=>[-1,3601,'0'],
    'musicVolume'=>[-0.1,1.1,'0'], 'musicId'=>['unknown'], 'backgroundId'=>['../bad'],
    'introEnabled'=>['true',null], 'endingEnabled'=>[1], 'removeSilence'=>['false']] as $key=>$values) {
    foreach ($values as $value) {
        $bad = $defaults; $bad['settings'][$key] = $value;
        check(shorts_automation_config($bad, $autoMusic) === null, 'automation setting rejected ' . $key);
    }
}
$bounded = $defaults;
$bounded['settings']['speed'] = 1.8; $bounded['settings']['musicStartSeconds'] = 3600;
$bounded['settings']['musicVolume'] = 1; $bounded['daysOfWeek'] = [0];
check(shorts_automation_config($bounded, $autoMusic) === $bounded, 'automation valid upper bounds Sunday');
$readyState = ['version'=>1,'updatedAt'=>gmdate('Y-m-d\TH:i:s\Z'),'status'=>'idle',
    'readiness'=>array_fill_keys(['oauth','telegram','pipeline','discovery','storage','ready'], true),
    'error'=>'private-secret','token'=>'private-secret','stage'=>'private-secret'];
check(shorts_automation_state($readyState)['readiness']['ready'], 'fresh readiness enables');
check(!str_contains(json_encode(shorts_automation_state($readyState)), 'private-secret'), 'state projection hides diagnostics secrets');
foreach ([null, [], array_merge($readyState, ['updatedAt'=>gmdate('Y-m-d\TH:i:s\Z',time()-901)]),
    array_merge($readyState, ['updatedAt'=>gmdate('Y-m-d\TH:i:s\Z',time()+60)]),
    array_merge($readyState, ['readiness'=>['ready'=>true]])] as $bad) {
    check(!shorts_automation_state($bad)['readiness']['ready'], 'missing invalid stale readiness fail closed');
}
$telegramState = $readyState + ['delivery'=>'telegram'];
$telegramState['readiness']['oauth'] = false;
$projected = shorts_automation_state($telegramState);
check($projected['delivery'] === 'telegram' && !$projected['readiness']['oauth'] && $projected['readiness']['ready'], 'telegram only skips oauth');
foreach (['telegram','pipeline','discovery','storage','ready'] as $gate) {
    $bad = $telegramState;
    $bad['readiness'][$gate] = false;
    check(!shorts_automation_state($bad)['readiness']['ready'], 'telegram requires '.$gate);
}
foreach ([null,'Telegram','unknown',true] as $mode) {
    $bad = $telegramState;
    $bad['delivery'] = $mode;
    check(!shorts_automation_state($bad)['readiness']['ready'], 'only exact telegram bypasses oauth');
}
$bad = $telegramState;
unset($bad['delivery']);
check(!shorts_automation_state($bad)['readiness']['ready'], 'legacy requires oauth');
check(!shorts_automation_state($telegramState, time()+901)['readiness']['ready'], 'telegram requires fresh state');
check(shorts_automation_config($defaults + ['delivery'=>'telegram'], $autoMusic) === null, 'delivery is worker only');
$records = [];
for ($i=0; $i<55; $i++) $records[] = ['id'=>'auto-'.$i, 'sourceVideoId'=>'abcdefghijk',
    'youtubeVideoId'=>'12345678901', 'title'=>'Sermon '.$i, 'status'=>'completed',
    'completedAt'=>gmdate('Y-m-d\TH:i:s\Z', 1700000000+$i),
    'reviewUrl'=>'javascript:alert(1)','token'=>'private-secret'];
$history = shorts_automation_history($records);
$autoOutputId = 'auto-'.str_repeat('a',24).'-analysis';
$localReview = '/DKEngine/shorts-review.php?action=video&id='.$autoOutputId;
$telegramRecord = array_merge($records[1], ['delivery'=>'telegram', 'youtubeVideoId'=>null, 'youtubeUrl'=>null,
    'reviewUrl'=>'https://untrusted.invalid'.$localReview]);
$mixed = shorts_automation_history([$records[0], $telegramRecord]);
check(count($mixed) === 2 && $mixed[0]['delivery'] === 'telegram' && $mixed[0]['youtubeVideoId'] === null
    && $mixed[0]['youtubeUrl'] === null && $mixed[0]['reviewUrl'] === $localReview
    && $mixed[1]['youtubeUrl'] === 'https://www.youtube.com/watch?v=12345678901', 'mixed local telegram and private history');
check(shorts_automation_history([array_merge($telegramRecord, ['delivery'=>'unknown'])]) === [], 'non-telegram requires upload ID');
check(shorts_automation_history([$records[0] + ['delivery'=>'telegram']])[0]['reviewUrl'] === null, 'telegram rejects unsafe review');
check(shorts_is_automation_output($autoOutputId) && !shorts_is_automation_output('job_123'), 'reserved automation output namespace');
check(shorts_automation_review_url('https://untrusted.invalid/DKEngine/shorts-review.php?action=video&id='.$autoOutputId)
    === '/DKEngine/shorts-review.php?action=video&id='.$autoOutputId, 'review canonical same-origin authenticated route');
check(shorts_automation_review_url('javascript:alert(1)') === null
    && shorts_automation_review_url('/DKEngine/shorts-review.php?action=delete&id='.$autoOutputId) === null, 'unsafe review link rejected');
check(count($history) === 50 && $history[0]['id'] === 'auto-54' && $history[49]['id'] === 'auto-5', 'history latest50 newest first');
check(!str_contains(json_encode($history), 'private-secret') && !str_contains(json_encode($history), 'javascript'), 'history allowlist safe links');
check(shorts_automation_history([['status'=>'failed']]) === [] && shorts_automation_history(null) === [], 'history missing invalid safe');
$manualOwner = shorts_owner(['admin_role'=>'full','admin_uid'=>'full-row']);
check(shorts_owner(['admin_role'=>'automation','admin_uid'=>'full-row']) === $manualOwner, 'automation manual owner shared');
$_SESSION = ['admin_uid'=>'full-row','admin_role'=>'automation'];
check(admin_has_full_role() && admin_has_automation_role(), 'automation full existing permissions');
foreach (['full','shorts','unknown'] as $role) {
    $_SESSION['admin_role'] = $role;
    check(!admin_has_automation_role(), 'only automation permission ' . $role);
}
check(!admin_automation_password(null) && !admin_automation_password('invalid') && !admin_automation_password(str_repeat('x',1025)), 'automation password invalid inputs');
$authFixture = str_replace('$2y$12$dGs.02u0difdLscbDct.meQ47Xksfqfz2l5J4kCgo02b0algdR6UK', password_hash('fixture-full-password', PASSWORD_DEFAULT), $sources['admin-auth.php']);
[$exit,$out,$err] = subprocess($authFixture . "\n" . '
$rows=[["uid"=>"other-row","sub_title"=>"other"],["uid"=>"correct-row","sub_title"=>"fixture-full-password"]];
if (admin_full_uid($rows)!=="correct-row" || admin_full_uid([])!==null || admin_full_uid([$rows[1],$rows[1]])!==null) exit(1);
echo "UID_OK";');
check($exit === 0 && $out === 'UID_OK' && $err === '', 'automation maps exact legacy full DB uid and fails ambiguous/missing');
$automationEndpoint = preg_replace('/^require __DIR__ .*;$/m', '', $sources['shorts-automation.php']);
$automationPanel = preg_replace('/^require_once __DIR__ .*;$/m', '', $sources['shorts-automation-panel.php']);
foreach ([[false,'automation',401],[true,'full',403],[true,'shorts',403],[true,'automation',200]] as [$login,$role,$status]) {
    $session = str_replace('admin_role|s:4:"full";', 'admin_role|s:'.strlen($role).':"'.$role.'";', $memorySession);
    $code = $sources['admin-auth.php'] . substr($sources['_memory_fs.php'],5)
        . '$testLogin='.var_export($login,true).';$testExpired=false;' . $session . substr($automationPanel,5);
    [$exit,$out,$err] = subprocess($code);
    check($exit === 0 && $err === '' && str_contains($out,'|STATUS='.$status), 'automation panel direct role guard '.$role.' '.$status.' '.$err);
    check(str_contains($out,'id="shorts-automation-delivery"') === ($status === 200), 'automation panel markup private');
}
$autoNodes = ['fixture://automation'=>['mode'=>0040700],
    'fixture://automation/state.json'=>['mode'=>0100600,'data'=>json_encode($readyState)],
    'fixture://automation/history.json'=>['mode'=>0100600,'data'=>json_encode($records)],
    'fixture://automation/ledger.json'=>['mode'=>0100600,'data'=>'durable-ledger']];
foreach ([
    [false,'automation','GET',[],401], [true,'full','GET',[],403], [true,'shorts','GET',[],403],
    [true,'full','POST',['csrf'=>'abc','config'=>json_encode($defaults)],403],
    [true,'shorts','POST',['csrf'=>'abc','config'=>json_encode($defaults)],403],
    [true,'automation','POST',['config'=>json_encode($defaults)],403],
    [true,'automation','POST',['csrf'=>'bad','config'=>json_encode($defaults)],403],
    [true,'automation','DELETE',[],405], [true,'automation','GET',[],200],
    [true,'automation','POST',['csrf'=>'abc','config'=>'null'],422],
    [true,'automation','POST',['csrf'=>'abc','config'=>json_encode($defaults)],200],
    [true,'automation','POST',['csrf'=>'abc','config'=>json_encode(array_merge($defaults,['enabled'=>true]))],200],
    [true,'automation','POST',['csrf'=>'abc','config'=>json_encode(array_merge($defaults,['enabled'=>true]))],409],
    [true,'automation','POST',['csrf'=>'abc','config'=>json_encode($defaults)],503]
] as [$login,$role,$method,$post,$status]) {
    $session = str_replace('admin_role|s:4:"full";', 'admin_role|s:'.strlen($role).':"'.$role.'";', $memorySession);
    $fixtureNodes = $autoNodes;
    if ($status === 409) $fixtureNodes['fixture://automation/state.json']['data'] = json_encode(array_merge($readyState,
        ['updatedAt'=>gmdate('Y-m-d\TH:i:s\Z', time()-901)]));
    if ($status === 503) unset($fixtureNodes['fixture://automation']);
    $code = $sources['admin-auth.php'] . substr($sources['shorts-lib.php'],5)
        . substr($sources['shorts-queue-lib.php'],5) . substr($automationLibrary,5) . substr($sources['_memory_fs.php'],5)
        . '$testLogin='.var_export($login,true).';$testExpired=false;$_SERVER=["REQUEST_METHOD"=>'.var_export($method,true).'];'
        . '$_POST='.var_export($post,true).';' . $session
        . 'AdminMemoryFiles::$nodes=array_merge(AdminMemoryFiles::$nodes,'.var_export($fixtureNodes,true).');'
        . substr($automationEndpoint,5);
    [$exit,$out,$err] = subprocess($code);
    check($exit === 0 && $err === '' && str_contains($out,'|STATUS='.$status), 'automation endpoint '.$role.' '.$method.' '.$status.' '.$err.$out);
}
foreach (['full','shorts','automation'] as $role) {
    foreach (['list','video','delete'] as $action) {
        $session = str_replace('admin_role|s:4:"full";', 'admin_role|s:'.strlen($role).':"'.$role.'";', $memorySession);
        $reviewEndpoint = str_replace("'php://input'", "'fixture://body'", $endpoint);
        $nodes = [
            'fixture://review/'.$autoOutputId=>['mode'=>0040700],
            'fixture://review/'.$autoOutputId.'/review.json'=>['mode'=>0100600,'data'=>json_encode([
                'id'=>$autoOutputId,'title'=>'AUTOMATION_PRIVATE_TITLE','completedAt'=>gmdate('Y-m-d\TH:i:s\Z',time()-60)])],
            'fixture://review/'.$autoOutputId.'/preview.mp4'=>['mode'=>0100600,'data'=>'automatic-video'],
            'fixture://body'=>['mode'=>0100600,'data'=>json_encode(['action'=>'delete','id'=>$autoOutputId])]];
        $code = $sources['admin-auth.php'] . substr($library,5) . substr($sources['_memory_fs.php'],5)
            . '$testLogin=true;$testExpired=false;$_POST=["csrf"=>"abc"];'
            . '$_SERVER=["REQUEST_METHOD"=>'.var_export($action === 'delete' ? 'POST' : 'GET',true).'];'
            . '$_GET='.var_export(['action'=>$action,'id'=>$autoOutputId],true).';' . $session
            . 'AdminMemoryFiles::$nodes=array_merge(AdminMemoryFiles::$nodes,'.var_export($nodes,true).');'
            . substr($reviewEndpoint,5);
        [$exit,$out,$err] = subprocess($code);
        $expected = $action === 'list' || ($action === 'video' && $role === 'automation') ? 200 : 403;
        check($exit === 0 && $err === '' && str_contains($out,'|STATUS='.$expected), 'auto review '.$role.' '.$action.' '.$err.$out);
        if ($action === 'list') {
            check(str_contains($out, 'job_123') && str_contains($out, 'AUTOMATION_PRIVATE_TITLE') === ($role === 'automation'),
                'combined history restricts automatic outputs to automation role: '.$role);
        }
        if ($role === 'automation' && $action === 'video') check(str_contains($out,'automatic-video'), 'automation authenticated review bytes');
    }
}
AdminMemoryFiles::$nodes = $autoNodes;
shorts_automation_save('fixture://automation', $defaults);
check(shorts_automation_read('fixture://automation/config.json') === $defaults, 'atomic config save');
check(AdminMemoryFiles::$nodes['fixture://automation/history.json'] === $autoNodes['fixture://automation/history.json']
    && AdminMemoryFiles::$nodes['fixture://automation/ledger.json']['data'] === 'durable-ledger', 'config saves never mutate history/dedup');
echo "PASS: automation role guards, uid/owner, strict options, fresh readiness, safe history50, config-only atomic save\n";
