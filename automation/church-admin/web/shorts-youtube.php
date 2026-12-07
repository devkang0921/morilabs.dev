<?php
require __DIR__ . '/admin-auth.php';
require __DIR__ . '/shorts-youtube-lib.php';
header('Cache-Control: private, no-store, max-age=0');
header('Referrer-Policy: no-referrer');
header('X-Content-Type-Options: nosniff');
header('X-Frame-Options: DENY');
header('Content-Type: application/json; charset=utf-8');
$method = $_SERVER['REQUEST_METHOD'] ?? '';
$action = $method === 'POST' ? ($_POST['action'] ?? '') : ($_GET['action'] ?? 'status');
$cookie = '__Host-church_youtube_oauth';
$cookieOptions = ['path'=>'/', 'secure'=>true, 'httponly'=>true, 'samesite'=>'Lax'];
// Only the short-lived, one-time capability issued by a full-admin CSRF POST can
// authorize this cross-site callback. The global Strict session is never relaxed.
if ($method === 'GET' && $action === 'callback') {
    try {
        $state = $_GET['state'] ?? null; $binding = $_COOKIE[$cookie] ?? null;
        if (!is_string($state) || !preg_match('/\A[a-f0-9]{64}\z/D', $state)
            || !is_string($binding) || !preg_match('/\A[a-f0-9]{64}\z/D', $binding)) throw new RuntimeException('state');
        $lock = shorts_youtube_lock();
        $name = 'state-' . hash('sha256', $state) . '.json';
        $grant = shorts_youtube_read($name);
        if (!$grant || !is_int($grant['expires_at'] ?? null) || $grant['expires_at'] < time()
            || !hash_equals($grant['binding'] ?? '', hash('sha256', $binding))) throw new RuntimeException('state');
        if (!unlink(SHORTS_YOUTUBE_ROOT . '/' . $name)) throw new RuntimeException('state');
        setcookie($cookie, '', ['expires'=>1] + $cookieOptions);
        $config = shorts_youtube_config();
        if (!hash_equals($grant['config_hash'] ?? '', hash('sha256', json_encode($config)))) throw new RuntimeException('configuration');
        $code = $_GET['code'] ?? null;
        if (isset($_GET['error']) || !is_string($code) || $code === '' || strlen($code) > 8192) throw new RuntimeException('denied');
        $reply = shorts_youtube_http('token', ['client_id'=>$config['client_id'], 'client_secret'=>$config['client_secret'],
            'redirect_uri'=>$config['redirect_uri'], 'grant_type'=>'authorization_code', 'code'=>$code, 'code_verifier'=>$grant['verifier']]);
        $access = $reply['access_token'] ?? null;
        if (!is_string($access) || $access === '' || preg_match('/[\r\n]/', $access)) throw new RuntimeException('token');
        $channels = shorts_youtube_http('channels', [], $access);
        shorts_youtube_write('tokens.json', shorts_youtube_verified_tokens($reply, $channels, $config));
        flock($lock, LOCK_UN); fclose($lock);
        header('Location: /admin?youtubeOAuth=connected', true, 303); exit;
    } catch (Throwable $error) {
        // Never echo Google payloads, authorization codes, tokens, or config.
        admin_fail(400, '유튜브 연결을 완료하지 못했습니다. 관리자 화면에서 다시 연결해 주세요. 채널과 권한 설정도 확인해 주세요.');
    }
}
admin_start();
admin_require_full();
try {
    if ($method === 'GET' && $action === 'status') {
        echo json_encode(shorts_youtube_status(), JSON_UNESCAPED_UNICODE); exit;
    }
    if ($method !== 'POST') admin_fail(405, '지원하지 않는 요청입니다.');
    admin_require_csrf();
    if (!in_array($action, ['connect','disconnect'], true)) admin_fail(400, '지원하지 않는 요청입니다.');
    umask(0077);
    $lock = shorts_youtube_lock();
    // Remove expired grants. Disconnect invalidates all in-flight connections too.
    foreach (glob(SHORTS_YOUTUBE_ROOT . '/state-*.json') ?: [] as $path) {
        $name = basename($path);
        if (!preg_match('/\Astate-[a-f0-9]{64}\.json\z/D', $name) || is_link($path)) continue;
        $grant = shorts_youtube_read($name);
        if ($action === 'disconnect' || !$grant || ($grant['expires_at'] ?? 0) < time()) {
            if (!unlink($path)) throw new RuntimeException('storage');
        }
    }
    if ($action === 'disconnect') {
        $path = SHORTS_YOUTUBE_ROOT . '/tokens.json';
        if (is_link($path) || (is_file($path) && !unlink($path))) throw new RuntimeException('storage');
        flock($lock, LOCK_UN); fclose($lock);
        echo '{"connected":false}'; exit;
    }
    $config = shorts_youtube_config();
    $state = bin2hex(random_bytes(32)); $binding = bin2hex(random_bytes(32));
    $verifier = rtrim(strtr(base64_encode(random_bytes(48)), '+/', '-_'), '=');
    $challenge = rtrim(strtr(base64_encode(hash('sha256', $verifier, true)), '+/', '-_'), '=');
    shorts_youtube_write('state-' . hash('sha256', $state) . '.json', [
        'expires_at'=>time() + 600, 'binding'=>hash('sha256', $binding), 'verifier'=>$verifier,
        'config_hash'=>hash('sha256', json_encode($config))]);
    setcookie($cookie, $binding, ['expires'=>time() + 600] + $cookieOptions);
    flock($lock, LOCK_UN); fclose($lock);
    $query = http_build_query(['client_id'=>$config['client_id'], 'redirect_uri'=>$config['redirect_uri'],
        'response_type'=>'code', 'scope'=>SHORTS_YOUTUBE_SCOPES, 'state'=>$state,
        'access_type'=>'offline', 'prompt'=>'consent', 'code_challenge'=>$challenge, 'code_challenge_method'=>'S256'], '', '&', PHP_QUERY_RFC3986);
    echo json_encode(['authorizationUrl'=>'https://accounts.google.com/o/oauth2/v2/auth?' . $query]);
} catch (Throwable $error) {
    admin_fail(503, '유튜브 연결 설정 또는 저장소를 확인해 주세요. 관리자에게 문의해 주세요.');
}
