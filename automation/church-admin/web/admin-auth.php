<?php
// No credentials are serialized to HTML or kept in the session.
function admin_start(): void {
    ini_set('session.use_strict_mode', '1');
    ini_set('session.use_only_cookies', '1');
    session_name('__Host-church_admin');
    session_set_cookie_params(['lifetime' => 0, 'path' => '/', 'secure' => true,
        'httponly' => true, 'samesite' => 'Strict']);
    session_start();
    header('Cache-Control: private, no-store, max-age=0');
    header('X-Content-Type-Options: nosniff');
    header('X-Frame-Options: DENY');
    header('Referrer-Policy: same-origin');
    if (!isset($_SESSION['csrf'])) $_SESSION['csrf'] = bin2hex(random_bytes(32));
}
function admin_logged_in(?int $now = null): bool {
    $now = $now ?? time();
    return isset($_SESSION['admin_uid'], $_SESSION['issued'], $_SESSION['seen'])
        && is_string($_SESSION['admin_uid']) && $_SESSION['admin_uid'] !== ''
        && $now >= $_SESSION['issued'] && $now - $_SESSION['issued'] < 28800
        && $now >= $_SESSION['seen'] && $now - $_SESSION['seen'] < 1800;
}
function admin_csrf_valid($token): bool {
    return is_string($token) && isset($_SESSION['csrf'])
        && hash_equals($_SESSION['csrf'], $token);
}
function admin_fail(int $status, string $message): void {
    http_response_code($status);
    header('Content-Type: application/json; charset=utf-8');
    echo json_encode(['error' => $message], JSON_UNESCAPED_UNICODE);
    exit;
}
function admin_require(): void {
    if (!admin_logged_in()) admin_fail(401, '관리자 로그인이 필요합니다.');
    $_SESSION['seen'] = time();
}
function admin_has_full_role(): bool {
    return in_array($_SESSION['admin_role'] ?? '', ['full', 'automation'], true);
}
function admin_has_automation_role(): bool {
    return ($_SESSION['admin_role'] ?? '') === 'automation';
}
function admin_require_automation(): void {
    admin_require();
    if (!admin_has_automation_role()) admin_fail(403, '자동화 전용 관리자 권한이 필요합니다.');
}
function admin_automation_password($password): bool {
    return is_string($password) && strlen($password) <= 1024
        && password_verify($password, '$2y$12$sbiYbsqIr6w38CTlGI3BpukBWMYGEj..JWBS5kve.OFUsNSe/DSnO');
}
function admin_full_uid(array $rows): ?string {
    // Map the new login to the SAME legacy DB row, never an invented admin UID.
    $matches = [];
    foreach ($rows as $row) {
        if (is_string($row['sub_title'] ?? null) && strlen($row['sub_title']) <= 1024
            && password_verify($row['sub_title'], '$2y$12$dGs.02u0difdLscbDct.meQ47Xksfqfz2l5J4kCgo02b0algdR6UK')
            && is_string($row['uid'] ?? null) && $row['uid'] !== '') $matches[] = $row['uid'];
    }
    return count($matches) === 1 ? $matches[0] : null;
}
function admin_require_full(): void {
    admin_require();
    if (!admin_has_full_role()) {
        admin_fail(403, '쇼츠 전용 계정은 이 기능에 접근할 수 없습니다.');
    }
}
function admin_shorts_password($password): bool {
    return is_string($password) && strlen($password) <= 1024
        && password_verify($password, '$2y$12$ApuXh55jLQp4SxpJpR0oq.ToF8c.2mxrDJ4JIAk94B29d853kUPdO');
}
function admin_require_csrf(): void {
    if (!admin_csrf_valid($_SERVER['HTTP_X_CSRF_TOKEN'] ?? $_POST['csrf'] ?? null)) {
        admin_fail(403, '요청을 확인할 수 없습니다. 다시 로그인해 주세요.');
    }
}
function admin_match_password(array $rows, $password): ?string {
    if (!is_string($password) || $password === '' || strlen($password) > 1024) return null;
    foreach ($rows as $row) {
        if (is_string($row['sub_title'] ?? null) && $row['sub_title'] !== ''
            && hash_equals($row['sub_title'], $password)
            && is_string($row['uid'] ?? null) && $row['uid'] !== '') return $row['uid'];
    }
    return null;
}
// Count attempts before verification, under a lock; deleting cookies cannot reset this limit.
function admin_login_allowed(): bool {
    $dir = '/home/xn--9d0b27ilqohhkr7l/admin-auth';
    if (!is_dir($dir) || is_link($dir)) admin_fail(503, '인증 저장소를 확인해 주세요.');
    $key = hash('sha256', $_SERVER['REMOTE_ADDR'] ?? 'unknown');
    $file = fopen($dir . '/' . $key . '.json', 'c+');
    if (!$file || !flock($file, LOCK_EX)) admin_fail(503, '인증을 잠시 사용할 수 없습니다.');
    chmod($dir . '/' . $key . '.json', 0600);
    $state = json_decode(stream_get_contents($file), true);
    $now = time();
    if (!is_array($state) || ($state['until'] ?? 0) <= $now) $state = ['until' => $now + 900, 'count' => 0];
    $allowed = $state['count'] < 10;
    $state['count']++;
    rewind($file);
    ftruncate($file, 0);
    fwrite($file, json_encode($state));
    fflush($file);
    flock($file, LOCK_UN);
    fclose($file);
    return $allowed;
}
function admin_page_gate($db): void {
    admin_start();
    $error = '';
    if (($_SERVER['REQUEST_METHOD'] ?? 'GET') === 'POST') {
        admin_require_csrf();
        if (($_POST['admin_action'] ?? '') === 'logout') {
            $_SESSION = [];
            session_destroy();
            setcookie(session_name(), '', ['expires' => 1, 'path' => '/', 'secure' => true,
                'httponly' => true, 'samesite' => 'Strict']);
            header('Location: /admin', true, 303);
            exit;
        }
        if (($_POST['admin_action'] ?? '') !== 'login') admin_fail(400, '잘못된 요청입니다.');
        if (!admin_login_allowed()) {
            http_response_code(429);
            header('Retry-After: 900');
            $error = '로그인 시도가 많습니다. 15분 후 다시 시도해 주세요.';
        } else {
            $password = $_POST['password'] ?? null;
            $shortsOnly = admin_shorts_password($password);
            $fullPassword = is_string($password) && strlen($password) <= 1024
                && password_verify($password, '$2y$12$dGs.02u0difdLscbDct.meQ47Xksfqfz2l5J4kCgo02b0algdR6UK');
            $automation = admin_automation_password($password);
            $rows = ($fullPassword || $automation) ? $db->select('SELECT uid, sub_title FROM data') : [];
            $uid = $shortsOnly ? 'shorts-editor' : ($automation ? admin_full_uid($rows)
                : ($fullPassword ? admin_match_password($rows, $password) : null));
            if ($uid !== null) {
                session_regenerate_id(true);
                $_SESSION = ['admin_uid' => $uid, 'admin_role' => $shortsOnly ? 'shorts' : ($automation ? 'automation' : 'full'),
                    'issued' => time(), 'seen' => time(),
                    'csrf' => bin2hex(random_bytes(32))];
                header('Location: /admin', true, 303);
                exit;
            }
            http_response_code(401);
            $error = '비밀번호가 일치하지 않습니다.';
        }
    }
    if (admin_logged_in()) {
        $_SESSION['seen'] = time();
        if (($_SESSION['admin_role'] ?? '') === 'shorts') {
            require __DIR__ . '/shorts-only.php';
            exit;
        }
        if (admin_has_full_role()) return;
        // Sessions issued before roles existed must authenticate again.
        unset($_SESSION['admin_uid']);
    }
    require __DIR__ . '/admin-login.php';
    exit;
}
function admin_upload_extension(array $file): string {
    $mime = (new finfo(FILEINFO_MIME_TYPE))->file($file['tmp_name']);
    $types = ['image/jpeg' => 'jpg', 'image/png' => 'png', 'image/gif' => 'gif',
        'image/webp' => 'webp', 'image/avif' => 'avif'];
    if (!isset($types[$mime]) || !@getimagesize($file['tmp_name'])) admin_fail(422, '지원하지 않는 이미지 파일입니다.');
    return $types[$mime];
}
