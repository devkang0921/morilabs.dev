<?php
$oauthLibrary = str_replace("'/home/xn--9d0b27ilqohhkr7l/youtube-oauth'", "'fixture://oauth'", $sources['shorts-youtube-lib.php']);
eval(substr($oauthLibrary, 5));
$oauthConfig = ['client_id'=>'fixture-client','client_secret'=>'fixture-secret',
    'redirect_uri'=>'https://church.example/DKEngine/shorts-youtube.php?action=callback',
    'expected_channel_id'=>'UC'.str_repeat('a',22)];
$oauthTokens = ['refresh_token'=>'fixture-refresh','access_token'=>'fixture-access','expires_in'=>3600,'scope'=>SHORTS_YOUTUBE_SCOPES];
$oauthChannel = ['items'=>[['id'=>$oauthConfig['expected_channel_id'],'snippet'=>['title'=>'Church']]]];
$verified = shorts_youtube_verified_tokens($oauthTokens, $oauthChannel, $oauthConfig);
check($verified['expires_at'] >= time()+3599 && $verified['expires_at'] <= time()+3600, 'OAuth expiry is absolute epoch');
check(array_keys($verified) === ['refresh_token','access_token','expires_at','channel_id','channel_title'], 'OAuth worker token contract');
foreach ([['refresh_token'=>null],['refresh_token'=>''],['access_token'=>"injected\r\nheader"],['scope'=>'https://www.googleapis.com/auth/youtube.upload'],['expires_in'=>0],['expires_in'=>90000]] as $bad) {
    try { shorts_youtube_verified_tokens(array_merge($oauthTokens,$bad),$oauthChannel,$oauthConfig); check(false,'invalid OAuth token accepted'); }
    catch (RuntimeException $error) { check(true,'invalid OAuth token rejected'); }
}
foreach ([[], ['items'=>[]], ['items'=>[['id'=>'wrong']]], ['items'=>[$oauthChannel['items'][0],$oauthChannel['items'][0]]]] as $bad) {
    try { shorts_youtube_verified_tokens($oauthTokens,$bad,$oauthConfig); check(false,'channel mismatch accepted'); }
    catch (RuntimeException $error) { check(true,'OAuth channel verified exactly'); }
}
$oauthNodes = ['fixture://oauth'=>['mode'=>0040700], 'fixture://oauth/config.json'=>['mode'=>0100600,'data'=>json_encode($oauthConfig)],
    'fixture://oauth/tokens.json'=>['mode'=>0100600,'data'=>json_encode($verified)]];
AdminMemoryFiles::$nodes = $oauthNodes;
check(shorts_youtube_status()['connected'] === true, 'OAuth configured connected status');
foreach ([null, '', 'UCwrong'] as $expected) {
    AdminMemoryFiles::$nodes['fixture://oauth/config.json']['data'] = json_encode(array_merge($oauthConfig,['expected_channel_id'=>$expected]));
    check(shorts_youtube_status()['connected'] === false, 'missing/invalid expected channel fails closed');
}
AdminMemoryFiles::$nodes = $oauthNodes;
AdminMemoryFiles::$nodes['fixture://oauth/tokens.json']['data'] = json_encode(array_merge($verified,['channel_id'=>'wrong']));
check(shorts_youtube_status()['connected'] === false, 'status never advertises mismatched tokens');
$oauthEndpoint = preg_replace('/^require __DIR__ .*;$/m','',$sources['shorts-youtube.php']);
foreach ([
    [false,'full','GET',['action'=>'status'],[],401],
    [true,'shorts','GET',['action'=>'status'],[],403],
    [true,'shorts','POST',[],['action'=>'connect','csrf'=>'abc'],403],
    [true,'shorts','POST',[],['action'=>'disconnect','csrf'=>'abc'],403],
    [true,'full','POST',[],['action'=>'connect'],403],
    [true,'full','POST',[],['action'=>'disconnect','csrf'=>'wrong'],403],
    [true,'full','GET',['action'=>'connect'],[],405],
    [false,'full','GET',['action'=>'callback'],[],400],
    [false,'full','GET',['action'=>'callback','state'=>str_repeat('a',64),'code'=>'fixture-code'],[],400],
    [true,'full','GET',['action'=>'status'],[],200],
] as [$login,$role,$method,$get,$post,$expected]) {
    $session = $role === 'full' ? $memorySession : str_replace('admin_role|s:4:"full";', 'admin_role|s:6:"shorts";', $memorySession);
    $code = $sources['admin-auth.php'].substr($oauthLibrary,5).substr($sources['_memory_fs.php'],5)
        .'$testLogin='.var_export($login,true).';$testExpired=false;'.$session
        .'AdminMemoryFiles::$nodes='.var_export($oauthNodes,true).';'
        .'$_SERVER=["REQUEST_METHOD"=>'.var_export($method,true).'];$_GET='.var_export($get,true).';$_POST='.var_export($post,true).';$_COOKIE=[];'
        .'register_shutdown_function(function(){echo "|STATUS=".(http_response_code()?:200);});'.substr($oauthEndpoint,5);
    [$exit,$out,$err] = subprocess($code);
    check($exit === 0 && $err === '' && str_contains($out,'|STATUS='.$expected), 'OAuth actual endpoint authorization '.$expected.' '.$out.' '.$err);
    foreach (['fixture-secret','fixture-refresh','fixture-access','fixture-code'] as $secret) check(!str_contains($out,$secret),'OAuth response never exposes secret');
}
// Callback state consumption and atomic token writes, with Google transport replaced
// ONLY in the in-memory test harness (no real credentials or network calls).
$callbackLibrary = preg_replace('/function shorts_youtube_http\(.*?(?=function shorts_youtube_verified_tokens)/s',
    'function shorts_youtube_http(string $operation, array $fields = [], string $token = ""): array { return $GLOBALS["googleFixture"][$operation]; }' . "\n", $oauthLibrary);
$callbackLibrary = str_replace('!fsync($handle)', 'false /* fixture stream has no OS descriptor */', $callbackLibrary);
$stateKey = str_repeat('b',64); $binding = str_repeat('c',64);
$stateName = 'fixture://oauth/state-'.hash('sha256',$stateKey).'.json';
$grant = ['expires_at'=>time()+600,'binding'=>hash('sha256',$binding),'verifier'=>'fixture-verifier',
    'config_hash'=>hash('sha256',json_encode($oauthConfig))];
foreach (['valid','expired','missing','binding','wrong-channel','denied'] as $scenario) {
    $nodes = $oauthNodes; unset($nodes['fixture://oauth/tokens.json']);
    $scenarioGrant = $grant;
    if ($scenario==='expired') $scenarioGrant['expires_at']=time()-1;
    if ($scenario!=='missing') $nodes[$stateName]=['mode'=>0100600,'data'=>json_encode($scenarioGrant)];
    $channels = $oauthChannel;
    if ($scenario==='wrong-channel') $channels['items'][0]['id']='UCwrong';
    $get=['action'=>'callback','state'=>$stateKey,'code'=>'fixture-code'];
    if ($scenario==='denied') $get=['action'=>'callback','state'=>$stateKey,'error'=>'access_denied'];
    $code = $sources['admin-auth.php'].substr($callbackLibrary,5).substr($sources['_memory_fs.php'],5)
        .'AdminMemoryFiles::$nodes='.var_export($nodes,true).';'
        .'$GLOBALS["googleFixture"]='.var_export(['token'=>$oauthTokens,'channels'=>$channels],true).';'
        .'$_SERVER=["REQUEST_METHOD"=>"GET"];$_GET='.var_export($get,true).';$_POST=[];'
        .'$_COOKIE=["__Host-church_youtube_oauth"=>'.var_export($scenario==='binding'?str_repeat('d',64):$binding,true).'];'
        .'register_shutdown_function(function(){echo "|STATUS=".(http_response_code()?:200)."|TOKENS=".(int)isset(AdminMemoryFiles::$nodes["fixture://oauth/tokens.json"])."|STATE=".(int)isset(AdminMemoryFiles::$nodes['.var_export($stateName,true).']);});'
        .substr($oauthEndpoint,5);
    [$exit,$out,$err]=subprocess($code);
    check($exit===0 && $err==='', 'OAuth callback executes natively '.$scenario.' '.$err);
    check(str_contains($out, $scenario==='valid'?'|STATUS=303|TOKENS=1|STATE=0':'|STATUS=400|TOKENS=0'), 'OAuth callback one-time validation '.$scenario.' '.$out);
    if (in_array($scenario,['wrong-channel','denied'],true)) check(str_contains($out,'|STATE=0'),'failed valid grant consumed');
    foreach (['fixture-secret','fixture-refresh','fixture-access','fixture-code'] as $secret) check(!str_contains($out,$secret),'callback secret never exposed');
}
