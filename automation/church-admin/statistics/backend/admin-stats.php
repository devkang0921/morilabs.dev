<?php
function admin_visitor_stats($db, $period = '7')
{
    if (!in_array($period, ['7', '30', '12m'], true)) {
        $period = '7';
    }
    $monthly = $period === '12m';
    $size = $monthly ? 12 : (int) $period;
    $format = $monthly ? 'Y-m' : 'Y-m-d';
    $sqlFormat = $monthly ? '%Y-%m' : '%Y-%m-%d';
    $unit = $monthly ? 'month' : 'day';

    // Anchor every range to one database clock reading, even across midnight.
    $human = 'COUNT(DISTINCT CASE WHEN is_bot = 0 THEN ip_address END) AS visitors,
              COUNT(CASE WHEN is_bot = 0 THEN 1 END) AS views';
    $metrics = $human . ', COUNT(CASE WHEN is_bot = 1 THEN 1 END) AS bots';
    $total = $db->select("SELECT NOW() AS as_of, DATE(MIN(created_at)) AS first_log, $human
                          FROM visitor_logs WHERE created_at <= NOW() ")[0];
    $asOf = $total['as_of'];
    // UTC here is only for DST-free arithmetic on database calendar dates.
    $today = new DateTimeImmutable(substr($asOf, 0, 10), new DateTimeZone('UTC'));
    $yesterday = $today->modify('-1 day')->format('Y-m-d');
    $last = $monthly ? $today->modify('first day of this month') : $today;
    $first = $last->modify('-' . ($size - 1) . " $unit");
    $start = $first->format('Y-m-d');
    $prior = $first->modify("-$size $unit")->format('Y-m-d');
    $range = "created_at >= '$start' AND created_at <= '$asOf'";

    $counts = static function ($row, $bots = false) {
        $values = ['visitors' => (int) ($row['visitors'] ?? 0), 'views' => (int) ($row['views'] ?? 0)];
        if ($bots) {
            $values['bots'] = (int) ($row['bots'] ?? 0);
        }
        return $values;
    };
    $days = $db->select("SELECT DATE(created_at) AS bucket, $human FROM visitor_logs
                         WHERE created_at >= '$yesterday' AND created_at <= '$asOf' GROUP BY bucket");
    $days = array_column($days, null, 'bucket');
    // Count distinct visitors across each whole window, not by summing daily uniques.
    $windows = $db->select("SELECT IF(created_at >= '$start', 'current', 'previous') AS bucket, $metrics
                            FROM visitor_logs WHERE created_at >= '$prior' AND created_at <= '$asOf'
                            GROUP BY bucket");
    $windows = array_column($windows, null, 'bucket');
    $rows = $db->select("SELECT DATE_FORMAT(created_at, '$sqlFormat') AS bucket, $metrics
                         FROM visitor_logs WHERE $range GROUP BY bucket");
    $rows = array_column($rows, null, 'bucket');
    $trend = [];
    for ($date = $first; $date <= $last; $date = $date->modify("+1 $unit")) {
        $key = $date->format($format);
        $trend[] = ['date' => $key] + $counts($rows[$key] ?? [], true);
    }

    // Group in SQL first, then merge equivalent labels before taking the top seven.
    $breakdown = static function ($field, $kind) use ($db, $range) {
        $rows = $db->select("SELECT $field AS label, COUNT(*) AS hits FROM visitor_logs
                             WHERE $range AND is_bot = 0 GROUP BY label");
        $groups = [];
        foreach ($rows as $row) {
            $label = trim((string) $row['label']);
            if ($kind === 'pages') {
                $path = parse_url($label, PHP_URL_PATH);
                $label = '/' . ltrim((string) $path, '/');
                $label = preg_replace('~/(?:[^/]*(@|%40|:)[^/]*|\d+(?:\.\d+){3}|[a-f0-9-]{24,})(?=/|$)~i', '/[redacted]', $label);
            } elseif ($kind === 'sources') {
                $label = strtolower($label);
                if (in_array($label, ['', '-', 'direct', '(direct)'], true)) {
                    $label = 'Direct';
                } else {
                    $url = strpos($label, '://') === false ? '//' . ltrim($label, '/') : $label;
                    $host = rtrim((string) parse_url($url, PHP_URL_HOST), '.');
                    $label = preg_replace('/^www\./', '', $host);
                    if (!filter_var($label, FILTER_VALIDATE_DOMAIN, FILTER_FLAG_HOSTNAME)) {
                        $label = 'Other';
                    }
                }
            }
            if ($label === '' || preg_match('/@|%40|:|\b\d+(?:\.\d+){3}\b|[<>\x00-\x1f]/', $label)) {
                $label = 'Unknown';
            }
            $groups[$label] = ($groups[$label] ?? 0) + (int) $row['hits'];
        }
        ksort($groups, SORT_STRING);
        arsort($groups, SORT_NUMERIC);
        $result = [];
        foreach ($groups as $label => $count) {
            $result[] = ['label' => (string) $label, 'count' => $count];
            if (count($result) === 7 && ($kind === 'pages' || $kind === 'sources')) {
                break;
            }
        }
        return $result;
    };

    require_once __DIR__ . '/index-clicks.php';
    try {
        $clicks = index_click_totals(index_click_dir(), $start, $today->format('Y-m-d'));
    } catch (Throwable $error) {
        $clicks = null;
    }
    return [
        'clicks' => $clicks,
        'period' => $period, 'asOf' => $asOf, 'startDate' => $total['first_log'],
        'today' => $counts($days[$today->format('Y-m-d')] ?? []),
        'yesterday' => $counts($days[$yesterday] ?? []), 'allTime' => $counts($total),
        'current' => $counts($windows['current'] ?? [], true),
        'previous' => $counts($windows['previous'] ?? [], true), 'trend' => $trend,
        'pages' => $breakdown("SUBSTRING_INDEX(SUBSTRING_INDEX(request_url, '?', 1), '#', 1)", 'pages'),
        'sources' => $breakdown('referer_domain', 'sources'),
        'devices' => $breakdown('device', 'devices'), 'os' => $breakdown('os', 'os'),
    ];
}
