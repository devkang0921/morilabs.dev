<?php
// Run explicitly with the deployed DKEngine directory and a private backup directory.
if (PHP_SAPI !== 'cli' || $argc !== 3) {
    fwrite(STDERR, "Usage: php migrate-page-image-storage.php DKENGINE PRIVATE_BACKUP_DIR\n");
    exit(1);
}
chdir($argv[1]);
require './DK.php';
$db->setAttribute(PDO::ATTR_ERRMODE, PDO::ERRMODE_EXCEPTION);
$columns = $db->query('SHOW FULL COLUMNS FROM data')->fetchAll(PDO::FETCH_ASSOC);
$changes = [];
foreach ($columns as $column) {
    if (!in_array($column['Field'], ['content', 'notice_content'], true)) continue;
    if ($column['Type'] === 'mediumtext' || $column['Type'] === 'longtext') continue;
    if (!preg_match('/^(varchar\([0-9]+\)|text)$/', $column['Type'])
        || $column['Collation'] !== 'utf8mb4_unicode_ci' || $column['Default'] !== '{}') {
        throw new RuntimeException('Unexpected schema; inspect before migration.');
    }
    $nullable = $column['Null'] === 'YES' ? 'NULL' : 'NOT NULL';
    $changes[] = 'MODIFY `' . $column['Field'] . '` MEDIUMTEXT CHARACTER SET utf8mb4 '
        . "COLLATE utf8mb4_unicode_ci $nullable DEFAULT ('{}')";
}
if (!$changes) { echo "IMAGE_STORAGE_ALREADY_EXPANDED\n"; exit; }
$backup = realpath($argv[2]);
if ($backup === false || (fileperms($backup) & 0077) !== 0) {
    throw new RuntimeException('Backup directory must exist and be private (0700).');
}
$before = $db->query('SELECT uid, content, notice, notice_content FROM data ORDER BY uid')->fetchAll(PDO::FETCH_ASSOC);
$path = $backup . '/page-images-' . gmdate('Ymd-His') . '-' . bin2hex(random_bytes(4)) . '.json';
$oldMask = umask(0077);
file_put_contents($path, json_encode(['columns' => $columns, 'rows' => $before], JSON_THROW_ON_ERROR), LOCK_EX);
umask($oldMask);
$db->exec('ALTER TABLE data ' . implode(', ', $changes));
$after = $db->query('SELECT uid, content, notice, notice_content FROM data ORDER BY uid')->fetchAll(PDO::FETCH_ASSOC);
if ($before !== $after) throw new RuntimeException('Data changed during migration; inspect private backup.');
echo "IMAGE_STORAGE_EXPANDED DATA_PRESERVED\n";
