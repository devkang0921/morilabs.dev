(() => {
    'use strict';
    let stopSequence = () => {};
    const tabStorage = {
        get(key) { try { return window.localStorage.getItem(key); } catch (_) { return null; } },
        set(key, value) { try { window.localStorage.setItem(key, value); } catch (_) { /* Optional persistence. */ } }
    };
    function restoreAdminTab() {
        const tabs = Array.from(document.querySelectorAll('#adminTabs [data-bs-toggle="tab"]'));
        const visibleTabs = tabs.filter(tab => !tab.disabled && tab.getClientRects().length > 0);
        const key = 'church-admin-tab:' + visibleTabs.map(tab => tab.id).join(',');
        tabs.forEach(tab => tab.addEventListener('shown.bs.tab', () => tabStorage.set(key, tab.id)));
        const saved = visibleTabs.find(tab => tab.id === tabStorage.get(key));
        if (saved && window.bootstrap?.Tab) window.bootstrap.Tab.getOrCreateInstance(saved).show();
    }
    if (document.readyState === 'complete') restoreAdminTab();
    else window.addEventListener('load', restoreAdminTab, {once: true});
    const subTabNames = window.adminAutomation === true ? ['create', 'completed', 'archive', 'automation'] : ['create', 'completed'];
    const subTabs = subTabNames.map(name => ({
        button: document.getElementById(`shorts-${name}-tab`),
        panel: document.getElementById(`shorts-${name}-panel`)
    }));
    const archiveTab = window.adminAutomation === true ? initArchive() : null;
    function selectSubTab(index) {
        stopSequence();
        tabStorage.set('church-shorts-subtab', subTabNames[index]);
        subTabs.forEach(({button, panel}, current) => {
            button.setAttribute('aria-selected', String(current === index));
            button.tabIndex = current === index ? 0 : -1;
            panel.hidden = current !== index;
        });
        archiveTab?.(subTabNames[index] === 'archive');
    }
    if (subTabs.every(tab => tab.button && tab.panel)) {
        selectSubTab(Math.max(0, subTabNames.indexOf(tabStorage.get('church-shorts-subtab'))));
        subTabs.forEach(({button}, index) => {
            button.addEventListener('click', () => selectSubTab(index));
            button.addEventListener('keydown', event => {
                if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
                event.preventDefault();
                const next = event.key === 'Home' ? 0 : event.key === 'End' ? subTabs.length - 1
                    : (index + (event.key === 'ArrowRight' ? 1 : -1) + subTabs.length) % subTabs.length;
                selectSubTab(next);
                subTabs[next].button.focus();
            });
        });
    }
    function initArchive() {
        const panel = document.getElementById('shorts-archive-panel');
        if (!panel) return null;
        const get = id => document.getElementById('sa-' + id);
        const rows = get('list'), message = get('message'), link = get('link');
        const copy = get('copy'), open = get('open'), reload = get('refresh');
        let active;
        function closePlayer() {
            if (!active) return;
            active.video.pause();
            active.container.remove();
            active.button.textContent = '영상 보기';
            active.button.setAttribute('aria-expanded', 'false');
            active = null;
        }
        function row(item, index) {
            const card = document.createElement('article');
            const info = document.createElement('div');
            if (!index) {
                const badge = document.createElement('small');
                badge.textContent = '최신';
                info.append(badge);
            }
            const title = document.createElement('strong');
            title.textContent = item.title;
            const meta = document.createElement('p');
            meta.textContent = `${item.date} · MP4 · ${item.size} MB`;
            info.append(title, meta);
            const url = '/DKEngine/' + item.url;
            const actions = document.createElement('div');
            actions.className = 'sa-actions';
            const button = document.createElement('button');
            button.type = 'button';
            button.className = 'shorts-button';
            button.textContent = '영상 보기';
            button.setAttribute('aria-expanded', 'false');
            button.onclick = () => {
                const same = active?.button === button;
                closePlayer();
                if (same) return;
                const container = document.createElement('div');
                container.className = 'sa-player';
                const video = document.createElement('video');
                video.controls = video.playsInline = true;
                video.preload = 'metadata';
                video.setAttribute('aria-label', item.title);
                video.src = url + '&stream=1#t=0.5';
                container.append(video);
                card.append(container);
                button.textContent = '영상 닫기';
                button.setAttribute('aria-expanded', 'true');
                active = {button, video, container};
            };
            const download = document.createElement('a');
            download.className = 'shorts-button';
            download.textContent = '↓ 다운로드';
            download.href = url + '&download=1';
            download.download = '';
            actions.append(button, download);
            card.append(info, actions);
            return card;
        }
        async function load() {
            if (panel.hidden || reload.disabled) return;
            closePlayer();
            reload.disabled = copy.disabled = open.hidden = link.hidden = true;
            rows.replaceChildren();
            get('count').textContent = '공유된 영상';
            message.textContent = '목록을 불러오는 중입니다…';
            try {
                const response = await fetch('/DKEngine/shorts-archive.php', {
                    method:'POST', cache:'no-store', headers:{'X-CSRF-Token':window.adminCsrf}
                });
                if (!response.ok) throw new Error();
                const data = await response.json();
                rows.replaceChildren(...data.items.map(row));
                get('count').textContent = `공유된 영상 ${data.items.length}편 · 최신순`;
                message.textContent = data.items.length ? '' : '아직 공유된 영상이 없습니다.';
                link.value = open.href = location.origin + data.link;
                copy.disabled = open.hidden = false;
            } catch {
                message.textContent = '보관함을 불러오지 못했습니다. 로그인 상태를 확인하고 새로고침해 주세요.';
            } finally { reload.disabled = false; }
        }
        copy.onclick = async () => {
            try {
                await navigator.clipboard.writeText(link.value);
                message.textContent = '보관함 링크를 복사했습니다.';
            } catch {
                link.hidden = false;
                link.focus(); link.select();
                message.textContent = '위 주소를 직접 복사해 주세요.';
            }
        };
        reload.onclick = load;
        document.getElementById('shorts-tab')?.addEventListener('hidden.bs.tab', closePlayer);
        return selected => selected ? load() : closePlayer();
    }
    const list = document.getElementById('shorts-list');
    const status = document.getElementById('shorts-status');
    const form = document.getElementById('shorts-create');
    const slides = document.getElementById('shorts-slides');
    const canvas = document.getElementById('shorts-slide-preview');
    const context = canvas.getContext('2d');
    const introEnabled = document.getElementById('shorts-intro-enabled');
    const endingEnabled = document.getElementById('shorts-ending-enabled');
    const introCanvas = document.getElementById('shorts-intro-preview');
    const introContext = introCanvas.getContext('2d');
    let introChurchName = '라이트하우스 순천 더교회';
    let introStyle = {fontId:null, fontSize:90, backgroundId:null, durationSeconds:2, transition:null};
    let bodyTitleFontSize = null, bodyCaptionFontSize = 78;
    let endingDurationSeconds = 5;
    let transitionEffect = 'none';
    const transitionEffects = ['none', 'fade', 'slideleft', 'slideright', 'slideup', 'slidedown', 'wipeleft', 'wiperight'];
    const fontFamilies = {
        'nanum-gothic': 'NanumGothic',
        'nanum-myeongjo': 'NanumMyeongjo',
        'nanum-square-round': 'NanumSquareRound',
        'nanum-barun-gothic': 'NanumBarunGothic',
        'nanum-square': 'NanumSquare',
        'nanum-gothic-coding': 'NanumGothicCoding'
    };
    const validFont = id => Object.prototype.hasOwnProperty.call(fontFamilies, id);
    const defaultDuration = (intro, effect) => intro ? 2 + (effect === 'none' ? 0 : 0.8) : 5;
    function adjustDefaultDuration(input, intro, previous, next, inherited = null) {
        // Ending transitions never rewrite explicit historic/custom durations (including 0.8).
        if (!intro || !transitionEffects.includes(previous) || !transitionEffects.includes(next)) return;
        const value = input.value === '' ? inherited : Number(input.value);
        if (value !== 0.8 && value !== defaultDuration(intro, previous)) return;
        const duration = defaultDuration(intro, next);
        input.value = !intro && duration === inherited ? '' : String(duration);
    }
    const validDuration = value => Number.isFinite(value) && value >= 0.8 && value <= 15;
    let introImage = null;
    let introImageVersion = 0;
    let activeCard = null;
    function previewIntro() {
        document.getElementById('shorts-intro-preview-panel').hidden = false;
        drawPreview(form.elements.title.value.trim(), introCanvas, introContext,
            introStyle.backgroundId ? introImage : backgroundImage, introStyle.fontId, introStyle.fontSize, true);
        renderCardDialog();
    }
    introEnabled.addEventListener('change', previewIntro);
    form.elements.title.addEventListener('input', previewIntro);
    const createStatus = document.getElementById('shorts-create-status');
    const backgrounds = [
    {
        "id": "sky",
        "label": "하늘"
    },
    {
        "id": "mountains",
        "label": "산"
    },
    {
        "id": "forest",
        "label": "숲"
    },
    {
        "id": "river",
        "label": "강"
    },
    {
        "id": "sea",
        "label": "바다"
    },
    {
        "id": "light",
        "label": "빛·조명"
    },
    {
        "id": "prayer",
        "label": "기도하는 손"
    },
    {
        "id": "bible",
        "label": "성경"
    },
    {
        "id": "sky-003",
        "label": "하늘 003"
    },
    {
        "id": "sky-004",
        "label": "하늘 004"
    },
    {
        "id": "sky-005",
        "label": "하늘 005"
    },
    {
        "id": "sky-007",
        "label": "하늘 007"
    },
    {
        "id": "sky-008",
        "label": "하늘 008"
    },
    {
        "id": "sky-009",
        "label": "하늘 009"
    },
    {
        "id": "sky-011",
        "label": "하늘 011"
    },
    {
        "id": "sky-012",
        "label": "하늘 012"
    },
    {
        "id": "sky-013",
        "label": "하늘 013"
    },
    {
        "id": "sky-014",
        "label": "하늘 014"
    },
    {
        "id": "sky-015",
        "label": "하늘 015"
    },
    {
        "id": "sky-020",
        "label": "하늘 020"
    },
    {
        "id": "sky-021",
        "label": "하늘 021"
    },
    {
        "id": "sky-023",
        "label": "하늘 023"
    },
    {
        "id": "sky-024",
        "label": "하늘 024"
    },
    {
        "id": "sky-026",
        "label": "하늘 026"
    },
    {
        "id": "sky-027",
        "label": "하늘 027"
    },
    {
        "id": "sky-028",
        "label": "하늘 028"
    },
    {
        "id": "sky-029",
        "label": "하늘 029"
    },
    {
        "id": "sky-030",
        "label": "하늘 030"
    },
    {
        "id": "sky-031",
        "label": "하늘 031"
    },
    {
        "id": "sky-032",
        "label": "하늘 032"
    },
    {
        "id": "mountains-002",
        "label": "산 002"
    },
    {
        "id": "mountains-005",
        "label": "산 005"
    },
    {
        "id": "mountains-006",
        "label": "산 006"
    },
    {
        "id": "mountains-007",
        "label": "산 007"
    },
    {
        "id": "mountains-008",
        "label": "산 008"
    },
    {
        "id": "mountains-009",
        "label": "산 009"
    },
    {
        "id": "mountains-027",
        "label": "산 027"
    },
    {
        "id": "mountains-028",
        "label": "산 028"
    },
    {
        "id": "mountains-030",
        "label": "산 030"
    },
    {
        "id": "mountains-031",
        "label": "산 031"
    },
    {
        "id": "forest-001",
        "label": "숲 001"
    },
    {
        "id": "forest-002",
        "label": "숲 002"
    },
    {
        "id": "forest-003",
        "label": "숲 003"
    },
    {
        "id": "forest-006",
        "label": "숲 006"
    },
    {
        "id": "forest-007",
        "label": "숲 007"
    },
    {
        "id": "forest-008",
        "label": "숲 008"
    },
    {
        "id": "forest-010",
        "label": "숲 010"
    },
    {
        "id": "forest-014",
        "label": "숲 014"
    },
    {
        "id": "forest-015",
        "label": "숲 015"
    },
    {
        "id": "forest-016",
        "label": "숲 016"
    },
    {
        "id": "forest-017",
        "label": "숲 017"
    },
    {
        "id": "forest-018",
        "label": "숲 018"
    },
    {
        "id": "forest-019",
        "label": "숲 019"
    },
    {
        "id": "forest-020",
        "label": "숲 020"
    },
    {
        "id": "forest-021",
        "label": "숲 021"
    },
    {
        "id": "forest-022",
        "label": "숲 022"
    },
    {
        "id": "forest-024",
        "label": "숲 024"
    },
    {
        "id": "forest-025",
        "label": "숲 025"
    },
    {
        "id": "forest-026",
        "label": "숲 026"
    },
    {
        "id": "forest-027",
        "label": "숲 027"
    },
    {
        "id": "forest-028",
        "label": "숲 028"
    },
    {
        "id": "forest-029",
        "label": "숲 029"
    },
    {
        "id": "forest-030",
        "label": "숲 030"
    },
    {
        "id": "forest-031",
        "label": "숲 031"
    },
    {
        "id": "forest-032",
        "label": "숲 032"
    },
    {
        "id": "river-023",
        "label": "강 023"
    },
    {
        "id": "river-024",
        "label": "강 024"
    },
    {
        "id": "river-025",
        "label": "강 025"
    },
    {
        "id": "river-027",
        "label": "강 027"
    },
    {
        "id": "sea-002",
        "label": "바다 002"
    },
    {
        "id": "sea-003",
        "label": "바다 003"
    },
    {
        "id": "sea-005",
        "label": "바다 005"
    },
    {
        "id": "sea-007",
        "label": "바다 007"
    },
    {
        "id": "sea-008",
        "label": "바다 008"
    },
    {
        "id": "sea-009",
        "label": "바다 009"
    },
    {
        "id": "sea-010",
        "label": "바다 010"
    },
    {
        "id": "sea-017",
        "label": "바다 017"
    },
    {
        "id": "sea-018",
        "label": "바다 018"
    },
    {
        "id": "sea-021",
        "label": "바다 021"
    },
    {
        "id": "sea-024",
        "label": "바다 024"
    },
    {
        "id": "sea-026",
        "label": "바다 026"
    },
    {
        "id": "sea-027",
        "label": "바다 027"
    },
    {
        "id": "light-001",
        "label": "빛·조명 001"
    },
    {
        "id": "light-002",
        "label": "빛·조명 002"
    },
    {
        "id": "light-003",
        "label": "빛·조명 003"
    },
    {
        "id": "light-004",
        "label": "빛·조명 004"
    },
    {
        "id": "light-006",
        "label": "빛·조명 006"
    },
    {
        "id": "light-007",
        "label": "빛·조명 007"
    },
    {
        "id": "light-008",
        "label": "빛·조명 008"
    },
    {
        "id": "light-018",
        "label": "빛·조명 018"
    },
    {
        "id": "light-020",
        "label": "빛·조명 020"
    },
    {
        "id": "light-021",
        "label": "빛·조명 021"
    },
    {
        "id": "light-023",
        "label": "빛·조명 023"
    },
    {
        "id": "light-024",
        "label": "빛·조명 024"
    },
    {
        "id": "light-026",
        "label": "빛·조명 026"
    },
    {
        "id": "light-027",
        "label": "빛·조명 027"
    },
    {
        "id": "lighting-001",
        "label": "조명 1"
    },
    {
        "id": "lighting-002",
        "label": "조명 2"
    },
    {
        "id": "lighting-003",
        "label": "조명 3"
    },
    {
        "id": "lighting-004",
        "label": "조명 4"
    },
    {
        "id": "lighting-005",
        "label": "조명 5"
    },
    {
        "id": "lighting-006",
        "label": "조명 6"
    },
    {
        "id": "lighting-007",
        "label": "조명 7"
    }
];
    const backgroundStatus = document.getElementById('shorts-background-status');
    const rememberedPhotoKey = 'shorts-preferred-background';
    const rememberPhoto = document.getElementById('shorts-remember-background');
    let rememberedPhoto = null;
    try { rememberedPhoto = window.localStorage.getItem(rememberedPhotoKey); } catch (_) { /* Storage may be disabled. */ }
    rememberPhoto.checked = backgrounds.some(photo => photo.id === rememberedPhoto);
    function initialBackgroundIndex() {
        const saved = backgrounds.findIndex(photo => photo.id === rememberedPhoto);
        return saved >= 0 ? saved : Math.floor(Math.random() * backgrounds.length);
    }
    let backgroundIndex = initialBackgroundIndex();
    function rememberBackground() {
        rememberedPhoto = rememberPhoto.checked ? backgrounds[backgroundIndex].id : null;
        try {
            if (rememberedPhoto) window.localStorage.setItem(rememberedPhotoKey, rememberedPhoto);
            else window.localStorage.removeItem(rememberedPhotoKey);
        } catch (_) { /* Selecting a photo still works when storage is disabled. */ }
    }
    rememberPhoto.addEventListener('change', rememberBackground);
    let backgroundImage = null;
    let backgroundVersion = 0;
    let previewText = '';
    function loadBackground() {
        const version = ++backgroundVersion;
        const selected = backgrounds[backgroundIndex];
        if (rememberPhoto.checked) rememberBackground();
        backgroundImage = null;
        preview(previewText);
        backgroundStatus.textContent = `${selected.label} 사진 불러오는 중…`;
        const image = new Image();
        image.onload = () => {
            if (version !== backgroundVersion) return;
            if (!image.naturalWidth || !image.naturalHeight) { image.onerror(); return; }
            backgroundImage = image;
            backgroundStatus.textContent = `${selected.label} (${backgroundIndex + 1}/${backgrounds.length}) · 인트로와 공통 배경을 사용하는 엔딩에 적용`;
            preview(previewText);
        };
        image.onerror = () => {
            if (version !== backgroundVersion) return;
            backgroundImage = null;
            preview(previewText);
            backgroundStatus.textContent = `${selected.label} 사진을 불러오지 못했습니다. 다음 사진을 선택하거나 새로고침해 주세요. 제작 요청은 차단됩니다.`;
        };
        image.src = `/DKEngine/shorts-background.php?id=${selected.id}`;
    }
    document.getElementById('shorts-next-background')?.addEventListener('click', () => {
        backgroundIndex = (backgroundIndex + 1) % backgrounds.length;
        loadBackground();
    });
    document.getElementById('shorts-prev-background')?.addEventListener('click', () => {
        backgroundIndex = (backgroundIndex - 1 + backgrounds.length) % backgrounds.length;
        loadBackground();
    });
    document.getElementById('shorts-random-background').addEventListener('click', () => {
        if (backgrounds.length > 1) {
            backgroundIndex = (backgroundIndex + 1 + Math.floor(Math.random() * (backgrounds.length - 1))) % backgrounds.length;
        }
        const different = document.getElementById('shorts-random-different').checked;
        const pool = backgrounds.map(photo => photo.id);
        const common = backgrounds[backgroundIndex].id;
        // Explicit whole-storyboard action overrides per-card AI/manual backgrounds.
        // Other card styling and text remain untouched.
        pool.splice(pool.indexOf(common), 1);
        const nextPhoto = () => pool.splice(Math.floor(Math.random() * pool.length), 1)[0] || common;
        introStyle.backgroundId = different ? common : null;
        loadIntroPhoto();
        Array.from(slides.children).forEach(row => row.updateCard(row.cardText(), {
            fontId:row.fontId(), fontSize:row.fontSize(),
            backgroundId:different ? nextPhoto() : null,
            durationSeconds:row.durationSeconds(), transition:row.transition()
        }));
        loadBackground();
    });
    const photoDialog = document.getElementById('shorts-photo-dialog');
    const photoGrid = document.getElementById('shorts-photo-grid');
    function openPhotos(selectedId, choose, inherit = false) {
        photoGrid.replaceChildren();
        backgrounds.forEach((photo, index) => {
            const button = document.createElement('button');
            button.type = 'button';
            button.setAttribute('aria-pressed', String(photo.id === selectedId));
            const image = document.createElement('img');
            image.src = `/DKEngine/shorts-background.php?id=${photo.id}`;
            image.alt = photo.label;
            image.loading = 'lazy';
            const label = document.createElement('span');
            label.textContent = `${index + 1}. ${photo.label}`;
            button.append(image, label);
            button.addEventListener('click', () => {
                choose(photo.id);
                photoDialog.close();
            });
            photoGrid.append(button);
        });
        if (inherit) {
            const button = node('button', 'shorts-button', '공통 배경 사용');
            button.type = 'button';
            button.addEventListener('click', () => { choose(''); photoDialog.close(); });
            photoGrid.prepend(button);
        }
        photoDialog.showModal();
    }
    document.getElementById('shorts-all-backgrounds')?.addEventListener('click', () => {
        openPhotos(backgrounds[backgroundIndex].id, id => {
            backgroundIndex = backgrounds.findIndex(photo => photo.id === id);
            introStyle.backgroundId = null;
            loadIntroPhoto();
            Array.from(slides.children).forEach(row => row.updateCard(row.cardText(), {
                fontId:row.fontId(), fontSize:row.fontSize(), backgroundId:null,
                durationSeconds:row.durationSeconds(), transition:row.transition()
            }));
            loadBackground(); changed();
        });
    });
    document.getElementById('shorts-close-photos').addEventListener('click', () => photoDialog.close());
    function preview(text) {
        previewText = text;
        previewIntro();
        drawPreview(text, canvas, context);
        Array.from(slides.children).forEach(row => row.renderPreview());
    }
    const fontSelect = document.getElementById('shorts-font');
    const fontStatus = document.getElementById('shorts-font-status');
    let fontVersion = 0;
    async function loadFont() {
        const version = ++fontVersion;
        const id = fontSelect.value || 'nanum-gothic';
        fontStatus.textContent = '글꼴 불러오는 중…';
        try {
            if (typeof FontFace === 'undefined') throw new Error('unsupported');
            if (!validFont(id)) throw new Error('invalid font');
            const face = await new FontFace(fontFamilies[id], `url(/DKEngine/shorts-font.php?id=${id})`).load();
            document.fonts.add(face);
            if (version !== fontVersion) return;
            fontStatus.textContent = '선택한 서버 글꼴로 미리보기 표시';
        } catch (_) {
            if (version !== fontVersion) return;
            fontStatus.textContent = '글꼴을 불러오지 못했습니다. 미리보기는 대체 글꼴이며 서버 글꼴 설치를 확인해 주세요.';
        }
        preview(previewText);
    }
    fontSelect.addEventListener('change', () => { changed(); loadFont(); preview(previewText); });
    function endingParts(text, title) {
        const body = String(text ?? '').replace(/\r\n?/g, '\n');
        if (title !== undefined) return {title:String(title ?? ''), body};
        const separator = /\n[\t ]*\n/.exec(body);
        if (separator) {
            const prefix = body.slice(0, separator.index);
            if (prefix.trim() && !prefix.includes('\n')) {
                return {title:prefix.trim(), body:body.slice(separator.index + separator[0].length).trim()};
            }
        }
        return {title:'', body};
    }
    function drawEndingText(title, body, target, ctx, family, fontSize, textAlign = 'center') {
        const scale = target.width / 1080;
        function wrap(text, size, bold) {
            ctx.font = `${bold ? 'bold ' : ''}${size * scale}px "${family}", sans-serif`;
            const lines = [];
            if (!text.trim()) return lines;
            for (const paragraph of text.normalize('NFC').replace(/\r\n?/g, '\n').split('\n')) {
                let line = '';
                const width = value => {
                    const units = Array.from(value).reduce((sum, char) =>
                        sum + (/[A-Zmw@%&]/u.test(char) ? 2 : bodyTextUnits(char)), 0);
                    return Math.max(units * size * 0.55 * scale, ctx.measureText(value).width);
                };
                for (const word of paragraph.split(/\s+/u).filter(Boolean)) {
                    if (line && width(`${line} ${word}`) > 980 * scale) {
                        lines.push(line); line = '';
                    }
                    if (line) line += ' ';
                    for (const char of Array.from(word)) {
                        if (line && width(line + char) > 980 * scale) {
                            lines.push(line.trimEnd()); line = '';
                        }
                        line += char;
                    }
                }
                lines.push(line.trimEnd());
            }
            return lines;
        }
        let size = fontSize, headingSize, heading, lines, gap, height;
        do {
            headingSize = Math.round(size * 1.25);
            const headingText = title.normalize('NFC').replace(/\s+/gu, ' ').trim();
            const headingUnits = Array.from(headingText).reduce((sum, char) =>
                sum + (/[A-Zmw@%&]/u.test(char) ? 2 : bodyTextUnits(char)), 0);
            while (headingSize > 24) {
                ctx.font = `bold ${headingSize * scale}px "${family}", sans-serif`;
                if (Math.max(headingUnits * headingSize * 0.55 * scale,
                    ctx.measureText(headingText).width) <= 980 * scale) break;
                headingSize = Math.max(24, headingSize - 2);
            }
            heading = wrap(headingText, headingSize, true);
            lines = wrap(body, size, false);
            gap = heading.length && lines.length ? 48 : 0;
            height = heading.length * headingSize * 1.3 + gap + lines.length * size * 1.3;
            if (height <= 1300 || size <= 24) break;
            size = Math.max(24, size - 2);
        } while (true);
        let y = (1920 - height) / 2;
        for (const [block, blockSize, bold] of [[heading, headingSize, true], [lines, size, false]]) {
            ctx.font = `${bold ? 'bold ' : ''}${blockSize * scale}px "${family}", sans-serif`;
            for (const line of block) {
                if (line) ctx.fillText(line, textAlign === 'left' ? 50 * scale : target.width / 2, (y + blockSize * 1.3 / 2) * scale);
                y += blockSize * 1.3;
            }
            if (bold) y += gap;
        }
    }
    function drawPreview(text, canvas, context, image = backgroundImage, fontId = null, fontSize = 76, intro = false, endingTitle) {
        context.clearRect(0, 0, canvas.width, canvas.height);
        if (!image) return;
        const scale = Math.max(canvas.width / image.naturalWidth, canvas.height / image.naturalHeight);
        const width = image.naturalWidth * scale;
        const height = image.naturalHeight * scale;
        context.drawImage(image, (canvas.width - width) / 2, (canvas.height - height) / 2, width, height);
        context.fillStyle = intro ? 'rgba(0, 0, 0, 0.58)' : 'rgba(0, 0, 0, 0.45)';
        context.fillRect(0, 0, canvas.width, canvas.height);
        context.fillStyle = '#fff';
        context.textAlign = !intro && draft.endingTextAlign === 'left' ? 'left' : 'center';
        context.textBaseline = 'middle';
        if (!intro && endingTitle !== undefined) {
            const family = fontFamilies[fontId || fontSelect.value] || fontFamilies['nanum-gothic'];
            drawEndingText(endingTitle, text, canvas, context, family, fontSize, draft.endingTextAlign);
            return;
        }
        // Render coordinates use the 1080px-wide frame; new ending bodies default to 76px.
        let size = fontSize * canvas.width / 1080;
        let lines;
        do {
            const family = fontFamilies[fontId || fontSelect.value] || fontFamilies['nanum-gothic'];
            context.font = `${size}px "${family}", sans-serif`;
            lines = [];
            for (const paragraph of text.normalize('NFC').replace(/\r\n?/g, '\n').split('\n')) {
                let line = '';
                for (const char of paragraph) {
                    if (line && context.measureText(line + char).width > canvas.width * 0.78) {
                        lines.push(line); line = '';
                    }
                    line += char;
                }
                lines.push(line);
            }
            if (lines.length * size * 1.55 <= canvas.height * 0.8 || size <= 1) break;
            size *= 0.9;
        } while (true);
        lines.forEach((line, index) => {
            if (line) context.fillText(line, canvas.width / 2,
                canvas.height / 2 + (index - (lines.length - 1) / 2) * size * 1.55);
        });
        if (intro) {
            const sx = canvas.width / 1080;
            const sy = canvas.height / 1920;
            context.fillStyle = '#fff';
            for (const y of [70, 220]) context.fillRect(80 * sx, y * sy, 920 * sx, sy);
            const family = fontFamilies[fontId || fontSelect.value] || fontFamilies['nanum-gothic'];
            context.font = `${48 * sx}px "${family}", sans-serif`;
            context.textBaseline = 'alphabetic';
            context.textAlign = 'left';
            context.fillText(introChurchName, 96 * sx, 170 * sy, 500 * sx);
            context.textAlign = 'right';
            const date = form.elements.sourcePublishedDate.value;
            if (date) context.fillText(date.replace(/-/g, "."), 984 * sx, 170 * sy);
        }
    }
    // Parse only at import, never when restoring or saving an edited draft.
    function importVideo(video) {
        let title = video.title.trim();
        let date = publishedDateInSeoul(video.publishedAt);
        const prefix = /^(\d{2})(\d{2})(\d{2})\s+/.exec(title);
        if (prefix) {
            const iso = `20${prefix[1]}-${prefix[2]}-${prefix[3]}`;
            const day = new Date(`${iso}T00:00:00Z`);
            if (Number.isFinite(day.getTime()) && day.toISOString().slice(0, 10) === iso) {
                date = iso;
                title = title.slice(prefix[0].length);
            }
        }
        form.elements.title.value = Array.from(title).slice(0, 100).join('');
        form.elements.youtubeUrl.value = video.youtubeUrl;
        form.elements.sourcePublishedDate.value = date;
        changed(); previewIntro(); sourceFields(); refreshBodyHeaders();
    }
    function publishedDateInSeoul(value) {
        if (typeof value !== 'string' || !value.trim()) return '';
        const date = new Date(value);
        if (!Number.isFinite(date.getTime())) return '';
        const parts = new Intl.DateTimeFormat('en-US', {
            timeZone:'Asia/Seoul', year:'numeric', month:'2-digit', day:'2-digit'
        }).formatToParts(date);
        const part = type => parts.find(item => item.type === type).value;
        return `${part('year')}-${part('month')}-${part('day')}`;
    }
    const $ = id => document.getElementById(id);
    let draft = {};
    let editorOpen = false;
    let projectGeneration = 0;
    const captionSavers = new Map();
    const captionDisplays = new Map();
    let activeCaptionEditor = null;
    window.addEventListener('resize', () => captionDisplays.forEach(refresh => refresh()));
    let step = 1;
    let initialized = false;
    let busy = false;
    let revision = 0;
    let savedRevision = 0;
    let saving = Promise.resolve();
    let pendingSaves = 0;
    let aiConfigured = false;
    let telegramReviewConfigured = false;
    let selected = null;
    let candidateKey = '';
    const unsavedCaptions = new Set();
    const reviewSpeeds = [1, 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 1.8];
    const validSpeed = value => reviewSpeeds.includes(Number(value));
    let queueLoading = false;
    let completedPreviewId = '';
    let youtubeUploadConfigured = false;
    let finalizing = false;
    let musicReason = '';
    let musicCatalog = [{id:'none',label:'음악 없음'}];
    let savedMusicTrack = null;
    const endpoint = '/DKEngine/shorts-queue.php';
    const deepLinkProjectId = (window.location?.search || '').match(/(?:^|[?&])(?:projectId|project|shortsProject)=([a-f0-9]{32})(?:&|$)/)?.[1] || null;
    const preparationLabels = {analysis:'AI 설교 분석 중', recommendation:'AI 추천 장면 1개 선택 중',
        design:'설교에 맞는 디자인·엔딩 준비 및 저장 중', ready:'검수 준비 완료 · 직접 확인 후 최종 제작을 눌러 주세요.',
        failed:'검수 준비 실패 · 기존 편집은 유지됩니다.', stale:'편집 내용이 변경되어 자동 적용을 중단했습니다.', cancelled:'검수 준비가 중단되었습니다.'};
    const preparationPending = () => ['analysis','recommendation','design'].includes(draft.reviewPreparation?.state);
    function updatePreparation() {
        const prep = draft.reviewPreparation;
        $('shorts-preparation').hidden = !prep;
        $('shorts-preparation-status').textContent = prep ? (preparationLabels[prep.state] || '') : '';
        $('shorts-preparation-detail').textContent = prep?.error || (preparationPending()
            ? '창을 닫아도 서버에서 계속 진행합니다. 완료하면 텔레그램으로 알려드립니다. 최종 영상 제작·업로드는 자동 실행하지 않습니다.' : '');
        $('shorts-preparation-cancel').hidden = !preparationPending();
        $('shorts-preparation-cancel').disabled = busy;
        $('shorts-preparation-retry').hidden = !['failed','stale','cancelled'].includes(prep?.state);
        $('shorts-preparation-retry').disabled = busy || currentJob?.status !== 'awaiting_selection' || Number(draft.aiDesignUsed || 0) >= 5;
    }
    const texts = () => Array.from(slides.children, row => row.cardText());
    const endingTitles = () => Array.from(slides.children, row => row.cardTitle());
    function changed() {
        revision++;
        $('shorts-draft-status').textContent = '변경사항 저장 대기…';
        $('shorts-project-title').textContent = form.elements.title.value.trim() || '새 쇼츠 제작';
    }
    let currentJob = null;
    function canVisit(target) {
        if (target === 1 || target === 3) return true;
        if (!draft.id || currentJob?.id !== draft.id) return false;
        if (target === 3) return true;
        if (['rendering', 'completed'].includes(currentJob.status)) return true;
        if (currentJob.status !== 'awaiting_selection' || selected?.candidateIds.length !== 1 || unsavedCaptions.size) return false;
        return target === 2 || target === 4;
    }
    const editRoutes = [
        ['장면 선택', 3, 'scene'], ['자막 수정', 3, 'captions'], ['디자인', 2, 'design'],
        ['음악', 2, 'music'], ['미리보기', 4, 'preview']
    ];
    if (window.adminAutomation === true) {
        window.openShortsAutomationEdit = async sourceId => {
            if (busy || !initialized) throw new Error('다른 작업이 끝나면 다시 시도해 주세요.');
            busy = true;
            try {
                await saveBeforeLeaving();
                const result = await post('reeditAutomation', {sourceId});
                createStatus.textContent = '';
                applyProject(result.draft); showEditor(true); selectSubTab(0);
                $('shorts-edit-state').focus();
                await refreshQueue();
            } finally { busy = false; updateNavigation(); }
        };
        for (const [label, target, route] of editRoutes) {
            const button = node('button', 'shorts-button', label); button.type = 'button';
            button.addEventListener('click', () => {
                if (button.disabled || busy || !canVisit(target)) return;
                setStep(target);
                if (route === 'captions') $('shorts-candidates').querySelector('.selected .shorts-caption-editor button')?.click();
                else if (route === 'music') $('shorts-music-summary').click();
                else $(route === 'scene' ? 'shorts-candidates' : `shorts-step-${target}`).scrollIntoView({block:'start'});
            });
            $('shorts-edit-buttons').append(button);
        }
    }
    function updateEditRoutes() {
        if (window.adminAutomation !== true) return;
        const show = draft.cloneFromAutomation === true && !['rendering','completed'].includes(currentJob?.status);
        $('shorts-edit-routes').hidden = !show;
        if (!show) return;
        const ready = canVisit(2);
        $('shorts-edit-state').textContent = ready
            ? `자동 제작 편집본 · 장면 ${selected.candidateIds[0]} 선택 · 원본 보존`
            : unsavedCaptions.size ? '수정한 자막을 먼저 저장해 주세요.'
            : ['failed','canceled'].includes(currentJob?.status) ? '편집 자료를 열지 못했습니다. 작업 상태를 확인해 주세요.'
            : '선택한 장면과 자막을 복원하고 있습니다…';
        editRoutes.forEach(([, target, route], index) => {
            const button = $('shorts-edit-buttons').children[index];
            button.disabled = busy || !ready;
            button.setAttribute('aria-current', String(step === target && !['captions','music'].includes(route)));
        });
    }
    function updateNavigation() {
        updateEditRoutes();
        for (let index = 1; index <= 4; index++) {
            const button = $(`shorts-go-${index}`);
            button.disabled = !initialized || busy || !canVisit(index);
            button.title = button.disabled ? '앞 단계의 준비를 먼저 완료해 주세요.' : '이 단계로 이동';
        }
        $('shorts-next-final').disabled = !canVisit(4);
        const completed = currentJob?.status === 'completed';
        $('shorts-submit').textContent = currentJob?.status === 'rendering' ? '최종 영상 제작 중…' : '최종 영상 제작 시작';
        $('shorts-submit').disabled = busy || currentJob?.rerenderPending || (!completed && (preparationPending() || !canVisit(4) || currentJob?.status !== 'awaiting_selection'));
        $('shorts-body-preparation').hidden = currentJob?.status !== 'awaiting_selection';
        $('shorts-body-render').hidden = true;
        const selectedIndex = currentJob?.candidates?.findIndex(candidate => selected?.candidateIds.includes(candidate.id)) ?? -1;
        $('shorts-body-selection').textContent = selectedIndex >= 0
            ? `${['첫 번째', '두 번째', '세 번째'][selectedIndex] || (selectedIndex + 1) + '번째'} 영상이 선택되었습니다.`
            : '아직 영상이 선택되지 않았습니다.';
        updateAiEnding();
        updatePreparation();
        refreshMusicSummary();
        $('shorts-music-summary').disabled = !selected || busy;
        $('shorts-navigation-panel').classList.toggle('shorts-analysis-launch', step === 3);
        const sourceReady = draft.sourceReady === true || (currentJob && currentJob.id === draft.id
            && ['source_ready','awaiting_selection','completed'].includes(currentJob.status));
        const working = currentJob && currentJob.id === draft.id && ['queued','analyzing'].includes(currentJob.status);
        $('shorts-start-analysis').hidden = step !== 3;
        $('shorts-download-source').hidden = step !== 3;
        $('shorts-analysis-count').hidden = step !== 3;
        $('shorts-send-telegram').disabled = busy || !telegramReviewConfigured || preparationPending()
            || currentJob?.status !== 'awaiting_selection' || !selected
            || unsavedCaptions.size > 0;
        $('shorts-start-analysis').disabled = busy || preparationPending() || working || !sourceReady || !aiConfigured || Number(draft.analysisUsed || 0) >= 5;
        $('shorts-start-analysis').textContent = Number(draft.analysisUsed || 0) ? 'AI 재분석·검수 준비' : 'AI 분석·검수 준비';
        const restoringSource = !!draft.cloneFromJobId && !!draft.id;
        $('shorts-download-source').hidden = step !== 3 || sourceReady || restoringSource;
        $('shorts-download-source').disabled = busy || working || sourceReady || restoringSource;
        $('shorts-download-source').textContent = sourceReady
            ? (restoringSource ? '✓ 기존 원본 재사용' : '✓ 영상 다운로드 완료')
            : restoringSource
                ? (currentJob?.status === 'failed' ? '기존 원본 복원 실패' : '기존 원본·분석 복원 중…')
                : working && currentJob.requestPhase === 'download' ? '영상 다운로드 중…' : '영상 다운로드';
        $('shorts-analysis-count').textContent = `AI 분석 ${Number(draft.analysisUsed || 0)}/5회`;
        const history = $('shorts-analysis-history');
        const historyKey = JSON.stringify([draft.id, draft.analysisHistory || []]);
        if (history.dataset.key !== historyKey) {
            history.dataset.key = historyKey;
            const entries = draft.analysisHistory || [];
            history.replaceChildren(...(entries.length ? entries.map(item => {
                const selected = item.id === draft.id;
                const button = node('button', `shorts-button${selected ? ' primary' : ''}`, `분석 ${item.batch}`);
                button.type = 'button';
                button.dataset.analysisId = item.id;
                button.setAttribute('aria-pressed', String(selected));
                button.addEventListener('click', () => {
                    if (!button.disabled) task(button, () => selectAnalysis(item.id));
                });
                return button;
            }) : [node('span', 'shorts-muted', '분석 이력 없음')]));
        }
        history.querySelectorAll('button').forEach(button => { button.disabled = busy; });
        $('shorts-navigation-help').textContent = step === 1
            ? '다음을 누르면 입력 내용을 저장하고 AI 장면 선택으로 이동합니다.'
            : step === 3 ? (sourceReady
                ? ('기존 원본과 분석 후보를 재사용합니다. 후보를 선택하거나 추가 AI 분석을 진행할 수 있습니다.'
                    + (draft.unavailableAnalyses > 0 ? ` 이전에 삭제된 분석 ${draft.unavailableAnalyses}회는 복원할 수 없습니다.` : ''))
                : restoringSource ? '기존 원본·분석 후보 복원 중입니다. 재다운로드나 AI 분석 없이 완료 후 자동 표시됩니다.'
                : '먼저 영상을 다운로드하세요. 다운로드 완료 후 AI 분석을 누르면 후보 3개가 만들어집니다. 프로젝트당 총 5회이며 이전 분석을 다시 열 수 있습니다.')
            : step === 2 ? ''
            : '최종 영상 제작 시작을 눌러야 제작됩니다. 완료 후 이 화면에서 전체 영상을 확인하세요.';
    }
    function setStep(next, persist = true) {
        stopSequence();
        step = next;
        for (let index = 1; index <= 4; index++) {
            $(`shorts-step-${index}`).hidden = index !== step;
            $(`shorts-step-actions-${index}`).hidden = index !== step;
            $(`shorts-step-label-${index}`).setAttribute('aria-current', index === step ? 'step' : 'false');
        }
        updateNavigation();
        if (persist) changed();
        if (next === 4 && initialized) prepareSequence();
    }
    for (let index = 1; index <= 4; index++) {
        $(`shorts-go-${index}`).addEventListener('click', () => {
            if (!initialized || busy || !canVisit(index)) return;
            setStep(index);
            if (index === 3 && sourceType() === 'youtube' && !['rendering','completed'].includes(currentJob?.status)) return task($('shorts-go-3'), async () => {
                await saveDraft(false, true);
                await refreshQueue();
            });
        });
    }
    // Legacy uploaded drafts stay usable, but new source input is URL-only.
    const sourceType = () => draft.sourceType !== 'youtube' && draft.sourceUploaded && !form.elements.youtubeUrl.value.trim() ? 'upload' : 'youtube';
    function validYoutubeUrl(value) {
        try {
            const url = new URL(value);
            if (!['https:', 'http:'].includes(url.protocol) || url.username || url.password || url.port || url.searchParams.has('list')) return false;
            const host = url.hostname.toLowerCase();
            const id = host === 'youtu.be' ? url.pathname.slice(1)
                : ['youtube.com', 'www.youtube.com', 'm.youtube.com'].includes(host)
                    ? url.pathname === '/watch' ? url.searchParams.get('v') : url.pathname.startsWith('/shorts/') ? url.pathname.slice(8) : '' : '';
            return /^[A-Za-z0-9_-]{11}$/.test(id || '');
        } catch (_) { return false; }
    }
    function sourceFields() {
        $('shorts-source-status').textContent = sourceType() === 'upload'
            ? `서버에 원본 저장됨: ${draft.sourceName || '원본 영상'} · 링크 입력 시 원본을 교체합니다.`
            : '';
    }
    let latestGeneration = 0;
    const latestButton = $('shorts-load-latest');
    latestButton.addEventListener('click', () => {
        if (!initialized || busy || pendingSaves || latestButton.disabled) return;
        return loadLatest(true);
    });
    const videoDialog = $('shorts-video-dialog');
    $('shorts-video-close').addEventListener('click', () => videoDialog.close());
    $('shorts-video-list').addEventListener('click', async () => {
        if (!initialized || busy || pendingSaves) return;
        const items = $('shorts-video-items');
        const status = $('shorts-video-status');
        items.replaceChildren();
        status.textContent = '최신 영상 목록을 불러오는 중…';
        videoDialog.showModal();
        try {
            const data = await request('/DKEngine/shorts-videos.php');
            if (!Array.isArray(data.items) || !data.items.length) throw new Error('영상 목록이 없습니다.');
            for (const video of data.items.slice(0, 30)) {
                if (typeof video.title !== 'string' || !video.title.trim()
                    || !/^https:\/\/www\.youtube\.com\/watch\?v=[A-Za-z0-9_-]{11}$/.test(video.youtubeUrl)) {
                    throw new Error('영상 목록 응답이 올바르지 않습니다.');
                }
            }
            status.textContent = `최근 영상 ${Math.min(data.items.length, 30)}개입니다(최대 30개). 선택하면 제목·날짜·링크가 입력됩니다.`;
            for (const video of data.items.slice(0, 30)) {
                const button = document.createElement('button');
                button.type = 'button'; button.className = 'shorts-button';
                button.style.cssText = 'text-align:left;white-space:normal;padding:16px;line-height:1.6';
                button.textContent = `▶ ${video.title} · ${publishedDateInSeoul(video.publishedAt)}`;
                button.addEventListener('click', async () => {
                    if (busy || pendingSaves) return;
                    latestGeneration++;
                    latestButton.disabled = false;
                    importVideo(video);
                    videoDialog.close();
                    await saveDraft();
                });
                items.appendChild(button);
            }
        } catch (error) {
            items.replaceChildren(); status.textContent = error.message;
        }
    });
    async function loadLatest(explicit = false) {
        const generation = ++latestGeneration;
        latestButton.disabled = true;
        const version = revision;
        const eligible = !draft.id && !draft.sourceUploaded && !draft.title && !draft.youtubeUrl
            && !draft.sourcePublishedDate && !form.elements.sourcePublishedDate.value
            && !form.elements.title.value && !form.elements.youtubeUrl.value;
        const status = $('shorts-latest-status');
        status.textContent = '순천더교회 최신 영상 확인 중…';
        try {
            const video = await request('/DKEngine/shorts-latest.php');
            if (generation !== latestGeneration) return;
            if (!video || typeof video.title !== 'string' || !video.title.trim()
                || !/^https:\/\/www\.youtube\.com\/watch\?v=[A-Za-z0-9_-]{11}$/.test(video.youtubeUrl)) {
                throw new Error('최신 영상 응답이 올바르지 않습니다.');
            }
            if (version === revision && !busy && !pendingSaves
                && (explicit || (eligible && !form.elements.title.value && !form.elements.youtubeUrl.value))) {
                importVideo(video);
                if (explicit) await saveDraft();
                if (generation === latestGeneration) {
                    status.textContent = '순천더교회 최신 영상의 링크와 제목을 불러왔습니다. 필요하면 수정해 주세요.';
                }
            } else status.textContent = '기존 초안과 입력 내용을 유지했습니다. 링크와 제목을 직접 수정할 수 있습니다.';
        } catch (error) {
            if (generation === latestGeneration) status.textContent = `${error.message} 링크와 제목을 직접 입력해 주세요.`;
        } finally {
            if (generation === latestGeneration) latestButton.disabled = false;
        }
    }
    let storyboardOrder = [];
    const storyboard = $('shorts-storyboard');
    const introCard = $('shorts-intro-preview-panel');
    const bodyCard = $('shorts-body-card');
    const musicDialog = $('shorts-music-dialog');
    const musicAudio = $('shorts-music-audio');
    const musicStart = $('shorts-music-start');
    const musicRange = $('shorts-music-range');
    const musicVolumeInput = $('shorts-music-volume');
    const musicVolumeRange = $('shorts-music-volume-range');
    const musicDurations = new Map();
    let musicEdit = null;
    let measuredBody = null;
    const positiveSeconds = value => typeof value === 'number' && Number.isFinite(value) && value > 0;
    function musicOffset(value) {
        if (!['number', 'string'].includes(typeof value) || String(value).trim() === '') return null;
        const seconds = Number(value);
        return Number.isFinite(seconds) && seconds >= 0 && seconds <= 86400 ? seconds : null;
    }
    function musicVolume(value) {
        if (!['number', 'string'].includes(typeof value) || String(value).trim() === '') return null;
        const volume = Number(value);
        return Number.isFinite(volume) && volume >= 0 && volume <= 1 ? volume : null;
    }
    function selectedMusicVolume(selection = selected) {
        return musicVolume(selection && Object.prototype.hasOwnProperty.call(selection, 'musicVolume')
            ? selection.musicVolume : 0.25);
    }
    function musicPercent() {
        if (String(musicVolumeInput.value).trim() === '') return null;
        return musicVolume(Number(musicVolumeInput.value) / 100);
    }
    function bodyTimingKey() {
        return selected ? JSON.stringify([draft.id, selected.candidateIds, Number(selected.speed),
            selected.removeSilence ?? true, selected.captionsRevision ?? 0]) : '';
    }
    function musicTrack(id) {
        return musicCatalog.find(track => track.id === id)
            || (savedMusicTrack?.id === id ? savedMusicTrack : undefined);
    }
    const musicGainNodes = new WeakMap();
    let musicAudioContext = null;
    function musicLevel(selection) {
        const manual = selectedMusicVolume(selection) ?? 0;
        const speech = currentJob?.candidates?.find(candidate => candidate.id === selected?.candidateIds[0])?.speechLoudnessDb;
        const music = musicTrack(selection?.musicId)?.loudnessDb;
        const measured = [speech, music].every(value => typeof value === 'number' && Number.isFinite(value));
        const raw = measured && manual !== 0 ? 10 ** ((speech - 3 - music) / 20) * (manual / 0.25) : manual;
        return {manual, measured, gain:Math.min(4, raw), capped:raw > 4};
    }
    function applyMusicLevel(audio, selection) {
        const level = musicLevel(selection);
        const graph = musicGainNodes.get(audio);
        const amplified = graph && musicAudioContext?.state === 'running';
        const suspended = graph && !amplified;
        const limited = level.gain > 1 && !amplified;
        const gain = limited ? level.manual : level.gain;
        if (graph) { graph.gain.value = gain; audio.volume = 1; }
        else audio.volume = gain;
        const percent = Math.round(level.manual * 1000) / 10;
        const status = suspended ? '브라우저 오디오 일시 정지 · 재생 버튼을 눌러 주세요'
            : !level.measured ? '측정 정보 없음 · 자동 기준 사용 불가 · 기존 수동 음량'
            : limited ? '브라우저 증폭 사용 불가 · 자동 기준 미적용 · 기존 수동 음량'
            : `선택한 말소리 기준 자동 보정${level.capped ? ' · 최대 4배 제한' : ' · 기본 25% = −3dB'}`;
        return `${status} · 수동 ${percent}%${level.manual === 0 ? ' · 음소거' : ''}`;
    }
    // Called only by explicit user controls, never metadata/polling/autoplay events.
    // Keep one source per element: disconnecting/recreating MediaElementSource is invalid.
    function activateMusicGain(audio, selection, refresh) {
        if (musicLevel(selection).gain <= 1 && !musicGainNodes.has(audio)) return;
        const Context = window.AudioContext || window.webkitAudioContext;
        if (!Context) return;
        try {
            musicAudioContext ||= new Context();
            const ready = () => {
                if (musicAudioContext.state !== 'running') return;
                if (!musicGainNodes.has(audio)) {
                    const gain = musicAudioContext.createGain();
                    const source = musicAudioContext.createMediaElementSource(audio);
                    source.connect(gain); gain.connect(musicAudioContext.destination);
                    musicGainNodes.set(audio, gain);
                }
                refresh();
            };
            if (musicAudioContext.state === 'running') ready();
            else Promise.resolve(musicAudioContext.resume()).then(ready).catch(() => refresh());
        } catch (_) { refresh(); /* Native volume remains the conservative fallback. */ }
    }
    function refreshMusicLevel() {
        if (musicEdit) $('shorts-music-level-status').textContent = musicEdit.musicId === 'none'
            ? '배경음악 없음' : applyMusicLevel(musicAudio, musicEdit);
    }
    function musicDuration(track) {
        const seconds = musicDurations.get(track?.id) ?? track?.durationSeconds;
        return positiveSeconds(seconds) ? seconds : null;
    }
    function musicTime(seconds) {
        if (!Number.isFinite(seconds)) return '확인 중';
        const tenths = Math.round(seconds * 10);
        return `${Math.floor(tenths / 600)}:${((tenths % 600) / 10).toFixed(1).padStart(4, '0')}`;
    }
    function expectedDuration() {
        const candidate = currentJob?.candidates?.find(item => selected?.candidateIds.includes(item.id));
        if (!candidate || !positiveSeconds(candidate.durationSeconds) || !validSpeed(selected?.speed)) return null;
        const measured = measuredBody?.key === bodyTimingKey() && positiveSeconds(measuredBody.seconds);
        const body = measured ? measuredBody.seconds : candidate.durationSeconds / Number(selected.speed);
        const rows = Array.from(slides.children);
        const active = [];
        for (const token of storyboardOrder) {
            if (token === 'intro' && introEnabled.checked) {
                active.push({duration:introStyle.durationSeconds, effect:introStyle.transition ?? transitionEffect});
            } else if (token === 'body') {
                active.push({duration:body, effect:transitionEffect});
            } else if (token.startsWith('ending-') && endingEnabled.checked) {
                const row = rows[Number(token.slice(7))];
                if (row?.hasContent()) {
                    active.push({duration:row.durationSeconds() ?? endingDurationSeconds, effect:row.transition() ?? transitionEffect});
                }
            }
        }
        const overlaps = active.slice(0, -1).filter(item => item.effect !== 'none').length * 0.4;
        return {seconds:active.reduce((sum, item) => sum + Number(item.duration), 0) - overlaps,
            measured, body, overlaps};
    }
    function refreshMusicSummary() {
        const track = musicTrack(selected?.musicId ?? 'none');
        const volume = selectedMusicVolume();
        const text = !track ? `저장된 음악 (${selected?.musicId}) · 현재 목록에서 확인할 수 없음 · 음악 선택에서 새로고침하세요`
            : track.id === 'none' ? '배경음악 없음 · 음악 선택에서 곡을 적용하세요'
            : `${track.label} · ${musicTime(musicOffset(selected?.musicStartSeconds ?? 0))}부터 · 음량 ${volume === null ? '확인 필요' : Math.round(volume * 1000) / 10 + '%'}${volume === 0 ? ' · 음소거' : ''}`;
        $('shorts-music-summary').textContent = text;
        $('shorts-body-music-summary').textContent = text;
    }
    function stopMusic() {
        musicAudio.pause(); musicAudio.removeAttribute('src'); musicAudio.load();
    }
    function closeMusic() {
        musicEdit = null; stopMusic(); musicStart.disabled = true; musicDialog.close();
    }
    function refreshMusicWindow() {
        if (!musicEdit) return;
        const track = musicTrack(musicEdit.musicId);
        const duration = musicDuration(track);
        const offset = musicOffset(musicStart.value);
        const noMusic = !track || track.id === 'none';
        const volume = musicPercent();
        const invalid = !track ? '사용 가능한 음악을 선택해 주세요.'
            : volume === null ? '음량은 0~100%의 유효한 숫자로 입력해 주세요.'
            : offset === null ? '시작 위치는 0~86400초의 유효한 숫자로 입력해 주세요.'
            : !noMusic && duration !== null && offset >= duration ? `시작 위치는 곡 길이 ${musicTime(duration)}보다 작아야 합니다.` : '';
        $('shorts-music-error').textContent = invalid;
        $('shorts-music-apply').disabled = !!invalid || !selected;
        musicStart.disabled = noMusic;
        musicVolumeInput.disabled = noMusic;
        musicVolumeRange.disabled = noMusic;
        if (volume !== null) {
            musicEdit.musicVolume = volume;
            musicVolumeRange.value = String(volume * 100);
            refreshMusicLevel();
        }
        musicRange.disabled = noMusic || duration === null;
        musicRange.max = String(duration === null ? 0 : Math.min(86400, Math.max(0, duration - 0.001)));
        if (!invalid) musicRange.value = String(offset);
        $('shorts-music-use-position').disabled = noMusic || duration === null;
        musicAudio.hidden = noMusic;
        const timing = expectedDuration();
        $('shorts-music-duration').textContent = timing
            ? `예상 최종 길이 ${musicTime(timing.seconds)} · 본편 ${musicTime(timing.body)} (${timing.measured ? '처리 후 실측' : '처리 전 추정 · 무음 제거 결과 미반영'}) · 활성 카드 전환 겹침 ${timing.overlaps.toFixed(1)}초 반영`
            : '장면을 선택하면 활성 인트로·본편·엔딩의 예상 최종 길이를 표시합니다.';
        $('shorts-music-window').textContent = noMusic ? '배경음악 없이 본편 원음만 사용합니다.'
            : invalid ? '입력한 시작 위치와 음량을 확인해 주세요. 자동으로 보정하지 않습니다.'
            : duration === null ? `${musicTime(offset)}부터 · 곡 길이 확인 전에는 사용 구간과 반복 여부를 확정할 수 없습니다.`
            : `${musicTime(offset)} → ${musicTime(Math.min(duration, offset + (timing?.seconds ?? duration)))} · 곡 길이 ${musicTime(duration)} · 남은 음악 ${musicTime(duration - offset)}`;
        const loops = !noMusic && !invalid && duration !== null && timing && duration - offset < timing.seconds;
        $('shorts-music-warning').hidden = !loops;
        $('shorts-music-warning').textContent = loops
            ? '선택한 시작점 이후 음악이 최종 영상보다 짧습니다. 최종 제작에서는 음악을 반복해 끝까지 채웁니다.' : '';
    }
    function seekMusic() {
        const offset = musicOffset(musicStart.value);
        const duration = musicDuration(musicTrack(musicEdit?.musicId));
        if (offset !== null && duration !== null && offset < duration) {
            try { musicAudio.currentTime = offset; } catch (_) { /* Metadata may not be loaded yet. */ }
        }
    }
    function chooseMusic(id, reset = true) {
        const track = musicTrack(id);
        if (!musicEdit) return;
        if (!track) {
            stopMusic();
            $('shorts-music-license').textContent = `저장된 음악 (${id})을 현재 목록에서 확인할 수 없습니다. 다른 곡을 선택하거나 목록을 새로고침하세요.`;
            refreshMusicWindow(); showMusicMaintenance(); return;
        }
        stopMusic(); musicEdit.musicId = id;
        if (reset) musicEdit.musicStartSeconds = 0;
        musicStart.value = String(musicEdit.musicStartSeconds);
        $('shorts-music-list').querySelectorAll('button[data-music-id]').forEach(button => {
            button.setAttribute('aria-pressed', String(button.dataset.musicId === id));
        });
        $('shorts-music-license').textContent = id === 'none' ? (musicReason || '음악 없음')
            : track.provenance?.type === 'ai-generated'
                ? `${track.label} · AI 생성 · OpenRouter / Google Lyria · CC0 아님 · 제공자 이용 조건 적용 · ${track.licenseUrl}`
                : `${track.label} · ${track.license || '라이선스 확인 음원'} · ${track.attribution || '출처 표시 의무 없음'}`;
        if (id !== 'none') {
            musicAudio.src = `/DKEngine/shorts-music.php?id=${encodeURIComponent(id)}`; musicAudio.load();
        }
        refreshMusicWindow();
        showMusicMaintenance();
        activateMusicGain(musicAudio, musicEdit, refreshMusicLevel);
    }
    let musicMaintenance = null, musicMaintenanceBusy = false;
    function renderMusicLibrary() {
        $('shorts-music-list').replaceChildren();
        const count = musicCatalog.filter(track => track.id !== 'none').length;
        $('shorts-music-catalog-status').textContent = count
            ? `사용 가능한 음악 ${count}곡 · 선택/듣기는 프로젝트를 변경하지 않습니다.`
            : '현재 사용 가능한 음악이 없습니다. 새 음악 추가·다운로드 또는 목록 새로고침을 이용하세요.';
        for (const track of musicCatalog) {
            const row = node('div', 'shorts-music-row');
            const duration = musicDuration(track);
            const button = node('button', 'shorts-button shorts-music-track',
                track.label + (track.provenance?.type === 'ai-generated' ? ' · AI 생성 · CC0 아님' : '')
                    + (duration === null ? '' : ` · ${musicTime(duration)}`));
            button.type = 'button'; button.dataset.musicId = track.id;
            button.setAttribute('aria-pressed', String(track.id === musicEdit?.musicId));
            button.addEventListener('click', () => chooseMusic(track.id));
            row.append(button);
            if (track.id !== 'none') {
                const listen = node('button', 'shorts-button', '듣기');
                listen.type = 'button'; listen.setAttribute('aria-label', `${track.label} 미리 듣기`);
                listen.addEventListener('click', () => {
                    if (!musicEdit) return;
                    chooseMusic(track.id, musicEdit.musicId !== track.id);
                    activateMusicGain(musicAudio, musicEdit, refreshMusicLevel);
                    musicAudio.play().catch(() => {
                        $('shorts-music-error').textContent = '재생을 시작하지 못했습니다. 아래 재생 버튼 또는 로그인 상태를 확인해 주세요.';
                    });
                });
                const remove = node('button', 'shorts-button', '삭제');
                remove.type = 'button'; remove.dataset.deleteMusicId = track.id;
                remove.setAttribute('aria-label', `${track.label} 보관함에서 삭제`);
                remove.addEventListener('click', () => maintainMusic('delete', track.id));
                row.append(listen, remove);
            }
            $('shorts-music-list').append(row);
        }
        showMusicMaintenance();
    }
    function showMusicMaintenance() {
        const operation = musicMaintenance?.operation;
        const pending = ['queued','processing'].includes(operation?.status);
        const deleteDisabled = musicMaintenanceBusy || pending || musicMaintenance?.deletionConfigured !== true;
        $('shorts-music-more').disabled = musicMaintenanceBusy || pending || musicMaintenance?.configured !== true;
        $('shorts-music-generate').disabled = musicMaintenanceBusy || pending || musicMaintenance?.generationConfigured !== true;
        $('shorts-music-generation-status').textContent = musicMaintenance?.generationConfigured === true
            ? 'AI 음악 생성 연결됨 · 생성 버튼을 누르면 예상 비용을 확인합니다.'
            : 'AI 음악 생성은 서버 준비 및 이용 조건 확인 후 사용할 수 있습니다.';
        $('shorts-music-refresh').disabled = musicMaintenanceBusy;
        $('shorts-music-delete').disabled = deleteDisabled || !musicEdit || musicEdit.musicId === 'none' || !musicTrack(musicEdit.musicId);
        $('shorts-music-list').querySelectorAll('[data-delete-music-id]').forEach(button => { button.disabled = deleteDisabled; });
        const action = operation?.action === 'delete' ? '삭제' : operation?.action === 'generate' ? 'AI 생성' : '추가 다운로드';
        $('shorts-music-maintenance-status').textContent = pending
            ? `음악 ${action} ${operation.status === 'queued' ? '대기' : '진행'} 중입니다. 창을 닫아도 서버에서 계속 진행합니다.`
            : operation?.status === 'failed' ? operation.error || '음악 작업에 실패했습니다. 기존 선택은 유지됩니다.'
            : operation?.status === 'completed' ? `음악 ${action} 완료 · 최신 목록 ${musicCatalog.filter(track => track.id !== 'none').length}곡 · 곡을 선택해 들어 보세요.`
            : !musicMaintenance ? '음악 보관함 상태를 확인하는 중입니다.'
            : musicMaintenance.configured === false ? '추가 다운로드는 서버 준비 후 사용할 수 있습니다.'
            : musicMaintenance.deletionConfigured !== true ? '안전한 음악 삭제는 서버의 전체 저장 경로 잠금 확인 후 사용할 수 있습니다.'
            : '새 음원은 검증 후 목록에 추가됩니다. 사용 중인 음악의 삭제는 서버에서 차단합니다.';
    }
    async function refreshMusicLibrary() {
        const data = await request('/DKEngine/shorts-music-library.php');
        if (typeof data.configured !== 'boolean' || typeof data.deletionConfigured !== 'boolean'
            || (data.generationConfigured !== undefined && typeof data.generationConfigured !== 'boolean')
            || !Array.isArray(data.items) || !data.items.every(item => item && typeof item.id === 'string'
                && /^(none|[a-z0-9][a-z0-9_-]{0,79})$/.test(item.id) && typeof item.label === 'string')
            || !data.items.some(item => item.id === 'none')
            || new Set(data.items.map(item => item.id)).size !== data.items.length) {
            throw new Error('음악 목록 응답을 확인할 수 없습니다. 기존 선택은 유지됩니다.');
        }
        musicMaintenance = data;
        if (Array.isArray(data.items) && data.items.some(item => item.id === 'none')) {
            musicCatalog = data.items;
            if (musicEdit) {
                renderMusicLibrary();
                if (!musicTrack(musicEdit.musicId)) chooseMusic(musicEdit.musicId, false);
                else refreshMusicWindow();
            }
            refreshMusicSummary();
        }
        showMusicMaintenance();
    }
    async function maintainMusic(action, requestedMusicId = musicEdit?.musicId) {
        if (musicMaintenanceBusy || ['queued','processing'].includes(musicMaintenance?.operation?.status)) return;
        if (!['collect','delete','generate'].includes(action)) return;
        if (action === 'generate' && (musicMaintenance?.generationConfigured !== true
            || !window.confirm('AI 음악 1곡을 생성할까요? 밝고 따뜻한 현대적 설교 배경 연주곡이며 보컬은 없습니다. OpenRouter 제공자 표시 가격 기준 예상 US$0.08/곡으로 실제 청구액을 보장하지 않습니다. AI 생성 음원은 CC0가 아니며 제공자 이용 조건이 적용됩니다. 자동 재생하거나 현재 프로젝트 음악을 바꾸지 않습니다.'))) return;
        const musicId = requestedMusicId;
        const track = musicTrack(musicId);
        if (action === 'collect' && musicMaintenance?.configured !== true) return;
        if (action === 'delete' && (musicMaintenance?.deletionConfigured !== true || !track || musicId === 'none'
            || !window.confirm(`‘${track.label}’을 보관함에서 삭제할까요? 삭제 후 복구할 수 없습니다. 프로젝트·영상에서 사용 중이거나 사용 여부를 확인할 수 없으면 서버에서 삭제를 차단합니다.`))) return;
        musicMaintenanceBusy = true; showMusicMaintenance();
        try {
            const bytes = new Uint8Array(16); window.crypto.getRandomValues(bytes);
            const token = Array.from(bytes, value => value.toString(16).padStart(2,'0')).join('');
            const body = new FormData(); body.append('action', action); body.append('csrf', window.adminCsrf);
            body.append('revision', token);
            if (action === 'delete') body.append('musicId', musicId);
            musicMaintenance = await request('/DKEngine/shorts-music-library.php', {method:'POST',body});
            await refreshMusicLibrary();
        } catch (error) {
            $('shorts-music-maintenance-status').textContent = error.message;
        } finally {
            musicMaintenanceBusy = false;
            const message = $('shorts-music-maintenance-status').textContent;
            showMusicMaintenance();
            if (message) $('shorts-music-maintenance-status').textContent = message;
        }
    }
    $('shorts-music-generate').addEventListener('click', () => maintainMusic('generate'));
    $('shorts-music-more').addEventListener('click', () => maintainMusic('collect'));
    $('shorts-music-delete').addEventListener('click', () => maintainMusic('delete'));
    $('shorts-music-refresh').addEventListener('click', () => {
        refreshMusicLibrary().catch(error => { $('shorts-music-maintenance-status').textContent = error.message; });
    });
    $('shorts-music-summary').addEventListener('click', () => {
        if (!selected || busy) return;
        musicEdit = {musicId:selected.musicId ?? 'none', musicStartSeconds:selected.musicStartSeconds ?? 0,
            musicVolume:selectedMusicVolume()};
        musicVolumeInput.value = musicEdit.musicVolume === null ? '' : String(musicEdit.musicVolume * 100);
        renderMusicLibrary();
        musicStart.value = String(musicEdit.musicStartSeconds);
        musicDialog.showModal(); chooseMusic(musicEdit.musicId, false); refreshMusicWindow();
        showMusicMaintenance();
        refreshMusicLibrary().catch(error => { $('shorts-music-maintenance-status').textContent = error.message; });
        if (selected.bodyPreviewRevision) pollBodyPreview();
    });
    musicAudio.addEventListener('loadedmetadata', () => {
        if (!musicEdit || !positiveSeconds(musicAudio.duration)) return;
        musicDurations.set(musicEdit.musicId, musicAudio.duration); refreshMusicWindow(); seekMusic();
    });
    musicAudio.addEventListener('play', () => $('shorts').querySelectorAll('video').forEach(video => video.pause()));
    musicAudio.addEventListener('error', () => {
        if (musicEdit && musicEdit.musicId !== 'none') {
            $('shorts-music-error').textContent = '음악을 재생할 수 없습니다. 로그인 또는 서버 음원 상태를 확인해 주세요.';
        }
    });
    const activateModalGain = () => activateMusicGain(musicAudio, musicEdit, refreshMusicLevel);
    musicAudio.addEventListener('pointerdown', activateModalGain);
    musicAudio.addEventListener('keydown', activateModalGain);
    musicVolumeInput.addEventListener('input', () => { refreshMusicWindow(); activateModalGain(); });
    musicVolumeRange.addEventListener('input', () => {
        musicVolumeInput.value = musicVolumeRange.value; refreshMusicWindow(); activateModalGain();
    });
    musicStart.addEventListener('input', () => { refreshMusicWindow(); seekMusic(); });
    musicRange.addEventListener('input', () => {
        musicStart.value = musicRange.value; refreshMusicWindow(); seekMusic();
    });
    $('shorts-music-use-position').addEventListener('click', () => {
        if (Number.isFinite(musicAudio.currentTime)) {
            musicStart.value = String(Math.round(musicAudio.currentTime * 1000) / 1000); refreshMusicWindow();
        }
    });
    $('shorts-music-apply').addEventListener('click', () => {
        refreshMusicWindow();
        if (!musicEdit || !selected || $('shorts-music-apply').disabled) return;
        const offset = musicOffset(musicStart.value);
        const volume = musicPercent();
        if (selected.musicId !== musicEdit.musicId || (selected.musicStartSeconds ?? 0) !== offset
            || selectedMusicVolume() !== volume) {
            selected.musicId = musicEdit.musicId; selected.musicStartSeconds = offset; selected.musicVolume = volume;
            invalidateBodyPreview(); changed(); updateNavigation();
        }
        closeMusic(); refreshMusicSummary();
    });
    $('shorts-music-cancel').addEventListener('click', closeMusic);
    musicDialog.addEventListener('cancel', event => { event.preventDefault(); closeMusic(); });
    musicDialog.addEventListener('close', () => { musicEdit = null; stopMusic(); musicStart.disabled = true; });
    let bodyPreviewReady = false;
    let bodyPreviewBusy = false;
    let bodyPreviewFailed = false;
    const bodyDialog = $('shorts-body-editor');
    const bodyVideo = $('shorts-body-preview');
    const bodyStatus = $('shorts-body-status');
    function bodySettings() {
        return JSON.stringify([draft.id, selected?.candidateIds, selected?.speed,
            selected?.removeSilence, selected?.backgroundId, selected?.musicId,
            selected?.musicStartSeconds ?? 0, selectedMusicVolume(), selected?.captionsRevision ?? 0]);
    }
    function invalidateBodyPreview() {
        bodyPreviewReady = false;
        bodyPreviewFailed = false;
        if (selected) delete selected.bodyPreviewRevision;
        bodyVideo.pause(); bodyVideo.removeAttribute('src');
        bodyVideo.removeAttribute('data-revision'); bodyVideo.load(); bodyVideo.hidden = true;
        bodyStatus.textContent = '아래 최종 미리보기에서 확인한 뒤 최종 영상 제작 시작을 눌러 주세요.';
    }
    function reselectBody() {
        if (canVisit(3)) setStep(3);
        if (selected?.bodyPreviewRevision) pollBodyPreview();
    }
    $('shorts-body-open').addEventListener('click', reselectBody);
    $('shorts-body-reselect').addEventListener('click', reselectBody);
    $('shorts-body-close').addEventListener('click', () => { bodyVideo.pause(); bodyDialog.close(); });
    for (const id of ['shorts-body-speed','shorts-body-silence','shorts-body-background']) {
        $(id).addEventListener('change', () => {
            if (!selected) return;
            if (!validSpeed($('shorts-body-speed').value)) {
                bodyStatus.textContent = '속도는 1~1.8배, 0.1배 단위로 선택해 주세요.'; return;
            }
            selected.speed = Number($('shorts-body-speed').value);
            $('shorts-candidates').querySelectorAll('video').forEach(video => video.restoreReviewSpeed?.());
            selected.removeSilence = $('shorts-body-silence').checked;
            selected.backgroundId = $('shorts-body-background').value;
            invalidateBodyPreview(); changed(); updateNavigation();
        });
    }
    async function pollBodyPreview() {
        if (bodyPreviewBusy || !selected?.bodyPreviewRevision) return;
        const revision = selected.bodyPreviewRevision;
        const key = bodySettings();
        bodyPreviewBusy = true;
        try {
            const result = await request(`${endpoint}?action=bodyPreviewStatus&id=${encodeURIComponent(draft.id)}&revision=${revision}`);
            if (selected?.bodyPreviewRevision !== revision || key !== bodySettings()) return;
            const expected = result.request;
            const matching = expected?.candidateId === selected.candidateIds[0]
                && expected.speed === Number(selected.speed) && expected.removeSilence === selected.removeSilence
                && expected.backgroundId === selected.backgroundId && expected.musicId === selected.musicId
                && musicOffset(expected.musicStartSeconds ?? 0) !== null
                && musicOffset(expected.musicStartSeconds ?? 0) === musicOffset(selected.musicStartSeconds ?? 0)
                && selectedMusicVolume(expected) !== null
                && selectedMusicVolume(expected) === selectedMusicVolume()
                && (expected.candidateOverrides?.find(item => item.id === selected.candidateIds[0])?.captionsRevision ?? 0)
                    === (selected.captionsRevision ?? 0);
            bodyPreviewReady = matching && result.status === 'completed';
            bodyPreviewFailed = result.status === 'failed' || !matching;
            bodyStatus.textContent = bodyPreviewReady ? '최종 제작 준비 완료 · 최종 영상 제작 시작을 눌러 주세요.'
                : !matching ? '설정이 바뀌었습니다. 현재 설정으로 미리보기를 다시 렌더링해 주세요.'
                : result.status === 'failed' ? (result.error || '미리보기 제작 실패. 다시 요청해 주세요.') : '서버에서 실제 영상을 렌더링하고 있습니다.';
            if (bodyPreviewReady) {
                if (positiveSeconds(result.bodyDurationSeconds)) {
                    measuredBody = {key:bodyTimingKey(), seconds:result.bodyDurationSeconds};
                    refreshMusicWindow();
                }
                if (bodyVideo.getAttribute('data-revision') !== revision) {
                    bodyVideo.src = `${endpoint}?action=bodyPreview&id=${encodeURIComponent(draft.id)}&revision=${revision}`;
                    bodyVideo.setAttribute('data-revision', revision); bodyVideo.load();
                }
                bodyVideo.playbackRate = 1; bodyVideo.hidden = false;
            } else {
                bodyVideo.pause(); bodyVideo.hidden = true;
            }
        } catch (error) { bodyPreviewReady = false; bodyPreviewFailed = true; bodyStatus.textContent = error.message; }
        finally { bodyPreviewBusy = false; updateNavigation(); }
    }
    $('shorts-body-render').addEventListener('click', () => task($('shorts-body-render'), async () => {
        if (selected?.candidateIds.length !== 1 || !draft.id) throw new Error('AI 장면 하나를 먼저 선택해 주세요.');
        if (unsavedCaptions.size) throw new Error('수정한 자막을 먼저 저장해 주세요.');
        if (!validSpeed(selected.speed)) throw new Error('속도는 1~1.8배, 0.1배 단위로 선택해 주세요.');
        invalidateBodyPreview();
        const key = bodySettings();
        const result = await post('bodyPreview', {id:draft.id, candidateId:selected.candidateIds[0],
            speed:selected.speed, removeSilence:selected.removeSilence ?? true, captionsRevision:selected.captionsRevision ?? 0,
            backgroundId:selected.backgroundId, musicId:selected.musicId,
            musicStartSeconds:selected.musicStartSeconds ?? 0, musicVolume:selectedMusicVolume()});
        if (key !== bodySettings()) return;
        selected.bodyPreviewRevision = result.revision;
        bodyStatus.textContent = '서버 렌더링 대기 중입니다.';
        changed(); await saveDraft(); await pollBodyPreview();
    }));
    setInterval(() => { if (initialized && selected?.bodyPreviewRevision && !bodyPreviewReady) pollBodyPreview(); }, 3000);
    const sequenceVideo = $('shorts-sequence-video');
    const sequenceSlide = $('shorts-sequence-slide');
    const sequenceCaptions = $('shorts-sequence-captions');
    let sequenceOrder = [], sequenceIndex = 0, sequenceRunning = false, sequenceElapsed = 0, sequenceTick = 0;
    let sequenceCandidate = null;
    const sequenceMusic = $('shorts-sequence-music');
    const sequenceSeek = $('shorts-sequence-seek');
    let sequenceFinished = false, sequenceMusicFailed = false, sequenceMusicNeedsPosition = false;
    let speechGain = null;
    function resetSpeechFade() {
        if (!speechGain) return;
        const now = musicAudioContext?.currentTime || 0;
        speechGain.gain.cancelScheduledValues?.(now);
        speechGain.gain.setValueAtTime?.(1, now);
        speechGain.gain.value = 1;
    }
    function scheduleSpeechFade() {
        if (!speechGain || musicAudioContext?.state !== 'running') return;
        resetSpeechFade();
        if (!sequenceRunning || sequenceOrder[sequenceIndex] !== 'body' || sequenceVideo.paused) return;
        const rate = Number(sequenceVideo.playbackRate) || 1;
        const duration = Number(sequenceVideo.duration);
        const elapsed = Math.max(0, Number(sequenceVideo.currentTime) || 0) / rate;
        const total = duration / rate;
        if (!Number.isFinite(total) || total <= 0) return;
        const remaining = Math.max(0, total - elapsed), now = musicAudioContext.currentTime || 0;
        // Gain-only edge smoothing in output seconds: no media trim/seek, normalization or syllable cut.
        const fadeIn = Math.min(0.08, total / 2), fadeOut = Math.min(0.15, total / 2);
        const level = Math.max(0, Math.min(1, elapsed / fadeIn, remaining / fadeOut));
        speechGain.gain.setValueAtTime?.(level, now);
        if (elapsed < fadeIn) speechGain.gain.linearRampToValueAtTime?.(1, now + fadeIn - elapsed);
        if (remaining > fadeOut) speechGain.gain.setValueAtTime?.(1, now + remaining - fadeOut);
        speechGain.gain.linearRampToValueAtTime?.(0, now + remaining);
    }
    function activateSpeechFade() {
        const Context = window.AudioContext || window.webkitAudioContext;
        if (!Context) return; // Unsupported/blocked WebAudio keeps original speech volume.
        try {
            musicAudioContext ||= new Context();
            const ready = () => {
                if (musicAudioContext.state !== 'running') return;
                if (!speechGain) {
                    speechGain = musicAudioContext.createGain();
                    const source = musicAudioContext.createMediaElementSource(sequenceVideo);
                    source.connect(speechGain); speechGain.connect(musicAudioContext.destination);
                }
                scheduleSpeechFade();
            };
            if (musicAudioContext.state === 'running') ready();
            else Promise.resolve(musicAudioContext.resume()).then(ready).catch(() => {});
        } catch (_) { resetSpeechFade(); }
    }
    function sequenceLengths() {
        const duration = Number(sequenceVideo.duration);
        const body = Number.isFinite(duration) && duration > 0 ? duration : Number(sequenceCandidate?.durationSeconds) || 0;
        const cards = storyCards();
        return sequenceOrder.map(token => {
            if (token === 'body') return body / (Number(selected?.speed) || 1.2);
            const seconds = token === 'intro' ? introStyle.durationSeconds
                : cards.get(token)?.durationSeconds() ?? endingDurationSeconds;
            return validDuration(seconds) ? Number(seconds) : defaultDuration(token === 'intro', transitionEffect);
        });
    }
    function sequencePosition() {
        const lengths = sequenceLengths();
        if (sequenceFinished) return lengths.reduce((sum, value) => sum + value, 0);
        return lengths.slice(0, sequenceIndex).reduce((sum, value) => sum + value, 0)
            + (sequenceOrder[sequenceIndex] === 'body' ? (Number(sequenceVideo.currentTime) || 0) / (Number(selected?.speed) || 1.2) : sequenceElapsed / 1000);
    }
    function updateSequencePosition() {
        const total = sequenceLengths().reduce((sum, value) => sum + value, 0);
        const position = Math.min(total, sequencePosition());
        sequenceSeek.max = String(total); sequenceSeek.value = String(position);
        sequenceSeek.disabled = !total;
        $('shorts-sequence-time').textContent = `${musicTime(position)} / ${musicTime(total)}`;
        sequenceSeek.setAttribute('aria-valuetext', $('shorts-sequence-time').textContent);
    }
    function sequenceMusicPosition() {
        const position = (Number(selected?.musicStartSeconds) || 0) + sequencePosition();
        const duration = Number(sequenceMusic.duration);
        return Number.isFinite(duration) && duration > 0 ? position % duration : position;
    }
    function refreshSequenceMusicLevel() {
        const status = applyMusicLevel(sequenceMusic, selected);
        if (!sequenceMusicFailed && selected?.musicId && selected.musicId !== 'none') {
            $('shorts-sequence-music-status').textContent = `♫ ${musicTrack(selected.musicId)?.label || '선택한 배경음악'} · ${status}`;
        }
    }
    function syncSequenceMusic(force = false) {
        if (force) sequenceMusicNeedsPosition = true;
        if (!sequenceMusicNeedsPosition || !selected?.musicId || selected.musicId === 'none' || sequenceMusicFailed) return;
        try { sequenceMusic.currentTime = sequenceMusicPosition(); sequenceMusicNeedsPosition = false; }
        catch (_) { /* Complete this explicit seek once metadata becomes available. */ }
    }
    function playSequenceMusic() {
        if (!selected?.musicId || selected.musicId === 'none' || sequenceMusicFailed) return;
        syncSequenceMusic();
        sequenceMusic.play().then(() => { if (!sequenceRunning) sequenceMusic.pause(); }).catch(error => {
            if (!sequenceRunning || error?.name === 'AbortError') return;
            sequenceMusicFailed = true;
            $('shorts-sequence-music-status').textContent = '배경음악을 재생하지 못했습니다. 재생 버튼을 다시 눌러 주세요.';
        });
    }
    stopSequence = () => {
        sequenceRunning = false; sequenceVideo.pause(); sequenceMusic.pause(); resetSpeechFade();
        $('shorts-sequence-play').textContent = '재생';
    };
    // Canonical 1080x1920 geometry shared with the renderer; resizing never changes page times.
    function bodyTextUnits(text) {
        return Array.from(text.normalize('NFC')).reduce((sum, char) => sum + (char.codePointAt(0) > 255 ? 2 : 1), 0);
    }
    function bodyTitleLayout(value, measure = null, requestedSize = null, height = 480) {
        const original = typeof value === 'string' ? value.normalize('NFC').replace(/\r\n?/g, '\n').trim() : '';
        const paragraphs = original.split('\n').map(line => line.replace(/[^\S\n]+/g, ' ').trim());
        const text = paragraphs.join('\n');
        if (!text) return {text:'', size:requestedSize ?? 180};
        // Fit each deliberate line first. Only titles without hard breaks prefer a single line.
        for (let size = requestedSize ?? 180; size >= 24; size -= 2) {
            const fits = paragraphs.every(line => Math.max(bodyTextUnits(line) * size * 0.55,
                measure ? measure(line, size) : 0) <= 920);
            if (fits && paragraphs.length * size * 1.3 <= height) return {text, size};
        }
        let lines = [];
        for (let size = requestedSize ?? 180; size >= 24; size -= 2) {
            lines = [];
            for (const paragraph of paragraphs) {
                let line = '';
                for (const char of Array.from(paragraph)) {
                    const estimated = bodyTextUnits(line + char) * size * 0.55;
                    const measured = measure ? measure(line + char, size) : 0;
                    if (line && Math.max(estimated, measured) > 920) {
                        lines.push(line.trim()); line = '';
                    }
                    line += char;
                }
                lines.push(line.trim());
            }
            if (lines.length <= Math.max(3, paragraphs.length) && lines.length * size * 1.3 <= height) {
                return {text:lines.join('\n'), size};
            }
        }
        return {text:lines.join('\n'), size:24};
    }
    function refreshBodyHeaders() {
        captionDisplays.forEach(refresh => refresh());
        fitSequenceBody();
    }
    function fitBodyHeader(title, date, church, context, family, scale) {
        const value = form.elements.sourcePublishedDate.value;
        const hasHeader = value || introChurchName;
        const height = hasHeader ? 356 : 480;
        const layout = bodyTitleLayout(form.elements.title.value, (text, size) => {
            context.font = `${size}px "${family}", sans-serif`;
            return context.measureText(text).width;
        }, bodyTitleFontSize, height);
        title.textContent = layout.text;
        title.style.fontFamily = church.style.fontFamily = date.style.fontFamily = `"${family}", sans-serif`;
        title.style.fontSize = `${layout.size * scale}px`;
        title.style.lineHeight = '1.3';
        // Reserve y=210..566 for titles with a header, below the intro's date baseline at 170.
        title.style.top = `${(hasHeader ? 388 : 326) / 1920 * 100}%`;
        title.style.maxHeight = `${height * scale}px`;
        date.hidden = !value;
        date.textContent = value.replace(/-/g, ".");
        date.style.fontSize = `${48 * scale}px`;
        church.hidden = !introChurchName;
        church.textContent = introChurchName;
        context.font = `48px "${family}", sans-serif`;
        const width = context.measureText(introChurchName).width;
        church.style.fontSize = `${48 * scale * Math.min(1, 500 / Math.max(1, width))}px`;
    }
    function fitSequenceBody() {
        const title = $('shorts-sequence-title');
        if (title.hidden) return;
        const frame = sequenceVideo.parentElement || sequenceVideo.parent;
        const width = frame?.clientWidth || sequenceSlide.clientWidth || sequenceSlide.getBoundingClientRect().width || 360;
        const scale = width / 1080;
        const family = fontFamilies[fontSelect.value] || fontFamilies['nanum-gothic'];
        const context = sequenceSlide.getContext('2d');
        fitBodyHeader(title, $('shorts-sequence-date'), $('shorts-sequence-church'), context, family, scale);
        sequenceCaptions.style.fontFamily = `"${family}", sans-serif`;
        sequenceCaptions.style.fontSize = `${bodyCaptionFontSize * scale}px`;
        sequenceCaptions.style.lineHeight = '1.3';
    }
    if (typeof ResizeObserver !== 'undefined') {
        new ResizeObserver(fitSequenceBody).observe(sequenceSlide.parentElement || sequenceSlide);
    }
    window.addEventListener('resize', fitSequenceBody);
    document.fonts?.addEventListener?.('loadingdone', fitSequenceBody);
    // Follow presented video frames, not the browser's coarse timeupdate cadence.
    function bindCaptionClock(video, update) {
        let pending = null;
        const framed = typeof video.requestVideoFrameCallback === 'function';
        function stop() {
            if (pending === null) return;
            if (framed) video.cancelVideoFrameCallback(pending);
            else window.cancelAnimationFrame(pending);
            pending = null;
        }
        function schedule() {
            if (pending !== null || video.paused || video.ended) return;
            if (framed) pending = video.requestVideoFrameCallback(frame);
            else if (typeof window.requestAnimationFrame === 'function') pending = window.requestAnimationFrame(frame);
        }
        function frame(now, metadata) {
            pending = null;
            update(metadata?.mediaTime ?? video.currentTime);
            schedule();
        }
        video.addEventListener('playing', schedule);
        for (const event of ['pause', 'ended', 'emptied', 'waiting']) video.addEventListener(event, stop);
        for (const event of ['timeupdate', 'seeking', 'seeked', 'loadedmetadata']) {
            video.addEventListener(event, () => update(video.currentTime));
        }
        window.addEventListener('pagehide', stop);
    }
    function sequenceCaption(mediaTime = sequenceVideo.currentTime) {
        const time = Number(mediaTime) || 0;
        const observed = observedCaptionPages(sequenceCandidate, sequenceCandidate?.captions || []);
        const pages = observed && bodyCaptionFontSize === 78 ? observed
            : (observed || sequenceCandidate?.captions || []).flatMap(cue => captionPages(cue, 22 * 78 / bodyCaptionFontSize, bodyTextUnits));
        const active = pages.filter(page => time >= page.start && time < page.end);
        let shown = active[0];
        if (active.length > 1) {
            let start = -Infinity, end = Infinity;
            pages.forEach(page => [page.start, page.end].forEach(boundary => {
                if (boundary <= time) start = Math.max(start, boundary); else end = Math.min(end, boundary);
            }));
            let position = (time - start) / (end - start) * active.reduce((sum, page) => sum + page.weight, 0);
            shown = active[active.length - 1];
            for (const page of active) { if (position < page.weight) { shown = page; break; } position -= page.weight; }
        }
        sequenceCaptions.textContent = shown?.text || '';
        sequenceCaptions.setAttribute('aria-label', shown
            ? (observedCaptionPages(sequenceCandidate, sequenceCandidate?.captions || [])
                ? '현재 자막 · 최대 3줄 · 발화 타임스탬프 기준'
                : '현재 자막 · 최대 3줄 · 긴 원본 자막의 페이지 시간은 추정')
            : '현재 자막 · 원본 타임스탬프 기준');
    }
    function showSequenceCard(offset = 0, explicitSeek = false) {
        sequenceVideo.pause(); sequenceElapsed = offset * 1000; sequenceTick = Date.now();
        const token = sequenceOrder[sequenceIndex];
        sequenceVideo.hidden = token !== 'body'; sequenceVideo.style.display = token === 'body' ? 'block' : 'none';
        sequenceSlide.hidden = token === 'body'; sequenceSlide.style.display = token === 'body' ? 'none' : 'block';
        sequenceCaptions.hidden = token !== 'body'; sequenceCaptions.textContent = '';
        $('shorts-sequence-title').hidden = token !== 'body';
        $('shorts-sequence-date').hidden = true;
        $('shorts-sequence-church').hidden = true;
        $('shorts-sequence-status').textContent = token ? `${sequenceIndex + 1}/${sequenceOrder.length} · ${token === 'body' ? `본편 · ${selected.speed}배` : `${token === 'intro' ? '인트로' : '엔딩'} · ${sequenceLengths()[sequenceIndex]}초`}` : '선택한 영상이 없습니다.';
        if (token === 'body') {
            sequenceVideo.currentTime = offset * (Number(selected.speed) || 1.2);
            sequenceVideo.defaultPlaybackRate = Number(selected.speed); sequenceVideo.playbackRate = Number(selected.speed);
            fitSequenceBody(); sequenceCaption();
            if (sequenceRunning) sequenceVideo.play().catch(sequencePlayError);
        } else {
            const source = token === 'intro' ? $('shorts-intro-preview') : storyCards().get(token)?.querySelectorAll('canvas')[0];
            const context = sequenceSlide.getContext('2d'); context.clearRect(0, 0, 360, 640);
            if (source) context.drawImage(source, 0, 0, 360, 640);
        }
        updateSequencePosition();
        if (explicitSeek) syncSequenceMusic(true);
        scheduleSpeechFade();
        if (sequenceRunning && token !== 'body' && sequenceMusic.paused) playSequenceMusic();
    }
    function sequencePlayError(error) {
        if (error?.name === 'AbortError') return;
        stopSequence(); $('shorts-sequence-status').textContent = '영상을 재생하지 못했습니다. 재생을 다시 누르거나 영상 연결을 확인해 주세요.';
    }
    function prepareSequence() {
        stopSequence(); renderOrder();
        sequenceCandidate = currentJob?.candidates?.find(candidate => candidate.id === selected?.candidateIds[0]) || null;
        const cards = storyCards();
        sequenceOrder = sequenceCandidate ? storyboardOrder.filter(token => token === 'body'
            || token === 'intro' && introEnabled.checked
            || token.startsWith('ending-') && endingEnabled.checked && cards.get(token)?.hasContent()) : [];
        sequenceIndex = 0; sequenceFinished = false; sequenceMusicFailed = false;
        sequenceMusic.pause(); sequenceMusic.removeAttribute('src');
        if (selected?.musicId && selected.musicId !== 'none') {
            sequenceMusic.src = `/DKEngine/shorts-music.php?id=${encodeURIComponent(selected.musicId)}`;
            refreshSequenceMusicLevel();
        } else $('shorts-sequence-music-status').textContent = '배경음악 없음';
        sequenceMusic.loop = true; refreshSequenceMusicLevel(); sequenceMusic.load();
        if (sequenceCandidate) sequenceVideo.src = `${endpoint}?action=preview&id=${encodeURIComponent(draft.id)}&candidateId=${encodeURIComponent(sequenceCandidate.id)}&v=${encodeURIComponent(sequenceCandidate.previewVersion ?? 1)}`;
        else { sequenceVideo.removeAttribute('src'); sequenceVideo.load(); }
        $('shorts-sequence-play').disabled = !sequenceOrder.length;
        $('shorts-sequence-restart').disabled = !sequenceOrder.length;
        showSequenceCard(0, true);
    }
    function advanceSequence() {
        if (!sequenceRunning) return;
        if (sequenceIndex + 1 >= sequenceOrder.length) {
            stopSequence(); sequenceFinished = true; updateSequencePosition();
            $('shorts-sequence-status').textContent = '최종 미리보기 완료 · 실제 제작 결과가 아닙니다.';
            return;
        }
        sequenceIndex++; showSequenceCard();
    }
    $('shorts-sequence-play').addEventListener('click', () => {
        if (sequenceRunning) { stopSequence(); return; }
        if (!sequenceOrder.length) prepareSequence();
        if (!sequenceOrder.length) return;
        if (sequenceFinished) {
            sequenceFinished = false; sequenceIndex = 0; showSequenceCard(0, true);
        }
        sequenceRunning = true; sequenceMusicFailed = false;
        sequenceTick = Date.now(); $('shorts-sequence-play').textContent = '일시 정지';
        musicAudio.pause();
        activateMusicGain(sequenceMusic, selected, refreshSequenceMusicLevel);
        activateSpeechFade();
        playSequenceMusic();
        $('shorts-candidates').querySelectorAll('video').forEach(video => video.pause());
        if (sequenceOrder[sequenceIndex] === 'body') sequenceVideo.play().then(scheduleSpeechFade).catch(sequencePlayError);
    });
    $('shorts-sequence-restart').addEventListener('click', () => {
        prepareSequence(); $('shorts-sequence-play').click();
    });
    sequenceSeek.addEventListener('input', () => {
        const lengths = sequenceLengths(), total = lengths.reduce((sum, value) => sum + value, 0);
        let offset = Number(sequenceSeek.value);
        if (!Number.isFinite(offset) || !total) return;
        offset = Math.max(0, Math.min(total, offset));
        sequenceFinished = offset >= total;
        if (sequenceFinished) stopSequence();
        sequenceIndex = 0;
        while (sequenceIndex < lengths.length - 1 && offset >= lengths[sequenceIndex]) {
            offset -= lengths[sequenceIndex++];
        }
        showSequenceCard(offset, true);
    });
    sequenceMusic.addEventListener('loadedmetadata', () => syncSequenceMusic());
    sequenceMusic.addEventListener('error', () => {
        if (selected?.musicId && selected.musicId !== 'none') {
            sequenceMusicFailed = true;
            $('shorts-sequence-music-status').textContent = '배경음악 파일을 불러오지 못했습니다. 음악 선택 또는 로그인을 확인해 주세요.';
        }
    });
    bindCaptionClock(sequenceVideo, sequenceCaption);
    sequenceVideo.addEventListener('timeupdate', updateSequencePosition);
    sequenceVideo.addEventListener('waiting', () => { sequenceMusic.pause(); resetSpeechFade(); });
    sequenceVideo.addEventListener('seeking', resetSpeechFade);
    sequenceVideo.addEventListener('seeked', scheduleSpeechFade);
    sequenceVideo.addEventListener('ratechange', scheduleSpeechFade);
    sequenceVideo.addEventListener('playing', () => {
        scheduleSpeechFade();
        if (sequenceRunning && sequenceMusic.paused) playSequenceMusic();
    });
    sequenceVideo.addEventListener('ended', advanceSequence);
    sequenceVideo.addEventListener('error', sequencePlayError);
    sequenceVideo.addEventListener('loadedmetadata', () => {
        if (selected) sequenceVideo.playbackRate = Number(selected.speed);
        updateSequencePosition();
    });
    setInterval(() => {
        if (!sequenceRunning) return;
        if (step !== 4 || !editorOpen || $('shorts-create-panel').hidden || document.hidden) { stopSequence(); return; }
        const now = Date.now(), delta = now - sequenceTick; sequenceTick = now;
        if (sequenceOrder[sequenceIndex] !== 'body') {
            sequenceElapsed += delta;
            if (sequenceElapsed >= sequenceLengths()[sequenceIndex] * 1000) advanceSequence();
        }
        refreshSequenceMusicLevel();
        updateSequencePosition();
    }, 100);
    window.addEventListener('pagehide', () => {
        stopSequence(); stopMusic();
        if (musicAudioContext?.state === 'running') musicAudioContext.suspend().catch(() => {});
    });
    document.addEventListener?.('visibilitychange', () => { if (document.hidden) stopSequence(); });
    document.addEventListener?.('hidden.bs.tab', stopSequence);
    async function youtubeAction(action) {
        await saveBeforeLeaving(); stopSequence();
        const body = new FormData(); body.append('action', action); body.append('csrf', window.adminCsrf);
        const data = await request('/DKEngine/shorts-youtube.php', {method:'POST', body});
        if (action === 'connect') {
            const url = new URL(data.authorizationUrl);
            if (url.origin !== 'https://accounts.google.com' || url.pathname !== '/o/oauth2/v2/auth') throw new Error('연결 주소를 확인할 수 없습니다.');
            window.location.assign(url.href);
        } else {
            $('shorts-youtube-status').textContent = 'YouTube 연결이 해제되었습니다. 이미 업로드된 영상은 삭제되지 않습니다.';
            $('shorts-auto-upload').checked = false; changed(); await refreshQueue();
        }
    }
    $('shorts-youtube-connect').addEventListener('click', () => task($('shorts-youtube-connect'), () => youtubeAction('connect')));
    $('shorts-youtube-disconnect').addEventListener('click', () => {
        if (window.confirm('YouTube 연결을 해제할까요? 이후 자동 업로드는 중단됩니다.')) task($('shorts-youtube-disconnect'), () => youtubeAction('disconnect'));
    });
    function storyCards() {
        return new Map([['intro', introCard], ['body', bodyCard],
            ...Array.from(slides.children, (row, index) => [`ending-${index}`, row])]);
    }
    function renderOrder() {
        const cards = storyCards();
        const expected = [...cards.keys()].filter(token => token !== 'intro' || introEnabled.checked);
        storyboardOrder = storyboardOrder.filter(token => expected.includes(token));
        expected.forEach(token => { if (!storyboardOrder.includes(token)) storyboardOrder.push(token); });
        if (introEnabled.checked) storyboardOrder = ['intro', ...storyboardOrder.filter(token => token !== 'intro')];
        storyboardOrder.forEach((token, index) => {
            const card = cards.get(token);
            card.style.order = String(index);
            card.dataset.storyToken = token;
        });
        introCard.hidden = false;
        introCard.style.order = -1;
        introCard.classList.toggle('shorts-intro-inactive', !introEnabled.checked);
        $('shorts-intro-state').textContent = introEnabled.checked ? `사용 · ${introStyle.durationSeconds}초` : '미사용';
        $('shorts-intro-heading').textContent = `인트로 · ${introStyle.durationSeconds}초`;
        $('shorts-ending-state').textContent = endingEnabled.checked ? '사용' : '미사용 · 설정 보관';
        Array.from(slides.children).forEach(row => {
            row.classList.toggle('shorts-intro-inactive', !endingEnabled.checked);
            row.setAttribute('aria-label', endingEnabled.checked ? '엔딩 슬라이드' : '엔딩 슬라이드 · 미사용 · 설정 보관');
        });
    }
    function moveStory(card, destination) {
        if (card === introCard) return;
        const from = storyboardOrder.indexOf(card.dataset.storyToken);
        const to = Math.max(introEnabled.checked ? 1 : 0, Math.min(storyboardOrder.length - 1, destination));
        if (from < 0 || from === to) return;
        storyboardOrder.splice(to, 0, storyboardOrder.splice(from, 1)[0]);
        renderOrder(); changed();
        $('shorts-order-status').textContent = `${to + 1}번째 카드로 이동했습니다.`;
    }
    function storyControls(card, tools) {
        const handle = node('button', 'shorts-button shorts-drag-handle', '⠿ 순서 이동');
        handle.type = 'button';
        handle.setAttribute('aria-label', '카드 순서 이동');
        handle.setAttribute('aria-describedby', 'shorts-order-help');
        handle.addEventListener('keydown', event => {
            if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
            event.preventDefault();
            const current = storyboardOrder.indexOf(card.dataset.storyToken);
            moveStory(card, event.key === 'Home' ? 0 : event.key === 'End' ? storyboardOrder.length - 1
                : current + (event.key === 'ArrowLeft' ? -1 : 1));
            card.scrollIntoView?.({block:'nearest', inline:'nearest'});
        });
        let dragging = null;
        handle.addEventListener('pointerdown', event => {
            if (event.button !== 0 || dragging !== null) return;
            event.preventDefault(); handle.focus();
            const rect = card.getBoundingClientRect();
            dragging = {id:event.pointerId, order:[...storyboardOrder], x:event.clientX, y:event.clientY, left:rect.left, top:rect.top};
            handle.setPointerCapture(event.pointerId);
            card.classList.add('shorts-dragging');
        });
        handle.addEventListener('pointermove', event => {
            if (!dragging || dragging.id !== event.pointerId) return;
            event.preventDefault();
            const bounds = storyboard.getBoundingClientRect();
            if (event.clientX < bounds.left + 48) storyboard.scrollLeft -= 24;
            if (event.clientX > bounds.right - 48) storyboard.scrollLeft += 24;
            const others = storyboardOrder.filter(token => token !== card.dataset.storyToken);
            const cards = storyCards();
            let destination = 0;
            for (const token of others) {
                const rect = cards.get(token).getBoundingClientRect();
                if (event.clientX > rect.left + rect.width / 2) destination++;
            }
            card.style.transform = '';
            moveStory(card, destination);
            const rect = card.getBoundingClientRect();
            card.style.transform = `translate(${dragging.left + event.clientX - dragging.x - rect.left}px, ${dragging.top + event.clientY - dragging.y - rect.top}px) rotate(1deg)`;
        });
        function finishDrag(event) {
            if (!dragging || dragging.id !== event.pointerId) return;
            if (event.type === 'pointercancel') { storyboardOrder = dragging.order; renderOrder(); changed(); }
            dragging = null;
            card.style.transform = '';
            card.classList.toggle('shorts-dragging', false);
            if (handle.hasPointerCapture(event.pointerId)) handle.releasePointerCapture(event.pointerId);
        }
        ['pointerup', 'pointercancel', 'lostpointercapture'].forEach(type => handle.addEventListener(type, finishDrag));
        tools.prepend(handle);
    }
    const bodyTools = node('div', 'shorts-slide-tools');
    storyControls(bodyCard, bodyTools);
    bodyCard.prepend(bodyTools);
    function toggleIntro(enabled) {
        introEnabled.checked = enabled;
        if (enabled && !storyboardOrder.includes('intro')) storyboardOrder.unshift('intro');
        renderOrder(); previewIntro(); changed();
    }
    const introTools = node('div', 'shorts-slide-tools');
    const fixedIntro = node('button', 'shorts-button', '이동 불가');
    fixedIntro.type = 'button'; fixedIntro.disabled = true;
    introTools.append(fixedIntro);
    introCard.prepend(introTools);
    introEnabled.addEventListener('change', () => toggleIntro(introEnabled.checked));
    endingEnabled.addEventListener('change', () => { changed(); renderOrder(); });
    let aiDesignFlight = null;
    let aiDesignTerminal = '';
    let aiDesignRequestBusy = false;
    let aiDesignPollBusy = false;
    let aiDesignMessage = '';
    function aiReference() {
        const ref = draft.aiDesign;
        if (ref?.revision === draft.reviewPreparation?.preparationId) return null;
        return ref && /^[a-f0-9]{32}$/.test(ref.revision || '') && ref.status === 'queued' ? ref : null;
    }
    function aiContextMatches(flight) {
        return flight && flight.generation === projectGeneration && flight.projectId === draft.projectId
            && flight.id === draft.id && flight.candidateId === selected?.candidateIds[0]
            && flight.captionsRevision === Number(selected?.captionsRevision || 0)
            && flight.projectRevision === draft.projectRevision && flight.localRevision === revision
            && !unsavedCaptions.size;
    }
    function updateAiEnding() {
        const ref = aiReference();
        const pending = aiDesignRequestBusy || (ref && ref.revision !== aiDesignTerminal);
        const button = $('shorts-ai-ending-open');
        button.disabled = busy || pending || preparationPending() || !draft.projectId || !selected || !aiConfigured
            || currentJob?.status !== 'awaiting_selection' || unsavedCaptions.size > 0
            || Number(draft.aiDesignUsed || 0) >= 5;
        button.setAttribute('aria-busy', String(!!pending));
        $('shorts-ai-design-count').textContent = `${Number(draft.aiDesignUsed || 0)}/5회`;
        $('shorts-ai-ending-status').setAttribute('aria-busy', String(!!pending));
        $('shorts-ai-ending-status').textContent = aiDesignMessage || (pending
            ? 'AI 자동화 진행 중입니다. 완료 전까지 잠시 기다려주세요.'
            : draft.aiDesign?.status === 'applied' ? 'AI 자동화 완료 · 배경·음악·엔딩을 적용하고 저장했습니다.'
            : draft.aiDesign?.status === 'failed' ? 'AI 요청에 실패했습니다. 기존 설정을 유지합니다.'
            : draft.aiDesign?.status === 'stale' ? 'AI 요청 이후 편집이 변경되어 자동 적용하지 않았습니다. 기존 설정을 유지합니다.'
            : Number(draft.aiDesignUsed || 0) >= 5 ? '프로젝트의 AI 적용 한도(5회)를 모두 사용했습니다. 수동 편집은 계속할 수 있습니다.'
            : !selected ? 'STEP02에서 장면 하나를 선택하면 AI 적용을 사용할 수 있습니다.'
            : '원본 설교와 선택한 장면으로 배경·음악과 시작 구간·엔딩 2~3장을 자동 구성합니다.');
        if (draft.reviewPreparation && draft.aiDesign?.revision === draft.reviewPreparation.preparationId) {
            // The preparation panel owns this request, including its terminal reason.
            // Do not display a stale banner from the separate legacy AI apply flow.
            $('shorts-ai-ending-status').textContent = '';
        }
        $('shorts-ai-ending-status').hidden = !$('shorts-ai-ending-status').textContent;
    }
    function stopStaleAi(ref) {
        aiDesignTerminal = ref.revision;
        aiDesignMessage = 'AI 요청 이후 프로젝트·장면·자막 또는 편집이 변경되어 자동 적용하지 않았습니다. 기존 설정을 유지합니다.';
        updateAiEnding();
    }
    async function pollAiDesign() {
        const saved = draft.aiDesign;
        if (saved?.revision === draft.reviewPreparation?.preparationId) return;
        // A later edit can mark a failed request stale. Read its final status
        // once after reload without ever applying it over newer edits.
        const ref = aiReference() || (saved && ['failed', 'stale'].includes(saved.status)
            && /^[a-f0-9]{32}$/.test(saved.revision || '') ? saved : null);
        if (!initialized || !editorOpen || !ref || ref.revision === aiDesignTerminal
            || aiDesignPollBusy || aiDesignRequestBusy || busy || pendingSaves) return;
        if (!aiDesignFlight || aiDesignFlight.revision !== ref.revision) {
            aiDesignFlight = {...ref, generation:projectGeneration, projectId:draft.projectId, localRevision:revision};
        }
        const flight = aiDesignFlight;
        if (ref.status === 'queued' && (!aiContextMatches(flight) || revision !== savedRevision)) {
            stopStaleAi(ref); return;
        }
        aiDesignPollBusy = true;
        try {
            const status = await request(`${endpoint}?action=aiDesignStatus&id=${encodeURIComponent(ref.id)}&revision=${encodeURIComponent(ref.revision)}`);
            if (flight.generation !== projectGeneration || draft.aiDesign?.revision !== ref.revision) return;
            if (status.revision !== ref.revision || !['queued','processing','completed','failed'].includes(status.status))
                throw new Error('AI 응답을 확인하지 못했습니다. 기존 설정을 유지합니다.');
            if (status.status === 'failed') {
                aiDesignTerminal = ref.revision;
                aiDesignMessage = status.error || 'AI 요청에 실패했습니다. 기존 설정을 유지합니다.';
            } else if (ref.status !== 'queued' || !aiContextMatches(flight)) {
                stopStaleAi(ref);
            } else if (status.status === 'completed') {
                // Modal draft edits are not autosaved until the user closes/applies them.
                if (activeCard || musicDialog.open || $('shorts-common-settings').open || photoDialog.open) return;
                const data = await post('applyAiDesign', {id:ref.id, revision:ref.revision});
                if (flight.generation !== projectGeneration) return;
                if (!aiContextMatches(flight)) {
                    draft.projectRevision = data.draft.projectRevision;
                    draft.aiDesign = data.draft.aiDesign;
                    stopStaleAi(ref); return;
                }
                const current = currentJob;
                applyProject(data.draft);
                if (current) displayJob(current);
                aiDesignMessage = '';
                $('shorts-draft-status').textContent = '✓ AI 설정 저장됨';
                aiDesignTerminal = ref.revision;
            } else {
                aiDesignMessage = status.status === 'processing'
                    ? 'AI 자동화 진행 중입니다. 완료 전까지 잠시 기다려주세요.'
                    : 'AI 자동화 진행 중입니다. 완료 전까지 잠시 기다려주세요.';
            }
        } catch (error) {
            if (flight.generation !== projectGeneration) return;
            // An unavailable GET is recoverable. A completed result's apply conflict must never retry.
            aiDesignMessage = error.message + ' 기존 설정은 유지됩니다.';
            if (/변경|적용|유효|로그인|없습니다/.test(error.message)) aiDesignTerminal = ref.revision;
        } finally { aiDesignPollBusy = false; updateAiEnding(); }
    }
    $('shorts-ai-ending-open').addEventListener('click', async () => {
        if (busy || aiDesignRequestBusy || (aiReference() && aiReference().revision !== aiDesignTerminal)
            || !selected || !draft.projectId || !aiConfigured || Number(draft.aiDesignUsed || 0) >= 5) return;
        const generation = projectGeneration;
        aiDesignRequestBusy = true; aiDesignMessage = '변경사항을 저장하고 AI 요청을 준비하고 있습니다…'; updateAiEnding();
        try {
            if (unsavedCaptions.size) throw new Error('수정한 자막을 먼저 저장해 주세요.');
            await saveDraft();
            if (generation !== projectGeneration) return;
            const localRevision = revision;
            const data = await post('requestAiDesign', {id:draft.id, candidateId:selected.candidateIds[0], captionsRevision:String(selected.captionsRevision || 0)});
            if (generation !== projectGeneration) return;
            draft = {...draft, projectRevision:data.draft.projectRevision, aiDesign:data.draft.aiDesign, aiDesignUsed:data.draft.aiDesignUsed};
            aiDesignTerminal = '';
            aiDesignFlight = {...draft.aiDesign, generation, projectId:draft.projectId, localRevision};
            aiDesignMessage = 'AI 자동화 진행 중입니다. 완료 전까지 잠시 기다려주세요.';
            if (!aiContextMatches(aiDesignFlight)) stopStaleAi(draft.aiDesign);
        } catch (error) {
            if (generation === projectGeneration) aiDesignMessage = error.message + ' 기존 설정은 유지됩니다.';
        } finally {
            aiDesignRequestBusy = false; updateAiEnding();
            if (generation === projectGeneration) pollAiDesign();
        }
    });
    setInterval(pollAiDesign, 2500);
    function addSlide(value = '', focus = false, backgroundId = null, fontId = null, fontSize = 76, durationSeconds = null, transition = null, title) {
        if (slides.children.length >= 10) return;
        const parts = endingParts(value, title);
        let headingText = parts.title;
        value = parts.body;
        const row = node('div', 'shorts-slide');
        const input = node('textarea', '');
        input.placeholder = '슬라이드 멘트 (최대 300자)';
        input.setAttribute('aria-label', '순서대로 표시되는 엔딩 멘트');
        input.rows = 3;
        input.hidden = true;
        input.value = value;
        input.addEventListener('input', () => { preview(input.value); changed(); });
        input.addEventListener('focus', () => preview(input.value));
        const tools = node('div', 'shorts-slide-tools');
        for (const [label, direction] of [['삭제', 0]]) {
            const button = node('button', 'shorts-button shorts-delete', label);
            button.type = 'button';
            button.addEventListener('click', () => {
                if (direction) moveStory(row, storyboardOrder.indexOf(row.dataset.storyToken) + direction);
                else {
                    if (!window.confirm('이 엔딩 슬라이드를 삭제할까요?')) return;
                    const index = Array.from(slides.children).indexOf(row);
                    storyboardOrder = storyboardOrder.filter(token => token !== `ending-${index}`).map(token => {
                        if (!token.startsWith('ending-')) return token;
                        const raw = Number(token.slice(7));
                        return `ending-${raw > index ? raw - 1 : raw}`;
                    });
                    row.remove(); renderOrder();
                }
                changed(); preview(input.value);
            });
            tools.append(button);
        }
        storyControls(row, tools);
        const photoLabel = node('label', '', '이 슬라이드 배경');
        const photo = node('select', '');
        const inherited = node('option', '', '공통 배경 사용'); inherited.value = ''; photo.append(inherited);
        backgrounds.forEach(item => {
            const option = node('option', '', item.label); option.value = item.id; photo.append(option);
        });
        photo.value = backgroundId || '';
        photoLabel.append(photo);
        photoLabel.hidden = true;
        const slideCanvas = node('canvas', 'shorts-ending-preview');
        slideCanvas.width = 360; slideCanvas.height = 640;
        slideCanvas.setAttribute('aria-label', '이 엔딩 멘트와 배경 미리보기');
        const imageStatus = node('p', 'shorts-muted');
        let image = null;
        let version = 0;
        row.fontId = () => fontId;
        row.fontSize = () => fontSize;
        row.durationSeconds = () => durationSeconds;
        row.transition = () => transition;
        const heading = node('h5', '', '엔딩');
        row.backgroundId = () => photo.value || null;
        row.previewReady = () => !photo.value || image !== null;
        row.renderPreview = () => {
            heading.textContent = `엔딩 · ${durationSeconds ?? endingDurationSeconds}초`;
            drawPreview(input.value, slideCanvas, slideCanvas.getContext('2d'),
                photo.value ? image : backgroundImage, fontId, fontSize ?? 76, false, headingText);
            if (activeCard === row) renderCardDialog();
        };
        row.cardText = () => input.value;
        row.cardTitle = () => headingText;
        row.hasContent = () => Boolean(headingText.trim() || input.value.trim());
        row.cardImage = () => photo.value ? image : backgroundImage;
        row.updateCard = (text, style, title = headingText) => {
            headingText = title;
            input.value = text; fontId = style.fontId; fontSize = style.fontSize;
            durationSeconds = style.durationSeconds ?? null; transition = style.transition ?? null;
            if (photo.value !== (style.backgroundId || '')) { photo.value = style.backgroundId || ''; loadSlidePhoto(); }
            row.renderPreview();
        };
        function loadSlidePhoto() {
            const current = ++version;
            image = null;
            imageStatus.textContent = photo.value ? '사진 불러오는 중…' : '공통 배경 사용';
            row.renderPreview();
            if (!photo.value) return;
            const next = new Image();
            next.onload = () => {
                if (current !== version) return;
                if (!next.naturalWidth || !next.naturalHeight) { next.onerror(); return; }
                image = next; imageStatus.textContent = '개별 배경 적용'; row.renderPreview();
            };
            next.onerror = () => {
                if (current !== version) return;
                image = null; imageStatus.textContent = '사진 로드 실패 · 배경을 다시 선택해 주세요.'; row.renderPreview();
            };
            next.src = `/DKEngine/shorts-background.php?id=${photo.value}`;
        }
        photo.addEventListener('change', () => { loadSlidePhoto(); changed(); });
        const edit = node('button', 'shorts-card-button'); edit.type = 'button';
        edit.setAttribute('aria-label', '엔딩 카드 편집'); edit.setAttribute('aria-haspopup', 'dialog');
        edit.append(slideCanvas, node('span', '', '엔딩 편집'));
        edit.addEventListener('click', () => openCard(row, edit));
        row.append(tools, heading, input, photoLabel, edit, imageStatus); slides.append(row);
        renderOrder();
        loadSlidePhoto(); loadCardFont(fontId);
        if (focus) openCard(row, edit);
    }
    const cardDialog = $('shorts-card-dialog');
    const cardText = $('shorts-card-text');
    const cardTitle = $('shorts-card-title');
    const cardChurch = $('shorts-card-church');
    const cardDate = $('shorts-card-date');
    const cardFont = $('shorts-card-font');
    const cardSize = $('shorts-card-size');
    const cardBackground = $('shorts-card-background');
    const cardDuration = $('shorts-card-duration');
    const cardTransition = $('shorts-card-transition');
    let cardOpener = null;
    let cardSnapshot = null;
    const inheritedPhoto = node('option', '', '공통 배경 사용'); inheritedPhoto.value = '';
    cardBackground.append(inheritedPhoto);
    backgrounds.forEach(photo => {
        const option = node('option', '', photo.label); option.value = photo.id; cardBackground.append(option);
    });
    const commonSettings = $('shorts-common-settings');
    const commonIntroDuration = $('shorts-common-intro-duration');
    const commonEndingDuration = $('shorts-common-ending-duration');
    const commonTransition = $('shorts-common-transition');
    const endingFont = $('shorts-ending-font');
    const endingSize = $('shorts-ending-size');
    const commonIntroSize = $('shorts-common-intro-size');
    const endingBackground = $('shorts-ending-background');
    backgrounds.forEach(photo => {
        const option = node('option', '', photo.label);
        option.value = photo.id;
        endingBackground.append(option);
    });
    let commonPreviousTransition = transitionEffect;
    let commonPreviousIntroTransition = transitionEffect;
    commonTransition.addEventListener('change', () => {
        adjustDefaultDuration(commonIntroDuration, true, commonPreviousIntroTransition, commonTransition.value);
        adjustDefaultDuration(commonEndingDuration, false, commonPreviousTransition, commonTransition.value);
        if (transitionEffects.includes(commonTransition.value)) {
            commonPreviousTransition = commonTransition.value;
            commonPreviousIntroTransition = commonTransition.value;
        }
    });
    $('shorts-common-open').addEventListener('click', () => {
        if (busy) return;
        endingFont.value = fontSelect.value || 'nanum-gothic';
        commonIntroSize.value = String(introStyle.fontSize);
        endingSize.value = String(slides.children[0]?.fontSize() ?? 76);
        endingBackground.value = backgrounds[backgroundIndex].id;
        commonIntroDuration.value = String(introStyle.durationSeconds);
        commonEndingDuration.value = String(endingDurationSeconds);
        commonTransition.value = transitionEffect;
        commonPreviousTransition = transitionEffect;
        commonPreviousIntroTransition = introStyle.transition ?? transitionEffect;
        $('shorts-ending-status').textContent = '';
        commonSettings.showModal();
    });
    $('shorts-common-cancel').addEventListener('click', () => commonSettings.close());
    $('shorts-ending-apply').addEventListener('click', () => {
        const size = Number(endingSize.value);
        const introSize = Number(commonIntroSize.value);
        if (!Number.isInteger(size) || size < 32 || size > 120 ||
            !Number.isInteger(introSize) || introSize < 32 || introSize > 200) {
            $('shorts-ending-status').textContent = '인트로는 32–200, 엔딩은 32–120 사이의 정수여야 합니다.';
            return;
        }
        const introDuration = Number(commonIntroDuration.value);
        const endingDuration = Number(commonEndingDuration.value);
        if (!validDuration(introDuration) || !validDuration(endingDuration) || !transitionEffects.includes(commonTransition.value)) {
            $('shorts-ending-status').textContent = '시간은 0.8–15초, 전환은 목록에서 선택해 주세요.'; return;
        }
        if (!validFont(endingFont.value)) {
            $('shorts-ending-status').textContent = '글꼴은 목록에서 선택해 주세요.'; return;
        }
        const index = backgrounds.findIndex(photo => photo.id === endingBackground.value);
        if (index < 0) return;
        fontSelect.value = endingFont.value;
        endingDurationSeconds = endingDuration;
        transitionEffect = commonTransition.value;
        introStyle = {fontId: null, fontSize: introSize, backgroundId: null, durationSeconds:introDuration, transition:null};
        backgroundIndex = index;
        Array.from(slides.children).forEach(row => row.updateCard(row.cardText(), {
            fontId: null, fontSize: size, backgroundId: null, durationSeconds:endingDuration, transition:null
        }));
        loadBackground();
        loadFont();
        changed();
        preview(previewText);
        renderOrder();
        $('shorts-ending-status').textContent = '전체 슬라이드에 적용되었습니다. 새 엔딩에도 기본 시간·전환이 적용됩니다.';
        commonSettings.close();
    });
    const loadedCardFonts = new Map();
    async function loadCardFont(id) {
        if (!validFont(id) || typeof FontFace === 'undefined') return;
        if (!loadedCardFonts.has(id)) loadedCardFonts.set(id, new FontFace(fontFamilies[id], `url(/DKEngine/shorts-font.php?id=${id})`).load());
        try { document.fonts.add(await loadedCardFonts.get(id)); preview(previewText); }
        catch (_) { $('shorts-card-status').textContent = '글꼴 로드 실패 · 대체 글꼴로 표시합니다.'; }
    }
    function loadIntroPhoto() {
        const version = ++introImageVersion; introImage = null; previewIntro();
        if (!introStyle.backgroundId) return;
        const image = new Image();
        image.onload = () => {
            if (version !== introImageVersion) return;
            introImage = image.naturalWidth && image.naturalHeight ? image : null; previewIntro();
        };
        image.onerror = () => {
            if (version !== introImageVersion) return;
            introImage = null; $('shorts-card-status').textContent = '사진 로드 실패 · 다른 배경을 선택해 주세요.'; previewIntro();
        };
        image.src = `/DKEngine/shorts-background.php?id=${introStyle.backgroundId}`;
    }
    function renderCardDialog() {
        if (!activeCard) return;
        const target = $('shorts-card-preview');
        const intro = activeCard === 'intro';
        drawPreview(intro ? form.elements.title.value : activeCard.cardText(), target, target.getContext('2d'),
            intro ? (introStyle.backgroundId ? introImage : backgroundImage) : activeCard.cardImage(),
            intro ? introStyle.fontId : activeCard.fontId(), intro ? introStyle.fontSize : activeCard.fontSize() ?? 76,
            intro, intro ? undefined : activeCard.cardTitle());
    }
    function openCard(card, opener) {
        activeCard = card; cardOpener = opener;
        const intro = card === 'intro';
        $('shorts-card-heading').textContent = intro ? '인트로 편집 · 쇼츠 제목' : '엔딩 카드 편집';
        cardText.value = intro ? form.elements.title.value : card.cardText();
        cardText.maxLength = intro ? 200 : 600; // Unicode limits below count code points, not UTF-16 units.
        cardTitle.value = intro ? '' : card.cardTitle();
        $('shorts-card-title-field').hidden = intro;
        $('shorts-card-text-label').textContent = intro ? '쇼츠 제목' : '본문 (최대 300자)';
        $('shorts-card-header-fields').hidden = !intro;
        cardChurch.value = introChurchName;
        cardDate.value = form.elements.sourcePublishedDate.value;
        cardFont.value = (intro ? introStyle.fontId : card.fontId()) || '';
        cardSize.max = intro ? '200' : '120';
        $('shorts-card-size-label').textContent = `글자 크기 (32–${cardSize.max})`;
        cardSize.value = String(intro ? introStyle.fontSize : card.fontSize() ?? 76);
        cardBackground.value = (intro ? introStyle.backgroundId : card.backgroundId()) || '';
        cardDuration.value = String(intro ? introStyle.durationSeconds : card.durationSeconds() ?? '');
        cardDuration.placeholder = String(endingDurationSeconds);
        cardTransition.value = (intro ? introStyle.transition : card.transition()) ?? '';
        cardSnapshot = {text: cardText.value, title:cardTitle.value, font: cardFont.value, size: cardSize.value, background: cardBackground.value,
            duration:cardDuration.value, transition:cardTransition.value, church:cardChurch.value, date:cardDate.value};
        $('shorts-card-status').textContent = '완료를 누르면 저장됩니다. 취소하면 변경 전으로 돌아갑니다.';
        renderCardDialog(); cardDialog.showModal(); (intro ? cardText : cardTitle).focus();
    }
    function updateCard() {
        if (!activeCard) return;
        const size = Number(cardSize.value);
        const maxSize = activeCard === 'intro' ? 200 : 120;
        if (!Number.isInteger(size) || size < 32 || size > maxSize) {
            $('shorts-card-status').textContent = `글자 크기는 32–${maxSize} 사이의 정수여야 합니다.`; return;
        }
        const duration = cardDuration.value === '' && activeCard !== 'intro' ? null : Number(cardDuration.value);
        if ((duration !== null && !validDuration(duration)) || (cardTransition.value !== '' && !transitionEffects.includes(cardTransition.value))) {
            $('shorts-card-status').textContent = '시간은 0.8–15초, 전환은 목록에서 선택해 주세요.'; return false;
        }
        if (cardFont.value !== '' && !validFont(cardFont.value)) {
            $('shorts-card-status').textContent = '글꼴은 목록에서 선택해 주세요.'; return false;
        }
        if (activeCard === 'intro' && (!cardDate.checkValidity() || [...cardChurch.value].length > 30 || /[\x00-\x1f\x7f]/.test(cardChurch.value))) {
            $('shorts-card-status').textContent = '교회명은 30자 이내, 날짜는 올바른 날짜로 입력해 주세요.'; return false;
        }
        if (activeCard !== 'intro' && (Array.from(cardTitle.value.trim()).length > 100
            || Array.from(cardText.value.trim()).length > 300
            || /[\x00-\x09\x0b-\x1f\x7f-\x9f]/.test(cardTitle.value.replace(/\r\n?/g, '\n'))
            || /[\x00-\x09\x0b-\x1f\x7f-\x9f]/.test(cardText.value.replace(/\r\n?/g, '\n')))) {
            $('shorts-card-status').textContent = '제목은 한 줄 100자, 본문은 300자 이내로 입력해 주세요.';
            return false;
        }
        const style = {fontId:cardFont.value || null, fontSize:size, backgroundId:cardBackground.value || null,
            durationSeconds:duration, transition:cardTransition.value || null};
        if (activeCard === 'intro') {
            const previous = introStyle.backgroundId; introStyle = style;
            introChurchName = cardChurch.value.trim();
            form.elements.sourcePublishedDate.value = cardDate.value;
            form.elements.title.value = Array.from(cardText.value.replace(/\r\n?/g, '\n')).slice(0, 100).join('');
            if (previous !== style.backgroundId) loadIntroPhoto();
            previewIntro(); refreshBodyHeaders();
        } else activeCard.updateCard(cardText.value, style, cardTitle.value);
        loadCardFont(style.fontId); renderOrder(); renderCardDialog();
        $('shorts-card-status').textContent = '변경사항이 반영되었습니다.';
        return true;
    }
    cardTitle.addEventListener('input', updateCard);
    cardChurch.addEventListener('input', updateCard);
    cardDate.addEventListener('input', updateCard);
    cardDuration.addEventListener('input', updateCard);
    cardTransition.addEventListener('change', () => {
        if (!activeCard) return;
        const intro = activeCard === 'intro';
        const previous = (intro ? introStyle.transition : activeCard.transition()) ?? transitionEffect;
        adjustDefaultDuration(cardDuration, intro, previous, cardTransition.value || transitionEffect,
            intro ? null : endingDurationSeconds);
        updateCard();
    });
    cardText.addEventListener('input', updateCard); cardSize.addEventListener('input', updateCard);
    cardFont.addEventListener('change', updateCard); cardBackground.addEventListener('change', updateCard);
    $('shorts-edit-intro').addEventListener('click', () => openCard('intro', $('shorts-edit-intro')));
    $('shorts-card-photos').addEventListener('click', () => {
        openPhotos(cardBackground.value, id => { cardBackground.value = id; updateCard(); }, true);
    });
    $('shorts-ending-photos').addEventListener('click', () => {
        openPhotos(endingBackground.value, id => {
            endingBackground.value = id;
            $('shorts-ending-photos').textContent = backgrounds.find(photo => photo.id === id).label + ' · 변경';
        });
    });
    function cancelCard() {
        if (cardSnapshot) {
            cardText.value = cardSnapshot.text; cardTitle.value = cardSnapshot.title;
            cardChurch.value = cardSnapshot.church; cardDate.value = cardSnapshot.date;
            cardFont.value = cardSnapshot.font;
            cardSize.value = cardSnapshot.size;
            cardBackground.value = cardSnapshot.background;
            cardDuration.value = cardSnapshot.duration; cardTransition.value = cardSnapshot.transition;
            updateCard();
        }
        cardDialog.close();
    }
    $('shorts-card-cancel').addEventListener('click', cancelCard);
    cardDialog.addEventListener('cancel', event => { event.preventDefault(); cancelCard(); });
    $('shorts-card-close').addEventListener('click', () => {
        const size = Number(cardSize.value);
        if (!Number.isInteger(size) || size < 32 || size > (activeCard === 'intro' ? 200 : 120)) { updateCard(); return; }
        if (!updateCard()) return;
        changed(); cardDialog.close();
    });
    cardDialog.addEventListener('close', () => {
        cardSize.value = String(activeCard === 'intro' ? introStyle.fontSize : activeCard?.fontSize() ?? 76);
        activeCard = null; cardOpener?.focus();
    });
    $('shorts-add-slide').addEventListener('click', () => { addSlide('', true); changed(); });
    ['shorts-prev-background', 'shorts-random-background', 'shorts-next-background'].forEach(id => {
        $(id)?.addEventListener('click', changed);
    });
    form.elements.title.addEventListener('input', () => { changed(); refreshBodyHeaders(); });
    form.elements.sourcePublishedDate.addEventListener('input', () => { changed(); previewIntro(); refreshBodyHeaders(); });
    introEnabled.addEventListener('change', changed);
    form.elements.youtubeUrl.addEventListener('input', changed);
    function saveDraft(includeFile = false, restoreVideo = false) {
        const generation = projectGeneration;
        const projectId = draft.projectId;
        pendingSaves++;
        const version = revision;
        const body = new FormData();
        body.append('action', 'saveDraft');
        if (restoreVideo) body.append('restoreVideo', '1');
        if (projectId) body.append('projectId', projectId);
        body.append('title', form.elements.title.value);
        body.append('sourcePublishedDate', form.elements.sourcePublishedDate.value);
        body.append('introChurchName', introChurchName);
        body.append('sourceType', sourceType());
        body.append('youtubeUrl', form.elements.youtubeUrl.value);
        body.append('storyboardOrder', JSON.stringify(storyboardOrder));
        body.append('endingTexts', JSON.stringify(texts()));
        body.append('endingTextAlign', draft.endingTextAlign === 'left' ? 'left' : 'center');
        body.append('endingTitles', JSON.stringify(endingTitles()));
        body.append('endingBackgroundIds', JSON.stringify(Array.from(slides.children, row => row.backgroundId())));
        body.append('fontId', fontSelect.value || 'nanum-gothic');
        body.append('introDurationSeconds', String(introStyle.durationSeconds));
        body.append('endingDurationSeconds', String(endingDurationSeconds));
        body.append('endingDurations', JSON.stringify(Array.from(slides.children, row => row.durationSeconds())));
        body.append('transitionEffect', transitionEffect);
        body.append('introTransition', introStyle.transition || '');
        body.append('endingTransitions', JSON.stringify(Array.from(slides.children, row => row.transition())));
        body.append('introFontId', introStyle.fontId || '');
        body.append('introFontSize', String(introStyle.fontSize));
        body.append('bodyTitleFontSize', bodyTitleFontSize === null ? '' : String(bodyTitleFontSize));
        body.append('bodyCaptionFontSize', String(bodyCaptionFontSize));
        body.append('introBackgroundId', introStyle.backgroundId || '');
        body.append('endingFontIds', JSON.stringify(Array.from(slides.children, row => row.fontId())));
        body.append('endingFontSizes', JSON.stringify(Array.from(slides.children, row => row.fontSize())));
        body.append('introEnabled', String(introEnabled.checked));
        body.append('endingEnabled', String(endingEnabled.checked));
        body.append('backgroundId', backgrounds[backgroundIndex].id);
        body.append('step', String(step));
        body.append('autoUploadYoutube', String($('shorts-auto-upload').checked));
        if (selected) Object.entries(selected).forEach(([key, value]) => {
            // The draft background belongs to step 2; final selection has its own background.
            if (key !== 'backgroundId' && value !== undefined) body.append(key, Array.isArray(value) ? JSON.stringify(value) : String(value));
        });
        if (selected) body.append('selectionBackgroundId', selected.backgroundId);
        const operation = saving.catch(() => {}).then(async () => {
            if (generation !== projectGeneration) throw new Error('프로젝트가 변경되어 이전 저장을 취소했습니다.');
            if (projectId) body.set('projectRevision', String(draft.projectRevision));
            $('shorts-draft-status').textContent = includeFile ? '원본·초안 저장 중…' : '초안 저장 중…';
            const data = await request(endpoint, {method: 'POST', headers: {'X-CSRF-Token': window.adminCsrf}, body});
            if (generation !== projectGeneration) return data.draft;
            if (draft.id && draft.id !== data.draft?.id) invalidateBodyPreview();
            draft = data.draft;
            savedRevision = version;
            $('shorts-draft-status').textContent = savedRevision === revision ? '✓ 변경사항 저장됨' : '변경사항 저장 대기…';
            sourceFields();
            return draft;
        });
        saving = operation.finally(() => { pendingSaves--; });
        return saving;
    }
    async function post(action, values = {}) {
        const generation = projectGeneration;
        const project = draft.projectId ? {projectId:draft.projectId, projectRevision:draft.projectRevision} : {};
        if (['newProject','reedit','reeditAutomation','dismiss'].includes(action)) Object.keys(project).forEach(key => delete project[key]);
        const result = await request(endpoint, {method:'POST', headers:{'X-CSRF-Token':window.adminCsrf},
            body:new URLSearchParams({action, ...project, ...values})});
        if (generation === projectGeneration && result.projectRevision !== undefined) draft.projectRevision = result.projectRevision;
        return result;
    }
    async function task(button, action) {
        if (busy || !initialized) return;
        busy = true; button.disabled = true; createStatus.textContent = '';
        try { await action(); }
        catch (error) { createStatus.textContent = error.message; $('shorts-project-status').textContent = error.message; }
        finally { busy = false; button.disabled = false; updateNavigation(); }
    }
    $('shorts-next-1').addEventListener('click', () => task($('shorts-next-1'), async () => {
        if (!form.elements.title.value.trim()) throw new Error('제목을 입력해 주세요.');
        if (!validYoutubeUrl(form.elements.youtubeUrl.value)) throw new Error('공개 단일 YouTube 영상 링크를 입력해 주세요.');
        await saveDraft(true);
        setStep(3);
        await saveDraft(false, true);
        await refreshQueue();
        createStatus.textContent = '';
    }));
    async function startSourceAction(action) {
        if (!form.elements.title.value.trim()) throw new Error('제목을 입력해 주세요.');
        if (sourceType() === 'youtube' && !validYoutubeUrl(form.elements.youtubeUrl.value)) throw new Error('공개 단일 YouTube 영상 링크를 입력해 주세요.');
        createStatus.textContent = '원본 링크와 초안을 저장하고 있습니다.';
        await saveDraft(true);
        const generation = projectGeneration;
        const data = await post(action, action === 'analyze' ? {prepareReview:'true'} : {});
        if (generation !== projectGeneration) return;
        if (data.draft?.projectId) applyProject(data.draft);
        else { draft = {...draft, ...data.draft, id:data.id}; selected = null; invalidateBodyPreview(); }
        setStep(3, false);
        await refreshQueue(false, true);
        createStatus.textContent = action === 'downloadSource'
            ? '영상 다운로드를 요청했습니다. 완료 후 AI 분석 버튼을 눌러 주세요.' : 'AI 분석 후 추천 장면 1개와 설교에 맞는 엔딩을 자동으로 저장합니다. 텔레그램 안내 후 최종 검수해 주세요.';
    }
    $('shorts-download-source').addEventListener('click', () => task($('shorts-download-source'), () => startSourceAction('downloadSource')));
    $('shorts-start-analysis').addEventListener('click', () => {
        if ($('shorts-start-analysis').disabled) return;
        task($('shorts-start-analysis'), () => startSourceAction('analyze'));
    });
    $('shorts-preparation-cancel').addEventListener('click', () => task($('shorts-preparation-cancel'), async () => {
        await saveDraft();
        const result = await post('cancelPreparation');
        applyProject(result.draft); await refreshQueue();
    }));
    $('shorts-preparation-retry').addEventListener('click', () => task($('shorts-preparation-retry'), async () => {
        await saveDraft();
        const values = {id:draft.id};
        if (selected?.candidateIds.length === 1) values.candidateId = selected.candidateIds[0];
        const result = await post('startPreparation', values);
        applyProject(result.draft); await refreshQueue();
    }));
    $('shorts-send-telegram').addEventListener('click', () => {
        const button = $('shorts-send-telegram');
        if (button.disabled) return;
        task(button, async () => {
            if (unsavedCaptions.size) throw new Error('수정한 자막을 먼저 저장해 주세요.');
            await saveDraft();
            const result = await post('sendTelegramReview', {id:draft.id});
            applyProject(result.draft);
            await refreshQueue();
            createStatus.textContent = '텔레그램 미리보기를 준비합니다. 영상의 승인 버튼을 눌러야 최종 제작됩니다.';
        });
    });
    async function selectAnalysis(id) {
        if (!id || id === draft.id) return;
        if (unsavedCaptions.size) throw new Error('수정한 자막을 먼저 저장해 주세요.');
        await saveDraft();
        const result = await post('selectAnalysis', {id});
        applyProject(result.draft);
        await refreshQueue();
        createStatus.textContent = '이전 분석과 해당 장면의 자막·선택 설정을 복원했습니다.';
    }
    $('shorts-back-2').addEventListener('click', () => setStep(3));
    $('shorts-back-3').addEventListener('click', () => setStep(1));
    form.addEventListener('submit', event => {
        event.preventDefault();
        if (step !== 4) return;
        if (busy || $('shorts-submit').disabled) return;
        if (currentJob?.status === 'completed') {
            if (!window.confirm('현재 편집 설정을 저장하고 최종 영상을 다시 제작할까요? 기존 완성 영상은 보존됩니다. 새 영상은 자동 업로드하지 않습니다.')) return;
            task($('shorts-submit'), rerenderCompleted);
            return;
        }
        task($('shorts-submit'), finalizeDesign);
    });
    function optionSelect(label, options, value, update) {
        const wrapper = node('label', '', label);
        const select = node('select', '');
        for (const item of options) {
            const option = node('option', '', item.label);
            option.value = String(item.id); select.append(option);
        }
        select.value = String(value);
        select.addEventListener('change', () => update(select.value));
        wrapper.append(select); return wrapper;
    }
    function observedCaptionPages(candidate, cues) {
        const rows = candidate?.timedCaptions;
        const duration = candidate?.durationSeconds;
        if (!Number.isFinite(duration) || duration <= 0 || !Array.isArray(rows) || !rows.length || rows.length > 512) return null;
        const validCue = cue => cue && Number.isFinite(cue.start) && Number.isFinite(cue.end)
            && cue.start >= 0 && cue.end > cue.start && cue.end <= duration
            && typeof cue.text === 'string' && cue.text.trim() !== '';
        const normalizeText = text => text.normalize('NFC').replace(/\r\n?/g, '\n');
        const sourceKey = source => Array.isArray(source) && source.every(validCue)
            ? JSON.stringify(source.map(cue => ({start:cue.start, end:cue.end, text:normalizeText(cue.text)}))) : null;
        const currentKey = sourceKey(cues);
        if (!currentKey || currentKey !== sourceKey(candidate.timedCaptionsSource)
            || !rows.every((row, index) => validCue(row) && normalizeText(row.text).split('\n').length <= 3
                && (!index || row.start >= rows[index - 1].start))) return null;
        const content = source => source.map(cue => normalizeText(cue.text)).join('').replace(/\s/gu, '');
        // Partial observations must never replace complete source captions. Genuine timed gaps stay intact.
        if (content(rows) !== content(cues)) return null;
        return rows.map(row => ({...row, text:normalizeText(row.text), weight:1}));
    }
    function captionPages(cue, width, measure) {
        if (!cue || !Number.isFinite(cue.start) || !Number.isFinite(cue.end) || cue.end <= cue.start || typeof cue.text !== 'string') return [];
        // Sentence endings take priority. Wrapping adds presentation breaks only; source text is untouched.
        const sentences = cue.text.normalize('NFC').match(/[^.!?。！？]*[.!?。！？]+[”"'’)]*\s*|[^.!?。！？]+$/gu) || [];
        const pages = [];
        for (const sentence of sentences) {
            const chars = Array.from(sentence), lines = [];
            while (chars.length) {
                let count = 0, wordBreak = 0;
                while (count < chars.length) {
                    if (chars[count] === '\n') { count++; break; }
                    if (count && measure(chars.slice(0, count + 1).join('')) > width) break;
                    count++;
                    if (/\s/u.test(chars[count - 1])) wordBreak = count;
                }
                if (count < chars.length && chars[count - 1] !== '\n' && wordBreak) count = wordBreak;
                const raw = chars.splice(0, Math.max(1, count)).join('');
                lines.push({raw, text:raw.replace(/\r?\n$/, '')});
            }
            for (let index = 0; index < lines.length; index += 3) {
                const chunk = lines.slice(index, index + 3);
                pages.push({text:chunk.map(line => line.text).join('\n'), weight:Array.from(chunk.map(line => line.raw).join('')).length});
            }
        }
        const total = pages.reduce((sum, page) => sum + page.weight, 0);
        let used = 0;
        return pages.map((page, index) => {
            const start = cue.start + (cue.end - cue.start) * used / total;
            used += page.weight;
            return {...page, start, end:index === pages.length - 1 ? cue.end : cue.start + (cue.end - cue.start) * used / total};
        });
    }
    function captionEditor(item, candidate, video, display, synchronize, card, speedControl, frame, title) {
        const date = node('div', 'shorts-body-date');
        const church = node('div', 'shorts-body-church');
        frame.append(date, church);
        const wrapper = node('div', 'shorts-caption-editor');
        const launch = node('button', 'shorts-button', '타임스탬프 자막 검수 · 수정'); launch.type = 'button';
        launch.setAttribute('aria-haspopup', 'dialog');
        const editor = node('dialog', 'shorts-caption-dialog');
        const heading = node('h3', '', `장면 ${candidate.id} · 타임스탬프 자막 검수 · 수정`);
        heading.id = `shorts-caption-heading-${candidate.id}`; editor.setAttribute('aria-labelledby', heading.id);
        const layout = node('div', 'shorts-caption-layout'), media = node('div', 'shorts-caption-media');
        const controls = node('div', 'shorts-caption-controls');
        const cancel = node('button', 'shorts-button shorts-caption-cancel', '취소'); cancel.type = 'button';
        const context = document.createElement('canvas').getContext('2d');
        let displayPages = [], cachedWidth = -1, cueVersion = 0, cachedVersion = -1;
        let modalActive = false;
        let originalSizes = {title:bodyTitleFontSize, caption:bodyCaptionFontSize};
        const sizeControls = node('fieldset', 'shorts-body-font-controls');
        sizeControls.append(node('legend', '', '본편 글자 크기 · 1080px 기준'));
        const titleSize = node('input', ''), captionSize = node('input', '');
        for (const [input, label, minimum, maximum] of [
            [titleSize, '상단 제목 (비워두면 자동 맞춤)', 24, 180],
            [captionSize, '하단 자막', 32, 120]
        ]) {
            const wrapper = node('label', '', label);
            input.type = 'number'; input.min = String(minimum); input.max = String(maximum); input.step = '1';
            input.addEventListener('input', () => {
                const size = input.value === '' && input === titleSize ? null : Number(input.value);
                if (size !== null && (!Number.isInteger(size) || size < minimum || size > maximum)) {
                    input.setCustomValidity(`${minimum}~${maximum}의 정수를 입력해 주세요.`); return;
                }
                input.setCustomValidity('');
                if (input === titleSize) bodyTitleFontSize = size; else bodyCaptionFontSize = size;
                cachedWidth = -1; edited();
            });
            wrapper.append(input); sizeControls.append(wrapper);
        }
        function restoreMedia() {
            if (!modalActive) return;
            const time = Number(video.currentTime) || 0, rate = video.playbackRate;
            video.pause();
            card.insertBefore(frame, card.children[0] || null);
            video.currentTime = time; video.playbackRate = rate;
            // The whole portrait frame moves intact; overlays never detach from their video.
            card.insertBefore(speedControl, wrapper);
            modalActive = false; activeCaptionEditor = null; cachedWidth = -1; syncCue(); launch.focus();
        }
        function cancelEditing() {
            if (savingCaptions) return;
            fields.length = 0; rows.replaceChildren();
            (candidate.captions || []).forEach(addRow);
            bodyTitleFontSize = originalSizes.title; bodyCaptionFontSize = originalSizes.caption;
            unsavedCaptions.delete(candidate.id); cueVersion++;
            status.textContent = '변경을 취소했습니다. 저장된 원본 자막을 유지합니다.';
            restoreMedia(); editor.close(); captionDisplays.forEach(refresh => refresh()); fitSequenceBody();
            synchronize(); updateNavigation();
        }
        launch.addEventListener('click', () => {
            if (modalActive || savingCaptions) return;
            if (activeCaptionEditor) { activeCaptionEditor(); if (activeCaptionEditor) return; }
            fields.length = 0; rows.replaceChildren(); (candidate.captions || []).forEach(addRow); cueVersion++;
            const time = Number(video.currentTime) || 0, rate = video.playbackRate;
            video.pause(); modalActive = true; activeCaptionEditor = cancelEditing;
            originalSizes = {title:bodyTitleFontSize, caption:bodyCaptionFontSize};
            titleSize.value = bodyTitleFontSize ?? ''; captionSize.value = String(bodyCaptionFontSize);
            media.append(frame, speedControl); editor.showModal();
            video.currentTime = time; video.playbackRate = rate; cachedWidth = -1; syncCue();
            // Presentation pages are estimates, not new source timestamps or editable cues.
            // Opening/saving the editor must not turn proportional page timing into manual corrections.
            rows.scrollTop = 0;
        });
        cancel.addEventListener('click', cancelEditing);
        editor.addEventListener('cancel', event => { event.preventDefault(); cancelEditing(); });
        editor.addEventListener('close', () => { if (modalActive) cancelEditing(); });
        const rows = node('div', 'shorts-caption-rows');
        const status = node('p', 'shorts-caption-status', '원본 시간(초) 기준 · 긴 자막의 화면 페이지 전환은 추정이며 실제 발화 정렬이 아닙니다. 수정 후 자막 저장을 눌러 주세요.');
        status.setAttribute('role', 'status');
        const save = node('button', 'shorts-button shorts-caption-save', '자막 저장'); save.type = 'button';
        const add = node('button', 'shorts-button shorts-caption-add', '자막 추가'); add.type = 'button';
        let savingCaptions = false;
        const fields = [];
        const cues = () => fields.map(field => ({start:field.start.value === '' ? NaN : Number(field.start.value),
            end:field.end.value === '' ? NaN : Number(field.end.value), text:field.text.value}));
        function syncCue() {
            const currentTime = Number(video.currentTime) || 0;
            cues().forEach((cue, index) => fields[index].row.classList.toggle('active', currentTime >= cue.start && currentTime < cue.end));
            const scale = (frame.clientWidth || frame.getBoundingClientRect().width || 280) / 1080;
            const family = fontFamilies[fontSelect.value] || fontFamilies['nanum-gothic'];
            fitBodyHeader(title, date, church, context, family, scale);
            display.style.fontFamily = `"${family}", sans-serif`;
            display.style.fontSize = `${bodyCaptionFontSize * scale}px`;
            const style = window.getComputedStyle ? window.getComputedStyle(display) : null;
            context.font = style ? `${style.fontSize} ${style.fontFamily}` : '17px sans-serif';
            const width = Math.max(1, (display.clientWidth || display.getBoundingClientRect().width || 240) - 24);
            if (cachedWidth !== width || cachedVersion !== cueVersion) {
                const observed = observedCaptionPages(candidate, cues());
                displayPages = observed && bodyCaptionFontSize === 78 ? observed
                    : (observed || cues()).flatMap(cue => captionPages(cue, 22 * 78 / bodyCaptionFontSize, bodyTextUnits));
                cachedWidth = width; cachedVersion = cueVersion;
            }
            const active = displayPages.filter(page => currentTime >= page.start && currentTime < page.end);
            let shown = null;
            if (active.length) {
                // Overlapping source cues share each boundary interval instead of producing six visible lines.
                // Every page still receives time strictly inside its original cue, with no source mutation.
                let start = -Infinity, end = Infinity;
                for (const page of displayPages) for (const boundary of [page.start, page.end]) {
                    if (boundary <= currentTime) start = Math.max(start, boundary);
                    else end = Math.min(end, boundary);
                }
                const total = active.reduce((sum, page) => sum + page.weight, 0);
                let fraction = (currentTime - start) / (end - start) * total;
                shown = active[active.length - 1];
                for (const page of active) {
                    if (fraction < page.weight) { shown = page; break; }
                    fraction -= page.weight;
                }
            }
            display.textContent = shown ? shown.text : '';
            display.setAttribute('aria-label', shown
                ? `현재 자막 · ${displayPages.indexOf(shown) + 1}/${displayPages.length} 페이지 · 최대 3줄`
                : '현재 자막 · 최대 3줄 자동 페이지');
        }
        captionDisplays.set(candidate.id, syncCue);
        function edited() {
            unsavedCaptions.add(candidate.id); status.textContent = '저장하지 않은 자막 수정이 있습니다.';
            cueVersion++;
            syncCue(); synchronize(); updateNavigation();
        }
        function addRow(cue) {
            const row = node('div', 'shorts-caption-row');
            const times = node('div', 'shorts-caption-times');
            const field = {row};
            for (const [key, label] of [['start', '시작(초)'], ['end', '종료(초)']]) {
                const wrapper = node('label', '', label), input = node('input', '');
                // Preserve fractional ASR timestamps; hundredth-second steps block the parent form submission.
                input.type = 'number'; input.min = '0'; input.max = String(candidate.durationSeconds); input.step = 'any';
                input.value = String(cue[key]); input.disabled = savingCaptions;
                input.addEventListener('input', edited); wrapper.append(input); times.append(wrapper); field[key] = input;
            }
            const seek = node('button', 'shorts-button shorts-caption-seek', '이 구간 듣기'); seek.type = 'button';
            seek.addEventListener('click', () => {
                const time = Number(field.start.value);
                if (Number.isFinite(time) && time >= 0 && time < candidate.durationSeconds) {
                    video.currentTime = time; syncCue();
                    video.play().catch(() => { status.textContent = '영상 재생 버튼을 눌러 주세요.'; });
                }
            });
            const remove = node('button', 'shorts-button shorts-caption-delete', '삭제'); remove.type = 'button';
            remove.addEventListener('click', () => {
                if (savingCaptions) return;
                fields.splice(fields.indexOf(field), 1); row.remove(); edited();
            });
            field.text = node('textarea', ''); field.text.value = cue.text; field.text.maxLength = 2000;
            field.text.setAttribute('aria-label', `장면 ${candidate.id} 자막 내용`);
            field.text.addEventListener('input', edited);
            times.append(seek, remove); row.append(times, field.text); rows.append(row); fields.push(field);
        }
        (candidate.captions || []).forEach(addRow);
        add.addEventListener('click', () => {
            if (savingCaptions || fields.length >= 512) return;
            const start = Math.min(Math.max(0, Number(video.currentTime) || 0), Math.max(0, candidate.durationSeconds - 0.1));
            addRow({start, end:Math.min(start + 2, candidate.durationSeconds), text:''}); edited();
        });
        const saveCaptions = async () => {
            if (savingCaptions || !titleSize.reportValidity() || !captionSize.reportValidity()) return;
            const captions = cues();
            let previous = -1, total = 0;
            const valid = captions.every(cue => {
                const length = Array.from(cue.text).length; total += length;
                const ok = Number.isFinite(cue.start) && Number.isFinite(cue.end) && cue.start >= 0
                    && cue.start >= previous && cue.end > cue.start && cue.end <= candidate.durationSeconds
                    && cue.text.trim() !== '' && length <= 2000;
                previous = cue.start; return ok;
            });
            if (!valid || captions.length > 512 || total > 100000) {
                status.textContent = '자막의 시작·종료 시간(원본 범위, 시작순)과 내용(1~2000자)을 확인해 주세요.'; return;
            }
            savingCaptions = true; unsavedCaptions.add(candidate.id); synchronize(); updateNavigation();
            editor.querySelectorAll('input,textarea,button,select').forEach(control => { control.disabled = true; });
            status.textContent = '자막 저장 중…';
            try {
                const result = await post('saveCandidateCaptions', {id:item.id, candidateId:candidate.id,
                    captions:JSON.stringify(captions), captionsRevision:candidate.captionsRevision ?? 0});
                candidate.captions = result.captions; candidate.captionsRevision = result.captionsRevision;
                unsavedCaptions.delete(candidate.id);
                if (selected.candidateIds.includes(candidate.id)) {
                    selected.captionsRevision = result.captionsRevision; invalidateBodyPreview(); changed();
                }
                changed(); await saveDraft();
                originalSizes = {title:bodyTitleFontSize, caption:bodyCaptionFontSize};
                cueVersion++;
                captionDisplays.forEach(refresh => refresh()); fitSequenceBody();
                status.textContent = '✓ 자막·글자 크기 저장됨 · 최종 제작에 반영됩니다.';
                restoreMedia(); editor.close();
            } catch (error) { status.textContent = error.message; }
            finally {
                savingCaptions = false;
                editor.querySelectorAll('input,textarea,button,select').forEach(control => { control.disabled = false; });
                speedControl.querySelectorAll('select').forEach(control => { control.disabled = false; });
                synchronize(); updateNavigation();
            }
        };
        captionSavers.set(candidate.id, saveCaptions);
        save.addEventListener('click', saveCaptions);
        for (const event of ['timeupdate', 'seeking', 'seeked', 'loadedmetadata', 'ratechange']) video.addEventListener(event, syncCue);
        const footer = node('div', 'shorts-caption-footer'); footer.append(add, save, cancel);
        controls.append(sizeControls, rows); layout.append(media, controls); editor.append(heading, layout, footer, status);
        wrapper.append(launch, editor);
        if (typeof ResizeObserver !== 'undefined') new ResizeObserver(syncCue).observe(frame);
        syncCue(); return wrapper;
    }
    function drawRestorePreview(item) {
        const preview = item.restorePreview;
        if (preview?.candidates?.length !== 3 || unsavedCaptions.size || activeCaptionEditor) return;
        const key = `restore:${item.id}:${preview.id}`;
        if (candidateKey === key) return;
        candidateKey = key;
        const cards = preview.candidates.map(candidate => {
            const card = node('article', 'shorts-candidate');
            const video = node('video', '');
            video.controls = true; video.preload = 'metadata'; video.playsInline = true;
            video.src = `${endpoint}?action=preview&id=${encodeURIComponent(preview.id)}&candidateId=${encodeURIComponent(candidate.id)}`;
            card.append(video, node('p', '', `후보 ${candidate.id} · 복사 완료 후 선택·편집할 수 있습니다.`));
            return card;
        });
        $('shorts-candidates').replaceChildren(...cards);
        $('shorts-finalize').disabled = true;
    }
    function drawCandidates(item) {
        if (!Array.isArray(item.candidates) || item.candidates.length !== 3) return;
        const key = item.id + JSON.stringify(item.candidates);
        if (key === candidateKey || unsavedCaptions.size || activeCaptionEditor) return;
        captionDisplays.clear(); captionSavers.clear();
        candidateKey = key;
        $('shorts-candidates').replaceChildren();
        const first = item.candidates[0];
        selected ||= {candidateIds:[], speed:1.2, backgroundId:first.backgroundId,
            musicId:selected?.musicId ?? (musicCatalog.some(track => track.id === first.musicId) ? first.musicId : 'none'),
            musicStartSeconds:selected?.musicStartSeconds ?? 0, musicVolume:selectedMusicVolume(),
            removeSilence:true, captionsRevision:0};
        const chosen = item.candidates.find(candidate => selected.candidateIds.includes(candidate.id));
        if (chosen && (selected.captionsRevision ?? 0) !== (chosen.captionsRevision ?? 0)) {
            selected.captionsRevision = chosen.captionsRevision ?? 0; invalidateBodyPreview(); changed();
        }
        const syncCards = [];
        function synchronize() {
            syncCards.forEach(sync => sync());
            $('shorts-finalize').disabled = selected.candidateIds.length !== 1 || unsavedCaptions.size > 0;
            $('shorts-finalize').textContent = unsavedCaptions.size ? '수정한 자막을 먼저 저장하세요' : '다음 →';
        }
        for (const candidate of item.candidates) {
            const card = node('article', 'shorts-candidate'); card.dataset.candidate = candidate.id;
            const video = node('video', '');
            video.controls = true; video.preload = 'metadata'; video.playsInline = true;
            video.muted = false; video.defaultMuted = false; video.volume = 1;
            video.src = `${endpoint}?action=preview&id=${encodeURIComponent(item.id)}&candidateId=${encodeURIComponent(candidate.id)}&v=${encodeURIComponent(candidate.previewVersion ?? 1)}`;
            let reviewSpeed = selected.candidateIds.includes(candidate.id) && validSpeed(selected.speed)
                ? Number(selected.speed) : 1.2;
            const applySpeed = () => { video.defaultPlaybackRate = reviewSpeed; video.playbackRate = reviewSpeed; };
            const saveReviewSpeed = () => {
                if (selected.candidateIds.includes(candidate.id) && selected.speed !== reviewSpeed) {
                    selected.speed = reviewSpeed;
                    $('shorts-body-speed').value = String(reviewSpeed);
                    invalidateBodyPreview(); changed(); updateNavigation();
                }
            };
            video.restoreReviewSpeed = () => {
                if (selected.candidateIds.includes(candidate.id) && validSpeed(selected.speed)) {
                    reviewSpeed = Number(selected.speed);
                    applySpeed();
                    speedControl.querySelectorAll('select')[0].value = String(reviewSpeed);
                }
            };
            applySpeed(); video.addEventListener('loadedmetadata', applySpeed);
            video.addEventListener('play', () => {
                $('shorts-candidates').querySelectorAll('video').forEach(other => { if (other !== video) other.pause(); });
            });
            const display = node('div', 'shorts-review-caption');
            display.tabIndex = 0; display.setAttribute('role', 'region');
            display.setAttribute('aria-label', '현재 자막 · 최대 3줄 자동 페이지');
            const note = node('p', 'shorts-muted', `${candidate.startSeconds.toFixed(1)}초부터 · ${candidate.durationSeconds.toFixed(1)}초 본편`);
            video.addEventListener('error', () => { note.textContent = '미리보기를 재생하지 못했습니다. 로그인 또는 서버 영상 상태를 확인해 주세요.'; });
            const choose = node('button', 'shorts-button', '이 장면 선택'); choose.type = 'button';
            choose.addEventListener('click', () => {
                selected.candidateIds = [candidate.id]; selected.speed = reviewSpeed;
                selected.captionsRevision = candidate.captionsRevision ?? 0;
                invalidateBodyPreview(); synchronize(); changed(); updateNavigation();
            });
            const speedControl = optionSelect('검수 재생 속도', reviewSpeeds.map(id => ({id,label:`${id}배`})), reviewSpeed, value => {
                if (validSpeed(value)) { reviewSpeed = Number(value); applySpeed(); saveReviewSpeed(); }
            });
            video.addEventListener('ratechange', () => {
                const rate = Number(video.playbackRate);
                reviewSpeed = Number.isFinite(rate) ? Math.max(1, Math.min(1.8, Math.round(rate * 10) / 10)) : 1.2;
                if (video.playbackRate !== reviewSpeed) video.playbackRate = reviewSpeed;
                video.defaultPlaybackRate = reviewSpeed;
                speedControl.querySelectorAll('select')[0].value = String(reviewSpeed);
                saveReviewSpeed();
            });
            const frame = node('div', 'shorts-candidate-frame');
            const title = node('div', 'shorts-candidate-title');
            frame.append(video, title, display);
            card.append(frame, node('h4', '', `장면 ${candidate.id}`), note, speedControl,
                captionEditor(item, candidate, video, display, synchronize, card, speedControl, frame, title), choose);
            syncCards.push(() => {
                const active = selected.candidateIds.includes(candidate.id);
                card.classList.toggle('selected', active); choose.setAttribute('aria-pressed', String(active));
                choose.textContent = active ? '선택됨 · 1/3' : '이 장면 선택';
            });
            $('shorts-candidates').append(card);
        }
        synchronize();
    }
    const analysisStages = {
        queued:'작업 대기', starting_analysis:'분석 준비 중', preparing_source:'영상 파일 준비 중',
        downloading_source:'서버에 원본 저장 중', inspecting_source:'영상 파일 확인 중', reading_captions:'자막 확인 중',
        transcribing:'음성 전사 중', selecting_excerpts:'AI 장면 선택 중',
        rendering_candidate_1:'미리보기 1/3 렌더링 중', rendering_candidate_2:'미리보기 2/3 렌더링 중',
        rendering_candidate_3:'미리보기 3/3 렌더링 중', candidates_ready:'미리보기 준비 완료'
    };
    function failedStageLabel(item) {
        const label = analysisStages[item.stage];
        return label ? `실패 단계: ${label.replace(/ 중$/, '')} · ` : '';
    }
    function displayJob(item) {
        currentJob = item;
        const upload = item.youtubeUpload;
        const uploadLabels = {pending:'비공개 업로드 대기 중',uploading:'비공개 업로드 중',uploaded:'YouTube 비공개 업로드 완료',
            failed:'YouTube 업로드 실패',not_configured:'YouTube 연결 필요 · 업로드되지 않았습니다.',disabled:'자동 업로드 안 함'};
        $('shorts-upload-status').textContent = upload ? (uploadLabels[upload.status] || '업로드 상태 확인 중') + (upload.error ? ` · ${upload.error}` : '') : '';
        $('shorts-auto-upload').disabled = !youtubeUploadConfigured || ['rendering','completed'].includes(item.status);
        $('shorts-submit').disabled = item.status === 'rendering';

        const labels = {source_ready:'영상 다운로드 완료 · AI 분석을 눌러 주세요',queued:'작업 대기',analyzing:'AI 구간 분석 중',awaiting_selection:'미리보기 3개 준비 완료',rendering:'최종 영상 제작 중',completed:'제작 완료',failed:'작업 실패',canceled:'제작이 취소되었습니다.'};
        finalizing = item.status === 'rendering';
        const stageLabel = analysisStages[item.stage] || (item.status === 'queued' ? analysisStages.queued : '');
        const restoring = !!draft.cloneFromJobId && ['queued', 'analyzing'].includes(item.status);
        const statusLabel = restoring ? '기존 원본·분석 후보 복원 중 (재다운로드 없음)'
            : item.status === 'analyzing' && ['preparing_source', 'downloading_source'].includes(item.stage)
                ? '영상 다운로드 중' : labels[item.status] || '서버 상태 확인 중';
        const detail = item.status === 'failed'
            ? `작업 실패 · ${failedStageLabel(item)}${item.error || '서버에서 작업을 완료하지 못했습니다. 다시 분석하거나 관리자에게 확인해 주세요.'}`
            : `${statusLabel}${stageLabel ? ' · ' + stageLabel : ''}`;
        $('shorts-analysis-status').textContent = detail;
        $('shorts-render-status').textContent = detail;
        const analysisProgress = $('shorts-analysis-progress');
        const analyzing = ['queued', 'analyzing'].includes(item.status);
        analysisProgress.hidden = !analyzing;
        $('shorts-analysis-status').setAttribute('aria-busy', String(analyzing));
        if (analyzing && typeof item.progress === 'number' && Number.isFinite(item.progress)
            && item.progress >= 0 && item.progress <= 100) {
            analysisProgress.value = item.progress;
            $('shorts-analysis-status').textContent += ` · ${item.progress}%`;
        } else analysisProgress.removeAttribute('value');
        $('shorts-analysis-actions').replaceChildren();
        if (item.status === 'failed') {
            // currentJob is owned by the current draft even when absent from the queue list.
            $('shorts-analysis-actions').append(failureActions(item));
            $('shorts-candidates').replaceChildren(); candidateKey = '';
        }
        const progress = $('shorts-progress');
        progress.hidden = !['rendering', 'completed'].includes(item.status);
        $('shorts-render-heading').textContent = item.status === 'completed' ? '쇼츠가 완성되었습니다.'
            : item.status === 'rendering' ? '선택한 장면을 쇼츠로 완성하고 있어요.' : '최종 제작을 준비해 주세요.';
        if (typeof item.progress === 'number' && Number.isFinite(item.progress) && item.progress >= 0 && item.progress <= 100) {
            progress.value = item.progress;
            $('shorts-render-status').textContent += ` · ${item.progress}%`;
        } else progress.removeAttribute('value');
        if (item.status === 'completed') {
            progress.value = 100;
            $('shorts-render-status').textContent = '제작 완료 · 100%';
            if (completedPreviewId !== item.id) {
                completedPreviewId = item.id;
                const video = $('shorts-final-preview');
                video.src = `${endpoint}?action=finalPreview&id=${encodeURIComponent(item.id)}`;
                video.hidden = false; video.load();
            }
        }
        if (item.status === 'canceled') {
            const video = $('shorts-final-preview'); video.pause(); video.removeAttribute('src'); video.hidden = true;
            completedPreviewId = null;
            $('shorts-finalize').disabled = true;
        }
        if (item.status === 'failed') {
            $('shorts-analysis-status').textContent += ' 오류 상세를 확인해 주세요.';
            $('shorts-finalize').disabled = true;
        }
        if (item.status === 'awaiting_selection') drawCandidates(item);
        else if (item.restorePreview) drawRestorePreview(item);
        if (step === 4 && selected && sequenceCandidate?.id !== selected.candidateIds[0]) prepareSequence();
        updateNavigation();
        if (['rendering','completed'].includes(item.status) && step === 3) setStep(4, false);
    }
    const queueActions = new Set();
    function failureActions(item) {
        const row = node('div', '', `${item.title} · 작업 실패`);
        const details = node('details');
        details.append(node('summary', '', '오류 상세'), node('p', '',
            failedStageLabel(item) + (item.error || '서버에서 오류 상세를 제공하지 않았습니다. 관리자에게 확인해 주세요.')));
        row.append(details);
        if (item.id === draft.id && draft.cloneFromJobId && !draft.sourceReady) {
            row.append(node('p', '', '기존 분석 복원에 실패했습니다. 오류를 확인한 뒤 원본 완성 영상에서 재편집을 다시 시작해 주세요. 자동 다운로드나 유료 분석은 실행하지 않습니다.'));
            return row;
        }
        const button = node('button', '', '다시 분석');
        button.type = 'button'; button.disabled = queueActions.has(item.id);
        const note = node('span'); note.setAttribute('role', 'status');
        button.addEventListener('click', async () => {
            if (queueActions.has(item.id) || busy || pendingSaves || queueLoading) return;
            queueActions.add(item.id); button.disabled = true; busy = true; updateNavigation();
            try {
                if (item.id !== draft.id) throw new Error('해당 프로젝트를 먼저 열어 주세요.');
                await startSourceAction(draft.sourceReady ? 'analyze' : 'downloadSource');
            } catch (error) { note.textContent = error.message; }
            finally { queueActions.delete(item.id); button.disabled = false; busy = false; updateNavigation(); }
        });
        row.append(button, note);
        return row;
    }
    function applyProject(value) {
        projectGeneration++; latestGeneration++;
        revision = 0; savedRevision = 0;
        aiDesignFlight = null; aiDesignTerminal = ''; aiDesignMessage = '';
        currentJob = null; candidateKey = ''; completedPreviewId = '';
        if (form.elements.source) form.elements.source.value = '';
        finalizing = false;
        unsavedCaptions.clear(); captionSavers.clear();
        invalidateBodyPreview(); selected = null; measuredBody = null;
        if (musicDialog.open) closeMusic();
        $('shorts-candidates').replaceChildren();
        $('shorts-final-preview').hidden = true; $('shorts-final-preview').removeAttribute('src');
        createStatus.textContent = ''; $('shorts-draft-status').textContent = '';
        draft = value || {};
        $('shorts-auto-upload').checked = draft.autoUploadYoutube === true;
        form.elements.title.value = draft.title || '';
        introEnabled.checked = draft.introEnabled === true || Object.keys(draft).length === 0;
        endingEnabled.checked = draft.endingEnabled !== false;
        form.elements.youtubeUrl.value = draft.youtubeUrl || '';
        form.elements.sourcePublishedDate.value = draft.sourcePublishedDate || '';
        introChurchName = draft.introChurchName ?? '라이트하우스 순천 더교회';
        fontSelect.value = draft.fontId || 'nanum-gothic';
        bodyTitleFontSize = draft.bodyTitleFontSize ?? null;
        bodyCaptionFontSize = draft.bodyCaptionFontSize ?? 78;
        transitionEffect = draft.transitionEffect ?? 'none';
        endingDurationSeconds = draft.endingDurationSeconds ?? defaultDuration(false, transitionEffect);
        introStyle = {fontId:draft.introFontId ?? null, fontSize:draft.introFontSize ?? 90, backgroundId:draft.introBackgroundId ?? null,
            durationSeconds:draft.introDurationSeconds ?? defaultDuration(true, draft.introTransition ?? transitionEffect), transition:draft.introTransition ?? null};
        loadIntroPhoto(); loadCardFont(introStyle.fontId);
        loadFont();
        storyboardOrder = [];
        slides.replaceChildren(); (draft.endingTexts || []).forEach((text, index) =>
            addSlide(text, false, draft.endingBackgroundIds?.[index] ?? null,
                draft.endingFontIds?.[index] ?? null, draft.endingFontSizes?.[index] ?? 76,
                draft.endingDurations?.[index] ?? (draft.endingDurationSeconds == null && draft.endingTransitions?.[index] != null
                    && draft.endingTransitions[index] !== transitionEffect
                    ? defaultDuration(false, draft.endingTransitions[index]) : null),
                draft.endingTransitions?.[index] ?? null, draft.endingTitles?.[index]));
        storyboardOrder = Array.isArray(draft.storyboardOrder) ? [...draft.storyboardOrder] : [];
        renderOrder();
        const savedBackground = backgrounds.findIndex(item => item.id === draft.backgroundId);
        backgroundIndex = savedBackground >= 0 ? savedBackground : initialBackgroundIndex();
        loadBackground();
        selected = draft.selection ? {
            candidateIds:draft.selection.candidateIds || [draft.selection.candidateId],
            speed:draft.selection.speed, backgroundId:draft.selection.backgroundId, musicId:draft.selection.musicId,
            musicStartSeconds:draft.selection.musicStartSeconds ?? 0, musicVolume:selectedMusicVolume(draft.selection),
            removeSilence:draft.selection.removeSilence ?? true,
            bodyPreviewRevision:draft.selection.bodyPreviewRevision, captionsRevision:draft.selection.captionsRevision ?? 0
        } : null;
        sourceFields(); initialized = true;
        $('shorts-draft-status').textContent = '✓ 변경사항 저장됨';
        $('shorts-project-title').textContent = draft.title || '새 쇼츠 프로젝트';
        setStep([1,2,3,4].includes(draft.step) ? draft.step : 1, false);
    }
    function showEditor(open) {
        if (!open) stopSequence();
        if (!open && musicDialog.open) closeMusic();
        if (editorOpen !== open) projectGeneration++;
        editorOpen = open;
        $('shorts-projects').hidden = open;
        $('shorts-editor').hidden = !open;
    }
    async function saveBeforeLeaving() {
        if (!editorOpen || !draft.projectId) return;
        for (const id of Array.from(unsavedCaptions)) await captionSavers.get(id)?.();
        if (unsavedCaptions.size) throw new Error('자막 수정 내용을 저장한 뒤 프로젝트를 이동해 주세요.');
        await saveDraft();
        if (savedRevision !== revision) throw new Error('저장 중 내용이 바뀌었습니다. 다시 눌러 최신 내용을 저장해 주세요.');
    }
    function renderProjects(projects) {
        const list = $('shorts-project-list'); list.replaceChildren();
        const visible = projects.filter(project => project.status !== 'deleted');
        $('shorts-project-status').textContent = visible.length ? '' : '저장한 제작 프로젝트가 없습니다.';
        for (const project of visible) {
            const card = node('article', 'shorts-project');
            card.append(node('h5', '', project.title));
            const labels = {draft:'입력 내용 저장됨',source_ready:'다운로드 완료 · AI 분석 가능',queued:'작업 대기 중',analyzing:'분석 중',awaiting_selection:'편집 가능',rendering:'최종 제작 중',completed:'제작 완료 · 다시 편집 가능',failed:'작업 확인 필요',canceled:'제작 취소됨 · 프로젝트는 보관 중',deleting:'삭제 요청됨 · 서버에서 원본·전사·미리보기 정리 중'};
            const phase = [1,2,3,4].includes(project.step) ? project.step : 1;
            const stageNames = ['원본 선택', 'AI 장면 선택', '인트로·엔딩·배경음악', '최종 제작'];
            card.append(node('p', 'shorts-muted', `STEP 0${phase} · ${stageNames[phase - 1]} — ${preparationLabels[project.preparationState] || labels[project.status] || project.status}`));
            if (project.status === 'deleting') {
                const progress = node('p', 'shorts-delete-progress', project.error ? '삭제하지 못했습니다' : '삭제 중입니다');
                progress.setAttribute('role', 'status');
                if (!project.error) {
                    const spinner = node('span', 'shorts-delete-spinner');
                    spinner.setAttribute('aria-hidden', 'true');
                    progress.prepend(spinner);
                }
                card.append(progress);
                card.append(node('p', '', project.error ? `삭제 실패: ${project.error}` : '진행 중인 작업이 안전하게 멈춘 뒤 삭제됩니다. 완성 영상의 의존 파일은 보호됩니다.'));
                if (project.error) {
                    const retry = node('button','shorts-button','삭제 다시 시도'); retry.type = 'button';
                    retry.addEventListener('click', () => task(retry, async () => {
                        await post('deleteProject', {projectId:project.projectId, projectRevision:project.projectRevision});
                        await refreshQueue();
                    })); card.append(retry);
                }
            } else {
                const actions = node('div', 'shorts-actions');
                const open = node('button', 'shorts-button primary', project.status === 'completed' ? '수정 후 다시 제작' : '이어서 편집'); open.type = 'button';
                open.addEventListener('click', () => task(open, async () => {
                    await saving;
                    const result = await post('openProject', {projectId:project.projectId});
                    applyProject(result.draft); showEditor(true); await refreshQueue();
                }));
                const remove = node('button', 'shorts-button shorts-delete', '삭제'); remove.type = 'button';
                remove.addEventListener('click', () => task(remove, async () => {
                    if (!window.confirm('이 프로젝트를 삭제할까요? 연결된 원본·전사·미리보기·디자인이 삭제됩니다. 완성 영상과 그 재생에 필요한 파일은 보존됩니다. 되돌릴 수 없습니다.')) return;
                    const result = await post('deleteProject', {projectId:project.projectId, projectRevision:project.projectRevision});
                    await refreshQueue();
                    $('shorts-project-status').textContent = result.cleanupPending ? '삭제를 요청했습니다. 서버 정리가 끝날 때까지 목록에 삭제 중으로 표시됩니다.' : '프로젝트를 삭제했습니다.';
                }));
                actions.append(open, remove); card.append(actions);
            }
            list.append(card);
        }
    }
    async function createProject() {
        await saveBeforeLeaving();
        const result = await post('newProject');
        applyProject(result.draft); showEditor(true); await refreshQueue();
        loadLatest();
    }
    $('shorts-project-new').addEventListener('click', () => task($('shorts-project-new'), createProject));
    $('shorts-project-back').addEventListener('click', () => task($('shorts-project-back'), async () => {
        await saveBeforeLeaving();
        await post('closeProject');
        showEditor(false); await refreshQueue();
    }));
    async function refreshQueue(restore = false, mutation = false) {
        const restoreRevision = revision;
        if (queueLoading || (queueActions.size && !mutation)) return;
        queueLoading = true;
        try {
            const generation = projectGeneration;
            const target = restore && deepLinkProjectId ? deepLinkProjectId : (editorOpen ? draft.projectId : null);
            const query = target ? `?projectId=${encodeURIComponent(target)}` : '';
            const data = await request(endpoint + query);
            if (generation !== projectGeneration) return;
            renderProjects(data.projects || []);

            aiConfigured = data.aiConfigured === true;
            telegramReviewConfigured = data.telegramReviewConfigured === true;
            youtubeUploadConfigured = data.youtubeUploadConfigured === true;
            $('shorts-youtube-management').hidden = data.youtubeCanManage !== true;
            $('shorts-youtube-connect').disabled = busy;
            $('shorts-youtube-disconnect').disabled = !youtubeUploadConfigured || busy;
            $('shorts-auto-upload').disabled = !youtubeUploadConfigured;
            $('shorts-upload-capability').textContent = youtubeUploadConfigured
                ? 'YouTube 비공개 업로드 연결이 준비되었습니다.'
                : 'YouTube 연결 필요 · 자동 업로드는 연결 설정 전에는 실행되지 않습니다.';
            musicCatalog = Array.isArray(data.music) && data.music.length ? data.music : [{id:'none',label:'음악 없음'}];
            savedMusicTrack = data.savedMusic && typeof data.savedMusic.id === 'string'
                && typeof data.savedMusic.label === 'string' ? data.savedMusic : null;
            musicReason = data.musicUnavailableReason || '';
            if (restore) {
                const typed = revision !== restoreRevision ? {
                    title:form.elements.title.value, youtubeUrl:form.elements.youtubeUrl.value,
                    sourcePublishedDate:form.elements.sourcePublishedDate.value} : null;
                applyProject(data.draft);
                if (typed) { Object.entries(typed).forEach(([key,value]) => { form.elements[key].value = value; }); changed(); }
                showEditor(data.editorOpen === true || !!deepLinkProjectId && !!data.draft?.projectId);
                if (deepLinkProjectId && editorOpen) { selectSubTab(0); $('shorts-tab')?.click(); }
            } else if (editorOpen && data.draft?.projectId === draft.projectId
                && data.draft.projectRevision !== draft.projectRevision
                && (draft.reviewPreparation || data.draft.reviewPreparation)
                && revision === savedRevision && !pendingSaves && !activeCard && !activeCaptionEditor && !unsavedCaptions.size) {
                applyProject(data.draft);
            }
            if (data.draft?.projectId === draft.projectId && data.draft?.id === draft.id) {
                for (const key of ['analysisUsed','aiDesignUsed','analysisHistory','sourceJobId','sourceReady']) {
                    if (data.draft[key] !== undefined) draft[key] = data.draft[key];
                }
            }
            if (!aiConfigured && !draft.id) createStatus.textContent = 'AI 인증 또는 전사 설정이 아직 준비되지 않았습니다. OpenRouter API 키와 분석·전사 설정을 확인해 주세요. 원본·초안 저장은 가능하며 분석은 서버 준비 후 사용할 수 있습니다.';
            const item = data.currentJob?.id === draft.id ? data.currentJob : data.items.find(item => item.id === draft.id);
            if (item) displayJob(item);
            else { currentJob = null; updateNavigation(); }
            if (!canVisit(step)) setStep(canVisit(3) ? 3 : 1, false);
            pollAiDesign();
        } catch (error) { createStatus.textContent = error.message; $('shorts-project-status').textContent = error.message; }
        finally { queueLoading = false; }
    }
    $('shorts-finalize').addEventListener('click', () => {
        if (canVisit(2)) setStep(2);
    });
    async function rerenderCompleted() {
        if (selected?.candidateIds.length !== 1 || !draft.id) throw new Error('장면 하나를 선택해 주세요.');
        if (unsavedCaptions.size) throw new Error('수정한 자막을 먼저 저장해 주세요.');
        if (!validSpeed(selected.speed)) throw new Error('속도는 1~1.8배, 0.1배 단위로 선택해 주세요.');
        stopSequence();
        await saveDraft();
        const result = await post('rerenderCompleted', {id:draft.id});
        applyProject(result.draft);
        finalizing = true;
        setStep(4);
        await refreshQueue();
        createStatus.textContent = '저장된 편집 설정으로 다시 제작합니다. 기존 완성 영상은 보존되며 자동 업로드하지 않습니다. 브라우저를 닫아도 계속됩니다.';
    }
    async function finalizeDesign() {
        if (selected?.candidateIds.length !== 1 || !draft.id) throw new Error('장면 하나를 선택해 주세요.');
        if (unsavedCaptions.size) throw new Error('수정한 자막을 먼저 저장해 주세요.');
        if (!validSpeed(selected.speed)) throw new Error('속도는 1~1.8배, 0.1배 단위로 선택해 주세요.');
        stopSequence();
        await saveDraft();
        const {candidateIds, bodyPreviewRevision, ...settings} = selected;
        await post('finalizeDirect', {id:draft.id, ...settings, candidateId:candidateIds[0]});
        finalizing = true;
        $('shorts-progress').hidden = false;
        $('shorts-progress').removeAttribute('value');
        $('shorts-render-heading').textContent = '선택한 장면을 쇼츠로 완성하고 있어요.';
        $('shorts-render-status').textContent = '서버 제작 시작을 기다리고 있습니다.';
        setStep(4); await saveDraft(); await refreshQueue();
    }
    $('shorts-show-completed').addEventListener('click', () => { selectSubTab(1); refresh(); });
    $('shorts-next-final').addEventListener('click', () => { if (canVisit(4)) setStep(4); });
    $('shorts-back-4').addEventListener('click', () => { if (canVisit(2)) setStep(2); });
    $('shorts-auto-upload').addEventListener('change', changed);
    $('shorts-new').addEventListener('click', () => task($('shorts-new'), createProject));
    setInterval(() => {
        if (initialized && editorOpen && !busy && !activeCard && !activeCaptionEditor && !aiDesignRequestBusy && !aiDesignPollBusy && !pendingSaves && revision !== savedRevision) saveDraft().catch(error => { $('shorts-draft-status').textContent = error.message; });
    }, 2000);
    setInterval(() => { if (initialized && !busy) refreshQueue(); }, 5000);
    setInterval(() => {
        if (musicDialog.open && !musicMaintenanceBusy) refreshMusicLibrary().catch(error => {
            $('shorts-music-maintenance-status').textContent = error.message;
        });
    }, 5000);
    window.addEventListener('beforeunload', event => {
        if (busy || revision !== savedRevision || unsavedCaptions.size) { event.preventDefault(); event.returnValue = ''; }
    });
    let loading = false;
    async function request(url, options = {}) {
        const response = await fetch(url, {credentials:'same-origin', cache:'no-store', ...options});
        if (response.status === 401) throw new Error('로그인이 만료되었습니다. 페이지를 새로고침해 주세요.');
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || '요청을 처리하지 못했습니다.');
        return data;
    }
    function node(tag, className, text) {
        const element = document.createElement(tag); element.className = className;
        if (text !== undefined) element.textContent = text;
        return element;
    }
    let completedMutation = false;
    let completedGeneration = 0;
    function producingCard(item) {
        const column = node('div', 'col-12 col-md-6 col-xl-4');
        column.dataset.productionId = item.id;
        const card = node('article', 'content-card h-100');
        card.append(node('h6', 'fw-bold', item.title || item.id), node('p', 'fw-bold', '제작 중'));
        const measured = typeof item.progress === 'number' && Number.isFinite(item.progress)
            && item.progress >= 0 && item.progress <= 100;
        const progress = node('progress', 'shorts-production-progress');
        progress.max = 100;
        progress.setAttribute('aria-label', '최종 영상 제작 진행률');
        if (measured) progress.value = item.progress;
        card.append(progress, node('p', 'small text-muted', measured
            ? `${item.progress}% · ${item.stage || '최종 영상 제작 중'}`
            : `${item.stage || '최종 제작 대기 중'} · 진행률 확인 중`));
        const remove = node('button', 'shorts-button', '삭제');
        remove.type = 'button'; remove.disabled = item.canManage !== true;
        const note = node('p', 'small text-danger'); note.setAttribute('role', 'status');
        remove.addEventListener('click', async () => {
            if (remove.disabled || !window.confirm(`“${item.title || item.id}” 제작을 취소하고 생성된 영상을 삭제할까요? 되돌릴 수 없습니다.`)) return;
            completedMutation = true; completedGeneration++; remove.disabled = true;
            try {
                const data = new FormData(); data.set('action', 'cancelProduction'); data.set('id', item.id);
                await request('/DKEngine/shorts-queue.php', {method:'POST',
                    headers:{'X-CSRF-Token':window.adminCsrf}, body:data});
                column.remove();
            } catch (error) { note.textContent = error.message; remove.disabled = false; return; }
            finally { completedMutation = false; }
            await refresh();
        });
        card.append(remove, note); column.append(card); return column;
    }
    async function refresh() {
        if (loading || completedMutation) return;
        const generation = completedGeneration;
        loading = true;
        try {
            // Read production first, then published outputs to avoid duplicate handoff cards.
            const queue = await request('/DKEngine/shorts-queue.php');
            const data = await request('/DKEngine/shorts-review.php');
            if (completedMutation || generation !== completedGeneration) return;
            const completedJobs = new Set(data.items.map(item => item.sourceJobId).filter(Boolean));
            const producing = queue.items.filter(item => item.finalProducing === true && !completedJobs.has(item.id));
            const existing = new Map(Array.from(list.children)
                .filter(column => column.dataset.reviewId).map(column => [column.dataset.reviewId, column]));
            const desired = producing.map(producingCard);
            for (const item of data.items) {
                if (existing.has(item.id)) { desired.push(existing.get(item.id)); continue; }
                const column = node('div','col-12 col-md-6 col-xl-4');
                column.dataset.reviewId = item.id;
                const card = node('article','content-card h-100');
                const date = new Date(item.completedAt).toLocaleString('ko-KR', {timeZone:'Asia/Seoul'});
                const automated = item.automated === true;
                if (automated) card.append(node('span','badge rounded-pill bg-primary-subtle text-primary-emphasis mb-2','자동 제작'));
                card.append(node('h6','fw-bold',item.title || item.id), node('p','small text-muted',`완성: ${date} (한국 시간)`));
                const video = node('video','shorts-review-video');
                video.controls = true; video.preload = 'none'; video.playsInline = true;
                const url = '/DKEngine/shorts-review.php?action=video&id=' + encodeURIComponent(item.id);
                video.src = url;
                const note = node('p','small text-danger mt-2');
                video.addEventListener('error', () => { note.textContent = '영상을 불러오지 못했습니다. 로그인 상태와 영상 보관 여부를 확인해 주세요.'; });
                const download = node('a','btn btn-outline-primary btn-sm','MP4 다운로드'); download.href = url+'&download=1';
                const remove = node('button','shorts-button shorts-review-delete','삭제');
                remove.type = 'button';
                remove.setAttribute('aria-label', `${item.title || item.id} 삭제`);
                note.setAttribute('role', 'status');
                remove.addEventListener('click', async () => {
                    if (remove.disabled || !window.confirm(`“${item.title || item.id}” 완성 영상을 삭제할까요? 삭제한 영상은 복구할 수 없습니다.`)) return;
                    completedMutation = true; completedGeneration++;
                    remove.disabled = true;
                    note.textContent = '완성 영상을 삭제하는 중입니다.';
                    try {
                        await request('/DKEngine/shorts-review.php', {
                            method:'POST',
                            headers:{'X-CSRF-Token':window.adminCsrf, 'Content-Type':'application/json'},
                            body:JSON.stringify({action:'delete', id:item.id})
                        });
                        video.pause();
                        video.removeAttribute('src');
                        video.load();
                        column.remove();
                    } catch (error) {
                        note.textContent = error.message;
                        remove.disabled = false;
                    } finally { completedMutation = false; }
                    await refresh();
                });
                const actions = node('div','shorts-actions shorts-review-actions');
                actions.append(download);
                const reedit = node('button','shorts-button','수정 후 다시 제작');
                reedit.type = 'button';
                if (automated) {
                    if (/^a070feed[a-f0-9]{24}$/.test(item.id) && window.openShortsAutomationEdit) {
                        reedit.addEventListener('click', async () => {
                            reedit.disabled = true;
                            try { await window.openShortsAutomationEdit(item.id); }
                            catch (error) { note.textContent = error.message; }
                            finally { reedit.disabled = false; }
                        });
                        actions.append(reedit);
                    }
                } else {
                    reedit.addEventListener('click', () => task(reedit, async () => {
                        await saveBeforeLeaving();
                        const result = await post('reedit', {reviewId:item.id});
                        applyProject(result.draft); showEditor(true); selectSubTab(0);
                        await refreshQueue();
                        createStatus.textContent = '새 프로젝트로 설정을 복사했습니다. 원본 완성본은 유지되며 분석·최종 제작·업로드는 자동 실행하지 않습니다.';
                    }));
                    actions.append(reedit, remove);
                }
                card.append(video,actions,note);
                if (item.musicAttribution) {
                    const credit = node('p', 'small text-muted mt-3', item.musicAttribution);
                    credit.style.whiteSpace = 'pre-wrap';
                    const copy = node('button', 'shorts-button', '음악 출처 복사'); copy.type = 'button';
                    copy.addEventListener('click', async () => {
                        try {
                            await navigator.clipboard.writeText(item.musicAttribution);
                            note.textContent = '음악 출처를 복사했습니다. 영상 게시 시 함께 표기해 주세요.';
                        } catch (error) { note.textContent = '자동 복사가 불가능합니다. 아래 출처 문구를 직접 선택해 복사해 주세요.'; }
                    });
                    card.append(node('p', 'small mt-3', '출처 표기 조건 무료 음악 · 영상 게시 시 아래 출처를 포함하세요.'), credit, copy);
                }
                column.append(card); desired.push(column);
            }
            const keep = new Set(desired);
            for (const column of Array.from(list.children)) if (!keep.has(column)) column.remove();
            desired.forEach((column, index) => {
                if (list.children[index] !== column) list.insertBefore(column, list.children[index] || null);
            });
            status.textContent = producing.length || data.items.length
                ? `제작 중 ${producing.length}개 · 최근 완성 영상 ${data.items.length}개` : '아직 완성된 영상이 없습니다.';
        } catch (error) { status.textContent = error.message; }
        finally { loading = false; }
    }
    setInterval(() => { if (!document.hidden && !subTabs[1].panel.hidden) refresh(); }, 5000);
    $('shorts-completed-tab').addEventListener('click', refresh);
    $('shorts-refresh').addEventListener('click', refresh);
    $('shorts-tab')?.addEventListener('shown.bs.tab', refresh);
    $('shorts-tab')?.addEventListener('click', refresh);
    refreshQueue(true).then(() => { if (initialized && editorOpen) loadLatest(); }); refresh();
})();
