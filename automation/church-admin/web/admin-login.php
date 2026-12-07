<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><meta name="robots" content="noindex,nofollow">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>순천더교회 관리자 로그인</title>
<style>
body{margin:0;background:#f8f9fa;color:#212529;font-family:system-ui,sans-serif;display:grid;min-height:100vh;place-items:center}
main{box-sizing:border-box;width:min(420px,calc(100% - 32px));padding:32px;background:white;border:1px solid #dee2e6;border-radius:12px}
h1{font-size:23px}label{display:block;margin:24px 0 8px}input,button{box-sizing:border-box;width:100%;padding:12px;font:inherit;border:1px solid #adb5bd;border-radius:6px}
button{margin-top:16px;background:#0d6efd;color:white;border:0;cursor:pointer}.error{color:#b02a37}p{line-height:1.6;color:#495057}a{color:#0d6efd}
.password-field{position:relative}
.password-field input{padding-right:52px}
.password-field button{position:absolute;right:4px;top:4px;width:40px;height:36px;margin:0;padding:8px;background:transparent;color:#495057;display:grid;place-items:center}
.password-field button:hover{background:#f1f3f5}
.password-field button:focus-visible{outline:2px solid #0d6efd;outline-offset:1px}
.password-field svg{width:22px;height:22px}
.password-field .eye-slash{display:none}
.password-field [aria-pressed="true"] .eye-slash{display:block}
</style></head><body><main><h1>순천더교회 관리자</h1><p>관리자 비밀번호로 로그인해 주세요.</p>
<?php if ($error !== ''): ?><p class="error" role="alert"><?=htmlspecialchars($error, ENT_QUOTES, 'UTF-8')?></p><?php endif; ?>
<form method="post" action="/admin"><input type="hidden" name="admin_action" value="login">
<input type="hidden" name="csrf" value="<?=htmlspecialchars($_SESSION['csrf'], ENT_QUOTES, 'UTF-8')?>">
<label for="password">비밀번호</label>
<div class="password-field">
<input id="password" name="password" type="text" autocomplete="off" autocapitalize="none" spellcheck="false" required maxlength="1024" autofocus>
<button id="password-visibility" type="button" aria-controls="password" aria-pressed="false" aria-label="비밀번호 숨기기" title="비밀번호 숨기기">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z"/>
<circle cx="12" cy="12" r="3"/>
<path class="eye-slash" d="m3 3 18 18"/>
</svg>
</button>
</div>
<button type="submit">로그인</button>
<script>
document.getElementById('password-visibility').addEventListener('click', function () {
    const input = document.getElementById('password');
    const hide = input.type === 'text';
    input.type = hide ? 'password' : 'text';
    const label = hide ? '비밀번호 보기' : '비밀번호 숨기기';
    this.setAttribute('aria-label', label);
    this.title = label;
    this.setAttribute('aria-pressed', String(hide));
    input.focus();
});
</script></form><p><a href="/">홈페이지로 돌아가기</a></p></main></body></html>
