<?php
require_once __DIR__ . '/admin-auth.php';
if (session_status() !== PHP_SESSION_ACTIVE) admin_start();
admin_require_automation();
?>
<section id="shorts-automation-panel" role="tabpanel" aria-labelledby="shorts-automation-tab" hidden>
    <div class="shorts-shell">
        <p class="shorts-eyebrow">AUTOMATION · PRIVATE UPLOAD</p>
        <h4>새 설교를 자동으로 쇼츠까지</h4>
        <p class="shorts-muted">고정된 교회 채널의 새 업로드 감지 → 다운로드 → 자막 교정 → 후보 3개 중 최적 1개 선택 → AI 디자인 → 영상 제작 → YouTube 비공개 업로드</p>
        <p class="shorts-muted">처음 켤 때 기존 영상은 처리하지 않습니다. 시작·완료·실패 알림은 Telegram으로 전송됩니다. 공개 전환은 YouTube Studio에서 직접 검토 후 진행하세요.</p>
        <div id="shorts-automation-readiness" role="status" class="shorts-automation-readiness"></div>
        <p id="shorts-automation-worker" class="shorts-muted"></p>
        <form id="shorts-automation-form">
            <fieldset id="shorts-automation-fields" disabled>
                <label class="shorts-automation-toggle"><input type="checkbox" name="enabled"> 자동화 켜기</label>
                <p id="shorts-automation-enable-hint" class="shorts-muted"></p>
                <div class="shorts-automation-grid">
                    <label>감지할 업로드 요일<select name="days"><option value="all">모든 요일 (기본)</option><option value="sunday">일요일만 · 한국 시간</option><option value="custom" hidden>기존 사용자 지정 요일 유지</option></select></label>
                    <label>확인 주기 (분)<input name="pollIntervalMinutes" type="number" min="1" max="60" step="1" value="10" required></label>
                    <label>말씀 재생 속도<input name="speed" type="number" min="1" max="1.8" step="0.1" value="1" required></label>
                    <label>배경 음악<select name="musicId"><option value="none">음악 없음</option></select></label>
                    <label>음악 시작 (초)<input name="musicStartSeconds" type="number" min="0" max="3600" step="0.1" value="0" required></label>
                    <label>음악 음량 (0~1)<input name="musicVolume" type="number" min="0" max="1" step="0.05" value="0.25" required></label>
                    <label>기본 배경<select name="backgroundId"><option value="sky">sky</option></select></label>
                </div>
                <div class="shorts-automation-toggles">
                    <label><input type="checkbox" name="introEnabled" checked> 인트로 포함</label>
                    <label><input type="checkbox" name="endingEnabled" checked> 엔딩 포함</label>
                    <label><input type="checkbox" name="removeSilence"> 무음 구간 제거</label>
                </div>
                <p class="shorts-muted">AI 디자인은 영상별로 자동 적용됩니다. 설정 변경은 다음 작업부터 반영되며, 끄기는 이미 시작된 작업을 취소하지 않습니다.</p>
                <button type="submit" class="shorts-button primary">설정 저장</button>
            </fieldset>
        </form>
        <p id="shorts-automation-message" role="status" aria-live="polite">자동화 상태를 불러오는 중입니다.</p>
        <button id="shorts-automation-refresh" type="button" class="shorts-button">상태 새로고침</button>
    </div>
    <div class="shorts-project-heading"><div><h4>자동화 완료 이력</h4>
        <p class="shorts-muted">최근 완료 50건만 표시합니다. 초과 시 오래된 목록 기록만 정리하며 YouTube 영상·원본·미디어는 삭제하지 않습니다. 중복 처리 방지 기록은 계속 보관합니다. 수동 제작 이력과는 별개입니다.</p>
    </div></div>
    <div id="shorts-automation-history" class="shorts-automation-history"></div>
</section>
<style>
#shorts-automation-panel fieldset { border:0; padding:0; margin:20px 0 0; }
#shorts-automation-panel .shorts-automation-grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(200px,1fr)); gap:18px; margin:20px 0; }
#shorts-automation-panel .shorts-automation-grid label { display:grid; gap:8px; font-weight:600; font-size:14px; }
#shorts-automation-panel select, #shorts-automation-panel input[type=number] { width:100%; min-height:42px; padding:8px 10px; border:1px solid #dce4ef; border-radius:8px; background:white; color:#203147; }
#shorts-automation-panel input[type=checkbox] { width:18px; height:18px; accent-color:#2563eb; }
#shorts-automation-panel .shorts-automation-toggle, #shorts-automation-panel .shorts-automation-toggles label { display:flex; align-items:center; gap:8px; }
#shorts-automation-panel .shorts-automation-toggle { font-weight:700; font-size:18px; }
#shorts-automation-panel .shorts-automation-toggles, #shorts-automation-panel .shorts-automation-readiness { display:flex; flex-wrap:wrap; gap:12px 20px; margin:16px 0; }
#shorts-automation-panel .shorts-automation-readiness span { padding:6px 10px; background:#f1f5f9; border-radius:8px; font-size:13px; }
#shorts-automation-panel .shorts-automation-readiness span[data-ready=false] { color:#9c3d24; background:#fff3eb; }
#shorts-automation-panel .shorts-automation-history { display:grid; gap:12px; }
#shorts-automation-panel article { padding:20px 24px; border:1px solid #dce4ef; border-radius:14px; background:#fff; overflow-wrap:anywhere; }
#shorts-automation-panel article h5 { margin:0 0 8px; font-size:17px; }
#shorts-automation-panel article p { font-size:13px; color:#64748b; }
#shorts-automation-panel article a { display:inline-block; margin-right:20px; color:#2563eb; }
</style>
<script>window.adminAutomation = true;</script>
<script defer src="/DKEngine/shorts-automation.js"></script>
