<?php
// Page image documents are authoritative; legacy slots are compatibility projections only.
function page_images_json($raw): array {
    if ($raw === null || $raw === '') return [];
    if (!is_string($raw)) throw new RuntimeException('잘못된 저장 데이터입니다.');
    $value = json_decode($raw, true);
    if (!is_array($value) || json_last_error() !== JSON_ERROR_NONE) {
        throw new RuntimeException('저장 데이터가 손상되었습니다. 관리자에게 문의해 주세요.');
    }
    return $value;
}
function page_images_document(array $row): array {
    $content = page_images_json($row['content'] ?? null);
    $notice = page_images_json($row['notice_content'] ?? null);
    if (array_key_exists('page_images', $content)) {
        $doc = $content['page_images'];
        if (!is_array($doc) || ($doc['version'] ?? null) !== 1 || !is_array($doc['pages'] ?? null)) {
            throw new RuntimeException('지원하지 않는 이미지 데이터 버전입니다.');
        }
        $ids = [];
        foreach (['news', 'prayer', 'mercy', 'popup'] as $page) {
            if (!isset($doc['pages'][$page]) || !is_array($doc['pages'][$page])
                || array_values($doc['pages'][$page]) !== $doc['pages'][$page]) {
                throw new RuntimeException('이미지 목록이 손상되었습니다.');
            }
            foreach ($doc['pages'][$page] as $item) {
                if (!is_array($item) || !is_string($item['id'] ?? null)
                    || !preg_match('/^[a-zA-Z0-9_-]{1,80}$/D', $item['id'])
                    || isset($ids[$item['id']]) || !is_string($item['image_url'] ?? null)) {
                    throw new RuntimeException('이미지 항목이 손상되었습니다.');
                }
                $ids[$item['id']] = true;
            }
        }
    } else {
        $doc = ['version' => 1, 'pages' => ['news' => [], 'prayer' => [], 'mercy' => [], 'popup' => []]];
        foreach (['news' => [1, 10], 'prayer' => [11, 13], 'mercy' => [14, 29]] as $page => $range) {
            for ($i = $range[0]; $i <= $range[1]; $i++) {
                $url = $content['img' . $i] ?? '';
                if ($url !== '' && $url !== null) {
                    if (!is_string($url)) throw new RuntimeException('기존 이미지 경로가 잘못되었습니다.');
                    $doc['pages'][$page][] = ['id' => 'legacy-' . $page . '-' . $i, 'image_url' => $url];
                }
            }
        }
        foreach ($notice as $key => $item) {
            if (!preg_match('/^popup_[0-9]+$/D', (string)$key)) continue;
            if (!is_array($item)) throw new RuntimeException('기존 팝업 데이터가 잘못되었습니다.');
            if (($item['image_url'] ?? '') === '' && ($item['use'] ?? 'N') === 'N'
                && empty($item['start_date']) && empty($item['end_date'])) continue;
            $doc['pages']['popup'][] = array_merge($item, ['id' => 'legacy-popup-' . substr($key, 6),
                'image_url' => $item['image_url'] ?? '', 'use' => $item['use'] ?? 'N',
                'start_date' => $item['start_date'] ?? '', 'end_date' => $item['end_date'] ?? '']);
        }
    }
    // Include ALL stored fields: another editor changing any field causes a conflict.
    $doc['revision'] = hash('sha256', json_encode([$row['content'] ?? null, $row['notice'] ?? null, $row['notice_content'] ?? null]));
    return $doc;
}
function page_images_date($value): bool {
    if ($value === '') return true;
    if (!is_string($value) || !preg_match('/^([0-9]{4})-([0-9]{2})-([0-9]{2})$/D', $value, $m)) return false;
    return checkdate((int)$m[2], (int)$m[3], (int)$m[1]);
}
function page_images_merge(array $row, array $request, array $uploads): array {
    $old = page_images_document($row);
    if (($request['version'] ?? null) !== 1 || ($request['revision'] ?? null) !== $old['revision']) {
        throw new RuntimeException('다른 변경사항이 있습니다. 새로고침 후 다시 저장해 주세요.', 409);
    }
    if (!is_array($request['pages'] ?? null) || !is_array($request['deleted'] ?? null)
        || !in_array($request['notice'] ?? null, ['Y', 'N'], true)) throw new RuntimeException('저장 요청이 불완전합니다.');
    $doc = $old;
    $usedUploads = [];
    foreach (['news', 'prayer', 'mercy', 'popup'] as $page) {
        $items = $request['pages'][$page] ?? null;
        $deleted = $request['deleted'][$page] ?? null;
        if (!is_array($items) || array_values($items) !== $items || !is_array($deleted)
            || count($items) > max(500, count($old['pages'][$page]))) throw new RuntimeException('이미지 목록을 확인해 주세요 (페이지당 최대 500개).');
        $existing = [];
        foreach ($old['pages'][$page] as $item) {
            if (!is_array($item) || !is_string($item['id'] ?? null) || isset($existing[$item['id']])) {
                throw new RuntimeException('기존 이미지 ID가 손상되었습니다.');
            }
            $existing[$item['id']] = $item;
        }
        $seen = [];
        $next = [];
        foreach ($items as $input) {
            $id = is_array($input) ? ($input['id'] ?? null) : null;
            if (!is_string($id) || !preg_match('/^[a-zA-Z0-9_-]{1,80}$/D', $id) || isset($seen[$id])) throw new RuntimeException('이미지 ID가 잘못되었습니다.');
            $seen[$id] = true;
            $item = $existing[$id] ?? ['id' => $id, 'image_url' => ''];
            $fileKey = 'image_' . $id;
            if (($input['upload'] ?? false) !== isset($uploads[$fileKey]) || isset($usedUploads[$fileKey])) {
                throw new RuntimeException('업로드 파일이 누락되었거나 중복되었습니다. 다시 선택해 주세요.');
            }
            if (isset($uploads[$fileKey])) {
                $item['image_url'] = $uploads[$fileKey];
                $usedUploads[$fileKey] = true;
            } elseif (!isset($existing[$id])) throw new RuntimeException('새 이미지 파일이 누락되었습니다.');
            // Never accept a URL, path, or unknown metadata from the client.
            if ($page === 'popup') {
                if (!in_array($input['use'] ?? null, ['Y', 'N'], true)
                    || !page_images_date($input['start_date'] ?? null) || !page_images_date($input['end_date'] ?? null)
                    || ($input['start_date'] !== '' && $input['end_date'] !== '' && $input['start_date'] > $input['end_date'])) {
                    throw new RuntimeException('팝업 노출 기간을 확인해 주세요.');
                }
                foreach (['use', 'start_date', 'end_date'] as $key) $item[$key] = $input[$key];
            }
            $next[] = $item;
        }
        foreach ($deleted as $id) {
            if (!is_string($id) || !isset($existing[$id]) || isset($seen[$id])) throw new RuntimeException('삭제 목록이 잘못되었습니다.');
            $seen[$id] = true;
        }
        if (array_diff_key($existing, $seen)) throw new RuntimeException('기존 이미지가 요청에서 누락되었습니다. 다시 불러와 주세요.');
        $doc['pages'][$page] = $next;
    }
    if (array_diff_key($uploads, $usedUploads)) throw new RuntimeException('이미지에 연결되지 않은 업로드입니다.');
    $content = page_images_json($row['content'] ?? null);
    $notice = page_images_json($row['notice_content'] ?? null);
    unset($doc['revision']);
    $content['page_images'] = $doc;
    foreach (['news' => [1, 10], 'prayer' => [11, 13], 'mercy' => [14, 29]] as $page => $range) {
        for ($i = $range[0]; $i <= $range[1]; $i++) $content['img' . $i] = $doc['pages'][$page][$i - $range[0]]['image_url'] ?? '';
    }
    // Clear all legacy popup projections, retaining unrelated keys and metadata.
    $slotKeys = array_fill_keys(['popup_1', 'popup_2', 'popup_3', 'popup_4', 'popup_5'], true);
    foreach ($notice as $key => $value) {
        if (preg_match('/^popup_[0-9]+$/D', (string)$key)) $slotKeys[$key] = true;
    }
    foreach ($slotKeys as $key => $_) {
        $index = (int)substr($key, 6) - 1;
        $notice[$key] = array_merge(is_array($notice[$key] ?? null) ? $notice[$key] : [],
            $doc['pages']['popup'][$index] ?? ['image_url' => '', 'use' => 'N', 'start_date' => '', 'end_date' => '']);
    }
    return ['content' => json_encode($content, JSON_UNESCAPED_UNICODE | JSON_THROW_ON_ERROR),
        'notice' => $request['notice'], 'notice_content' => json_encode($notice, JSON_UNESCAPED_UNICODE | JSON_THROW_ON_ERROR)];
}
function page_images_endpoint($db): void {
    try {
        $rows = $db->select('SELECT content, notice, notice_content FROM data WHERE uid = :uid', ['uid' => $_SESSION['admin_uid']]);
        if (count($rows) !== 1) admin_fail(404, '관리자 데이터를 찾을 수 없습니다.');
        $row = $rows[0];
        if ($_POST['action'] === 'page_images_load') {
            header('Content-Type: application/json; charset=utf-8');
            echo json_encode(['document' => page_images_document($row), 'notice' => $row['notice'],
                'max_uploads' => (int)ini_get('max_file_uploads')]);
            return;
        }
        $raw = $_POST['document'] ?? null;
        if (!is_string($raw) || strlen($raw) > 2097152) throw new RuntimeException('저장 요청이 없거나 너무 큽니다.');
        $request = page_images_json($raw);
        $uploads = [];
        $validated = [];
        foreach ($_FILES as $key => $file) {
            if (!preg_match('/^image_[a-zA-Z0-9_-]{1,80}$/D', $key) || !is_array($file)
                || ($file['error'] ?? null) !== UPLOAD_ERR_OK || !is_string($file['tmp_name'] ?? null)
                || !is_uploaded_file($file['tmp_name']) || filesize($file['tmp_name']) > 10 * 1024 * 1024) {
                throw new RuntimeException('업로드 실패: 이미지당 10MB 이하 파일을 다시 선택해 주세요.');
            }
            $extension = admin_upload_extension($file);
            $size = getimagesize($file['tmp_name']);
            if ($size[0] * $size[1] > 40000000) throw new RuntimeException('이미지는 4천만 화소 이하여야 합니다.');
            $uploads[$key] = '/assets/images/upload/page_' . bin2hex(random_bytes(16)) . '.' . $extension;
            $validated[$key] = $file;
        }
        $next = page_images_merge($row, $request, $uploads);
        $dir = dirname(__DIR__) . '/assets/images/upload';
        if (!is_dir($dir) || is_link($dir)) throw new RuntimeException('이미지 저장소를 확인해 주세요.');
        foreach ($validated as $key => $file) {
            $target = $dir . '/' . basename($uploads[$key]);
            if (!move_uploaded_file($file['tmp_name'], $target)) throw new RuntimeException('파일을 저장하지 못했습니다.');
            chmod($target, 0644);
        }
        // Atomic compare-and-swap protects against stale tabs AND concurrent requests.
        $stmt = $db->prepare('UPDATE data SET content = :content, notice = :notice, notice_content = :notice_content WHERE uid = :uid AND content <=> :old_content AND notice <=> :old_notice AND notice_content <=> :old_notice_content');
        $params = $next + ['uid' => $_SESSION['admin_uid'], 'old_content' => $row['content'],
            'old_notice' => $row['notice'], 'old_notice_content' => $row['notice_content']];
        if (!$stmt->execute($params)) throw new RuntimeException('저장하지 못했습니다.');
        if ($stmt->rowCount() !== 1 && $next !== $row) throw new RuntimeException('다른 변경사항이 있습니다. 새로고침해 주세요.', 409);
        header('Content-Type: application/json; charset=utf-8');
        echo json_encode(['document' => page_images_document($next), 'notice' => $next['notice']]);
    } catch (Throwable $error) {
        admin_fail($error->getCode() === 409 ? 409 : 422, $error instanceof RuntimeException ? $error->getMessage() : '이미지 데이터를 저장하지 못했습니다.');
    }
}
