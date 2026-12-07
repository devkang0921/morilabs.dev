<?php
const SHORTS_YOUTUBE_ROOT = '/home/xn--9d0b27ilqohhkr7l/youtube-oauth';
const SHORTS_YOUTUBE_SCOPES = 'https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube.readonly';
function shorts_youtube_read(string $name): ?array {
    $path = SHORTS_YOUTUBE_ROOT . '/' . $name;
    if (is_link($path) || !is_file($path) || filesize($path) > 65536) return null;
    $data = json_decode(file_get_contents($path), true);
    return is_array($data) ? $data : null;
}
function shorts_youtube_config(): array {
    $config = shorts_youtube_read('config.json') ?? [];
    foreach (['client_id','client_secret','redirect_uri','expected_channel_id'] as $key) {
        if (!is_string($config[$key] ?? null) || trim($config[$key]) === '') throw new RuntimeException('configuration');
    }
    $uri = parse_url($config['redirect_uri']);
    if (!$uri || ($uri['scheme'] ?? '') !== 'https' || empty($uri['host']) || isset($uri['user']) || isset($uri['pass'])
        || isset($uri['fragment']) || ($uri['path'] ?? '') !== '/DKEngine/shorts-youtube.php'
        || ($uri['query'] ?? '') !== 'action=callback'
        || !preg_match('/\AUC[A-Za-z0-9_-]{22}\z/D', $config['expected_channel_id'])) throw new RuntimeException('configuration');
    return $config;
}
function shorts_youtube_lock() {
    $root = SHORTS_YOUTUBE_ROOT;
    if (!is_dir($root) || is_link($root) || is_link($root . '/.lock')) throw new RuntimeException('storage');
    $lock = fopen($root . '/.lock', 'c+');
    if (!$lock || !flock($lock, LOCK_EX)) throw new RuntimeException('lock');
    chmod($root . '/.lock', 0600);
    return $lock;
}
// Caller holds .lock, also used by the uploader while refreshing its tokens.
function shorts_youtube_write(string $name, array $value): void {
    $path = SHORTS_YOUTUBE_ROOT . '/' . $name;
    if (is_link($path)) throw new RuntimeException('storage');
    $temp = SHORTS_YOUTUBE_ROOT . '/.tmp-' . bin2hex(random_bytes(16));
    $json = json_encode($value, JSON_UNESCAPED_UNICODE | JSON_THROW_ON_ERROR);
    $mask = umask(0077);
    $handle = null;
    try {
        $handle = fopen($temp, 'x+b');
        if (!$handle || !chmod($temp, 0600) || fwrite($handle, $json) !== strlen($json) || !fflush($handle))
            throw new RuntimeException('storage');
        if (function_exists('fsync') && !fsync($handle)) throw new RuntimeException('storage');
        fclose($handle); $handle = null;
        if (!rename($temp, $path)) throw new RuntimeException('storage');
    } finally {
        if (is_resource($handle)) fclose($handle);
        if (is_file($temp)) unlink($temp);
        umask($mask);
    }
}
function shorts_youtube_status(): array {
    try {
        $config = shorts_youtube_config();
        $tokens = shorts_youtube_read('tokens.json');
        $connected = is_string($tokens['refresh_token'] ?? null) && $tokens['refresh_token'] !== ''
            && ($tokens['channel_id'] ?? null) === $config['expected_channel_id'];
        return ['configured'=>true, 'connected'=>$connected,
            'channelId'=>$connected ? $tokens['channel_id'] : null,
            'channelTitle'=>$connected && is_string($tokens['channel_title'] ?? null) ? $tokens['channel_title'] : null];
    } catch (Throwable $error) { return ['configured'=>false, 'connected'=>false, 'channelId'=>null, 'channelTitle'=>null]; }
}
function shorts_youtube_http(string $operation, array $fields = [], string $token = ''): array {
    // Never accept a remote URL, redirect, or endpoint from config/user input.
    $urls = ['token'=>'https://oauth2.googleapis.com/token',
        'channels'=>'https://www.googleapis.com/youtube/v3/channels?part=id%2Csnippet&mine=true'];
    if (!isset($urls[$operation]) || !function_exists('curl_init')) throw new RuntimeException('transport');
    $curl = curl_init($urls[$operation]);
    $options = [CURLOPT_RETURNTRANSFER=>true, CURLOPT_FOLLOWLOCATION=>false,
        CURLOPT_CONNECTTIMEOUT=>10, CURLOPT_TIMEOUT=>30, CURLOPT_PROTOCOLS=>CURLPROTO_HTTPS];
    if ($operation === 'token') {
        $options[CURLOPT_POST] = true;
        $options[CURLOPT_POSTFIELDS] = http_build_query($fields, '', '&', PHP_QUERY_RFC3986);
        $options[CURLOPT_HTTPHEADER] = ['Content-Type: application/x-www-form-urlencoded'];
    } else $options[CURLOPT_HTTPHEADER] = ['Authorization: Bearer ' . $token];
    curl_setopt_array($curl, $options);
    $raw = curl_exec($curl); $status = curl_getinfo($curl, CURLINFO_HTTP_CODE); curl_close($curl);
    if (!is_string($raw) || strlen($raw) > 1048576 || $status !== 200) throw new RuntimeException('google');
    $result = json_decode($raw, true);
    if (!is_array($result)) throw new RuntimeException('google');
    return $result;
}
function shorts_youtube_verified_tokens(array $reply, array $channels, array $config): array {
    foreach (['refresh_token','access_token'] as $key) {
        if (!is_string($reply[$key] ?? null) || $reply[$key] === '' || strlen($reply[$key]) > 16384
            || preg_match('/[\r\n]/', $reply[$key])) throw new RuntimeException('token');
    }
    if (!is_numeric($reply['expires_in'] ?? null) || $reply['expires_in'] <= 0 || $reply['expires_in'] > 86400)
        throw new RuntimeException('expiry');
    $scopes = explode(' ', $reply['scope'] ?? '');
    foreach (explode(' ', SHORTS_YOUTUBE_SCOPES) as $scope) if (!in_array($scope, $scopes, true)) throw new RuntimeException('scope');
    $items = $channels['items'] ?? [];
    if (!is_array($items) || count($items) !== 1 || ($items[0]['id'] ?? null) !== $config['expected_channel_id'])
        throw new RuntimeException('channel');
    return ['refresh_token'=>$reply['refresh_token'], 'access_token'=>$reply['access_token'],
        'expires_at'=>time() + (int)$reply['expires_in'], 'channel_id'=>$items[0]['id'],
        'channel_title'=>is_string($items[0]['snippet']['title'] ?? null) ? $items[0]['snippet']['title'] : ''];
}
