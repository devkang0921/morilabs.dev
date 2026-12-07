<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>순천더교회 · 쇼츠 관리</title>
<style>
body { margin:0; background:#f4f6f8; color:#172232; font:16px/1.6 system-ui,sans-serif; }
main { max-width:960px; margin:40px auto; padding:0 24px; }
header { display:flex; align-items:center; justify-content:space-between; gap:20px; }
.content-card { background:white; border:1px solid #dde3e9; border-radius:14px; padding:24px; margin:20px 0; }
textarea { box-sizing:border-box; width:100%; padding:12px; font:inherit; }
button,a.btn { padding:10px 16px; border:1px solid #bac5d2; border-radius:8px; background:white; color:#233b5b; cursor:pointer; }
button:disabled { opacity:.5; cursor:wait; }
.text-muted,.small { color:#586779; }
video { width:100%; background:#111; }
#shorts-list { display:grid; grid-template-columns:repeat(auto-fit,minmax(260px,1fr)); gap:20px; }
</style>
</head>
<body><main>
<header><h1 id="shorts-page-title">쇼츠 관리</h1><form method="post" action="/admin">
<input type="hidden" name="admin_action" value="logout">
<input type="hidden" name="csrf" value="<?=htmlspecialchars($_SESSION['csrf'], ENT_QUOTES, 'UTF-8')?>">
<button type="submit">로그아웃</button></form></header>
<?php require __DIR__ . '/shorts-panel.html'; ?>
</main>
<script>document.getElementById("shorts").setAttribute("aria-labelledby", "shorts-page-title"); window.adminCsrf = <?=json_encode($_SESSION['csrf'], JSON_HEX_TAG | JSON_HEX_AMP | JSON_HEX_APOS | JSON_HEX_QUOT)?>;</script>
<script src="/DKEngine/shorts-admin.js"></script>
</body></html>
