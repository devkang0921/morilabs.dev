<?php
// Only fixed category keys and daily totals. No request bodies or identifiers on disk.
const INDEX_CLICKS = [
    'menus' => ['home'=>'홈', 'youtube'=>'예배영상', 'map'=>'오시는 곳', 'gallery'=>'갤러리',
        'thechurch'=>'더 교회는..', 'app'=>'앱 설치', 'yt'=>'유튜브', 'ig'=>'인스타그램', 'blog'=>'블로그'],
    'content' => ['modal-1'=>'미취학부','modal-2'=>'유초등부','modal-3'=>'중고등부','modal-4'=>'주일예배',
        'modal-5'=>'등대모임','modal-6'=>'2030모임','modal-7'=>'소식 및 설교노트','modal-8'=>'선교편지',
        'modal-9'=>'긍휼사역','modal-10'=>'생명의 삶','modal-11'=>'중보기도 시간표','modal-12'=>'2026 긍휼사역',
        'seminaCollapse'=>'신앙 세미나','lhm'=>'라이트하우스 교회 소개','rss'=>'블로그 글',
        'swiper-1'=>'주일설교 영상','swiper-2'=>'tHE shorts','swiper-3'=>'With - tHEchurch','swiper-4'=>'예배스케치']
];
function index_click_store(string $dir, string $key, string $date): bool {
    if (!isset(INDEX_CLICKS['menus'][$key]) && !isset(INDEX_CLICKS['content'][$key])) return false;
    $lock = fopen($dir.'/.lock','c');
    if (!$lock || !flock($lock, LOCK_EX)) return false;
    $path = $dir.'/'.$date.'.json';
    $counts = is_file($path) ? json_decode(file_get_contents($path),true,4,JSON_THROW_ON_ERROR) : [];
    $counts[$key] = ($counts[$key] ?? 0) + 1;
    return file_put_contents($path.'.tmp', json_encode($counts, JSON_THROW_ON_ERROR)) !== false
        && rename($path.'.tmp', $path);
}
function index_click_totals(string $dir, string $start, string $end): array {
    $totals = [];
    foreach (glob($dir.'/????-??-??.json') ?: [] as $path) {
        $day = basename($path, '.json');
        if ($day < $start || $day > $end) continue;
        $counts = json_decode(file_get_contents($path),true,4,JSON_THROW_ON_ERROR);
        foreach ($counts as $id=>$n) $totals[$id] = ($totals[$id] ?? 0) + $n;
    }
    $out = [];
    foreach (INDEX_CLICKS as $group=>$labels) {
        $out[$group] = [];
        foreach ($labels as $key=>$label) if (isset($totals[$key])) {
            $out[$group][] = ['label'=>$label, 'count'=>$totals[$key]];
        }
    }
    return $out;
}
function index_click_dir(): string { return dirname(__DIR__,3).'/index-clicks'; }
if (realpath($_SERVER['SCRIPT_FILENAME'] ?? '') !== __FILE__) return;
header('Cache-Control: no-store');
if ($_SERVER['REQUEST_METHOD'] !== 'POST') { http_response_code(405); exit; }
if (($_SERVER['HTTP_ORIGIN'] ?? '') !== 'https://xn--9d0b27ilqohhkr7l.org'
    || ($_SERVER['HTTP_X_INDEX_CLICK'] ?? '') !== '1') { http_response_code(403); exit; }
$key = $_POST['key'] ?? null;
if (!is_string($key) || count($_POST)!==1 || (!isset(INDEX_CLICKS['menus'][$key]) && !isset(INDEX_CLICKS['content'][$key]))) {
    http_response_code(400); exit;
}
$day = (new DateTimeImmutable('now',new DateTimeZone('Asia/Seoul')))->format('Y-m-d');
http_response_code(index_click_store(index_click_dir(),$key,$day) ? 204 : 503);
