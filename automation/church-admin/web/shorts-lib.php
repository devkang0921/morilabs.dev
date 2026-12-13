<?php
const SHORTS_ROOT = '/home/xn--9d0b27ilqohhkr7l/shorts-review';
function shorts_is_automation_output($id): bool {
    return is_string($id) && preg_match('/\A(?:auto-[a-f0-9]{24}-(?:source|analysis)|a070feed[a-f0-9]{24})\z/D', $id) === 1;
}
function shorts_id($id): bool {
    return is_string($id) && preg_match('/\A[A-Za-z0-9][A-Za-z0-9_-]{0,127}\z/D', $id) === 1;
}
function shorts_timestamp($value): ?int {
    if (!is_string($value) || !preg_match('/\A\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|\+00:00)\z/', $value)) return null;
    try {
        $date = new DateTimeImmutable($value);
        $errors = DateTimeImmutable::getLastErrors();
        if ($errors && ($errors['warning_count'] || $errors['error_count'])) return null;
        return $date->getTimestamp();
    } catch (Exception $e) { return null; }
}
function shorts_metadata($data, string $id, int $now): ?array {
    if (!is_array($data) || ($data['id'] ?? null) !== $id || !shorts_id($id)
        || !is_string($data['title'] ?? null) || strlen($data['title']) > 2000) return null;
    $completed = shorts_timestamp($data['completedAt'] ?? null);
    if ($completed === null || $completed > $now) return null;
    // Worker retention is latest 20, never an elapsed-time expiry. Legacy expiry is ignored.
    if (isset($data['expiresAt']) && shorts_timestamp($data['expiresAt']) === null) return null;
    $item = ['id' => $id, 'title' => $data['title'], 'completedAt' => $data['completedAt'], 'expiresAt' => null];
    if (isset($data['musicAttribution'])) {
        if (!is_string($data['musicAttribution']) || strlen($data['musicAttribution']) > 5000 || !preg_match('//u', $data['musicAttribution'])) return null;
        $item['musicAttribution'] = $data['musicAttribution'];
    }
    return $item;
}
function shorts_review_json(string $path): array {
    if (is_link($path) || !is_file($path) || @filesize($path) > 2097152) return [];
    $value = json_decode(@file_get_contents($path) ?: 'null', true);
    return is_array($value) ? $value : [];
}
function shorts_review_queue_root(): string {
    return defined('SHORTS_QUEUE_ROOT') ? SHORTS_QUEUE_ROOT : '/home/xn--9d0b27ilqohhkr7l/shorts-queue';
}
function shorts_review_job(string $root, string $id, ?string $queue = null): ?string {
    $dir = $root . '/' . $id;
    if (!shorts_id($id) || is_link($root) || is_link($dir)) return null;
    $review = shorts_review_json($dir . '/review.json');
    $manifest = shorts_review_json($dir . '/manifest.json');
    foreach ([$review['sourceJobId'] ?? null, $manifest['parentId'] ?? null] as $source) {
        if (is_string($source) && preg_match('/\A[a-f0-9]{32}\z/D', $source)) return $source;
    }
    $queue = $queue ?? shorts_review_queue_root();
    if (is_link($queue)) return null;
    foreach (@scandir($queue) ?: [] as $jobId) {
        if (!preg_match('/\A[a-f0-9]{32}\z/D', $jobId) || is_link($queue . '/' . $jobId)) continue;
        $status = shorts_review_json($queue . '/' . $jobId . '/status.json');
        foreach (is_array($status['results'] ?? null) ? $status['results'] : [] as $result) {
            if (is_array($result) && ($result['id'] ?? null) === $id) return $jobId;
        }
    }
    return null;
}
function shorts_delete_review(string $root, string $id): void {
    if (!shorts_id($id) || is_link($root) || !is_dir($root) || is_link($root . '/' . $id)) throw new RuntimeException('review path');
    $marker = $root . '/.deleted-' . $id;
    $stat = @lstat($marker);
    if ($stat !== false) {
        if (($stat['mode'] & 0170000) !== 0100000 || $stat['nlink'] !== 1
            || ($stat['mode'] & 0777) !== 0600 || file_get_contents($marker) !== "deleted\n") throw new RuntimeException('review tombstone');
    } else {
        $temp = $root . '/.delete-tmp-' . bin2hex(random_bytes(8));
        $file = @fopen($temp, 'x+b');
        if (!$file) throw new RuntimeException('review tombstone create');
        try {
            if (@fwrite($file, "deleted\n") !== 8 || !@fflush($file) || !@chmod($temp, 0600)) throw new RuntimeException('review tombstone write');
            if (!@link($temp, $marker)) throw new RuntimeException('review tombstone publish');
        } finally { fclose($file); @unlink($temp); }
    }
    foreach (['preview.mp4', 'final.mp4'] as $name) {
        $path = $root . '/' . $id . '/' . $name;
        $stat = @lstat($path);
        if ($stat === false) continue;
        if (($stat['mode'] & 0170000) !== 0100000 || $stat['nlink'] !== 1) throw new RuntimeException('review video path');
        if (!@unlink($path)) throw new RuntimeException('review video delete');
    }
}
function shorts_bundle(string $root, $id, ?int $now = null): ?array {
    if (!shorts_id($id) || is_link($root) || !is_dir($root)) return null;
    if (@lstat($root . '/.deleted-' . $id) !== false) return null;
    $dir = $root . '/' . $id;
    if (is_link($dir) || !is_dir($dir)) return null;
    foreach (['review.json', 'preview.mp4'] as $name) {
        if (is_link($dir . '/' . $name) || !is_file($dir . '/' . $name)) return null;
    }
    if (filesize($dir . '/review.json') > 16384 || filesize($dir . '/preview.mp4') <= 0) return null;
    $raw = @file_get_contents($dir . '/review.json');
    if ($raw === false) return null;
    $item = shorts_metadata(json_decode($raw, true), $id, $now ?? time());
    if ($item === null) return null;
    $jobId = shorts_review_job($root, $id);
    if ($jobId !== null) {
        $queue = shorts_review_queue_root();
        $marker = is_link($queue) || is_link($queue . '/' . $jobId) ? []
            : shorts_review_json($queue . '/' . $jobId . '/delete-request.json');
        if (($marker['id'] ?? null) === $jobId && ($marker['deleteOutputs'] ?? false) === true) {
            // A late worker publish must never reappear, even before asynchronous cleanup.
            try { shorts_delete_review($root, $id); } catch (Throwable $error) { /* Still deny media. */ }
            return null;
        }
        $item['sourceJobId'] = $jobId;
    }
    return $item;
}
// null means no Range; false means malformed or unsatisfiable (including multipart).
function shorts_range($header, int $size) {
    if ($header === null) return null;
    if (!is_string($header) || $size < 1 || !preg_match('/\Abytes=(\d*)-(\d*)\z/', $header, $m)
        || ($m[1] === '' && $m[2] === '')) return false;
    if ($m[1] === '') {
        $suffix = (int)$m[2];
        return $suffix > 0 ? [max(0, $size - $suffix), $size - 1] : false;
    }
    $start = (int)$m[1];
    $end = $m[2] === '' ? $size - 1 : min((int)$m[2], $size - 1);
    return $start < $size && $start <= $end ? [$start, $end] : false;
}
