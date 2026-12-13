<?php
// In-memory fixtures: native filesystem APIs, including atomic writes, without touching remote files.
class AdminMemoryFiles {
    public $context;
    public static array $nodes = [];
    private string $data = '';
    private string $path = '';
    public function mkdir($path, $mode, $options): bool {
        self::$nodes[$path] = ['mode'=>0040000 | $mode]; return true;
    }
    public function rmdir($path, $options): bool { unset(self::$nodes[$path]); return true; }
    public function unlink($path): bool { unset(self::$nodes[$path]); return true; }
    public function rename($from, $to): bool {
        if (!isset(self::$nodes[$from])) return false;
        foreach (array_keys(self::$nodes) as $key) {
            if ($key === $from || str_starts_with($key, $from . '/')) {
                self::$nodes[$to . substr($key, strlen($from))] = self::$nodes[$key]; unset(self::$nodes[$key]);
            }
        }
        return true;
    }
    public function stream_metadata($path, $option, $value): bool { return true; }
    public function stream_lock($operation): bool { return true; }
    public function stream_flush(): bool { return true; }
    public function stream_write($data): int {
        $this->data = substr_replace($this->data, $data, $this->position, strlen($data));
        $this->position += strlen($data);
        self::$nodes[$this->path]['data'] = $this->data;
        return strlen($data);
    }
    private int $position = 0;
    private array $children = [];
    private int $childPosition = 0;
    public function url_stat($path, $flags) {
        $node = self::$nodes[$path] ?? null;
        if ($node === null) return false;
        return ['mode' => $node['mode'], 'size' => strlen($node['data'] ?? ''), 'nlink' => $node['nlink'] ?? 1,
            'ino' => crc32($path), 'dev' => 1, 0 => 1, 1 => crc32($path),
            2 => $node['mode'], 7 => strlen($node['data'] ?? ''), 3 => $node['nlink'] ?? 1];
    }
    public function stream_open($path, $mode, $options, &$openedPath): bool {
        $this->path = $path;
        if (str_starts_with($mode, 'x') && isset(self::$nodes[$path])) return false;
        if (str_starts_with($mode, 'w') || str_starts_with($mode, 'c') || str_starts_with($mode, 'x')) {
            if (!isset(self::$nodes[$path]) || str_starts_with($mode, 'w')) self::$nodes[$path] = ['mode'=>0100600,'data'=>''];
        } elseif (!isset(self::$nodes[$path])) return false;
        $this->data = self::$nodes[$path]['data'] ?? '';
        $this->position = 0;
        return true;
    }
    public function stream_read($count): string {
        $result = substr($this->data, $this->position, $count);
        $this->position += strlen($result);
        return $result;
    }
    public function stream_eof(): bool { return $this->position >= strlen($this->data); }
    public function stream_stat(): array {
        return ['mode' => 0100600, 'size' => strlen($this->data), 'nlink' => self::$nodes[$this->path]['nlink'] ?? 1,
            'ino' => crc32($this->path), 'dev' => 1,
            0 => 1, 1 => crc32($this->path), 2 => 0100600, 7 => strlen($this->data)];
    }
    public function stream_tell(): int { return $this->position; }
    public function stream_seek($offset, $whence): bool {
        $this->position = $whence === SEEK_SET ? $offset : ($whence === SEEK_END ? strlen($this->data) + $offset : $this->position + $offset);
        return $this->position >= 0;
    }
    public function dir_opendir($path, $options): bool {
        if (!isset(self::$nodes[$path])) return false;
        $this->children = ['.', '..'];
        foreach (array_keys(self::$nodes) as $key) {
            if (str_starts_with($key, $path . '/') && !str_contains(substr($key, strlen($path) + 1), '/')) {
                $this->children[] = substr($key, strlen($path) + 1);
            }
        }
        return true;
    }
    public function dir_readdir() { return $this->children[$this->childPosition++] ?? false; }
    public function dir_rewinddir(): bool { $this->childPosition = 0; return true; }
    public function dir_closedir(): bool { return true; }
}
stream_wrapper_register('fixture', AdminMemoryFiles::class);
