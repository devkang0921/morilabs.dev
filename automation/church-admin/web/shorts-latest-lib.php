<?php
// Resolved read-only from the channel's canonical feed link, 2026-12-03.
const SHORTS_YOUTUBE_CHANNEL = 'UC7vxmV_X0FSKCuqj_N-soww';
const SHORTS_YOUTUBE_FEED = 'https://www.youtube.com/feeds/videos.xml?channel_id=' . SHORTS_YOUTUBE_CHANNEL;

function shorts_latest_video(string $xml, ?int $now = null): ?array {
    return shorts_recent_videos($xml, $now)[0] ?? null;
}

function shorts_recent_videos(string $xml, ?int $now = null): array {
    if (strlen($xml) > 524288 || stripos($xml, '<!DOCTYPE') !== false || stripos($xml, '<!ENTITY') !== false) return [];
    if (!function_exists('simplexml_load_string')) return [];
    $previous = libxml_use_internal_errors(true);
    $feed = simplexml_load_string($xml, 'SimpleXMLElement', LIBXML_NONET);
    libxml_clear_errors(); libxml_use_internal_errors($previous);
    if ($feed === false || $feed->getName() !== 'feed') return [];
    $atom = $feed->children('http://www.w3.org/2005/Atom');
    $videos = []; $now = $now ?? time();
    foreach ($atom->entry as $entry) {
        $yt = $entry->children('http://www.youtube.com/xml/schemas/2015');
        $id = (string)$yt->videoId;
        $title = trim((string)$entry->title);
        $published = (string)$entry->published;
        $timestamp = preg_match('/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:Z|[+-]\d{2}:\d{2})$/D', $published) ? strtotime($published) : false;
        if ((string)$yt->channelId !== SHORTS_YOUTUBE_CHANNEL || !preg_match('/^[A-Za-z0-9_-]{11}$/D', $id)
            || $title === '' || strlen($title) > 4096 || preg_match('/[\x00-\x1f\x7f]/', $title)
            || $timestamp === false || $timestamp > $now) continue;
        $videos[$id] = ['youtubeUrl'=>'https://www.youtube.com/watch?v=' . $id, 'title'=>$title, 'publishedAt'=>$published];
    }
    usort($videos, static fn($a, $b) => strtotime($b['publishedAt']) <=> strtotime($a['publishedAt']));
    return array_slice($videos, 0, 30);
}

function shorts_youtube_initial_json(string $html, string $name): ?array {
    if (strlen($html) > 5242880 || !in_array($name, ['ytInitialData','ytInitialPlayerResponse'], true)) return null;
    if (!preg_match('/(?:var\s+)?' . $name . '\s*=\s*(\{.*?\});/s', $html, $match)) return null;
    $value = json_decode($match[1], true, 128);
    return is_array($value) ? $value : null;
}
function shorts_upload_video_ids(string $html): array {
    $data = shorts_youtube_initial_json($html, 'ytInitialData');
    $tabs = $data['contents']['twoColumnBrowseResultsRenderer']['tabs'] ?? [];
    $ids = [];
    $walk = static function ($value, int $depth = 0) use (&$walk, &$ids): void {
        if (!is_array($value) || $depth > 40 || count($ids) >= 60) return;
        $row = $value['playlistVideoRenderer'] ?? $value['videoRenderer'] ?? $value['lockupViewModel'] ?? null;
        if (is_array($row)) {
            $id = $row['videoId'] ?? $row['contentId'] ?? null;
            if (is_string($id) && preg_match('/\A[A-Za-z0-9_-]{11}\z/D', $id)) $ids[$id] = $id;
            return;
        }
        foreach ($value as $child) $walk($child, $depth + 1);
    };
    // Never include recommendations/sidebar unrelated to the fixed uploads playlist.
    foreach ($tabs as $tab) {
        if (($tab['tabRenderer']['selected'] ?? false) === true) $walk($tab['tabRenderer']['content'] ?? []);
    }
    return array_values($ids);
}
function shorts_watch_video(string $html, string $id, ?int $now = null): ?array {
    $data = shorts_youtube_initial_json($html, 'ytInitialPlayerResponse');
    $detail = $data['videoDetails'] ?? [];
    $meta = $data['microformat']['playerMicroformatRenderer'] ?? [];
    // Datacenter IPs may receive a playback login gate while public watch metadata
    // remains available. Read only that page's primary title/date and verified owner.
    if (!$detail) {
        $page = shorts_youtube_initial_json($html, 'ytInitialData');
        $primary = []; $channel = null;
        foreach ($page['contents']['twoColumnWatchNextResults']['results']['results']['contents'] ?? [] as $item) {
            if (isset($item['videoPrimaryInfoRenderer'])) $primary = $item['videoPrimaryInfoRenderer'];
            $channel = $item['videoSecondaryInfoRenderer']['owner']['videoOwnerRenderer']['navigationEndpoint']['browseEndpoint']['browseId'] ?? $channel;
        }
        $date = $primary['dateText']['simpleText'] ?? '';
        $title = $primary['title']['simpleText'] ?? implode('', array_column($primary['title']['runs'] ?? [], 'text'));
        if (($page['currentVideoEndpoint']['watchEndpoint']['videoId'] ?? null) === $id
            && $channel === SHORTS_YOUTUBE_CHANNEL && is_string($date)
            && preg_match('/\A(\d{4})\.\s*(\d{1,2})\.\s*(\d{1,2})\.\z/D', $date, $parts)
            && checkdate((int)$parts[2], (int)$parts[3], (int)$parts[1])) {
            $detail = ['videoId'=>$id, 'channelId'=>$channel, 'title'=>$title];
            $meta = ['publishDate'=>sprintf('%04d-%02d-%02d', $parts[1], $parts[2], $parts[3])];
        }
    }
    $title = $detail['title'] ?? null;
    $published = $meta['publishDate'] ?? $meta['uploadDate'] ?? null;
    $timestamp = is_string($published) && preg_match('/\A\d{4}-\d{2}-\d{2}(?:T\d{2}:\d{2}:\d{2}(?:Z|[+-]\d{2}:\d{2}))?\z/D', $published) ? strtotime($published) : false;
    if (!preg_match('/\A[A-Za-z0-9_-]{11}\z/D', $id) || ($detail['videoId'] ?? null) !== $id
        || ($detail['channelId'] ?? null) !== SHORTS_YOUTUBE_CHANNEL || ($detail['isUpcoming'] ?? false)
        || ($detail['isLive'] ?? false) || ($detail['isLiveNow'] ?? false)
        || !is_string($title) || trim($title) === '' || strlen($title) > 4096 || preg_match('/[\x00-\x1f\x7f]/', $title)
        || $timestamp === false || $timestamp > ($now ?? time())) return null;
    return ['youtubeUrl'=>'https://www.youtube.com/watch?v=' . $id, 'title'=>trim($title),
        'publishedAt'=>strlen($published) === 10 ? $published . 'T00:00:00Z' : $published];
}
function shorts_merge_recent_videos(array ...$groups): array {
    $videos = [];
    foreach ($groups as $group) foreach ($group as $video) $videos[$video['youtubeUrl']] = $video;
    $videos = array_values($videos);
    usort($videos, static fn($a, $b) => (strtotime($b['publishedAt']) <=> strtotime($a['publishedAt'])) ?: strcmp($a['youtubeUrl'], $b['youtubeUrl']));
    return array_slice($videos, 0, 30);
}

function shorts_fetch_latest_feed(): ?string {
    if (!function_exists('curl_init')) return null;
    $body = ''; $curl = curl_init(SHORTS_YOUTUBE_FEED);
    curl_setopt_array($curl, [CURLOPT_FOLLOWLOCATION=>false, CURLOPT_CONNECTTIMEOUT=>3,
        CURLOPT_TIMEOUT=>8, CURLOPT_PROTOCOLS=>CURLPROTO_HTTPS, CURLOPT_SSL_VERIFYPEER=>true,
        CURLOPT_SSL_VERIFYHOST=>2, CURLOPT_USERAGENT=>'ChurchAdmin/1.0',
        CURLOPT_WRITEFUNCTION=>static function ($handle, string $chunk) use (&$body): int {
            if (strlen($body) + strlen($chunk) > 524288) return 0;
            $body .= $chunk; return strlen($chunk);
        }]);
    $ok = curl_exec($curl); $status = curl_getinfo($curl, CURLINFO_HTTP_CODE); curl_close($curl);
    return $ok !== false && $status === 200 ? $body : null;
}

// Fixed-source, bounded parallel public metadata fetch. No shell/yt-dlp/API credentials.
function shorts_fetch_youtube_pages(array $urls): array {
    if (!function_exists('curl_multi_init')) return [];
    $multi = curl_multi_init(); $pending = array_values(array_unique($urls));
    $active = []; $results = []; $deadline = microtime(true) + 10; $bytes = 0;
    $playlist = 'https://www.youtube.com/playlist?list=UU' . substr(SHORTS_YOUTUBE_CHANNEL, 2) . '&hl=ko';
    try {
        do {
            while (count($active) < 6 && $pending && microtime(true) < $deadline) {
                $url = array_shift($pending);
                if ($url !== $playlist && preg_match('~\Ahttps://www\.youtube\.com/watch\?v=[A-Za-z0-9_-]{11}&hl=ko\z~D', $url) !== 1) continue;
                $handle = curl_init($url); $key = spl_object_id($handle);
                $active[$key] = ['handle'=>$handle, 'url'=>$url, 'body'=>''];
                curl_setopt_array($handle, [CURLOPT_FOLLOWLOCATION=>false, CURLOPT_CONNECTTIMEOUT=>2,
                    CURLOPT_TIMEOUT=>5, CURLOPT_PROTOCOLS=>CURLPROTO_HTTPS, CURLOPT_SSL_VERIFYPEER=>true,
                    CURLOPT_SSL_VERIFYHOST=>2, CURLOPT_USERAGENT=>'Mozilla/5.0 ChurchAdmin/1.0',
                    CURLOPT_HTTPHEADER=>['Accept-Language: ko-KR,ko;q=0.9'],
                    CURLOPT_WRITEFUNCTION=>static function ($handle, string $chunk) use (&$active, $key): int {
                        if (strlen($active[$key]['body']) + strlen($chunk) > 5242880) return 0;
                        $active[$key]['body'] .= $chunk; return strlen($chunk);
                    }]);
                curl_multi_add_handle($multi, $handle);
            }
            do { $code = curl_multi_exec($multi, $running); } while ($code === CURLM_CALL_MULTI_PERFORM);
            while ($info = curl_multi_info_read($multi)) {
                $handle = $info['handle']; $key = spl_object_id($handle);
                if ($info['result'] === CURLE_OK && curl_getinfo($handle, CURLINFO_HTTP_CODE) === 200
                    && $bytes + strlen($active[$key]['body']) <= 33554432) {
                    $bytes += strlen($active[$key]['body']);
                    $results[$active[$key]['url']] = $active[$key]['body'];
                }
                curl_multi_remove_handle($multi, $handle); curl_close($handle); unset($active[$key]);
            }
            if ($active && curl_multi_select($multi, .2) === -1) usleep(10000);
        } while (($active || $pending) && microtime(true) < $deadline && $code === CURLM_OK);
    } finally {
        foreach ($active as $item) { curl_multi_remove_handle($multi, $item['handle']); curl_close($item['handle']); }
        curl_multi_close($multi);
    }
    return $results;
}
function shorts_fetch_channel_videos(): array {
    $xml = shorts_fetch_latest_feed();
    $feed = $xml === null ? [] : shorts_recent_videos($xml);
    $playlist = 'https://www.youtube.com/playlist?list=UU' . substr(SHORTS_YOUTUBE_CHANNEL, 2) . '&hl=ko';
    $pages = shorts_fetch_youtube_pages([$playlist]);
    $ids = shorts_upload_video_ids($pages[$playlist] ?? '');
    $known = array_column($feed, null, 'youtubeUrl'); $urls = [];
    foreach (array_slice($ids, 0, 30) as $id) {
        if (!isset($known['https://www.youtube.com/watch?v=' . $id])) $urls[$id] = 'https://www.youtube.com/watch?v=' . $id . '&hl=ko';
    }
    $pages = shorts_fetch_youtube_pages(array_values($urls)); $extra = [];
    foreach ($urls as $id => $url) {
        $video = shorts_watch_video($pages[$url] ?? '', $id);
        if ($video) $extra[] = $video;
    }
    // A blocked upstream yields only genuine verified entries, never invented fillers.
    return shorts_merge_recent_videos($feed, $extra);
}
