<?php
// Install outside the document root with the adjacent, root-owned PHP libraries.
if (PHP_SAPI !== 'cli') { http_response_code(404); exit; }
ini_set('display_errors', '0');
ini_set('log_errors', '1');
header_remove();
function review_bridge_output(array $value, int $exitCode = 0): void {
    echo json_encode($value, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES) . "\n";
    exit($exitCode);
}
try {
    if (__DIR__ !== '/usr/local/lib/sermon-shorts-review' || realpath(__DIR__) !== __DIR__
        || fileowner(__DIR__) !== 0 || (fileperms(__DIR__) & 0022)
        || !function_exists('posix_geteuid') || posix_geteuid() === 0 || fileowner(__FILE__) !== 0 || is_link(__FILE__) || (fileperms(__FILE__) & 0022))
        throw new RuntimeException('bridge_identity');
    foreach (['shorts-lib.php','shorts-queue-lib.php','shorts-projects-lib.php','shorts-preparation-lib.php','shorts-settings-lib.php','shorts-telegram-lib.php'] as $file) {
        $path = __DIR__ . '/' . $file;
        if (is_link($path) || !is_file($path) || fileowner($path) !== 0 || (fileperms($path) & 0022))
            throw new RuntimeException('bridge_installation');
        require_once $path;
    }
    $root = SHORTS_QUEUE_ROOT;
    if (!is_dir($root) || is_link($root) || fileowner($root) !== posix_geteuid()) throw new RuntimeException('site_identity');
    $command = $argc === 2 ? $argv[1] : '';
    $input = [];
    if ($command !== 'scan') {
        $raw = stream_get_contents(STDIN, 4097);
        if (strlen($raw) > 4096) throw new RuntimeException('input_limit');
        $input = json_decode($raw, true, 8, JSON_THROW_ON_ERROR);
        if (!is_array($input)) throw new RuntimeException('input_shape');
        $allowed = in_array($command, ['telegram-approve','telegram-reject','telegram-music-list','telegram-music-change'], true)
            ? ['projectId','id','preparationId','reviewHash']
            : ($command === 'reserve' ? ['projectId','id','preparationId','candidateId']
                : ($command === 'fail' ? ['projectId','id','preparationId','error'] : ['projectId','id','preparationId']));
        if ($command === 'telegram-music-change') $allowed = array_merge($allowed, ['musicId','requestId','expiresAt','excludeMusicId']);
        if (array_diff(array_keys($input), $allowed)) throw new RuntimeException('input_fields');
    }
    $settings = shorts_json($root . '/capabilities.json', 1048576) ?? [];
    $receipt = in_array($command, ['telegram-snapshot','telegram-approve','telegram-reject','telegram-music-list','telegram-music-change'], true)
        ? shorts_telegram_bridge($root, $command, $input)
        : shorts_review_bridge($root, $command, $input, ($settings['aiConfigured'] ?? false) === true);
    review_bridge_output($receipt);
} catch (Throwable $error) {
    // Never echo local paths, captions, settings, owner IDs, exception text or credentials.
    review_bridge_output(['error'=>($error instanceof ShortsReviewException && $error->getCode() === 409)
        ? 'conflict' : 'bridge_rejected'], 1);
}
