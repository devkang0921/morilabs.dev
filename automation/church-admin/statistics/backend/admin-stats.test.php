<?php
// { cat admin-stats.php; tail -n +2 admin-stats.test.php; } | php
if (!function_exists('admin_visitor_stats')) {
    require __DIR__ . '/admin-stats.php';
}
function check_stats($condition, $message)
{
    if (!$condition) {
        throw new RuntimeException($message);
    }
}
class StatsStub
{
    public $queries = [];
    public $empty = false;

    public function select($sql)
    {
        $this->queries[] = $sql;
        if (strpos($sql, 'MIN(created_at)') !== false) {
            return [['as_of' => '2024-03-31 12:34:56', 'first_log' => $this->empty ? null : '2021-01-01',
                     'visitors' => $this->empty ? '0' : '20', 'views' => $this->empty ? '0' : '99']];
        }
        if ($this->empty) return [];
        if (strpos($sql, 'GROUP BY label') !== false) {
            check_stats(strpos($sql, 'AND is_bot = 0') !== false, 'human breakdown');
            if (strpos($sql, 'request_url') !== false) {
                $labels = ['/news?email=secret', '/news#secret', '/192.0.2.1', '/user/a@b.com'];
            } elseif (strpos($sql, 'referer_domain') !== false) {
                $labels = ['https://WWW.Example.com/path', 'example.com', null, '192.0.2.1'];
            } else {
                $labels = ['Desktop'];
            }
            return array_map(static function ($label) {
                return ['label' => $label, 'hits' => '2'];
            }, $labels);
        }
        $bucket = strpos($sql, 'IF(created_at') !== false ? 'current' :
            (strpos($sql, "'%Y-%m'") !== false ? '2024-03' : '2024-03-31');
        return [['bucket' => $bucket, 'visitors' => '2', 'views' => '5', 'bots' => '1']];
    }
}
foreach ([['bad', '7', 7, '2024-03-25', '2024-03-18'], ['30', '30', 30, '2024-03-02', '2024-02-01'],
          ['12m', '12m', 12, '2023-04-01', '2022-04-01']] as [$input, $period, $size, $start, $prior]) {
    $db = new StatsStub();
    $s = admin_visitor_stats($db, $input);
    check_stats($s['period'] === $period && count($s['trend']) === $size, 'period');
    check_stats(strpos($db->queries[2], $prior) !== false && strpos($db->queries[2], $start) !== false, 'bounds');
    check_stats($s['trend'][0]['date'] === substr($start, 0, $size === 12 ? 7 : 10), 'first bucket');
    check_stats($s['trend'][0]['views'] === 0 && $s['trend'][$size - 1]['bots'] === 1, 'zero fill');
    check_stats($s['today'] === ['visitors' => 2, 'views' => 5] && $s['yesterday']['views'] === 0, 'days');
    check_stats($s['current']['views'] === 5 && $s['previous']['bots'] === 0, 'windows');
    check_stats($s['pages'][0] === ['label' => '/news', 'count' => 4], 'paths');
    check_stats($s['sources'][0] === ['label' => 'example.com', 'count' => 4], 'domains');
    check_stats(!preg_match('/secret|192\.0\.2\.1|a@b/', json_encode($s)), 'privacy');
}
$db = new StatsStub();
$db->empty = true;
$s = admin_visitor_stats($db);
check_stats($s['startDate'] === null && $s['allTime']['views'] === 0 && $s['pages'] === [], 'empty');
echo "admin-stats OK\n";
$dir = sys_get_temp_dir().'/click-test-'.bin2hex(random_bytes(10));
mkdir($dir,0700);
try {
    check_stats(!index_click_store($dir,'unlisted','2026-12-11'), 'unknown rejected');
    foreach (['modal-7','modal-7','gallery'] as $key) check_stats(index_click_store($dir,$key,'2026-12-11'),'write');
    check_stats(index_click_store($dir,'gallery','2026-11-01'),'prior');
    $totals=index_click_totals($dir,'2026-12-01','2026-12-11');
    check_stats($totals['menus']===[['label'=>'갤러리','count'=>1]], 'date range');
    check_stats($totals['content']===[['label'=>'소식 및 설교노트','count'=>2]], 'content ranking');
    echo "PASS click aggregation\n";
} finally {
    foreach (glob($dir.'/*.json') as $file) unlink($file);
    unlink($dir.'/.lock'); rmdir($dir);
}
