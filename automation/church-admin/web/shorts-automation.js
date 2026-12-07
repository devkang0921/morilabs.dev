(() => {
    'use strict';
    if (window.adminAutomation !== true) return;
    const panel = document.getElementById('shorts-automation-panel');
    if (!panel) return;
    const form = document.getElementById('shorts-automation-form');
    const fields = document.getElementById('shorts-automation-fields');
    const message = document.getElementById('shorts-automation-message');
    const history = document.getElementById('shorts-automation-history');
    const enabled = form.elements.enabled;
    let config = null;
    let ready = false;
    let loading = false;
    const labels = {oauth:'YouTube OAuth', telegram:'Telegram', pipeline:'제작 엔진', discovery:'채널 감지', storage:'저장소'};
    const statuses = {disabled:'꺼짐', not_ready:'준비 필요', idle:'새 업로드 대기', running:'제작 중', failed:'실패 · 관리자 확인 필요', completed:'완료'};
    const date = value => value && Number.isFinite(Date.parse(value)) ? new Date(value).toLocaleString('ko-KR') : '아직 없음';
    function option(value, text) {
        const node = document.createElement('option'); node.value = value; node.textContent = text; return node;
    }
    function fill(data) {
        config = data.config;
        form.elements.musicId.replaceChildren(...data.music.map(track => option(track.id, track.label)));
        form.elements.backgroundId.replaceChildren(...data.backgrounds.map(id => option(id, id)));
        form.elements.days.value = config.daysOfWeek.length === 7 ? 'all'
            : config.daysOfWeek.length === 1 && config.daysOfWeek[0] === 0 ? 'sunday' : 'custom';
        form.elements.pollIntervalMinutes.value = config.pollIntervalMinutes;
        enabled.checked = config.enabled;
        for (const [key, value] of Object.entries(config.settings)) {
            if (typeof value === 'boolean') form.elements[key].checked = value;
            else form.elements[key].value = value;
        }
        fields.disabled = false;
    }
    function render(data) {
        ready = data.state.readiness.ready === true;
        enabled.disabled = !ready && !enabled.checked;
        document.getElementById('shorts-automation-enable-hint').textContent = ready
            ? '의존성이 준비되었습니다. 켜짐을 선택하고 저장하면 새 업로드부터 처리합니다.'
            : 'OAuth·Telegram 등 모든 의존성과 15분 이내 워커 상태가 필요합니다. 끄기 및 옵션 저장은 가능합니다.';
        const badges = Object.entries(labels).map(([key, label]) => {
            const node = document.createElement('span');
            const ok = data.state.readiness[key] === true;
            node.dataset.ready = String(ok); node.textContent = `${label}: ${ok ? '준비됨' : '준비 필요'}`;
            return node;
        });
        document.getElementById('shorts-automation-readiness').replaceChildren(...badges);
        const storedEnabled = 'storedEnabled' in data ? data.storedEnabled : data.config.enabled;
        document.getElementById('shorts-automation-worker').textContent =
            `저장된 설정: ${storedEnabled === null ? '확인 필요' : storedEnabled ? '켜짐' : '꺼짐'} · 워커: ${statuses[data.state.status] || '준비 필요'}`
            + ` · 최근 확인: ${date(data.state.lastPollAt)} · 상태 갱신: ${date(data.state.updatedAt)}`
            + (data.state.fresh ? '' : ' · 워커 상태가 없거나 오래되었습니다.');
        const cards = data.history.slice(0, 50).map(item => {
            const card = document.createElement('article');
            const title = document.createElement('h5'); title.textContent = item.title;
            const detail = document.createElement('p'); detail.textContent = `비공개 업로드 완료 · ${date(item.completedAt)}`;
            card.append(title, detail);
            const links = [
                ['원본 설교', item.sourceVideoId, id => `https://www.youtube.com/watch?v=${id}`],
                ['비공개 쇼츠 보기', item.youtubeVideoId, id => `https://www.youtube.com/watch?v=${id}`],
                ['YouTube Studio 검토', item.youtubeVideoId, id => `https://studio.youtube.com/video/${id}/edit`]
            ];
            for (const [label, id, url] of links) {
                if (typeof id !== 'string' || !/^[A-Za-z0-9_-]{11}$/.test(id)) continue;
                const link = document.createElement('a'); link.textContent = label;
                link.href = url(id); link.target = '_blank'; link.rel = 'noopener noreferrer'; card.append(link);
            }
            if (typeof item.reviewUrl === 'string'
                && /^\/DKEngine\/shorts-review\.php\?action=video&id=auto-[a-f0-9]{24}-(?:source|analysis)$/.test(item.reviewUrl)) {
                const link = document.createElement('a'); link.textContent = '서버 영상 검토';
                link.href = item.reviewUrl; link.target = '_blank'; link.rel = 'noopener noreferrer'; card.append(link);
            }
            return card;
        });
        if (!cards.length) {
            const empty = document.createElement('p'); empty.className = 'shorts-muted';
            empty.textContent = '아직 자동화로 완료된 영상이 없습니다. 비공개 영상은 업로드한 계정으로 로그인해 확인하세요.';
            cards.push(empty);
        }
        history.replaceChildren(...cards);
    }
    async function request(options = {}) {
        const response = await fetch('/DKEngine/shorts-automation.php', {credentials:'same-origin', cache:'no-store', ...options});
        let data;
        try { data = await response.json(); } catch (_) { throw new Error('자동화 응답을 확인하지 못했습니다.'); }
        if (!response.ok) throw new Error(response.status === 401 ? '로그인이 만료되었습니다. 다시 로그인해 주세요.'
            : response.status === 403 ? '자동화 권한 또는 요청 확인에 실패했습니다. 다시 로그인해 주세요.'
                : data.error || '자동화 요청에 실패했습니다.');
        return data;
    }
    async function refresh() {
        if (loading) return;
        loading = true;
        try {
            const data = await request();
            if (config === null) fill(data);
            render(data);
            message.textContent = data.configValid ? '상태가 갱신되었습니다. 편집 중인 옵션은 유지됩니다.'
                : '저장된 설정이 유효하지 않습니다. 기본값을 확인하고 저장해 주세요.';
        } catch (error) { message.textContent = error.message; ready = false; enabled.disabled = !enabled.checked; }
        finally { loading = false; }
    }
    form.addEventListener('submit', async event => {
        event.preventDefault();
        if (loading || config === null || !form.reportValidity()) return;
        if (enabled.checked && !ready) { message.textContent = '준비 상태를 확인한 후 켜 주세요.'; return; }
        const settings = {};
        for (const key of Object.keys(config.settings)) {
            settings[key] = ['introEnabled','endingEnabled','removeSilence'].includes(key) ? form.elements[key].checked
                : ['speed','musicStartSeconds','musicVolume'].includes(key) ? Number(form.elements[key].value) : form.elements[key].value;
        }
        const payload = {version:1, enabled:enabled.checked, pollIntervalMinutes:Number(form.elements.pollIntervalMinutes.value),
            daysOfWeek:form.elements.days.value === 'all' ? [0,1,2,3,4,5,6]
                : form.elements.days.value === 'sunday' ? [0] : config.daysOfWeek, settings};
        loading = true; fields.disabled = true;
        try {
            const data = await request({method:'POST', headers:{'X-CSRF-Token':window.adminCsrf},
                body:new URLSearchParams({config:JSON.stringify(payload)})});
            fill(data); render(data); message.textContent = '자동화 설정을 저장했습니다.';
        } catch (error) { message.textContent = error.message; }
        finally { loading = false; fields.disabled = false; }
    });
    document.getElementById('shorts-automation-refresh').addEventListener('click', refresh);
    refresh();
    window.setInterval(() => { if (!panel.hidden) refresh(); }, 60000);
})();
