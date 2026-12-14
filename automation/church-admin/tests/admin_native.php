<?php
// Sources are injected by verify_admin.py; no remote files, sessions or DB writes.
foreach (['admin-auth.php', 'shorts-lib.php', 'shorts-settings-lib.php', 'shorts-queue-lib.php'] as $name) {
    $isolatedSource = str_replace(
        ["'/home/xn--9d0b27ilqohhkr7l/shorts-review'", "'/home/xn--9d0b27ilqohhkr7l/shorts-queue'"],
        ["'fixture://review'", "'fixture://queue'"], $sources[$name]);
    eval(substr($isolatedSource, 5));
}
eval(substr($sources['shorts-latest-lib.php'], 5));
$count = 0;
function check($condition, string $name): void {
    global $count;
    if (!$condition) throw new RuntimeException('FAIL: ' . $name);
    $count++;
}
$entry = static function ($id, $title, $date, $channel = SHORTS_YOUTUBE_CHANNEL) {
    return '<entry><yt:videoId>' . $id . '</yt:videoId><yt:channelId>' . $channel
        . '</yt:channelId><title>' . $title . '</title><published>' . $date . '</published></entry>';
};
$feed = static function ($entries) {
    return '<feed xmlns="http://www.w3.org/2005/Atom" xmlns:yt="http://www.youtube.com/xml/schemas/2015">' . $entries . '</feed>';
};
$latestFixture = $feed($entry('abcdefghijk', 'Older', '2026-01-01T00:00:00Z')
    . $entry('12345678901', 'Latest &amp; title', '2026-02-01T00:00:00Z')
    . $entry('98765432101', 'Future', '2099-01-01T00:00:00Z'));
$latest = shorts_latest_video($latestFixture, strtotime('2026-03-01'));
check($latest['title'] === 'Latest & title', 'latest feed sorted by publication, future excluded');
check($latest['youtubeUrl'] === 'https://www.youtube.com/watch?v=12345678901', 'canonical latest URL');
foreach (['', '<bad', $feed(''), str_repeat('x', 524289), '<!DOCTYPE feed>' . $latestFixture,
    $feed($entry('../invalid', 'Title', '2026-01-01T00:00:00Z')),
    $feed($entry('abcdefghijk', '', '2026-01-01T00:00:00Z')),
    $feed($entry('abcdefghijk', 'Title', 'invalid')),
    $feed($entry('abcdefghijk', 'Title', '2026-01-01T00:00:00Z', 'other'))] as $invalidFeed) {
    check(shorts_latest_video($invalidFeed) === null, 'missing/invalid feed rejected');
}
$_SESSION = ['csrf' => str_repeat('a', 64), 'admin_uid' => 'notice', 'issued' => 100, 'seen' => 100];
check(admin_logged_in(101), 'valid session');
check(!admin_logged_in(1900), 'idle timeout boundary');
$_SESSION['seen'] = 28899;
check(!admin_logged_in(28900), 'absolute timeout boundary');
check(!admin_logged_in(99), 'future timestamp rejected');
unset($_SESSION['admin_uid']);
check(!admin_logged_in(101), 'missing login');
check(admin_csrf_valid(str_repeat('a', 64)), 'valid csrf');
foreach ([null, [], '', str_repeat('b', 64)] as $bad) check(!admin_csrf_valid($bad), 'bad csrf');
$rows = [['uid' => 'notice', 'sub_title' => 'test-only-password']];
check(admin_match_password($rows, 'test-only-password') === 'notice', 'exact credential');
foreach ([null, [], '', '%', "' OR 1=1 --", 'TEST-ONLY-PASSWORD', str_repeat('x', 1025)] as $bad) {
    check(admin_match_password($rows, $bad) === null, 'invalid credential');
}
check(admin_match_password([['uid' => 'notice', 'sub_title' => '']], '') === null, 'empty stored credential');
check(admin_shorts_password('순천더교회쇼츠'), 'shorts credential valid');
foreach ([null, [], '', 'wrong', "순천더교회쇼츠\n"] as $bad) {
    check(!admin_shorts_password($bad), 'shorts credential invalid');
}
foreach ([null, '', 'shorts', 'FULL'] as $role) {
    $_SESSION['admin_role'] = $role;
    check(!admin_has_full_role(), 'non full role denied');
}
$_SESSION['admin_role'] = 'full';
check(admin_has_full_role(), 'full role allowed');
$now = 1764547200;
$valid = ['id' => 'job_123', 'title' => '<script>fixture</script>',
    'completedAt' => gmdate('Y-m-d\TH:i:s\Z', $now - 60),
    'expiresAt' => null];
check(shorts_metadata($valid, 'job_123', $now) === $valid, 'complete valid metadata');
check(shorts_metadata($valid, 'job_123', $now - 60 + 604800) === $valid, 'no time based expiry');
check(shorts_metadata($valid, 'job_123', $now - 61) === null, 'future completion');
check(shorts_metadata($valid, 'other', $now) === null, 'mismatched id');
foreach (['id', 'title', 'completedAt'] as $key) {
    $missing = $valid; unset($missing[$key]);
    check(shorts_metadata($missing, 'job_123', $now) === null, 'missing metadata ' . $key);
}
$legacy = $valid; $legacy['expiresAt'] = gmdate('Y-m-d\TH:i:s\Z', $now - 1);
check(shorts_metadata($legacy, 'job_123', $now) === $valid, 'legacy expiry ignored');
$missingExpiry = $valid; unset($missingExpiry['expiresAt']);
check(shorts_metadata($missingExpiry, 'job_123', $now) === $valid, 'expiry may be omitted');
$invalid = $valid; $invalid['expiresAt'] = 'bad';
check(shorts_metadata($invalid, 'job_123', $now) === null, 'malformed optional expiry rejected');
foreach ([null, [], '', '../escape', '.staging', 'a/b', 'a%2fb', str_repeat('a', 129)] as $id) {
    check(!shorts_id($id), 'unsafe id');
}
foreach ([null, [], '2025-02-30T00:00:00Z', 'yesterday', '2025-01-01T00:00:00+09:00'] as $date) {
    check(shorts_timestamp($date) === null, 'bad UTC date');
}
check(shorts_range(null, 100) === null, 'full file');
foreach (['bytes=0-0' => [0, 0], 'bytes=10-19' => [10, 19], 'bytes=90-' => [90, 99],
    'bytes=-10' => [90, 99], 'bytes=-1000' => [0, 99], 'bytes=0-999' => [0, 99]] as $header => $want) {
    check(shorts_range($header, 100) === $want, 'range ' . $header);
}
foreach (['', 'bytes=-', 'bytes=-0', 'bytes=100-', 'bytes=20-10', 'bytes=0-1,3-4', 'items=0-1'] as $header) {
    check(shorts_range($header, 100) === false, 'invalid range');
}
check(shorts_range('bytes=0-', 0) === false, 'empty file range');
check(shorts_ending_text('') === '', 'empty ending');
check(shorts_ending_text(" \n　 ") === '', 'whitespace ending');
check(shorts_ending_text("  첫 줄\r\n둘째 줄\r마지막  ") === "첫 줄\n둘째 줄\n마지막", 'normalize ending');
check(shorts_ending_text(str_repeat('한', 300)) === str_repeat('한', 300), '300 Unicode chars');
foreach ([null, [], str_repeat('한', 301), "x\ty", "x\x00y", "\xff", "x\u{0085}y"] as $bad) {
    check(shorts_ending_text($bad) === null, 'invalid ending');
}
eval(substr($sources['_memory_fs.php'], 5));
$root = 'fixture://review';
$nodes = [
    $root => ['mode' => 0040700],
    $root . '/job_123' => ['mode' => 0040700],
    $root . '/job_123/review.json' => ['mode' => 0100600, 'data' => json_encode($valid)],
    $root . '/job_123/preview.mp4' => ['mode' => 0100600, 'data' => '0123456789'],
];
AdminMemoryFiles::$nodes = $nodes;
check(shorts_bundle($root, 'job_123', $now) === $valid, 'native filesystem complete bundle');
foreach (['/job_123/review.json', '/job_123/preview.mp4', '/job_123', ''] as $part) {
    AdminMemoryFiles::$nodes = $nodes;
    AdminMemoryFiles::$nodes[$root . $part]['mode'] = 0120700;
    clearstatcache();
    check(shorts_bundle($root, 'job_123', $now) === null, 'symlink rejected ' . $part);
}
foreach (['/job_123/review.json', '/job_123/preview.mp4'] as $part) {
    AdminMemoryFiles::$nodes = $nodes;
    unset(AdminMemoryFiles::$nodes[$root . $part]);
    clearstatcache();
    check(shorts_bundle($root, 'job_123', $now) === null, 'incomplete bundle ' . $part);
}
AdminMemoryFiles::$nodes = $nodes;
AdminMemoryFiles::$nodes[$root . '/job_123/preview.mp4']['data'] = '';
clearstatcache();
check(shorts_bundle($root, 'job_123', $now) === null, 'empty video rejected');
AdminMemoryFiles::$nodes = $nodes;
AdminMemoryFiles::$nodes[$root . '/job_123/review.json']['data'] = '{bad';
clearstatcache();
check(shorts_bundle($root, 'job_123', $now) === null, 'malformed JSON rejected');
AdminMemoryFiles::$nodes = $nodes;
clearstatcache();
check(shorts_bundle($root, '../job_123', $now) === null, 'filesystem traversal rejected');
check(shorts_bundle($root, 'job_123', $now + 604800) === $valid, 'filesystem old completion retained');
// Execute terminating authorization guards in separate CLI processes, without session_start.
function subprocess(string $code): array {
    $p = proc_open([PHP_BINARY], [['pipe', 'r'], ['pipe', 'w'], ['pipe', 'w']], $pipes);
    fwrite($pipes[0], $code); fclose($pipes[0]);
    $out = stream_get_contents($pipes[1]); fclose($pipes[1]);
    $err = stream_get_contents($pipes[2]); fclose($pipes[2]);
    return [proc_close($p), $out, $err];
}
foreach ([
    ["\$_SESSION=[]; admin_require();", 401],
    ["\$_SESSION=['csrf'=>'abc']; \$_POST=[]; admin_require_csrf();", 403],
    ["\$_SESSION=['csrf'=>'abc']; \$_POST=['csrf'=>[]]; admin_require_csrf();", 403],
    ["\$_SESSION=['csrf'=>'abc']; \$_POST=['csrf'=>'abc']; admin_require_csrf(); http_response_code(200);", 200],
] as [$body, $expected]) {
    $code = $sources['admin-auth.php'] . "\nregister_shutdown_function(function(){echo '|STATUS=' . http_response_code();});\n" . $body;
    [$exit, $out, $err] = subprocess($code);
    check($exit === 0 && $err === '' && str_contains($out, '|STATUS=' . $expected), 'HTTP authorization guard ' . $expected);
}
// Exercise the actual endpoint body with a read-only fixture filesystem and memory sessions.
// Dependency requires are replaced by the same artifact sources, never a production DB.
$endpoint = preg_replace('/^require __DIR__ .*;$/m', '', $sources['shorts-review.php']);
$library = str_replace(
    ["'/home/xn--9d0b27ilqohhkr7l/shorts-review'", "'/home/xn--9d0b27ilqohhkr7l/shorts-queue'"],
    ["'fixture://review'", "'fixture://queue'"], $sources['shorts-lib.php']);
$memorySession = <<<'PHP'
class TestMemorySession implements SessionHandlerInterface {
    public function open($path, $name): bool { return true; }
    public function close(): bool { return true; }
    public function read($id): string {
        if (!$GLOBALS['testLogin']) return '';
        return 'admin_uid|s:6:"notice";admin_role|s:4:"full";issued|i:' . time() . ';seen|i:' . time() . ';csrf|s:3:"abc";';
    }
    public function write($id, $data): bool { return true; }
    public function destroy($id): bool { return true; }
    public function gc($lifetime): int { return 0; }
}
session_set_save_handler(new TestMemorySession(), true);
register_shutdown_function(function(){echo '|STATUS=' . (http_response_code() ?: 200);});
$metadata = ['id'=>'job_123','title'=>'fixture','completedAt'=>gmdate('Y-m-d\TH:i:s\Z', time()-60),
    'expiresAt'=>gmdate('Y-m-d\TH:i:s\Z', time()-60+604800)];
if ($GLOBALS['testExpired']) {
    $metadata['completedAt'] = gmdate('Y-m-d\TH:i:s\Z', time()-604800);
    $metadata['expiresAt'] = gmdate('Y-m-d\TH:i:s\Z', time());
}
AdminMemoryFiles::$nodes = [
    'fixture://review'=>['mode'=>0040700],
    'fixture://review/job_123'=>['mode'=>0040700],
    'fixture://review/job_123/review.json'=>['mode'=>0100600,'data'=>json_encode($metadata)],
    'fixture://review/job_123/preview.mp4'=>['mode'=>0100600,'data'=>'0123456789'],
];
PHP;
$cases = [
    [false, false, 'GET', ['action'=>'list'], null, 401, null],
    [false, false, 'GET', ['action'=>'video','id'=>'job_123'], null, 401, null],
    [false, false, 'GET', ['action'=>'video','id'=>'job_123','download'=>'1'], 'bytes=0-1', 401, null],
    [true, false, 'GET', ['action'=>'list'], null, 200, '"id":"job_123"'],
    [true, true, 'GET', ['action'=>'list'], null, 200, '"id":"job_123"'],
    [true, true, 'GET', ['action'=>'video','id'=>'job_123'], null, 200, '0123456789|STATUS'],
    [true, true, 'GET', ['action'=>'video','id'=>'job_123','download'=>'1'], null, 200, '0123456789|STATUS'],
    [true, false, 'GET', ['action'=>'video','id'=>'../job_123'], null, 404, null],
    [true, false, 'GET', ['action'=>'video','id'=>'job_123'], null, 200, '0123456789|STATUS'],
    [true, false, 'GET', ['action'=>'video','id'=>'job_123'], 'bytes=2-5', 206, '2345|STATUS'],
    [true, false, 'GET', ['action'=>'video','id'=>'job_123','download'=>'1'], 'bytes=-3', 206, '789|STATUS'],
    [true, false, 'GET', ['action'=>'video','id'=>'job_123'], 'bytes=20-', 416, null],
    [true, false, 'GET', ['action'=>'video','id'=>'job_123'], 'bytes=0-1,3-4', 416, null],
    [true, false, 'HEAD', ['action'=>'video','id'=>'job_123'], null, 200, '|STATUS=200'],
    [true, false, 'POST', ['action'=>'video','id'=>'job_123'], null, 403, null],
];
foreach ($cases as [$login, $expired, $method, $get, $range, $status, $expected]) {
    $server = ['REQUEST_METHOD'=>$method];
    if ($range !== null) $server['HTTP_RANGE'] = $range;
    $code = $sources['admin-auth.php'] . substr($library, 5) . substr($sources['_memory_fs.php'], 5)
        . "\n" . '$testLogin=' . var_export($login, true) . ';$testExpired=' . var_export($expired, true) . ';'
        . '$_SERVER=' . var_export($server, true) . ';$_GET=' . var_export($get, true) . ';'
        . $memorySession . substr($endpoint, 5);
    [$exit, $out, $err] = subprocess($code);
    check($exit === 0 && $err === '' && str_contains($out, '|STATUS=' . $status)
        && ($expected === null || str_contains($out, $expected)), 'actual review endpoint ' . json_encode($get) . ' ' . $status . ' ' . $err);
}
// Automatic results are visible only to the existing automation role, outside the manual quota.
foreach (['automation','full','shorts'] as $role) {
    $session = str_replace('admin_role|s:4:"full";', 'admin_role|'.serialize($role), $memorySession);
    $fixtures = <<<'PHP'
$autoId = 'a070feed'.str_repeat('a',24);
foreach (array_merge([$autoId], range(1,20)) as $n) {
    $id = is_int($n) ? 'manual-'.$n : $n;
    $base = 'fixture://review/'.$id;
    $metadata['id'] = $id;
    $metadata['completedAt'] = gmdate('Y-m-d\TH:i:s\Z', time()-($id === $autoId ? 1 : 120));
    AdminMemoryFiles::$nodes[$base] = ['mode'=>0040700];
    AdminMemoryFiles::$nodes[$base.'/review.json'] = ['mode'=>0100600,'data'=>json_encode($metadata)];
    AdminMemoryFiles::$nodes[$base.'/preview.mp4'] = ['mode'=>0100600,'data'=>'0123456789'];
}
PHP;
    $code = $sources['admin-auth.php'] . substr($library,5) . substr($sources['_memory_fs.php'],5)
        . '$testLogin=true;$testExpired=false;$_SERVER=["REQUEST_METHOD"=>"GET"];$_GET=[];'
        . $session . $fixtures . substr($endpoint,5);
    [$exit,$out,$err] = subprocess($code);
    $items = json_decode(explode('|STATUS=', $out)[0],true)['items'] ?? [];
    check($exit===0 && $err==='' && count($items)===($role==='automation'?21:20)
        && ($items[0]['automated']??false)===($role==='automation')
        && str_contains($out, 'a070feed')===($role==='automation'), 'combined review list '.$role.' '.$err);
}
// Exercise all three public routes against one capability, without an admin session.
$publicEndpoint = preg_replace('/^require __DIR__ .*;$/m', '', $sources['shorts-public.php']);
$publicId = 'a070feed' . str_repeat('a', 24);
$publicKey = str_repeat('b', 48);
$publicDir = 'fixture://review/' . $publicId;
$publicNodes = [
    'fixture://review'=>['mode'=>0040700], $publicDir=>['mode'=>0040700],
    "$publicDir/review.json"=>['mode'=>0100600,'data'=>json_encode(['id'=>$publicId,'title'=>'private-title',
        'completedAt'=>'2025-01-01T00:00:00Z'])],
    "$publicDir/public-video.json"=>['mode'=>0100600,'data'=>json_encode(['token'=>$publicKey,'sha256'=>hash('sha256','0123456789')])],
    "$publicDir/preview.mp4"=>['mode'=>0100600,'data'=>'0123456789'],
];
foreach ([
    [[], 'GET', null, 200, null],
    [[], 'HEAD', null, 200, ''],
    [[], 'POST', null, 404, ''],
    [['stream'=>'1'], 'GET', 'bytes=2-5', 206, '2345'],
    [['stream'=>'1'], 'GET', 'bytes=20-', 416, ''],
    [['stream'=>'1'], 'HEAD', 'bytes=-3', 206, ''],
    [['download'=>'1'], 'GET', null, 200, '0123456789'],
    [['key'=>str_repeat('c',48)], 'GET', null, 404, ''],
    [['stream'=>'1','key'=>''], 'GET', null, 404, ''],
    [['download'=>'1','key'=>[]], 'GET', null, 404, ''],
    [[], 'GET', null, 404, '', 'tamper'],
    [['stream'=>'1'], 'GET', null, 404, '', 'deleted'],
    [['download'=>'1'], 'GET', null, 404, '', 'hardlink'],
] as $case) {
    [$params, $method, $range, $status, $body] = $case;
    $nodes = $publicNodes;
    if (($case[5] ?? '') === 'tamper') $nodes["$publicDir/preview.mp4"]['data'] = 'other';
    if (($case[5] ?? '') === 'deleted') $nodes['fixture://review/.deleted-' . $publicId] = ['mode'=>0100600];
    if (($case[5] ?? '') === 'hardlink') $nodes["$publicDir/preview.mp4"]['nlink'] = 2;
    $code = $library . substr($sources['_memory_fs.php'], 5)
        . 'AdminMemoryFiles::$nodes=' . var_export($nodes,true) . ';'
        . '$_SERVER=' . var_export(['REQUEST_METHOD'=>$method,'HTTP_RANGE'=>$range],true) . ';'
        . '$_GET=' . var_export($params + ['id'=>$publicId,'key'=>$publicKey],true) . ';'
        . 'register_shutdown_function(function(){echo "|STATUS=" . (http_response_code() ?: 200);});'
        . substr($publicEndpoint,5);
    [$exit, $out, $err] = subprocess($code);
    check($exit === 0 && $err === '' && str_ends_with($out, '|STATUS=' . $status)
        && ($body === null || $out === $body . '|STATUS=' . $status), 'public route ' . json_encode($case) . ' ' . $err);
    if ($body === null) {
        $query = '?id=' . $publicId . '&amp;key=' . $publicKey;
        check(str_contains($out, '<video controls playsinline preload="metadata" src="' . $query . '&amp;stream=1"')
            && str_contains($out, 'href="' . $query . '&amp;download=1" download')
            && !preg_match('/autoplay|private-title|<script/i', $out), 'private public player markup');
    }
}
$latestEndpoint = preg_replace('/^require __DIR__ .*;$/m', '', $sources['shorts-latest.php']);
$latestLibrary = substr($sources['shorts-latest-lib.php'], 5);
$latestLibrary = substr($latestLibrary, 0, strpos($latestLibrary, 'function shorts_fetch_latest_feed'));
foreach ([
    [false, 'GET', [], $latestFixture, 401],
    [true, 'POST', [], $latestFixture, 405],
    [true, 'GET', ['url'=>'http://127.0.0.1/'], $latestFixture, 400],
    [true, 'GET', [], $latestFixture, 200],
    [true, 'GET', [], null, 503],
    [true, 'GET', [], '<bad', 503],
] as [$login, $method, $get, $fixture, $status]) {
    foreach (['full', 'shorts'] as $role) {
        $session = $role === 'full' ? $memorySession : str_replace('admin_role|s:4:"full";', 'admin_role|s:6:"shorts";', $memorySession);
        $code = $sources['admin-auth.php'] . substr($sources['_memory_fs.php'], 5) . $latestLibrary
            . 'function shorts_fetch_latest_feed(): ?string { return ' . var_export($fixture, true) . '; }'
            . '$testLogin=' . var_export($login, true) . ';$testExpired=false;'
            . '$_SERVER=["REQUEST_METHOD"=>' . var_export($method, true) . '];$_GET=' . var_export($get, true) . ';'
            . $session . substr($latestEndpoint, 5);
        [$exit, $out, $err] = subprocess($code);
        check($exit === 0 && $err === '' && str_contains($out, '|STATUS=' . $status)
            && ($status !== 200 || str_contains($out, '12345678901')), 'latest endpoint ' . $role . ' ' . $status . ' ' . $err);
    }
}
$ajaxEndpoint = preg_replace('/^require __DIR__ .*;$/m', '', $sources['ajax.php']);
foreach ([
    [false, ['action'=>'insert'], [], 401],
    [false, ['action'=>'matchedData','password'=>"' OR 1=1 --"], [], 401],
    [false, ['action'=>'get_visitor_stats'], [], 401],
    [true, ['action'=>'insert'], [], 403],
    [true, ['action'=>'insert','csrf'=>'wrong'], [], 403],
    [true, ['action'=>'unknown','csrf'=>'abc'], [], 400],
    [false, ['action'=>'page_images_load'], [], 401],
    [false, ['action'=>'page_images_save'], [], 401],
    [true, ['action'=>'page_images_save','csrf'=>'wrong'], [], 403],
    [true, ['action'=>'insert','csrf'=>'abc'], [], 409],
    [true, ['action'=>'insert','csrf'=>'abc'], ['bad'=>['error'=>UPLOAD_ERR_INI_SIZE]], 422],
    [true, ['action'=>'insert','csrf'=>'abc','notice_content'=>[]], [], 422],
    [true, ['action'=>'insert','csrf'=>'abc','notice_content'=>'null'], [], 422],
    [true, ['action'=>'insert','csrf'=>'abc','notice_content'=>'{"popup_1":"invalid"}'], [], 422],
] as [$login, $post, $files, $status]) {
    $code = $sources['admin-auth.php'] . substr($sources['_memory_fs.php'], 5)
        . "\n" . '$testLogin=' . var_export($login, true) . ';$testExpired=false;'
        . '$_SERVER=["REQUEST_METHOD"=>"POST"];$_POST=' . var_export($post, true) . ';$_FILES=' . var_export($files, true) . ';'
        . $memorySession . substr($ajaxEndpoint, 5);
    [$exit, $out, $err] = subprocess($code);
    check($exit === 0 && $err === '' && str_contains($out, '|STATUS=' . $status), 'actual AJAX guard ' . $post['action'] . ' ' . $status . ' ' . $err);
}
foreach (['insert', 'matchedData', 'get_visitor_stats', 'page_images_load', 'page_images_save'] as $action) {
    $shortsSession = str_replace('admin_role|s:4:"full";', 'admin_role|s:6:"shorts";', $memorySession);
    $code = $sources['admin-auth.php'] . substr($sources['_memory_fs.php'], 5)
        . "\n" . '$testLogin=true;$testExpired=false;'
        . '$_SERVER=["REQUEST_METHOD"=>"POST"];$_POST=' . var_export(['action'=>$action, 'csrf'=>'abc'], true) . ';'
        . $shortsSession . substr($ajaxEndpoint, 5);
    [$exit, $out, $err] = subprocess($code);
    check($exit === 0 && $err === '' && str_contains($out, '|STATUS=403'), 'shorts role denied AJAX ' . $action);
}
eval(substr($sources['_page_images_native.php'], 5));
eval(substr($sources['_latest30_native.php'], 5));
eval(substr($sources['_wizard_native.php'], 5));
eval(substr($sources['_music_native.php'], 5));
eval(substr($sources['_youtube_native.php'], 5));
eval(substr($sources['_automation_native.php'], 5));
foreach ($sources as $name => $source) {
    if (!str_ends_with($name, '.php')) continue;
    $p = proc_open([PHP_BINARY, '-l'], [['pipe', 'r'], ['pipe', 'w'], ['pipe', 'w']], $pipes);
    fwrite($pipes[0], $source); fclose($pipes[0]);
    $out = stream_get_contents($pipes[1]); fclose($pipes[1]);
    $err = stream_get_contents($pipes[2]); fclose($pipes[2]);
    check(proc_close($p) === 0, 'PHP lint ' . $name . ': ' . $err . $out);
}
echo "PASS: $count PHP assertions (auth, CSRF, latest30 metadata, AI design/analysis limits/history, ranges, wizard drafts/selection/privacy, endingText, all artifact syntax)\n";
