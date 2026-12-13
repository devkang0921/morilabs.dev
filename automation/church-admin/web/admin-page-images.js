(() => {
    'use strict';
    const pages = ['news', 'prayer', 'mercy', 'popup'];
    const titles = {news: '소식 및 설교노트', prayer: '중보기도 시간표', mercy: '긍휼사역 갤러리', popup: '메인 팝업 관리'};
    let documentState = null;
    let original = null;
    let busy = false;
    let maxUploads = 20;
    let dirty = false;
    const files = new Map();
    const previews = new Map();
    const status = document.createElement('p');
    status.className = 'page-images-status';
    status.setAttribute('role', 'status');
    function button(label, action, className = 'btn btn-outline-secondary btn-sm') {
        const node = document.createElement('button');
        node.type = 'button'; node.className = className; node.textContent = label;
        node.onclick = action;
        return node;
    }
    function changed() { dirty = true; status.textContent = '저장하지 않은 변경사항이 있습니다.'; }
    function safePreview(value) {
        // Existing database paths are retained unchanged, but unsafe URLs are never rendered.
        if (typeof value !== 'string') return '';
        if (/^\/assets\/images\/[a-zA-Z0-9_./%-]+$/.test(value) && !value.includes('..')) return value;
        try {
            const url = new URL(value, location.origin);
            if (url.origin === location.origin && /^https?:$/.test(url.protocol)) return url.href;
        } catch (_) { /* Show a placeholder, not attacker-controlled markup. */ }
        return '';
    }
    function pick(page, item = null) {
        const input = document.createElement('input');
        input.type = 'file'; input.accept = 'image/jpeg,image/png,image/gif,image/webp,image/avif'; input.multiple = !item;
        input.onchange = () => {
            const selected = [...input.files];
            if (!selected.length) return;
            const pending = files.size - (item && files.has(item.id) ? 1 : 0) + selected.length;
            if (pending > maxUploads) return alert(`한 번에 ${maxUploads}개까지 업로드할 수 있습니다. 먼저 저장해 주세요.`);
            if (documentState.pages[page].length + (item ? 0 : selected.length) > 500) return alert('페이지당 최대 500개까지 추가할 수 있습니다.');
            if (selected.some(file => file.size > 10 * 1024 * 1024 || !/^image\/(jpeg|png|gif|webp|avif)$/.test(file.type))) {
                return alert('JPG, PNG, GIF, WebP, AVIF 이미지 (각 10MB 이하)를 선택해 주세요.');
            }
            selected.forEach(file => {
                const entry = item || {id: 'new-' + crypto.randomUUID(), image_url: '', ...(page === 'popup' ? {use: 'N', start_date: '', end_date: ''} : {})};
                if (!item) documentState.pages[page].push(entry);
                if (previews.has(entry.id)) URL.revokeObjectURL(previews.get(entry.id));
                previews.set(entry.id, URL.createObjectURL(file)); files.set(entry.id, file);
            });
            changed(); render(page);
        };
        input.click();
    }
    function render(page) {
        const host = document.querySelector(`[data-page-images="${page}"]`);
        host.replaceChildren();
        const toolbar = document.createElement('div'); toolbar.className = 'page-images-toolbar';
        const heading = document.createElement('h5'); heading.textContent = `${titles[page]} · ${documentState.pages[page].length}개`;
        toolbar.append(heading, button('+ 이미지 추가', () => pick(page), 'btn btn-primary btn-sm'));
        host.append(toolbar);
        if (page === 'popup') {
            const label = document.createElement('label'); label.className = 'page-images-global';
            const toggle = document.createElement('input'); toggle.type = 'checkbox'; toggle.checked = documentState.notice === 'Y';
            toggle.onchange = () => { documentState.notice = toggle.checked ? 'Y' : 'N'; changed(); };
            label.append(toggle, ' 전체 팝업 활성화'); host.append(label);
        }
        const grid = document.createElement('div'); grid.className = 'page-images-grid';
        host.append(grid);
        if (!documentState.pages[page].length) {
            const empty = document.createElement('p'); empty.className = 'page-images-empty';
            empty.textContent = '등록된 이미지가 없습니다. 이미지 추가 버튼으로 시작하세요.'; grid.append(empty);
        }
        documentState.pages[page].forEach((item, index) => {
            const card = document.createElement('article'); card.className = 'page-image-card'; card.dataset.imageId = item.id;
            const image = document.createElement('img'); image.alt = `${titles[page]} ${index + 1}`;
            const src = previews.get(item.id) || safePreview(item.image_url);
            if (src) image.src = src;
            image.onerror = () => { image.removeAttribute('src'); image.alt = '이미지 미리보기를 불러올 수 없습니다 (기존 경로 유지)'; };
            card.append(image);
            const body = document.createElement('div'); body.className = 'page-image-body';
            const number = document.createElement('strong'); number.textContent = `이미지 ${index + 1}`; body.append(number);
            const actions = document.createElement('div'); actions.className = 'page-image-actions';
            actions.append(button('교체', () => pick(page, item)), button('삭제', () => {
                if (!confirm('이 이미지를 목록에서 삭제하시겠습니까? 저장 후 반영되며 원본 파일은 삭제하지 않습니다.')) return;
                documentState.pages[page].splice(index, 1); files.delete(item.id);
                if (previews.has(item.id)) URL.revokeObjectURL(previews.get(item.id)); previews.delete(item.id);
                changed(); render(page);
            }, 'btn btn-outline-danger btn-sm'));
            const move = delta => {
                const list = documentState.pages[page]; [list[index], list[index + delta]] = [list[index + delta], list[index]];
                changed(); render(page);
            };
            const up = button('앞으로', () => move(-1)); up.disabled = index === 0;
            const down = button('뒤로', () => move(1)); down.disabled = index === documentState.pages[page].length - 1;
            actions.append(up, down); body.append(actions);
            if (page === 'popup') {
                const label = document.createElement('label'); const check = document.createElement('input');
                check.type = 'checkbox'; check.checked = item.use === 'Y';
                check.onchange = () => { item.use = check.checked ? 'Y' : 'N'; changed(); };
                label.append(check, ' 노출'); body.append(label);
                for (const [key, title] of [['start_date', '시작일'], ['end_date', '종료일']]) {
                    const label = document.createElement('label'); label.textContent = title;
                    const date = document.createElement('input'); date.type = 'date'; date.className = 'form-control form-control-sm'; date.value = item[key] || '';
                    date.onchange = () => { item[key] = date.value; changed(); }; label.append(date); body.append(label);
                }
            }
            card.append(body); grid.append(card);
        });
    }
    async function request(form) {
        const response = await fetch('/DKEngine/ajax.php', {method: 'POST', credentials: 'same-origin', headers: {'X-CSRF-Token': window.adminCsrf}, body: form});
        let result;
        try { result = await response.json(); } catch (_) { throw new Error('서버 응답을 확인할 수 없습니다. 업로드 용량과 연결을 확인해 주세요.'); }
        if (!response.ok) throw new Error(result.error || '저장하지 못했습니다.');
        return result;
    }
    function accept(result) {
        documentState = {...result.document, notice: result.notice};
        original = structuredClone(documentState);
        if (result.max_uploads > 0) maxUploads = result.max_uploads;
        previews.forEach(url => URL.revokeObjectURL(url)); previews.clear(); files.clear(); dirty = false;
        pages.forEach(render);
    }
    async function save() {
        if (busy || !documentState) return;
        busy = true; document.querySelectorAll('.submit').forEach(el => { el.disabled = true; });
        document.querySelectorAll('[data-page-images]').forEach(el => { el.inert = true; });
        status.textContent = '저장 중…';
        try {
            const payload = {version: 1, revision: documentState.revision, notice: documentState.notice, pages: {}, deleted: {}};
            pages.forEach(page => {
                payload.pages[page] = documentState.pages[page].map(({id, use, start_date, end_date}) => page === 'popup'
                    ? {id, use, start_date, end_date, upload: files.has(id)} : {id, upload: files.has(id)});
                const ids = new Set(payload.pages[page].map(item => item.id));
                payload.deleted[page] = original.pages[page].filter(item => !ids.has(item.id)).map(item => item.id);
            });
            const form = new FormData(); form.set('action', 'page_images_save'); form.set('document', JSON.stringify(payload));
            files.forEach((file, id) => form.append('image_' + id, file));
            accept(await request(form)); status.textContent = '저장되었습니다.';
        } catch (error) { status.textContent = error.message; alert(error.message); }
        finally {
            busy = false; document.querySelectorAll('.submit').forEach(el => { el.disabled = false; });
            document.querySelectorAll('[data-page-images]').forEach(el => { el.inert = false; });
        }
    }
    window.addEventListener('beforeunload', event => { if (dirty) { event.preventDefault(); event.returnValue = ''; } });
    document.addEventListener('DOMContentLoaded', async () => {
        document.querySelector('.admin-header .container').append(status);
        document.querySelectorAll('.submit').forEach(el => { el.disabled = true; el.addEventListener('click', save); });
        try {
            const form = new FormData(); form.set('action', 'page_images_load'); accept(await request(form));
            status.textContent = '이미지 추가 · 교체 · 순서 변경 후 변경사항 저장을 눌러 주세요.';
            document.querySelectorAll('.submit').forEach(el => { el.disabled = false; });
        } catch (error) { status.textContent = '불러오기 실패: ' + error.message; }
    });
})();
