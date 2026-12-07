<?php
// CLI-only capability: no web endpoint accepts Telegram approval or a caller selection.
function shorts_telegram_canonical(array $value): string {
    $sort = function ($item) use (&$sort) {
        if (!is_array($item)) return $item;
        if (!array_is_list($item)) ksort($item, SORT_STRING);
        foreach ($item as $key => $child) $item[$key] = $sort($child);
        return $item;
    };
    return json_encode($sort($value), JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES | JSON_THROW_ON_ERROR);
}
function shorts_telegram_hash(array $snapshot): string {
    unset($snapshot['reviewHash']);
    return hash('sha256', shorts_telegram_canonical($snapshot));
}
function shorts_telegram_receipt(string $state, array $input, ?array $snapshot = null): array {
    return ['state'=>$state, 'projectId'=>$input['projectId'], 'id'=>$input['id'],
        'title'=>mb_substr_safe($snapshot['selection']['design']['title'] ?? '', 100),
        'preparationId'=>$input['preparationId'], 'reviewHash'=>$snapshot['reviewHash'] ?? ($input['reviewHash'] ?? '')];
}
function shorts_telegram_ready(array $draft, array $input): bool {
    $prep = shorts_review_preparation($draft);
    return $prep && $prep['state'] === 'ready' && $prep['preparationId'] === $input['preparationId']
        && $prep['id'] === $input['id'] && ($draft['id'] ?? null) === $input['id']
        && ($prep['projectRevision'] ?? null) === ($draft['projectRevision'] ?? null)
        && is_string($prep['contextHash'] ?? null)
        && hash_equals($prep['contextHash'], shorts_review_context($draft));
}
function shorts_telegram_snapshot_valid(?array $snapshot, array $input): bool {
    if (!$snapshot || count($snapshot) !== 6 || ($snapshot['version'] ?? null) !== 1
        || ($snapshot['projectId'] ?? null) !== $input['projectId'] || ($snapshot['id'] ?? null) !== $input['id']
        || ($snapshot['preparationId'] ?? null) !== $input['preparationId']
        || !is_array($snapshot['selection'] ?? null) || !is_string($snapshot['reviewHash'] ?? null)
        || !preg_match('/\A[a-f0-9]{64}\z/D', $snapshot['reviewHash'])) return false;
    return hash_equals($snapshot['reviewHash'], shorts_telegram_hash($snapshot));
}
// Called only while holding the library lock. Exclusion is future-only: never
// unlink media or alter immutable snapshots, grants, or final selections.
function shorts_telegram_exclude_music(string $root, ?string $id): void {
    if ($id === null) return;
    $excluded = shorts_music_exclusions($root);
    if ($excluded === null) throw new ShortsReviewException('음악 제외 목록을 확인할 수 없습니다.', 503);
    if (in_array($id, $excluded, true)) return;
    $excluded[] = $id;
    sort($excluded, SORT_STRING);
    shorts_atomic($root . '/music-maintenance/excluded.json', ['version'=>1, 'excluded'=>$excluded]);
}
function shorts_telegram_bridge(string $root, string $command, array $input): array {
    if (!in_array($command, ['telegram-snapshot','telegram-approve','telegram-reject','telegram-music-list','telegram-music-change'], true))
        throw new ShortsReviewException('지원하지 않는 작업입니다.', 400);
    $mutation = $command !== 'telegram-snapshot';
    $fields = $mutation ? ['projectId','id','preparationId','reviewHash'] : ['projectId','id','preparationId'];
    if ($command === 'telegram-music-change') $fields = array_merge($fields, ['musicId','requestId','expiresAt','excludeMusicId']);
    if ($command === 'telegram-music-change' && array_key_exists('excludeMusicId', $input)) {
        $exclude = $input['excludeMusicId'];
        if (!is_string($exclude) || strlen($exclude) > 100
            || !shorts_music_id($exclude)
            || $exclude === ($input['musicId'] ?? null) || ($input['musicId'] ?? null) === 'none')
            throw new ShortsReviewException('제외할 음악과 다른 교체 음악을 확인해 주세요.', 400);
    }
    if ($command === 'telegram-music-change' && (!shorts_queue_id($input['requestId'] ?? null)
        || !is_string($input['musicId'] ?? null) || !preg_match('/\A[A-Za-z0-9][A-Za-z0-9_-]{0,99}\z/D', $input['musicId'])
        || !is_int($input['expiresAt'] ?? null) || $input['expiresAt'] <= 0))
        throw new ShortsReviewException('잘못된 음악 변경 요청입니다.', 400);
    if (array_diff(array_keys($input), $fields)) throw new ShortsReviewException('잘못된 입력입니다.', 400);
    foreach (['projectId','id','preparationId'] as $key) {
        if (!shorts_queue_id($input[$key] ?? null)) throw new ShortsReviewException('잘못된 입력입니다.', 400);
    }
    if ($mutation && (!is_string($input['reviewHash'] ?? null) || !preg_match('/\A[a-f0-9]{64}\z/D', $input['reviewHash'])))
        throw new ShortsReviewException('잘못된 검토 해시입니다.', 400);
    $owner = shorts_workspace_owner();
    $base = $root . '/.drafts/' . $owner;
    $library = $root . '/music-maintenance';
    if (is_link($root) || !is_dir($root) || is_link($root . '/.drafts') || is_link($base) || !is_dir($base)
        || is_link($library) || !is_dir($library) || is_link($library . '/.lock') || is_link($base . '/.lock'))
        throw new RuntimeException('telegram guards');
    // Same order as music deletion: library first, then shared church account.
    $libraryLock = fopen($library . '/.lock', 'c+');
    if (!$libraryLock) throw new RuntimeException('telegram library lock');
    $accountLock = null;
    try {
        if (!flock($libraryLock, LOCK_EX)) throw new RuntimeException('telegram library lock');
        $accountLock = fopen($base . '/.lock', 'c+');
        if (!$accountLock || !flock($accountLock, LOCK_EX)) throw new RuntimeException('telegram account lock');
        $draft = shorts_project_read($base, $input['projectId']);
        $dir = shorts_project_path($base, $input['projectId']);
        $job = shorts_job($root, $input['id'], $owner);
        if (!$draft || !$dir || !$job || ($draft['id'] ?? null) !== $input['id']
            || ($job['projectId'] ?? null) !== $input['projectId'])
            throw new ShortsReviewException('프로젝트가 없습니다.', 404);
        $path = $root . '/' . $input['id'];
        $reviews = $path . '/telegram-review';
        $reviewDir = $reviews . '/' . $input['preparationId'];
        if (is_link($reviews) || is_link($reviewDir)) throw new RuntimeException('telegram path');
        $snapshotPath = $reviewDir . '/snapshot.json';
        $snapshot = shorts_json($snapshotPath);
        $validSnapshot = shorts_telegram_snapshot_valid($snapshot, $input);
        $stale = function () use ($input, $snapshot, $validSnapshot, $command) {
            $receipt = shorts_telegram_receipt('stale', $input, $validSnapshot ? $snapshot : null);
            if ($command === 'telegram-music-list') $receipt += ['tracks'=>[], 'musicId'=>'none'];
            if ($command === 'telegram-music-change') $receipt['replacement'] = null;
            return $receipt;
        };
        // Write-ahead intent makes a music change recoverable without a second replacement.
        $changePath = $reviewDir . '/music-change.json';
        $change = shorts_json($changePath);
        if ($change !== null || file_exists($changePath) || is_link($changePath)) {
            if ($command !== 'telegram-music-change' || !$change) return $stale();
            if (($change['requestHash'] ?? '') !== hash('sha256', shorts_telegram_canonical($input)))
                return $stale();
            if (($change['state'] ?? '') === 'completed') return $change['receipt'];
            if (($change['state'] ?? '') !== 'pending' || !is_array($change['draft'] ?? null)) return $stale();
            if (isset($draft['deleteRequestedAt'])) return $stale();
            foreach ([$dir . '/delete.json', $path . '/delete-request.json', $path . '/cancel.json',
                $path . '/cancel-request.json', $path . '/selection.json'] as $marker) {
                if (file_exists($marker) || is_link($marker)) return $stale();
            }
            $live = shorts_job_state($path, $job);
            if ($live['status'] !== 'awaiting_selection' || !hash_equals(
                $change['draft']['reviewPreparation']['candidatesHash'],
                shorts_review_candidates_hash($live['candidates']))) return $stale();
            if ($input['musicId'] !== 'none' && shorts_music_asset($input['musicId']) === null) return $stale();
            if (($change['excludeMusicId'] ?? null) !== ($input['excludeMusicId'] ?? null)) return $stale();
            if (isset($input['excludeMusicId']) && (!$validSnapshot
                || $snapshot['selection']['musicId'] !== $input['excludeMusicId']
                || shorts_music_exclusions($root) === null)) return $stale();
            $currentHash = hash('sha256', shorts_telegram_canonical($draft));
            if ($currentHash === $change['beforeHash']) {
                shorts_atomic($dir . '/draft.json', $change['draft']);
            } elseif ($currentHash !== hash('sha256', shorts_telegram_canonical($change['draft']))) return $stale();
            shorts_telegram_exclude_music($root, $change['excludeMusicId'] ?? null);
            shorts_atomic($path . '/telegram-review-request.json', $change['marker']);
            $change['state'] = 'completed';
            shorts_atomic($changePath, $change);
            return $change['receipt'];
        }
        if (isset($draft['deleteRequestedAt'])) return $stale();
        foreach ([$dir . '/delete.json', $path . '/delete-request.json', $path . '/cancel.json', $path . '/cancel-request.json'] as $marker) {
            if (file_exists($marker) || is_link($marker)) return $stale();
        }
        if (!shorts_telegram_ready($draft, $input)) return $stale();
        $music = shorts_review_music($root);
        $state = shorts_job_state($path, $job);
        if (in_array($state['status'], ['canceled','cancelled','failed','deleted','deleting'], true)) return $stale();
        $selection = shorts_final_saved_selection($draft, $state, $music);
        if (!$selection) return $stale();
        $prep = shorts_review_preparation($draft);
        if (!is_string($prep['candidatesHash'] ?? null)
            || !hash_equals($prep['candidatesHash'], shorts_review_candidates_hash($state['candidates']))) return $stale();
        $core = ['version'=>1, 'projectId'=>$input['projectId'], 'id'=>$input['id'],
            'preparationId'=>$input['preparationId'], 'selection'=>$selection];
        $current = $core + ['reviewHash'=>shorts_telegram_hash($core)];
        if ($snapshot !== null || file_exists($snapshotPath) || is_link($snapshotPath)) {
            if (!$validSnapshot || !hash_equals($snapshot['reviewHash'], $current['reviewHash'])) return $stale();
        } elseif ($mutation) return $stale();
        if ($mutation && !hash_equals($snapshot['reviewHash'], $input['reviewHash'])) return $stale();
        $existing = shorts_json($path . '/selection.json');
        $hasSelection = file_exists($path . '/selection.json') || is_link($path . '/selection.json');
        if ($hasSelection && (!$existing || !$snapshot
            || shorts_telegram_canonical($existing) !== shorts_telegram_canonical($snapshot['selection']))) return $stale();
        $decisionPath = $reviewDir . '/decision.json';
        $decision = shorts_json($decisionPath);
        if ($decision !== null || file_exists($decisionPath) || is_link($decisionPath)) {
            if (in_array($command, ['telegram-music-list','telegram-music-change'], true)) return $stale();
            if (!$decision || !$snapshot || ($decision['reviewHash'] ?? null) !== $snapshot['reviewHash']
                || !in_array($decision['state'] ?? null, ['approved','rejected'], true)) return $stale();
            if ($decision['state'] === 'approved' && !$hasSelection) return $stale();
            if ($decision['state'] === 'rejected' && $hasSelection) return $stale();
            return shorts_telegram_receipt($decision['state'], $input, $snapshot);
        }
        if (!$hasSelection && $state['status'] !== 'awaiting_selection') return $stale();
        if (in_array($command, ['telegram-music-list','telegram-music-change'], true)) {
            if ($hasSelection || $decision) return $stale();
            $tracks = [];
            foreach (shorts_music_automatic_catalog($root, $music) as $track) {
                if ($track['id'] === 'none' || shorts_music_asset($track['id']) === null) continue;
                $label = trim(preg_replace('/[\x00-\x1f\x7f]/u', ' ', $track['label']));
                if ($label !== '') $tracks[] = ['id'=>$track['id'], 'label'=>mb_substr_safe($label,120)];
                if (count($tracks) >= 500) break;
            }
            if ($command === 'telegram-music-list')
                return shorts_telegram_receipt('snapshot-ready', $input, $snapshot)
                    + ['tracks'=>$tracks, 'musicId'=>$selection['musicId']];
            if ($input['expiresAt'] <= time() || ($input['musicId'] !== 'none'
                && !in_array($input['musicId'], array_column($tracks,'id'), true))) return $stale();
            if (isset($input['excludeMusicId']) && ($input['excludeMusicId'] !== $snapshot['selection']['musicId']
                || !in_array($input['excludeMusicId'], array_column($music, 'id'), true))) return $stale();
            if (isset($input['excludeMusicId']) && shorts_music_exclusions($root) === null) return $stale();
            $beforeHash = hash('sha256', shorts_telegram_canonical($draft));
            $draft['selection']['musicId'] = $input['musicId'];
            $draft['selection']['musicStartSeconds'] = 0;
            unset($draft['selection']['bodyPreviewRevision']);
            $draft['reviewPreparation'] = array_merge($prep, [
                'preparationId'=>bin2hex(random_bytes(16)), 'state'=>'ready', 'manualReview'=>true,
                'projectRevision'=>$draft['projectRevision'] + 1,
                'requestRevision'=>$draft['projectRevision'], 'error'=>'']);
            $draft['reviewPreparation']['contextHash'] = shorts_review_context($draft);
            $draft['projectRevision']++;
            $draft['updatedAt'] = gmdate('Y-m-d\TH:i:s\Z');
            $replacement = shorts_review_receipt($draft);
            $receipt = shorts_telegram_receipt('music-changed', $input, $snapshot) + ['replacement'=>$replacement];
            $marker = ['projectId'=>$input['projectId'], 'id'=>$input['id'],
                'preparationId'=>$replacement['preparationId']];
            $change = ['state'=>'pending', 'requestHash'=>hash('sha256', shorts_telegram_canonical($input)),
                'beforeHash'=>$beforeHash, 'draft'=>$draft, 'marker'=>$marker, 'receipt'=>$receipt];
            if (isset($input['excludeMusicId'])) $change['excludeMusicId'] = $input['excludeMusicId'];
            shorts_atomic($changePath, $change);
            shorts_atomic($dir . '/draft.json', $draft);
            shorts_telegram_exclude_music($root, $input['excludeMusicId'] ?? null);
            shorts_atomic($path . '/telegram-review-request.json', $marker);
            $change['state'] = 'completed';
            shorts_atomic($changePath, $change);
            return $receipt;
        }
        if ($command === 'telegram-snapshot') {
            if (!$snapshot) {
                if ($hasSelection) return $stale();
                foreach ([$reviews, $reviewDir] as $privateDir) {
                    if (!is_dir($privateDir) && !mkdir($privateDir, 0700)) throw new RuntimeException('telegram private directory');
                    chmod($privateDir, 0700);
                }
                shorts_atomic($snapshotPath, $current);
                $snapshot = $current;
            }
            return shorts_telegram_receipt('snapshot-ready', $input, $snapshot);
        }
        if ($command === 'telegram-reject') {
            if ($hasSelection) return $stale();
            shorts_atomic($decisionPath, ['state'=>'rejected', 'reviewHash'=>$snapshot['reviewHash']]);
            return shorts_telegram_receipt('rejected', $input, $snapshot);
        }
        // Only this branch publishes the immutable, already-reviewed selection. No AI or preview allocation.
        if (!$hasSelection) shorts_atomic($path . '/selection.json', $snapshot['selection']);
        if (($draft['step'] ?? null) !== 4 || ($draft['selection'] ?? null) !== $snapshot['selection']) {
            $draft['selection'] = $snapshot['selection'];
            $draft['step'] = 4;
            $draft['reviewPreparation']['projectRevision'] = $draft['projectRevision'] + 1;
            $draft['reviewPreparation']['contextHash'] = shorts_review_context($draft);
            shorts_project_save($dir, $draft);
        }
        shorts_atomic($decisionPath, ['state'=>'approved', 'reviewHash'=>$snapshot['reviewHash']]);
        return shorts_telegram_receipt('approved', $input, $snapshot);
    } finally {
        if (is_resource($accountLock)) { flock($accountLock, LOCK_UN); fclose($accountLock); }
        flock($libraryLock, LOCK_UN); fclose($libraryLock);
    }
}
