(() => {
    'use strict';
    const fixedPages = ['hero', 'news', 'prayer', 'mercy', 'popup'];
    let gallery = {};
    let activeTab = null;
    const titles = {hero: '메인 상단 사진', news: '소식 및 설교노트', prayer: '중보기도 시간표', mercy: '긍휼사역 갤러리', popup: '메인 팝업 관리'};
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
    function forgetUpload(id) {
        files.delete(id);
        if (previews.has(id)) URL.revokeObjectURL(previews.get(id));
        previews.delete(id);
    }
    function galleryDialog(title, field, action, apply) {
        const dialog = document.createElement('dialog');
        dialog.className = 'gallery-dialog';
        const form = document.createElement('form');
        const label = document.createElement('label');
        label.textContent = title;
        label.htmlFor = field.id = 'gallery-dialog-field';
        field.className = 'form-control';
        field.required = true;
        const submit = button(action, null, 'btn btn-primary btn-sm');
        submit.type = 'submit';
        form.append(label, field, button('취소', () => dialog.close()), submit);
        form.onsubmit = event => {
            event.preventDefault();
            const error = apply(field.value.trim());
            if (error) {
                field.setCustomValidity(error);
                field.reportValidity();
            } else dialog.close();
        };
        field.oninput = () => field.setCustomValidity('');
        dialog.onclose = () => dialog.remove();
        dialog.append(form);
        document.body.append(dialog);
        dialog.showModal();
    }
    function addTab() {
        const input = document.createElement('input');
        input.placeholder = '탭 이름 (최대 30자)';
        galleryDialog('새 갤러리 탭 이름', input, '추가', label => {
            if (!label || [...label].length > 30 || /[\x00-\x1f\x7f]/.test(label)) return '탭 이름을 1~30자로 입력하세요.';
            if (Object.values(gallery).includes(label)) return '이미 사용 중인 이름입니다.';
            const id = 'g_' + crypto.randomUUID().replaceAll('-', '');
            documentState.galleryTabs.push({id, label});
            documentState.pages[id] = [];
            activeTab = id;
            changed(); hydrateGallery();
        });
    }
    function tabSettings(entry, tab) {
        const dialog = document.createElement('dialog');
        dialog.className = 'gallery-dialog gallery-settings';
        dialog.setAttribute('aria-labelledby', 'gallery-settings-title');
        const title = document.createElement('h2');
        title.id = 'gallery-settings-title';
        title.textContent = `${entry.label} 탭 설정`;
        const row = document.createElement('label');
        row.textContent = '탭 숨기기';
        const toggle = document.createElement('input');
        toggle.type = 'checkbox';
        toggle.setAttribute('role', 'switch');
        toggle.checked = !!entry.hidden;
        row.append(toggle);
        const hint = document.createElement('p');
        hint.textContent = '홈페이지에서만 숨깁니다. 사진과 순서는 유지됩니다.';
        const actions = document.createElement('div');
        actions.className = 'gallery-settings-actions';
        const remove = button('탭 삭제', () => {
            if (removeTab(entry.id)) dialog.close();
        }, 'btn btn-outline-danger btn-sm');
        const apply = button('적용', () => {
            if (toggle.checked !== !!entry.hidden) {
                entry.hidden = toggle.checked;
                tab.classList.toggle('gallery-hidden', entry.hidden);
                changed();
            }
            dialog.close();
        }, 'btn btn-primary btn-sm');
        actions.append(remove, button('취소', () => dialog.close()), apply);
        dialog.append(title, row, hint, actions);
        dialog.onclose = () => dialog.remove();
        document.body.append(dialog);
        dialog.showModal();
    }
    function removeTab(page) {
        const items = documentState.pages[page];
        if (!confirm(`‘${gallery[page]}’ 탭과 사진 ${items.length}장을 삭제하시겠습니까?\n저장하면 갤러리에서 삭제되며 복구할 수 없습니다. 공유 원본 파일은 유지됩니다.`)) return;
        items.forEach(item => forgetUpload(item.id));
        documentState.galleryTabs = documentState.galleryTabs.filter(tab => tab.id !== page);
        delete documentState.pages[page];
        changed(); hydrateGallery();
        return true;
    }
    function movePhoto(page, index) {
        const select = document.createElement('select');
        for (const {id, label} of documentState.galleryTabs) {
            if (id !== page) select.add(new Option(label, id));
        }
        galleryDialog(`${gallery[page]} · ${index + 1}번 사진을 이동할 탭`, select, '이동', destination => {
            const list = documentState.pages[destination];
            if (list.length >= 500) return '탭당 최대 500장까지 등록할 수 있습니다.';
            list.push(documentState.pages[page].splice(index, 1)[0]);
            changed(); render(page); render(destination);
            status.textContent = `‘${gallery[destination]}’ 탭으로 이동했습니다. 변경사항을 저장해 주세요.`;
        });
    }
    function hydrateGallery() {
        const tabs = documentState.galleryTabs;
        gallery = Object.fromEntries(tabs.map(({id, label}) => [id, label]));
        if (!Object.hasOwn(gallery, activeTab)) activeTab = tabs[0]?.id;
        const group = document.querySelector('#gallery .gallery-groups');
        if (!group) return;
        for (const host of document.querySelectorAll('#gallery [data-page-images]')) {
            const grid = host.querySelector('.page-images-grid');
            if (grid && window.Sortable) Sortable.get(grid)?.destroy();
            host.remove();
        }
        const oldList = group.querySelector('.gallery-tab-list');
        if (oldList && window.Sortable) Sortable.get(oldList)?.destroy();
        group.replaceChildren();
        const list = document.createElement('div');
        list.className = 'gallery-tab-list';
        group.append(list);
        function syncOrder() {
            const byId = new Map(tabs.map(tab => [tab.id, tab]));
            documentState.galleryTabs = Array.from(list.children, node => byId.get(node.firstElementChild.dataset.group));
            changed();
            updateGallery();
        }
        function shiftActive(delta) {
            const current = list.querySelector('[aria-pressed="true"]')?.parentElement;
            const neighbor = delta < 0 ? current?.previousElementSibling : current?.nextElementSibling;
            if (!neighbor || busy) return;
            if (delta < 0) neighbor.before(current);
            else neighbor.after(current);
            syncOrder();
            current.scrollIntoView({block: 'nearest', inline: 'nearest'});
        }
        let previous = group;
        for (const entry of tabs) {
            const {id, label} = entry;
            const host = document.createElement('div');
            host.dataset.pageImages = id;
            previous.after(host);
            previous = host;
            const tab = button(label, () => { activeTab = id; updateGallery(); }, 'btn btn-sm');
            tab.dataset.group = id;
            tab.title = '드래그하여 탭 순서 변경';
            const pair = document.createElement('div');
            pair.className = 'gallery-tab-pair';
            tab.classList.toggle('gallery-hidden', !!entry.hidden);
            const settings = button('⚙︎', () => tabSettings(entry, tab), 'gallery-gear');
            settings.title = `${label} 탭 설정`;
            settings.setAttribute('aria-label', settings.title);
            settings.setAttribute('aria-haspopup', 'dialog');
            pair.append(tab, settings);
            list.append(pair);
        }
        if (tabs.length > 1) {
            if (window.Sortable) Sortable.create(list, {
                draggable: '.gallery-tab-pair', handle: '[data-group]', direction: 'horizontal', animation: 160,
                delay: 160, delayOnTouchOnly: true, touchStartThreshold: 5,
                ghostClass: 'hero-sort-ghost',
                onEnd({oldIndex, newIndex}) {
                    if (newIndex != null && newIndex !== oldIndex) syncOrder();
                }
            });
            for (const delta of [-1, 1]) {
                const move = button(delta < 0 ? '←' : '→', () => shiftActive(delta), 'btn btn-sm gallery-shift');
                move.dataset.shift = delta;
                move.title = `선택한 탭을 ${delta < 0 ? '왼쪽' : '오른쪽'}으로 이동`;
                move.setAttribute('aria-label', move.title);
                group.append(move);
            }
        }
        group.append(button('+ 탭 추가', addTab, 'btn btn-sm gallery-add'));
        if (!tabs.length) {
            const empty = document.createElement('p');
            empty.className = 'page-images-empty';
            empty.textContent = '갤러리 탭이 없습니다. 탭을 추가한 뒤 사진을 등록하세요.';
            group.append(empty);
        }
        updateGallery();
        tabs.forEach(({id}) => render(id));
    }
    function updateGallery() {
        document.querySelectorAll('#gallery [data-page-images]').forEach(host => {
            host.hidden = host.dataset.pageImages !== activeTab;
        });
        const index = documentState.galleryTabs.findIndex(tab => tab.id === activeTab);
        document.querySelectorAll('#gallery .gallery-shift').forEach(control => {
            control.disabled = !documentState.galleryTabs[index + Number(control.dataset.shift)];
        });
        document.querySelectorAll('#gallery .gallery-groups [data-group]').forEach(tab => {
            tab.setAttribute('aria-pressed', String(tab.dataset.group === activeTab));
        });
    }
    function render(page) {
        const isGallery = Object.hasOwn(gallery, page);
        const sortable = page === 'hero' || isGallery;
        const title = isGallery ? gallery[page] : titles[page];
        const host = document.querySelector(`[data-page-images="${page}"]`);
        if (!host) return;
        const oldGrid = host.querySelector('.page-images-grid');
        if (oldGrid && window.Sortable) Sortable.get(oldGrid)?.destroy();
        host.replaceChildren();
        const toolbar = document.createElement('div'); toolbar.className = 'page-images-toolbar';
        const heading = document.createElement('h5'); heading.textContent = `${title} · ${documentState.pages[page].length}개`;
        toolbar.append(heading, button('+ 이미지 추가', () => pick(page), 'btn btn-primary btn-sm'));
        if (isGallery) {
            const tab = document.querySelector(`#gallery [data-group="${page}"]`);
            tab.textContent = `${title} · ${documentState.pages[page].length}`;
        }
        host.append(toolbar);
        if (sortable) {
            const hint = document.createElement('p');
            hint.className = 'hero-sort-help';
            hint.textContent = '사진을 끌어 순서를 바꾼 뒤 변경사항을 저장하세요. 첫 번째 사진부터 표시됩니다.';
            host.append(hint);
        }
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
            const image = document.createElement('img'); image.alt = `${title} ${index + 1}`;
            const src = previews.get(item.id) || safePreview(item.image_url);
            if (sortable) { image.loading = 'lazy'; image.draggable = false; }
            if (src) image.src = src;
            image.onerror = () => { image.removeAttribute('src'); image.alt = '이미지 미리보기를 불러올 수 없습니다 (기존 경로 유지)'; };
            card.append(image);
            const body = document.createElement('div'); body.className = 'page-image-body';
            const number = document.createElement('strong'); number.textContent = `이미지 ${index + 1}`; body.append(number);
            const actions = document.createElement('div'); actions.className = 'page-image-actions';
            if (isGallery) {
                const transfer = button('이동', () => movePhoto(page, index));
                transfer.disabled = documentState.galleryTabs.length < 2;
                transfer.title = transfer.disabled ? '먼저 다른 탭을 추가하세요.' : '다른 탭으로 이동';
                actions.append(transfer);
            }
            actions.append(button('교체', () => pick(page, item)), button('삭제', () => {
                if (!confirm('이 이미지를 목록에서 삭제하시겠습니까? 저장 후 반영되며 원본 파일은 삭제하지 않습니다.')) return;
                documentState.pages[page].splice(index, 1); forgetUpload(item.id);
                changed(); render(page);
            }, 'btn btn-outline-danger btn-sm'));
            const move = delta => {
                const list = documentState.pages[page]; [list[index], list[index + delta]] = [list[index + delta], list[index]];
                changed(); render(page);
            };
            const up = button('앞으로', () => move(-1)); up.disabled = index === 0;
            const down = button('뒤로', () => move(1)); down.disabled = index === documentState.pages[page].length - 1;
            if (sortable) {
                number.textContent = page === 'hero' && index === 0 ? '01 · 첫 화면' : String(index + 1).padStart(2, '0');
                const handle = button('⠿ 순서 이동', null, 'hero-sort-handle');
                handle.title = '드래그 또는 방향키로 순서 이동';
                handle.setAttribute('aria-label', `${index + 1}번 사진 순서 이동`);
                handle.onkeydown = event => {
                    const delta = {ArrowLeft:-1, ArrowUp:-1, ArrowRight:1, ArrowDown:1}[event.key];
                    if (!delta) return;
                    event.preventDefault();
                    if (!documentState.pages[page][index + delta]) return;
                    move(delta);
                    host.querySelectorAll('.hero-sort-handle')[index + delta].focus();
                };
                body.prepend(handle);
                if (src) {
                    const download = document.createElement('a');
                    download.className = 'btn btn-outline-primary btn-sm';
                    download.href = src; download.download = files.get(item.id)?.name || '';
                    download.textContent = '다운로드'; actions.prepend(download);
                }
            }
            if (!sortable || !window.Sortable) actions.append(up, down);
            body.append(actions);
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
        if (sortable && window.Sortable) {
            Sortable.create(grid, {
                draggable: '.page-image-card', handle: '.hero-sort-handle, img',
                animation: 180, ghostClass: 'hero-sort-ghost', chosenClass: 'hero-sort-chosen',
                delay: 160, delayOnTouchOnly: true, touchStartThreshold: 5,
                onEnd({oldIndex, newIndex}) {
                    if (oldIndex === newIndex || newIndex == null) return;
                    const list = documentState.pages[page];
                    list.splice(newIndex, 0, list.splice(oldIndex, 1)[0]);
                    changed(); render(page);
                }
            });
        }
    }
    async function request(form) {
        const response = await fetch('/DKEngine/ajax.php?v=2', {method: 'POST', credentials: 'same-origin', headers: {'X-CSRF-Token': window.adminCsrf}, body: form});
        let result;
        try { result = await response.json(); } catch (_) { throw new Error('서버 응답을 확인할 수 없습니다. 업로드 용량과 연결을 확인해 주세요.'); }
        if (!response.ok) throw new Error(result.error || '저장하지 못했습니다.');
        return result;
    }
    function accept(result) {
        documentState = {
            galleryTabs: [{id: 'worship', label: '예배'}, {id: 'activity', label: '활동'}, {id: 'interior', label: '교회내부'}],
            ...result.document, notice: result.notice
        };
        original = structuredClone(documentState);
        if (result.max_uploads > 0) maxUploads = result.max_uploads;
        previews.forEach(url => URL.revokeObjectURL(url)); previews.clear(); files.clear(); dirty = false;
        fixedPages.forEach(render);
        hydrateGallery();
    }
    async function save() {
        if (busy || !documentState) return;
        busy = true; document.querySelectorAll('.submit').forEach(el => { el.disabled = true; });
        document.querySelectorAll('[data-page-images], #gallery .gallery-groups').forEach(el => { el.inert = true; });
        status.textContent = '저장 중…';
        try {
            const payload = {
                version: 1, revision: documentState.revision, notice: documentState.notice,
                galleryTabs: documentState.galleryTabs, pages: {}, deleted: {},
                deletedGalleryTabs: original.galleryTabs.map(tab => tab.id).filter(id => !Object.hasOwn(gallery, id))
            };
            const retained = new Set();
            const pages = [...fixedPages, ...Object.keys(gallery)];
            for (const page of pages) {
                payload.pages[page] = documentState.pages[page].map(({id, use, start_date, end_date}) => {
                    retained.add(id);
                    return page === 'popup' ? {id, use, start_date, end_date, upload: files.has(id)} : {id, upload: files.has(id)};
                });
            }
            // A photo moved then deleted is still owned by its original tab until save.
            for (const page of [...pages, ...payload.deletedGalleryTabs]) {
                payload.deleted[page] = (original.pages[page] || []).map(item => item.id).filter(id => !retained.has(id));
            }
            const form = new FormData(); form.set('action', 'page_images_save'); form.set('document', JSON.stringify(payload));
            files.forEach((file, id) => form.append('image_' + id, file));
            accept(await request(form)); status.textContent = '저장되었습니다.';
        } catch (error) { status.textContent = error.message; alert(error.message); }
        finally {
            busy = false; document.querySelectorAll('.submit').forEach(el => { el.disabled = false; });
            document.querySelectorAll('[data-page-images], #gallery .gallery-groups').forEach(el => { el.inert = false; });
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
