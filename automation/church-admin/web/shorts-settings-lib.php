<?php
function shorts_ending_title($value): ?string {
    $title = shorts_ending_text($value);
    if ($title === null || preg_match_all('/./us', $title) > 100) return null;
    return $title;
}

function shorts_ending_parts(string $text): array {
    $text = str_replace(["\r\n", "\r"], "\n", $text);
    $parts = preg_split('/\n[\t ]*\n/', $text, 2);
    if (count($parts) === 2 && trim($parts[0]) !== '' && !str_contains($parts[0], "\n")) {
        return ['title'=>trim($parts[0]), 'body'=>trim($parts[1])];
    }
    return ['title'=>'', 'body'=>$text];
}

function shorts_ending_text($value): ?string {
    if (!is_string($value) || strlen($value) > 4096 || preg_match('//u', $value) !== 1) return null;
    $value = str_replace(["\r\n", "\r"], "\n", $value);
    if (preg_match('/[\x00-\x09\x0B-\x1F\x7F-\x9F]/u', $value)) return null;
    $value = preg_replace('/\A\s+|\s+\z/u', '', $value);
    if (preg_match_all('/./us', $value) > 300) return null;
    return $value;
}
