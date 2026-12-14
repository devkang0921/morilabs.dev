// Native script behavior using DOM doubles; not browser appearance/media-decoding proof.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const code = fs.readFileSync('web/shorts-admin.js', 'utf8');
const catalog = JSON.parse(code.match(/const backgrounds = (\[[\s\S]*?\n\]);/)[1]);
const clone = value => JSON.parse(JSON.stringify(value));
const observedPages = vm.runInNewContext('(' + code.slice(code.indexOf('function observedCaptionPages('),
    code.indexOf('    function captionPages(')).trim() + ')');
const timingCues = [{start:0, end:12, text:'첫 말씀입니다. 다음 말씀입니다.'}];
const observedCandidate = {durationSeconds:12, timedCaptionsSource:timingCues,
    timedCaptions:[{start:0.2, end:1.7, text:'첫 말씀입니다.'},
        {start:8, end:11.8, text:'다음 말씀입니다.'}]};
assert.equal(observedPages(observedCandidate, timingCues)[1].start, 8);
assert.equal(observedPages({}, timingCues), null);
assert.equal(observedPages(observedCandidate, [{...timingCues[0], text:'교정된 말씀'}]), null);
assert.equal(observedPages({...observedCandidate, timedCaptions:[{start:0,end:99,text:'bad'}]}, timingCues), null);
const settle = async () => { for (let n = 0; n < 12; n++) await new Promise(resolve => setImmediate(resolve)); };
class Element {
    constructor(tag = 'div') {
        this.tagName = tag; this.children = []; this.listeners = {}; this.attributes = {};
        this.value = ''; this.textContent = ''; this.dataset = {}; this.style = {}; this.files = [];
        this.width = 360; this.height = 640; this.className = ''; this.hidden = false;
        this.classList = {
            add: name => { this.className += ' ' + name; },
            contains: name => this.className.split(/\s+/).includes(name),
            toggle: (name, on) => { this.className = this.className.replace(name, '').trim() + (on ? ' ' + name : ''); }
        };
    }
    addEventListener(name, callback) { (this.listeners[name] ||= []).push(callback); }
    async fire(name, data = {}) { for (const callback of this.listeners[name] || []) await callback({type:name, preventDefault() {}, ...data}); await settle(); }
    setAttribute(name, value) { this.attributes[name] = String(value); }
    getAttribute(name) { return this.attributes[name]; }
    setCustomValidity(message) { this.validationMessage = message; }
    reportValidity() { return !this.validationMessage; }
    checkValidity() { return this.value === '' || /^\d{4}-\d{2}-\d{2}$/.test(this.value); }
    click() { return this.fire('click'); }
    removeAttribute(name) { delete this.attributes[name]; if (name === 'value') this.value = undefined; }
    append(...children) { children.forEach(child => { child.remove(); child.parent = this; this.children.push(child); }); }
    appendChild(child) { this.append(child); return child; }
    prepend(...children) { children.forEach(child => { child.remove(); child.parent = this; }); this.children.unshift(...children); }
    replaceChildren(...children) { this.children.forEach(child => { child.parent = null; }); this.children = []; this.append(...children); }
    remove() { if (this.parent) this.parent.children.splice(this.parent.children.indexOf(this), 1); this.parent = null; }
    insertBefore(child, reference) { child.remove(); this.children.splice(reference ? this.children.indexOf(reference) : this.children.length, 0, child); child.parent = this; }
    get previousElementSibling() { return this.parent.children[this.parent.children.indexOf(this) - 1]; }
    get nextElementSibling() { return this.parent.children[this.parent.children.indexOf(this) + 1]; }
    querySelectorAll(selector) {
        if (selector.includes(',')) return [...new Set(selector.split(',').flatMap(part => this.querySelectorAll(part.trim())))];
        const found = [];
        for (const child of this.children) {
            const dataSelector = selector.match(/^(button)?\[data-([a-z-]+)\]$/);
            const dataKey = dataSelector?.[2].replace(/-([a-z])/g, (_, letter) => letter.toUpperCase());
            if ((selector.startsWith('.') && child.classList.contains(selector.slice(1))) || child.tagName === selector || (selector === '[aria-pressed]' && 'aria-pressed' in child.attributes)
                || (dataSelector && (!dataSelector[1] || child.tagName === dataSelector[1]) && dataKey in child.dataset)) found.push(child);
            found.push(...child.querySelectorAll(selector));
        }
        return found;
    }
    getContext() {
        if (this.context) return this.context;
        return {clearRect() {}, drawImage() {}, fillRect() {}, fillText() {},
            measureText(text) { return {width:text.length * 10}; }};
    }
    getBoundingClientRect() { return {left:Number(this.style.order || 0) * 228, top:0, width:210, right:1000}; }
    setPointerCapture(id) { this.pointer = id; }
    hasPointerCapture(id) { return this.pointer === id; }
    releasePointerCapture() { this.pointer = null; }
    focus() {}
    pause() { this.paused = true; }
    play() { this.paused = false; return Promise.resolve(); }
    load() { this.reloaded = true; }
    scrollIntoView() { this.scrolled = true; }
    querySelector(selector) {
        const [head,...tail] = selector.split(' ');
        const match = this.querySelectorAll(head)[0];
        return tail.length ? match?.querySelector(tail.join(' ')) : match;
    }
    showModal() { this.open = true; }
    close() { const wasOpen = this.open; this.open = false; if (wasOpen) this.fire('close'); }
}
function app(initial = {}, storage = new Map()) {
    const elements = new Map(); const images = []; const requests = []; const intervals = []; const draws = []; const fills = [];
    const loadedFonts = []; const windowEvents = new Map();
    const ctx = {clearRect() { draws.length = 0; }, drawImage(...args) { draws.push(args); },
        fillRect(...args) { fills.push([this.fillStyle, ...args]); }, fillText() {}, measureText(text) { return {width:text.length * 10}; }};
    const get = id => {
        if (!elements.has(id)) elements.set(id, new Element());
        return elements.get(id);
    };
    get('shorts-completed-panel').hidden = true;
    get('shorts-create').elements = Object.fromEntries(['title','source','sourceType','youtubeUrl','sourcePublishedDate'].map(key => [key,new Element('input')]));
    const sourceControls = ['youtube', 'upload'].map(value => {
        const control = new Element('input'); control.value = value; control.checked = value === 'youtube'; return control;
    });
    Object.defineProperty(sourceControls, 'value', {
        get() { return this.find(control => control.checked)?.value || ''; },
        set(value) { this.forEach(control => { control.checked = control.value === value; }); }
    });
    get('shorts-create').elements.sourceType = sourceControls;
    get('shorts-slide-preview').getContext = () => ctx;
    const introTexts = [];
    const footerRects = [];
    const footerTexts = [];
    get('shorts-intro-preview').getContext = () => ({...ctx,
        clearRect() { introTexts.length = 0; footerRects.length = 0; footerTexts.length = 0; }, drawImage() {},
        fillRect(...args) { footerRects.push([this.fillStyle, ...args]); },
        fillText(text, x, y) { introTexts.push(text); footerTexts.push({text,x,y,font:this.font,align:this.textAlign,baseline:this.textBaseline}); }});
    const state = {
        draft:{title:'저장된 말씀', endingTexts:['첫째','둘째'],backgroundId:'sky',step:2,sourceType:'upload',sourceUploaded:true,sourceName:'saved.mp4'},
        editorOpen:true, projects:[], items:[], music:[{id:'none',label:'음악 없음'}],aiConfigured:true,musicUnavailableReason:'음악 준비 안 됨', ...initial
    };
    state.projectDrafts ||= {};
    if (state.draft.projectId) state.projectDrafts[state.draft.projectId] = clone(state.draft);
    class Data {
        constructor() { this.values = {}; }
        append(key,value) { this.values[key] = value; }
        set(key,value) { this.values[key] = value; }
        get(key) { return this.values[key] ?? null; }
    }
    let clock = Date.now();
    let browser;
    vm.runInNewContext(code, {
        Date:class extends Date { static now() { return clock; } },
        document:{getElementById:get, createElement:tag => new Element(tag), fonts:{add() {}}},
        FontFace:class {
            constructor(family, source) { this.family = family; this.source = source; }
            async load() { loadedFonts.push({family:this.family, source:this.source}); return this; }
        },
        Image:class { constructor() { images.push(this); this.naturalWidth=1600; this.naturalHeight=900; } },
        FormData:Data, URL, URLSearchParams, window:browser={adminAutomation:initial.adminAutomation,AudioContext:initial.AudioContext,adminCsrf:'token',
            location:{search:initial.locationSearch || ''}, crypto:{getRandomValues:bytes=>bytes.fill(1)},
            confirm:() => initial.confirm !== false,addEventListener:(name,callback) => windowEvents.set(name,callback),
            localStorage:{getItem:key => storage.get(key),setItem:(key,value) => storage.set(key,value),removeItem:key => storage.delete(key)}},
        setInterval: (callback,delay) => intervals.push({callback,delay}),
        fetch:async (url, options) => {
            requests.push({url,options});
            let result;
            if (url.includes('shorts-music-library.php')) {
                if (options.method === 'POST') {
                    if (initial.maintenanceResponse) return initial.maintenanceResponse;
                    state.musicLibrary = {configured:true,deletionConfigured:false,
                        generationConfigured:state.musicLibrary?.generationConfigured === true,items:clone(state.music),
                        operation:{revision:options.body.get('revision'),action:options.body.get('action'),status:'queued'}};
                }
                return {ok:true,json:async()=>clone(state.musicLibrary || {configured:false,deletionConfigured:false,items:state.music,operation:null})};
            }
            if (url.includes('shorts-latest')) {
                if (initial.latest) return initial.latest;
                return {ok:false,status:503,json:async () => ({error:'feed unavailable'})};
            }
            if (url.includes('shorts-videos')) return {ok:true,status:200,json:async () => ({items:initial.videos || []})};
            if (url.includes('shorts-review')) {
                if (options.method === 'POST') {
                    assert.equal(options.headers['X-CSRF-Token'], 'token');
                    assert.equal(options.headers['Content-Type'], 'application/json');
                    const body = JSON.parse(options.body);
                    assert.equal(body.action, 'delete');
                    if (initial.deleteResponse) return initial.deleteResponse;
                    initial.reviewItems = (initial.reviewItems || []).filter(item => item.id !== body.id);
                    result = {ok:true};
                } else result = {items:initial.reviewItems || []};
            }
            else if (options.method === 'POST') {
                assert.equal(options.headers['X-CSRF-Token'],'token');
                const body = options.body instanceof Data ? options.body.values : Object.fromEntries(options.body);
                if (initial.postGate) await initial.postGate(body);
                if (body.action === 'newProject' || ['reedit','reeditAutomation'].includes(body.action)) {
                    state.draft = {projectId:String((state.nextProject || 0) + 1).padStart(32,'0'), projectRevision:1,
                        title:'',sourceType:'youtube',endingTexts:[],step:1,introEnabled:true,storyboardOrder:['intro','body']};
                    state.nextProject = (state.nextProject || 0) + 1; state.editorOpen = true;
                    if (['reedit','reeditAutomation'].includes(body.action)) state.draft = {...state.draft,...clone(initial.reeditDraft || {}),autoUploadYoutube:false};
                    state.projectDrafts[state.draft.projectId] = clone(state.draft);
                    state.projects.push({projectId:state.draft.projectId,title:'제목 없는 프로젝트',status:'draft',projectRevision:1});
                    result = {draft:clone(state.draft)};
                } else if (body.action === 'openProject') {
                    state.draft = clone(state.projectDrafts[body.projectId]); state.editorOpen = true;
                    result = {draft:clone(state.draft)};
                } else if (body.action === 'closeProject') {
                    state.editorOpen = false; result = {draft:clone(state.draft)};
                } else if (body.action === 'deleteProject') {
                    const project = state.projects.find(item=>item.projectId===body.projectId);
                    if (project) project.status = state.deletePending ? 'deleting' : 'deleted';
                    result = {cleanupPending:!!state.deletePending};
                } else if (body.action === 'cancelProduction') {
                    if (initial.cancelResponse) return initial.cancelResponse;
                    state.items = state.items.filter(item => item.id !== body.id);
                    initial.reviewItems = (initial.reviewItems || []).filter(item => item.sourceJobId !== body.id);
                    result = {deleted:true,cleanupPending:true};
                } else if (body.action === 'saveDraft') {
                    if (body.projectId) state.draft = clone(state.projectDrafts[body.projectId]);
                    state.draft = {...state.draft, title:body.title,sourceType:body.sourceType,youtubeUrl:body.youtubeUrl,sourcePublishedDate:body.sourcePublishedDate,
                        autoUploadYoutube:body.autoUploadYoutube === 'true',endingTexts:JSON.parse(body.endingTexts),
                        endingTitles:JSON.parse(body.endingTitles),storyboardOrder:JSON.parse(body.storyboardOrder),backgroundId:body.backgroundId,
                        endingBackgroundIds:JSON.parse(body.endingBackgroundIds),fontId:body.fontId,
                        introFontId:body.introFontId || null,introFontSize:Number(body.introFontSize),introBackgroundId:body.introBackgroundId || null,
                        endingFontIds:JSON.parse(body.endingFontIds),endingFontSizes:JSON.parse(body.endingFontSizes),
                        introDurationSeconds:Number(body.introDurationSeconds),endingDurationSeconds:Number(body.endingDurationSeconds),
                        endingDurations:JSON.parse(body.endingDurations),transitionEffect:body.transitionEffect,
                        introTransition:body.introTransition || null,endingTransitions:JSON.parse(body.endingTransitions),
                        introEnabled:body.introEnabled === 'true',endingEnabled:body.endingEnabled === 'true',step:Number(body.step)};
                    if (body.source) state.draft.sourceUploaded = true;
                    if (body.candidateIds === '[]') delete state.draft.selection;
                    else if (body.candidateIds) state.draft.selection = {candidateIds:JSON.parse(body.candidateIds),speed:Number(body.speed),
                        backgroundId:body.selectionBackgroundId,musicId:body.musicId,musicStartSeconds:Number(body.musicStartSeconds ?? 0),
                        musicVolume:Number(body.musicVolume ?? 0.25),
                        removeSilence:body.removeSilence === 'true',bodyPreviewRevision:body.bodyPreviewRevision,
                        captionsRevision:Number(body.captionsRevision || 0)};
                    if (body.projectId) {
                        state.draft.projectRevision++;
                        state.projectDrafts[body.projectId] = clone(state.draft);
                        const item = state.projects.find(item=>item.projectId===body.projectId);
                        if (item) Object.assign(item,{title:state.draft.title,projectRevision:state.draft.projectRevision});
                    }
                    result = {draft:clone(state.draft)};
                } else if (body.action === 'dismiss' || body.action === 'retry') {
                    if (initial.lifecycleResponse) return initial.lifecycleResponse;
                    if (body.action === 'dismiss') {
                        state.currentJob = state.items.find(item => item.id === body.id);
                        state.items = state.items.filter(item => item.id !== body.id);
                        result = {ok:true};
                    } else {
                        state.draft.id = 'c'.repeat(32); state.draft.step = 3;
                        delete state.draft.selection;
                        state.currentJob = {id:state.draft.id,title:'retried',status:'queued'};
                        state.items.push(state.currentJob); result = {id:state.draft.id};
                    }
                } else if (['downloadSource','analyze'].includes(body.action)) {
                    state.draft.id = body.action === 'downloadSource' ? 'd'.repeat(32) : 'a'.repeat(32);
                    state.draft.sourceJobId ||= 'd'.repeat(32);
                    if (body.action === 'analyze') state.draft.analysisUsed = (state.draft.analysisUsed || 0) + 1;
                    result = {id:state.draft.id,draft:clone(state.draft)};
                    state.items = [{id:state.draft.id, title:body.title || state.draft.title, status:'queued', requestPhase:body.action === 'downloadSource' ? 'download' : 'analysis'}];
                    delete state.currentJob;
                } else if (body.action === 'requestAiDesign') {
                    if (initial.aiRequestResponse) return initial.aiRequestResponse;
                    state.draft.projectRevision = Number(state.draft.projectRevision || 0) + 1;
                    state.draft.aiDesignUsed = Number(state.draft.aiDesignUsed || 0) + 1;
                    state.draft.aiDesign = {id:body.id,revision:'e'.repeat(32),candidateId:body.candidateId,
                        captionsRevision:Number(body.captionsRevision),projectRevision:state.draft.projectRevision,status:'queued'};
                    state.aiStatus = {revision:state.draft.aiDesign.revision,status:'processing'};
                    result = {draft:clone(state.draft)};
                } else if (body.action === 'applyAiDesign') {
                    if (initial.aiApplyResponse) return initial.aiApplyResponse;
                    const design = state.aiResult;
                    state.draft = {...state.draft,backgroundId:design.backgroundId,introBackgroundId:design.backgroundId,
                        endingTexts:design.endingTexts,endingBackgroundIds:design.endingBackgroundIds,endingEnabled:true,
                        projectRevision:state.draft.projectRevision+1,aiDesign:{...state.draft.aiDesign,status:'applied'},
                        selection:{...state.draft.selection,backgroundId:design.backgroundId,musicId:design.musicId,musicStartSeconds:design.musicStartSeconds}};
                    delete state.draft.selection.bodyPreviewRevision;
                    for (const key of ['endingFontIds','endingFontSizes','endingDurations','endingTransitions']) {
                        state.draft[key] = (state.draft[key] || []).slice(0, design.endingTexts.length);
                    }
                    state.draft.storyboardOrder = state.draft.storyboardOrder.filter(token => token !== 'ending-2');
                    result = {draft:clone(state.draft),reason:design.reason};
                } else if (body.action === 'saveCandidateCaptions') {
                    if (initial.captionResponse) return initial.captionResponse;
                    const candidate = state.items.find(item => item.id === body.id).candidates.find(item => item.id === body.candidateId);
                    candidate.captions = JSON.parse(body.captions); candidate.captionsRevision = Number(body.captionsRevision) + 1;
                    result = {candidateId:candidate.id,captions:candidate.captions,captionsRevision:candidate.captionsRevision};
                } else if (body.action === 'bodyPreview') {
                    state.preview = {revision:'b'.repeat(32),status:'queued',request:{candidateId:body.candidateId,speed:Number(body.speed),
                        removeSilence:body.removeSilence === 'true',backgroundId:body.backgroundId,musicId:body.musicId,
                        musicStartSeconds:Number(body.musicStartSeconds ?? 0), musicVolume:Number(body.musicVolume ?? 0.25)}};
                    result = state.preview;
                } else if (body.action === 'selectAnalysis') {
                    if (initial.historyResponse) return initial.historyResponse;
                    state.draft = {...state.draft, id:body.id};
                    result = {draft:clone(state.draft)};
                } else if (body.action === 'rerenderCompleted') {
                    if (initial.rerenderResponse) return initial.rerenderResponse;
                    const id = 'f'.repeat(32);
                    state.draft = {...state.draft,id,autoUploadYoutube:false,projectRevision:state.draft.projectRevision+1};
                    state.projectDrafts[state.draft.projectId] = clone(state.draft);
                    state.items.push({id,status:'queued',candidates:[]});
                    result = {id,draft:clone(state.draft)};
                } else if (['finalize','finalizeDirect'].includes(body.action)) result = {id:body.id};
                else if (body.action === 'resetDraft') {
                    state.draft = {title:'',endingTexts:[],backgroundId:'sky',introEnabled:true,step:1,sourceUploaded:false}; result = {ok:true};
                }
            } else if (url.includes('action=aiDesignStatus')) {
                if (initial.aiStatusResponse) return initial.aiStatusResponse;
                result = clone(state.aiStatus);
            } else if (url.includes('action=bodyPreviewStatus')) result = clone(state.preview);
            else {
                if (initial.queue) await initial.queue;
                result = clone(state);
            }
            return {ok:true,status:200,json:async () => result};
        }
    });
    return {browser,advance:milliseconds => { clock += milliseconds; },get,images,requests,intervals,draws,fills,introTexts,footerRects,footerTexts,loadedFonts,windowEvents,state,form:get('shorts-create'),
        posts:() => requests.filter(item => item.options.method === 'POST')};
}
module.exports = {app, settle, clone};
if (require.main === module) (async () => {
    const panel = fs.readFileSync('web/shorts-panel.html', 'utf8');
    for (const [draft, expected] of [
        [{endingTexts:['제목\n\n본문\n\n다음 문단']}, ['제목','본문\n\n다음 문단']],
        [{endingTexts:['첫줄\n둘째줄\n\n본문']}, ['', '첫줄\n둘째줄\n\n본문']],
        [{endingTexts:['제목\n\n본문'], endingTitles:['']}, ['', '제목\n\n본문']],
        [{endingTexts:[''], endingTitles:['제목만']}, ['제목만','']]
    ]) {
        const ending = app({editorOpen:true,draft:{...draft,title:'말씀',step:3,sourceType:'upload',sourceUploaded:true,sourceName:'saved.mp4',backgroundId:'sky'}}); await settle();
        const row = ending.get('shorts-slides').children[0];
        assert.deepEqual([row.cardTitle(),row.cardText()], expected);
        await row.children.find(child => child.className === 'shorts-card-button').click();
        assert.equal(ending.get('shorts-card-title-field').hidden, false);
        assert.equal(ending.get('shorts-card-title').value, expected[0]);
        ending.get('shorts-card-title').value = '임시 제목';
        await ending.get('shorts-card-title').fire('input');
        ending.get('shorts-card-text').value = '임시 본문';
        await ending.get('shorts-card-text').fire('input');
        assert.deepEqual([row.cardTitle(),row.cardText()], ['임시 제목','임시 본문']);
        ending.intervals.find(timer=>timer.delay===2000).callback(); await settle();
        assert.equal(ending.posts().length, 0, 'unsaved modal edits are not autosaved');
        await ending.get('shorts-card-cancel').click();
        assert.deepEqual([row.cardTitle(),row.cardText()], expected, 'cancel restores both independent fields');
        await row.children.find(child => child.className === 'shorts-card-button').click();
        ending.get('shorts-card-title').value = '😀'.repeat(101);
        await ending.get('shorts-card-title').fire('input');
        await ending.get('shorts-card-close').click();
        assert.equal(ending.get('shorts-card-dialog').open, true, 'invalid heading prevents save');
        ending.get('shorts-card-title').value = '😀'.repeat(100);
        await ending.get('shorts-card-title').fire('input');
        ending.get('shorts-card-text').value = '';
        await ending.get('shorts-card-text').fire('input');
        await ending.get('shorts-card-close').click(); await settle();
        assert.equal(ending.get('shorts-card-dialog').open, false, ending.get('shorts-card-status').textContent);
        ending.intervals.find(timer=>timer.delay===2000).callback(); await settle();
        assert.ok(ending.posts().length, ending.get('shorts-draft-status').textContent);
        const saved = ending.posts().filter(post=>post.options.body.get('action') === 'saveDraft').at(-1).options.body;
        assert.deepEqual(JSON.parse(saved.get('endingTitles')), ['😀'.repeat(100)]);
        assert.deepEqual(JSON.parse(saved.get('endingTexts')), ['']);
        assert.equal(row.hasContent(), true, 'title-only remains playable');
        row.updateCard('', {fontId:null,fontSize:54,backgroundId:null,durationSeconds:null,transition:null}, '');
        assert.equal(row.hasContent(), false, 'both blank skips playback');
    }
    console.log('PASS: ending title/body legacy restore, explicit empty title, title-only, Unicode100 boundary, transactional cancel/save and parallel autosave payload');
    const sequenceCaptionStyle = panel.match(/id="shorts-sequence-captions"[^>]*style="([^"]+)"/)[1];
    assert.match(sequenceCaptionStyle, /top:83\.020833%;transform:translateY\(-50%\)/,
        'final preview captions center vertically in the lower black band');
    assert.doesNotMatch(sequenceCaptionStyle, /bottom:/);
    const sequenceTitleStyle = panel.match(/id="shorts-sequence-title"[^>]*style="([^"]+)"/)[1];
    assert.match(sequenceTitleStyle, /top:16\.979167%;transform:translateY\(-50%\)/,
        'body preview title block centers in upper black band, mirroring lower caption placement');
    assert.match(sequenceTitleStyle, /text-align:center;white-space:pre-line/,
        'multiline title remains centered as one block');
    assert.doesNotMatch(sequenceTitleStyle, /top:6%|bottom:/);
    assert.doesNotMatch(panel, /type="(?:file|radio)"|name="sourceType"|shorts-source-selector/);
    assert.doesNotMatch(panel, /엔딩 공통설정|id="shorts-ending-settings"/);
    assert.match(panel, /checked>인트로\s*<span id="shorts-intro-state">사용<\/span>/,
        'intro label leaves usage text to the dynamic status');
    assert.match(panel, /checked>엔딩\s*<span id="shorts-ending-state" role="status">사용<\/span>/,
        'ending label leaves usage text to the dynamic status');
    assert.doesNotMatch(panel, /<select id="shorts-analysis-history"/);
    const historyEntries = [{id:'a'.repeat(32),batch:1},{id:'b'.repeat(32),batch:2}];
    const historyUI = app({draft:{title:'말씀',step:3,id:historyEntries[0].id,analysisHistory:historyEntries}});
    await settle();
    const historyButtons = () => historyUI.get('shorts-analysis-history').querySelectorAll('button');
    assert.deepEqual(historyButtons().map(button=>button.textContent), ['분석 1','분석 2']);
    assert.equal(historyButtons()[0].getAttribute('aria-pressed'),'true');
    await historyButtons()[0].click();
    assert.equal(historyUI.posts().length,0,'current history button does not save or analyze');
    await historyButtons()[1].click();
    assert.equal(historyUI.state.draft.id,historyEntries[1].id);
    assert.equal(historyButtons()[1].getAttribute('aria-pressed'),'true');
    assert.equal(historyButtons()[1].classList.contains('primary'),true);
    assert.ok(historyUI.posts().some(request=>request.options.body.get('action')==='selectAnalysis'));
    assert.ok(!historyUI.posts().some(request=>request.options.body.get('action')==='analyze'));
    const noHistory = app({draft:{title:'말씀',step:3}}); await settle();
    assert.equal(noHistory.get('shorts-analysis-history').children[0].textContent,'분석 이력 없음');
    const historyFailed = app({draft:{title:'말씀',step:3,id:historyEntries[0].id,analysisHistory:historyEntries},
        historyResponse:{ok:false,status:409,json:async()=>({error:'이력을 복원할 수 없습니다.'})}});
    await settle();
    await historyFailed.get('shorts-analysis-history').children[1].click();
    assert.equal(historyFailed.get('shorts-analysis-history').children[0].getAttribute('aria-pressed'),'true');
    console.log('PASS: analysis history buttons, active state, restore without analysis, empty and failed history');
    const settings = panel.match(/<dialog id="shorts-common-settings"[\s\S]*?<\/dialog>/)[0];
    assert.doesNotMatch(settings.split('>')[0], /\bopen\b/, 'common settings start collapsed');
    const gridIds = [...settings.matchAll(/<(?:select|input) id="([^"]+)"/g)].map(match => match[1]);
    assert.deepEqual(gridIds.slice(0, 6), ['shorts-ending-font', 'shorts-common-transition',
        'shorts-common-intro-size', 'shorts-ending-size', 'shorts-common-intro-duration',
        'shorts-common-ending-duration']);
    assert.doesNotMatch(settings, /<label>전체 배경/);
    const fonts = ['nanum-gothic', 'nanum-myeongjo', 'nanum-square-round',
        'nanum-barun-gothic', 'nanum-square', 'nanum-gothic-coding'];
    const effects = ['none', 'fade', 'slideleft', 'slideright', 'slideup', 'slidedown', 'wipeleft', 'wiperight'];
    for (const [ids, options] of [[['shorts-font', 'shorts-ending-font', 'shorts-card-font'], fonts],
        [['shorts-common-transition', 'shorts-card-transition'], effects]]) {
        for (const id of ids) {
            const select = panel.match(new RegExp(`<select id="${id}">([\\s\\S]*?)<\\/select>`))[1];
            assert.deepEqual([...select.matchAll(/value="([^"]+)"/g)].map(match => match[1]), options);
        }
    }
    const dialog = panel.match(/<dialog id="shorts-card-dialog"[\s\S]*?<\/dialog>/)[0];
    assert.ok(dialog.indexOf('<footer') > dialog.indexOf('id="shorts-card-preview"'));
    assert.match(dialog, /<footer[^>]*>[\s\S]*id="shorts-card-cancel"[\s\S]*id="shorts-card-close"[^>]*class="shorts-button primary"/);
    assert.match(panel, /\.shorts-review-video[^}]*width:min\(100%,270px,39\.375vh\)[^}]*aspect-ratio:9\/16/);
    const reviewItem = {id:'review-123', title:'완성 말씀', completedAt:'2026-01-01T00:00:00Z'};
    const mixedReviews = app({reviewItems:[{...reviewItem, id:'a070feed'+'a'.repeat(24), automated:true},reviewItem]});
    await settle();
    const mixedList = mixedReviews.get('shorts-list');
    assert.equal(mixedList.querySelectorAll('video').length, 2);
    assert.ok(mixedList.querySelectorAll('span').some(el => el.textContent === '자동 제작'));
    assert.equal(mixedList.querySelectorAll('button').filter(el => el.textContent === '삭제').length, 1);
    const cancelled = app({reviewItems:[reviewItem], confirm:false}); await settle();
    await cancelled.get('shorts-list').querySelectorAll('button').find(button => button.textContent === '삭제').click();
    assert.equal(cancelled.posts().length, 0, 'cancelled confirmation never deletes');
    assert.equal(cancelled.get('shorts-list').children.length, 1);
    const completed = app({reviewItems:[reviewItem]}); await settle();
    const completedVideo = completed.get('shorts-list').querySelectorAll('video')[0];
    assert.equal(completedVideo.className, 'shorts-review-video');
    assert.equal(completedVideo.controls, true);
    await completed.get('shorts-list').querySelectorAll('button').find(button => button.textContent === '삭제').click();
    assert.deepEqual(JSON.parse(completed.posts()[0].options.body), {action:'delete', id:'review-123'});
    assert.equal(completedVideo.paused, true);
    assert.equal(completedVideo.reloaded, true);
    assert.equal(completed.get('shorts-list').children.length, 0);
    assert.match(completed.get('shorts-status').textContent, /아직 완성된 영상/);
    for (const [status, message] of [[400,'잘못된 ID'], [404,'영상 없음'], [500,'삭제 실패'], [401,'로그인이 만료']]) {
        const failed = app({reviewItems:[reviewItem], deleteResponse:{ok:false,status,json:async () => ({error:message})}});
        await settle();
        const button = failed.get('shorts-list').querySelectorAll('button').find(button => button.textContent === '삭제');
        await button.click();
        assert.equal(failed.get('shorts-list').children.length, 1, 'failed deletion retains card');
        assert.equal(button.disabled, false, 'failed deletion permits retry');
        assert.ok(failed.get('shorts-list').querySelectorAll('p').some(note => note.textContent.includes(message)));
    }
    // Duration defaults follow effective transitions only while values remain defaults.
    for (const effect of effects) {
        const timing = app({draft:{transitionEffect:effect, endingTexts:[]}}); await settle();
        await timing.get('shorts-common-open').click();
        assert.equal(timing.get('shorts-common-intro-duration').value, effect === 'none' ? '2' : '2.8');
        assert.equal(timing.get('shorts-common-ending-duration').value, '5');
    }
    for (const saved of [undefined, 0.8, 3.7, 4, 4.8, 5, 15]) {
        const timing = app({draft:{endingTexts:['last'], introDurationSeconds:saved,
            endingDurationSeconds:saved, endingDurations:[6], transitionEffect:'none'}}); await settle();
        await timing.get('shorts-common-open').click();
        assert.equal(timing.get('shorts-common-intro-duration').value, String(saved ?? 2));
        timing.get('shorts-common-transition').value = 'fade';
        await timing.get('shorts-common-transition').fire('change');
        assert.equal(timing.get('shorts-common-intro-duration').value, String(saved === undefined || saved === 0.8 ? 2.8 : saved));
        assert.equal(timing.get('shorts-common-ending-duration').value, String(saved ?? 5));
        await timing.get('shorts-ending-apply').click();
        assert.equal(timing.get('shorts-slides').children[0].durationSeconds(), saved ?? 5, 'common apply replaces existing ending duration');
        await timing.get('shorts-edit-intro').click();
        timing.get('shorts-card-transition').value = 'none';
        await timing.get('shorts-card-transition').fire('change');
        assert.equal(timing.get('shorts-card-duration').value, String(saved === undefined || saved === 0.8 ? 2 : saved));
        timing.get('shorts-card-transition').value = '';
        await timing.get('shorts-card-transition').fire('change');
        assert.equal(timing.get('shorts-card-duration').value, String(saved === undefined || saved === 0.8 ? 2.8 : saved));
        for (const bad of ['0.7', '15.1', '', 'NaN']) {
            timing.get('shorts-card-duration').value = bad;
            await timing.get('shorts-card-duration').fire('input');
            assert.match(timing.get('shorts-card-status').textContent, /0.8–15/);
        }
    }
    for (const [global, override, expected] of [['fade','none','2'], ['none','fade','2.8']]) {
        const timing = app({draft:{transitionEffect:global, introTransition:override, endingTexts:[]}}); await settle();
        await timing.get('shorts-edit-intro').click();
        assert.equal(timing.get('shorts-card-duration').value, expected);
    }
    for (const globalDuration of [undefined, 7]) {
        const timing = app({draft:{endingTexts:['last'], endingDurationSeconds:globalDuration}}); await settle();
        const row = timing.get('shorts-slides').children[0];
        await row.children.find(child => child.className === 'shorts-card-button').click();
        assert.equal(timing.get('shorts-card-duration').value, '');
        timing.get('shorts-card-transition').value = 'fade';
        await timing.get('shorts-card-transition').fire('change');
        assert.equal(timing.get('shorts-card-duration').value, '', 'ending transitions retain inherited five second default');
        timing.get('shorts-card-transition').value = '';
        await timing.get('shorts-card-transition').fire('change');
        assert.equal(timing.get('shorts-card-duration').value, '', 'returning to global defaults retains nullable inheritance');
        timing.get('shorts-card-duration').value = '6.5';
        await timing.get('shorts-card-duration').fire('input');
        timing.get('shorts-card-transition').value = 'slideleft';
        await timing.get('shorts-card-transition').fire('change');
        assert.equal(timing.get('shorts-card-duration').value, '6.5', 'custom ending duration retained');
        await timing.get('shorts-card-cancel').click();
        assert.equal(row.durationSeconds(), null, 'cancel restores nullable duration');
        assert.equal(row.transition(), null, 'cancel restores nullable effect');
    }
    const autoEnding = app({draft:{endingTexts:['last'], transitionEffect:'fade',
        endingDurationSeconds:null, endingTransitions:['none']}}); await settle();
    assert.equal(autoEnding.get('shorts-slides').children[0].durationSeconds(), 5,
        'missing common duration restores effective ending override default');
    const common = app({confirm:false}); await settle();
    const commonRows = common.get('shorts-slides');
    if (commonRows.children.length) {
        const count = commonRows.children.length;
        const deletion = commonRows.children[0].children.find(el => el.className === 'shorts-slide-tools');
        if (deletion) await deletion.children.find(el => el.textContent === '삭제').fire('click');
        assert.equal(commonRows.children.length, count);
    }
    await common.get('shorts-common-open').click();
    common.get('shorts-ending-size').value = '54';
    common.get('shorts-common-intro-size').value = '201';
    await common.get('shorts-ending-apply').fire('click');
    assert.match(common.get('shorts-ending-status').textContent, /32–120/);
    common.get('shorts-common-intro-size').value = '200';
    common.get('shorts-ending-font').value = 'nanum-myeongjo';
    common.get('shorts-ending-background').value = 'sea';
    await common.get('shorts-ending-apply').fire('click');
    assert.equal(common.get('shorts-font').value, 'nanum-myeongjo');
    assert.match(common.get('shorts-ending-status').textContent, /적용되었습니다/);
    for (const [font, family] of [['nanum-barun-gothic', 'NanumBarunGothic'],
        ['nanum-square', 'NanumSquare'], ['nanum-gothic-coding', 'NanumGothicCoding']]) {
        common.get('shorts-ending-font').value = font;
        await common.get('shorts-ending-apply').click();
        assert.equal(common.get('shorts-font').value, font);
        assert.ok(common.loadedFonts.some(face => face.family === family
            && face.source === `url(/DKEngine/shorts-font.php?id=${font})`));
        await common.get('shorts-edit-intro').click();
        common.get('shorts-card-font').value = font;
        await common.get('shorts-card-font').fire('change');
        assert.match(common.get('shorts-card-status').textContent, /반영되었습니다/);
        await common.get('shorts-card-close').click();
    }
    for (const effect of effects) {
        common.get('shorts-common-transition').value = effect;
        await common.get('shorts-ending-apply').click();
        assert.match(common.get('shorts-ending-status').textContent, /적용되었습니다/);
        await common.get('shorts-edit-intro').click();
        common.get('shorts-card-transition').value = effect;
        await common.get('shorts-card-transition').fire('change');
        assert.match(common.get('shorts-card-status').textContent, /반영되었습니다/);
        await common.get('shorts-card-close').click();
    }
    for (const bad of ['', 'unknown', '../font.ttf']) {
        common.get('shorts-ending-font').value = bad;
        await common.get('shorts-ending-apply').click();
        assert.match(common.get('shorts-ending-status').textContent, /글꼴은 목록/);
    }
    common.get('shorts-ending-font').value = 'nanum-gothic';
    for (const bad of ['', 'unknown', 'SLIDEUP']) {
        common.get('shorts-common-transition').value = bad;
        await common.get('shorts-ending-apply').click();
        assert.match(common.get('shorts-ending-status').textContent, /전환은 목록/);
    }
    await common.get('shorts-edit-intro').click();
    common.get('shorts-card-font').value = '';
    common.get('shorts-card-transition').value = '';
    await common.get('shorts-card-font').fire('change');
    assert.match(common.get('shorts-card-status').textContent, /반영되었습니다/, 'missing card overrides inherit');
    common.get('shorts-card-font').value = 'unknown';
    await common.get('shorts-card-font').fire('change');
    assert.match(common.get('shorts-card-status').textContent, /글꼴은 목록/);
    common.get('shorts-card-font').value = '';
    common.get('shorts-card-transition').value = 'unknown';
    await common.get('shorts-card-transition').fire('change');
    assert.match(common.get('shorts-card-status').textContent, /전환은 목록/);
    const video = {youtubeUrl:'https://www.youtube.com/watch?v=abcdefghijk',title:'최신 말씀',publishedAt:'2026-07-01T16:00:00Z'};
    const response = data => ({ok:true,status:200,json:async () => data});
    const automatic = app({draft:{},latest:Promise.resolve(response(video))}); await settle();
    assert.equal(automatic.form.elements.title.value, video.title);
    assert.equal(automatic.form.elements.youtubeUrl.value, video.youtubeUrl);
    assert.equal(automatic.form.elements.sourcePublishedDate.value, '2026-07-02', 'latest uses Seoul calendar day');
    const sermon = {...video,title:'261213 기적을 체험하는 삶'};
    const imported = app({draft:{},latest:response(sermon)}); await settle();
    assert.equal(imported.form.elements.title.value,'기적을 체험하는 삶');
    assert.equal(imported.form.elements.sourcePublishedDate.value,'2026-12-13');
    for (const title of ['260229 말씀','261213','2612137 말씀','261213말씀','말씀 261213']) {
        const invalid = app({draft:{},latest:response({...video,title})}); await settle();
        assert.equal(invalid.form.elements.title.value,title);
        assert.equal(invalid.form.elements.sourcePublishedDate.value,'2026-07-02');
    }
    const custom = app({draft:{title:'261213 내 제목',sourcePublishedDate:'2026-01-01'},latest:response(sermon)}); await settle();
    assert.equal(custom.form.elements.title.value,'261213 내 제목');
    assert.equal(custom.form.elements.sourcePublishedDate.value,'2026-01-01');
    await custom.get('shorts-load-latest').click();
    assert.equal(custom.state.draft.title,'기적을 체험하는 삶');
    assert.equal(custom.state.draft.sourcePublishedDate,'2026-12-13');
    const leap = app({videos:[{...sermon,title:'240229 ' + '가'.repeat(101)}]}); await settle();
    await leap.get('shorts-video-list').click();
    await leap.get('shorts-video-items').children[0].click();
    assert.equal(leap.state.draft.title,'가'.repeat(100));
    assert.equal(leap.state.draft.sourcePublishedDate,'2024-02-29');
    for (const publishedAt of [undefined, '', 'invalid']) {
        const missingDate = app({draft:{},latest:response({...video,publishedAt})}); await settle();
        assert.equal(missingDate.form.elements.sourcePublishedDate.value, '');
    }
    const dateDraft = app({draft:{sourcePublishedDate:'2024-02-29'},latest:response(video)}); await settle();
    assert.equal(dateDraft.form.elements.sourcePublishedDate.value, '2024-02-29');
    assert.equal(dateDraft.form.elements.title.value, '', 'date-only draft prevents automatic overwrite');
    let resolveDate;
    const dateRace = app({draft:{},latest:new Promise(resolve => { resolveDate = resolve; })}); await settle();
    dateRace.form.elements.sourcePublishedDate.value = '2025-12-31';
    await dateRace.form.elements.sourcePublishedDate.fire('input');
    resolveDate(response(video)); await settle();
    assert.equal(dateRace.form.elements.sourcePublishedDate.value, '2025-12-31');
    assert.equal(dateRace.form.elements.youtubeUrl.value, '', 'date edit invalidates pending latest response');
    const picker = app({videos:[{...video,videoId:'abcdefghijk'}]}); await settle();
    await picker.get('shorts-video-list').click();
    assert.match(picker.get('shorts-video-items').children[0].textContent, /2026-07-02/);
    await picker.get('shorts-video-items').children[0].click();
    assert.equal(picker.form.elements.sourcePublishedDate.value, '2026-07-02');
    assert.equal(picker.state.draft.sourcePublishedDate, '2026-07-02', 'picker saves converted date');
    const manyVideos = Array.from({length:35}, (_, index) => ({title:`영상 ${index + 1} <script>`,
        youtubeUrl:`https://www.youtube.com/watch?v=v${String(index).padStart(10, '0')}`,publishedAt:'2026-01-02T03:04:05Z'}));
    const manyPicker = app({videos:manyVideos}); await settle();
    await manyPicker.get('shorts-video-list').click(); await settle();
    assert.equal(manyPicker.get('shorts-video-items').children.length,30,'latest list renders actual cap30');
    assert.match(manyPicker.get('shorts-video-items').children[29].textContent,/영상 30 <script>/);
    await manyPicker.get('shorts-video-items').children[29].click(); await settle();
    assert.equal(manyPicker.form.elements.title.value,'영상 30 <script>');
    assert.equal(manyPicker.form.elements.youtubeUrl.value,manyVideos[29].youtubeUrl);
    assert.equal(manyPicker.form.elements.sourcePublishedDate.value,'2026-01-02');
    assert.equal(manyPicker.posts().filter(item=>['analyze','downloadSource'].includes(item.options.body.get('action'))).length,0,'list selection saves only, never starts paid work');
    const retained = app({latest:Promise.resolve(response(video))}); await settle();
    assert.equal(retained.form.elements.title.value, '저장된 말씀');
    assert.equal(retained.form.elements.youtubeUrl.value, '');
    assert.doesNotMatch(panel, /어떤 말씀을 나눌까요/);
    assert.match(panel, /id="shorts-load-latest"[^>]*class="shorts-button primary"><span aria-hidden="true">▶<\/span> 순천더교회 최신 유튜브 불러오기/);
    assert.doesNotMatch(panel, /공개 단일 영상만 지원합니다|공개 단일 영상 링크를 입력해 주세요/);
    await retained.get('shorts-load-latest').click();
    assert.equal(retained.form.elements.title.value, video.title, 'explicit refresh replaces saved title');
    assert.equal(retained.form.elements.youtubeUrl.value, video.youtubeUrl);
    assert.equal(retained.state.draft.title, video.title, 'explicit refresh uses draft save');
    assert.equal(retained.state.draft.sourceType, 'youtube');
    assert.equal(retained.state.draft.sourcePublishedDate, '2026-07-02');
    assert.equal(retained.get('shorts-load-latest').disabled, false);
    for (const result of [response({}), {ok:false,status:503,json:async () => ({error:'feed unavailable'})}]) {
        const config = {latest:response(video)};
        const failedClick = app(config); await settle();
        config.latest = result;
        await failedClick.get('shorts-load-latest').click();
        assert.equal(failedClick.form.elements.title.value, '저장된 말씀');
        assert.equal(failedClick.form.elements.youtubeUrl.value, '');
        assert.equal(failedClick.posts().length, 0);
        assert.equal(failedClick.get('shorts-load-latest').disabled, false);
        assert.match(failedClick.get('shorts-latest-status').textContent, /직접 입력/);
    }
    const clickConfig = {latest:response(video)};
    const clickEditing = app(clickConfig); await settle();
    let resolveClick;
    clickConfig.latest = new Promise(resolve => { resolveClick = resolve; });
    const clickPending = clickEditing.get('shorts-load-latest').click();
    assert.equal(clickEditing.get('shorts-load-latest').disabled, true);
    assert.match(clickEditing.get('shorts-latest-status').textContent, /확인 중/);
    const beforeDuplicate = clickEditing.requests.length;
    await clickEditing.get('shorts-load-latest').click();
    assert.equal(clickEditing.requests.length, beforeDuplicate, 'duplicate click does not fetch');
    clickEditing.form.elements.title.value = '요청 중 새 제목';
    await clickEditing.form.elements.title.fire('input');
    resolveClick(response(video)); await clickPending;
    assert.equal(clickEditing.form.elements.title.value, '요청 중 새 제목');
    assert.equal(clickEditing.form.elements.youtubeUrl.value, '');
    assert.equal(clickEditing.posts().length, 0);
    assert.equal(clickEditing.get('shorts-load-latest').disabled, false);
    let resolveLatest;
    const delayed = app({draft:{},latest:new Promise(resolve => { resolveLatest = resolve; })}); await settle();
    delayed.form.elements.title.value = '직접 입력'; await delayed.form.elements.title.fire('input');
    resolveLatest(response(video)); await settle();
    assert.equal(delayed.form.elements.title.value, '직접 입력');
    assert.equal(delayed.form.elements.youtubeUrl.value, '');
    let resolveQueue;
    const restoring = app({queue:new Promise(resolve => { resolveQueue = resolve; }),latest:Promise.resolve(response(video))});
    restoring.form.elements.title.value = '복원 중 입력'; await restoring.form.elements.title.fire('input');
    restoring.form.elements.youtubeUrl.value = 'https://youtu.be/12345678901'; await restoring.form.elements.youtubeUrl.fire('input');
    resolveQueue(); await settle();
    assert.equal(restoring.form.elements.title.value, '복원 중 입력');
    assert.equal(restoring.form.elements.youtubeUrl.value, 'https://youtu.be/12345678901');
    let resolveOld;
    const resetting = app({draft:{},latest:new Promise(resolve => { resolveOld = resolve; })}); await settle();
    await resetting.get('shorts-new').fire('click');
    resetting.form.elements.title.value = '새 초안 편집'; await resetting.form.elements.title.fire('input');
    resolveOld(response(video)); await settle();
    assert.equal(resetting.form.elements.title.value, '새 초안 편집');
    for (const bad of [{}, {title:'x',youtubeUrl:'https://evil.test/'}, {title:'',youtubeUrl:video.youtubeUrl}]) {
        const invalid = app({draft:{},latest:Promise.resolve(response(bad))}); await settle();
        assert.equal(invalid.form.elements.youtubeUrl.value, '');
        assert.match(invalid.get('shorts-latest-status').textContent, /직접 입력/);
    }
    const failed = app({draft:{}}); await settle();
    assert.match(failed.get('shorts-latest-status').textContent, /직접 입력/);
    const mapped = app({draft:{title:'Mapping',sourceType:'upload',sourceUploaded:true,
        endingTexts:['First','','Last'],endingBackgroundIds:[null,'sky','forest'],fontId:'nanum-myeongjo'}});
    await settle();
    const rows = mapped.get('shorts-slides');
    assert.equal(rows.querySelectorAll('canvas').length, 3, 'every raw ending has its own preview');
    assert.equal(mapped.get('shorts-font').value, 'nanum-myeongjo');
    await rows.children[2].querySelectorAll('button')[0].fire('keydown', {key:'ArrowLeft'});
    assert.deepEqual(rows.children.map(row => row.backgroundId()), [null,'sky','forest']);
    assert.equal(rows.children[2].style.order, '2');
    await rows.children[0].querySelectorAll('button')[1].fire('click');
    mapped.intervals.find(item => item.delay === 2000).callback(); await settle();
    assert.deepEqual(mapped.state.draft.endingTexts, ['', 'Last']);
    assert.deepEqual(mapped.state.draft.storyboardOrder, ['body', 'ending-1', 'ending-0']);
    assert.deepEqual(mapped.state.draft.endingBackgroundIds, ['sky','forest']);
    assert.equal(mapped.state.draft.fontId, 'nanum-myeongjo');
    const sortable = app({draft:{title:'Sort', introEnabled:true, endingTexts:['A',''],
        storyboardOrder:['ending-1','body','intro','ending-0'], step:2}}); await settle();
    const bodyHandle = sortable.get('shorts-body-card').querySelectorAll('button')[0];
    await bodyHandle.fire('keydown', {key:'End'});
    sortable.intervals.find(item => item.delay === 2000).callback(); await settle();
    assert.deepEqual(sortable.state.draft.storyboardOrder, ['intro','ending-1','ending-0','body']);
    await bodyHandle.fire('pointerdown', {button:0,pointerId:7,clientX:500,clientY:100});
    await bodyHandle.fire('pointermove', {pointerId:7,clientX:0,clientY:110});
    await bodyHandle.fire('pointerup', {pointerId:7});
    sortable.intervals.find(item => item.delay === 2000).callback(); await settle();
    assert.deepEqual(sortable.state.draft.storyboardOrder, ['intro','body','ending-1','ending-0']);
    await bodyHandle.fire('pointerdown', {button:0,pointerId:8,clientX:500,clientY:100});
    await bodyHandle.fire('pointermove', {pointerId:8,clientX:2000,clientY:110});
    await bodyHandle.fire('pointercancel', {pointerId:8});
    sortable.intervals.find(item => item.delay === 2000).callback(); await settle();
    assert.equal(sortable.state.draft.storyboardOrder[0], 'intro', 'cancel restores order');
    sortable.get('shorts-intro-enabled').checked = false;
    await sortable.get('shorts-intro-enabled').fire('change');
    assert.equal(sortable.get('shorts-intro-preview-panel').hidden, false);
    sortable.intervals.find(item => item.delay === 2000).callback(); await settle();
    assert.deepEqual(sortable.state.draft.storyboardOrder, ['body','ending-1','ending-0']);
    sortable.get('shorts-intro-enabled').checked = true;
    await sortable.get('shorts-intro-enabled').fire('change');
    sortable.intervals.find(item => item.delay === 2000).callback(); await settle();
    assert.deepEqual(sortable.state.draft.storyboardOrder, ['intro','body','ending-1','ending-0']);
    assert.equal(sortable.state.draft.introEnabled, true);
    const navigation = app(); await settle();
    assert.match(navigation.images.at(-1).src, /id=sky$/);
    await navigation.get('shorts-prev-background').fire('click');
    assert.equal(navigation.images.at(-1).src, `/DKEngine/shorts-background.php?id=${catalog.at(-1).id}`);
    await navigation.get('shorts-next-background').fire('click');
    assert.match(navigation.images.at(-1).src, /id=sky$/);
    await navigation.get('shorts-random-background').fire('click');
    assert.doesNotMatch(navigation.images.at(-1).src, /id=sky$/);
    const wholeBackground = app({draft:{title:'배경 유지 검사', backgroundId:'sky', step:2,
        introBackgroundId:catalog[3].id, endingTexts:['첫째','둘째'],
        endingBackgroundIds:[catalog[4].id,catalog[5].id], introFontSize:120,
        endingFontSizes:[60,70], endingDurations:[3,5]}}); await settle();
    await wholeBackground.get('shorts-random-background').fire('click');
    wholeBackground.intervals.find(item => item.delay === 2000).callback(); await settle();
    assert.equal(wholeBackground.state.draft.introBackgroundId, null);
    assert.deepEqual(wholeBackground.state.draft.endingBackgroundIds, [null,null]);
    assert.deepEqual(wholeBackground.state.draft.endingTexts, ['첫째','둘째']);
    assert.deepEqual(wholeBackground.state.draft.endingFontSizes, [60,70]);
    assert.deepEqual(wholeBackground.state.draft.endingDurations, [3,5]);
    wholeBackground.get('shorts-random-different').checked = true;
    await wholeBackground.get('shorts-random-background').fire('click');
    wholeBackground.intervals.find(item => item.delay === 2000).callback(); await settle();
    assert.equal(new Set([wholeBackground.state.draft.introBackgroundId,
        ...wholeBackground.state.draft.endingBackgroundIds]).size, 3);
    const storage = new Map();
    const gallery = app({draft:{}}, storage); await settle();
    await gallery.get('shorts-all-backgrounds').fire('click');
    assert.equal(gallery.get('shorts-photo-dialog').open, true);
    assert.equal(gallery.get('shorts-photo-grid').children.length, 103);
    gallery.get('shorts-remember-background').checked = true;
    await gallery.get('shorts-remember-background').fire('change');
    await gallery.get('shorts-photo-grid').children[12].fire('click');
    assert.equal(gallery.get('shorts-photo-dialog').open, false);
    assert.equal(storage.get('shorts-preferred-background'), catalog[12].id);
    const preferenceRestored = app({draft:{}}, storage); await settle();
    assert.equal(preferenceRestored.images.at(-1).src, `/DKEngine/shorts-background.php?id=${catalog[12].id}`);
    preferenceRestored.get('shorts-remember-background').checked = false;
    await preferenceRestored.get('shorts-remember-background').fire('change');
    assert.equal(storage.has('shorts-preferred-background'), false);
    const fresh = app({draft:{}}); await settle();
    assert.equal(fresh.get('shorts-intro-enabled').checked, true, 'new draft enables intro');
    assert.match(panel, /box-sizing:border-box/);
    assert.equal(fresh.get('shorts-youtube-field').hidden, false);
    fresh.form.elements.title.value = 'URL sermon';
    fresh.form.elements.youtubeUrl.value = 'https://www.youtube.com/watch?v=abcdefghijk';
    fresh.form.elements.source.files = [{size:0}];
    await fresh.get('shorts-next-1').fire('click');
    assert.equal(fresh.posts()[0].options.body.values.sourceType, 'youtube');
    assert.equal(fresh.posts().filter(item => item.options.body.get?.('action') === 'analyze').length, 0, 'next saves without starting analysis');
    assert.equal(fresh.get('shorts-step-3').hidden, false);
    assert.equal(fresh.get('shorts-start-analysis').hidden,false,'analysis launch shown only at STEP02');
    assert.equal(fresh.get('shorts-navigation-panel').classList.contains('shorts-analysis-launch'),true);
    const stepTwoNav = panel.match(/<div id="shorts-step-actions-3"[^>]*>([\s\S]*?)<\/div>/)[1];
    assert.match(stepTwoNav,/← 이전/); assert.match(stepTwoNav,/다음 →/);
    assert.doesNotMatch(stepTwoNav,/shorts-start-analysis|선택한 장면 디자인하기/);
    assert.equal((panel.match(/id="shorts-start-analysis"/g)||[]).length,1,'one analysis control, no duplicate event targets');
    assert.match(panel,/<div id="shorts-navigation-panel">\s*<p id="shorts-navigation-help"[^>]*><\/p>\s*<div id="shorts-analysis-controls"[^>]*>\s*<button id="shorts-download-source"/,'download-first controls directly follow existing helper');
    assert.match(panel,/#shorts \.shorts-analysis-launch \{[^}]*border:1px solid #e6ecf3/,'STEP03-like bordered tool panel');
    assert.equal(fresh.posts()[0].options.body.values.source, undefined);
    await fresh.get('shorts-back-3').click();
    assert.equal(fresh.get('shorts-start-analysis').hidden,true,'STEP01 has no analysis launch button');
    assert.equal(fresh.get('shorts-navigation-panel').classList.contains('shorts-analysis-launch'),false);
    await fresh.get('shorts-next-1').click();
    const beforeInvalid = fresh.posts().length;
    for (const url of ['', 'https://evil.test/watch?v=abcdefghijk', 'https://youtube.com/playlist?list=bad']) {
        fresh.form.elements.youtubeUrl.value = url;
        await fresh.get('shorts-next-1').fire('click');
        assert.equal(fresh.posts().length, beforeInvalid, 'missing/invalid URL blocked');
    }
    const savedUrl = app({draft:{sourceType:'youtube',youtubeUrl:'https://youtu.be/abcdefghijk',sourceUploaded:true}});
    await settle();
    const legacy = app({draft:{sourceUploaded:true}}); await settle();
    assert.equal(legacy.get('shorts-intro-enabled').checked, false, 'legacy missing intro stays off');
    await legacy.get('shorts-new').fire('click');
    assert.equal(legacy.get('shorts-intro-enabled').checked, true, 'reset enables intro');
    const first = app({music:[{id:'none',label:'음악 없음'},
        {id:'inc-usuan1100626',label:'Calm fixture',attribution:'Kevin MacLeod · CC BY 4.0',licenseUrl:'https://creativecommons.org/licenses/by/4.0/'}]});
    await settle();
    assert.equal(first.form.elements.title.value,'저장된 말씀');
    assert.equal(first.form.elements.source.files.length,0,'file input never pretends to restore');
    assert.match(first.get('shorts-source-status').textContent,/서버에 원본 저장됨: saved.mp4/);
    assert.equal(first.get('shorts-step-2').hidden,true, 'unprepared design cannot restore');
    assert.equal(first.get('shorts-go-2').disabled,true);
    await first.get('shorts-go-2').fire('click');
    assert.equal(first.get('shorts-step-2').hidden,true, 'locked step click is ignored');
    assert.deepEqual(first.get('shorts-slides').querySelectorAll('textarea').map(el => el.value),['첫째','둘째']);
    await first.form.fire('submit');
    assert.equal(first.posts().length,0,'background loading blocks analysis');
    first.images[0].onload();
    assert.equal(first.get('shorts-intro-preview-panel').hidden, false);
    first.get('shorts-intro-enabled').checked = true;
    await first.get('shorts-intro-enabled').fire('change');
    assert.equal(first.get('shorts-intro-preview-panel').hidden, false);
    assert.deepEqual(first.introTexts, ['저장된 말씀', '라이트하우스 순천 더교회']);
    assert.deepEqual(first.footerRects.slice(-2), [70,220].map(y => ['#fff',80*(1/3),y/3,920*(1/3),1/3]));
    assert.equal(first.footerTexts.at(-1).x, 32);
    assert.equal(first.footerTexts.at(-1).y, 170*(1/3));
    assert.equal(first.footerTexts.at(-1).baseline, 'alphabetic');
    assert.match(first.footerTexts.at(-1).font, /^16px /);
    first.form.elements.sourcePublishedDate.value = '2024-02-29';
    await first.form.elements.sourcePublishedDate.fire('input');
    assert.equal(first.footerTexts.at(-1).text, '2024.02.29');
    assert.equal(first.footerTexts.at(-1).x, 328);
    assert.equal(first.footerTexts.at(-1).align, 'right');
    const modalText = [];
    first.get('shorts-card-preview').context = {clearRect() { modalText.length = 0; }, drawImage() {}, fillRect() {},
        fillText(text,x,y) { modalText.push({text,x,y}); }, measureText(text) { return {width:text.length*10}; }};
    await first.get('shorts-edit-intro').click();
    assert.deepEqual(modalText.slice(-2), [{text:'라이트하우스 순천 더교회',x:32,y:170*(1/3)},{text:'2024.02.29',x:328,y:170*(1/3)}]);
    first.get('shorts-card-church').value = '검수 교회';
    first.get('shorts-card-date').value = '2026-12-01';
    await first.get('shorts-card-church').fire('input');
    assert.equal(first.footerTexts.at(-2).text, '검수 교회');
    assert.equal(first.footerTexts.at(-1).text, '2026.12.01');
    await first.get('shorts-card-cancel').click();
    assert.equal(first.footerTexts.at(-2).text, '라이트하우스 순천 더교회');
    assert.equal(first.form.elements.sourcePublishedDate.value, '2024-02-29');
    first.form.elements.title.value = '';
    await first.form.elements.title.fire('input');
    assert.deepEqual(first.introTexts, ['라이트하우스 순천 더교회','2024.02.29'], 'blank title still has footer');
    first.form.elements.sourcePublishedDate.value = '';
    await first.form.elements.sourcePublishedDate.fire('input');

    first.form.elements.title.value = '새로운 제목';
    await first.form.elements.title.fire('input');
    assert.deepEqual(first.introTexts, ['새로운 제목', '라이트하우스 순천 더교회']);
    assert.deepEqual(first.fills[0],['rgba(0, 0, 0, 0.45)',0,0,360,640]);
    const [,x,y,width,height] = first.draws[0];
    assert.equal(height,640); assert.equal(y,0); assert.equal(x,(360-width)/2); assert.ok(width>360);
    await first.get('shorts-next-background').fire('click');
    assert.equal(first.draws.length,0);
    await first.get('shorts-next-background').fire('click');
    first.images[1].onload(); assert.equal(first.draws.length,0,'stale load ignored');
    first.images[2].onerror();
    await first.form.fire('submit'); assert.equal(first.posts().length,0,'failed background blocks analysis');
    for (const background of [...catalog.slice(3),...catalog.slice(0,3)]) {
        await first.get('shorts-next-background').fire('click');
        assert.equal(first.images.at(-1).src,`/DKEngine/shorts-background.php?id=${background.id}`);
        first.images.at(-1).onload();
    }
    await first.get('shorts-edit-intro').fire('click');
    assert.equal(first.get('shorts-card-dialog').open, true);
    assert.match(panel, /<textarea name="title"[^>]*rows="3"/, 'shared title input accepts Enter');
    first.get('shorts-card-text').value = '모달 제목\r\n\r\n둘째 줄';
    first.get('shorts-card-size').value = '200';
    first.get('shorts-card-font').value = 'nanum-myeongjo';
    await first.get('shorts-card-text').fire('input');
    assert.equal(first.form.elements.title.value, '모달 제목\n\n둘째 줄');
    assert.deepEqual(first.introTexts, ['모달 제목','둘째 줄','라이트하우스 순천 더교회'], 'card canvas respects explicit paragraphs');
    assert.deepEqual(modalText.slice(0,2).map(item=>item.text), ['모달 제목','둘째 줄'], 'modal canvas respects explicit paragraphs');
    assert.ok(modalText[1].y - modalText[0].y > 150, 'blank line retains vertical space');
    first.get('shorts-card-size').value = '31';
    await first.get('shorts-card-size').fire('input');
    assert.ok(first.get('shorts-card-status').textContent.includes('32–200'));
    await first.get('shorts-card-close').fire('click');
    const slideRows = first.get('shorts-slides').children;
    await slideRows[1].querySelectorAll('button')[2].fire('click');
    first.get('shorts-card-font').value = 'nanum-square-round';
    first.get('shorts-card-size').value = '72';
    first.get('shorts-card-text').value = '둘째';
    await first.get('shorts-card-font').fire('change');
    await first.get('shorts-card-close').fire('click');
    await slideRows[1].querySelectorAll('button')[0].fire('keydown', {key:'ArrowLeft'});
    assert.deepEqual(first.get('shorts-slides').querySelectorAll('textarea').map(el => el.value),['첫째','둘째'],'raw rows preserved during reorder');
    assert.ok(Number(slideRows[1].style.order) < Number(slideRows[0].style.order), 'visual order moved');
    assert.equal(first.get('shorts-start-analysis').disabled,true,'download completion required');
    const failedClone = app({draft:{title:'복원',step:3,id:'restoring-job',cloneFromJobId:'previous-completed-job'},
        currentJob:{id:'restoring-job',status:'failed',candidates:[]}});
    await settle();
    assert.equal(failedClone.get('shorts-download-source').disabled,true,'failed cache restore never offers a redownload');
    assert.equal(failedClone.get('shorts-download-source').textContent,'기존 원본 복원 실패');
    await first.get('shorts-download-source').fire('click');
    assert.equal(first.posts().at(-1).options.body.get('action'),'downloadSource');
    assert.equal(first.posts().filter(item=>item.options.body.get('action')==='analyze').length,0,'download never auto analyzes');
    first.state.currentJob = {...first.state.items[0],status:'source_ready',stage:'source_ready',candidates:[]};
    first.state.draft.sourceReady = true;
    first.intervals.find(item=>item.delay===5000).callback(); await settle();
    assert.equal(first.get('shorts-start-analysis').disabled,false);
    assert.equal(first.get('shorts-download-source').hidden,true,'cached source hides download control');
    assert.match(first.get('shorts-navigation-help').textContent,/기존 원본/,'ready source offers reuse, not download');
    await first.get('shorts-start-analysis').fire('click');
    assert.equal(first.posts().at(-1).options.body.get('action'),'analyze');
    assert.equal(first.posts().at(-1).options.body.get('prepareReview'),'true','new analysis explicitly authorizes browser-closed preparation');
    assert.equal(first.posts()[0].options.body.values.backgroundId,catalog[2].id);
    assert.equal(first.posts()[0].options.body.values.introEnabled,'true');
    assert.equal(first.state.draft.title,'모달 제목\n\n둘째 줄','multiline intro survives saved draft');
    assert.equal(first.state.draft.introFontSize,200);
    assert.equal(first.state.draft.introFontId,'nanum-myeongjo');
    assert.deepEqual(first.state.draft.endingFontIds,[null,'nanum-square-round']);
    assert.deepEqual(first.state.draft.endingFontSizes,[76,72]);
    assert.equal(first.posts()[0].options.body.values.source,undefined,'saved source reused without fake file');
    assert.equal(first.get('shorts-step-3').hidden,false);
    assert.equal(first.get('shorts-candidates').children.length,0,'no fabricated previews');
    first.state.items = [{id:first.state.draft.id,title:'test',status:'analyzing',stage:'전사',progress:null,candidates:[]}];
    first.intervals.find(item=>item.delay===5000).callback(); await settle();
    assert.equal(first.get('shorts-progress').value,undefined,'unknown progress remains indeterminate');
    const analysisStages = {
        starting_analysis:'분석 준비', preparing_source:'영상 파일 준비 중',
        downloading_source:'서버에 원본 저장 중', inspecting_source:'영상 파일 확인',
        reading_captions:'자막 확인', transcribing:'음성 전사', selecting_excerpts:'AI 장면 선택',
        rendering_candidate_1:'미리보기 1/3', rendering_candidate_2:'미리보기 2/3', rendering_candidate_3:'미리보기 3/3'
    };
    for (const [stage, label] of Object.entries(analysisStages)) {
        first.state.currentJob = {...first.state.items[0], stage};
        first.intervals.find(item=>item.delay===5000).callback(); await settle();
        assert.ok(first.get('shorts-analysis-status').textContent.includes(label), stage);
        assert.equal(first.get('shorts-analysis-progress').hidden,false);
        assert.equal(first.get('shorts-analysis-progress').value,undefined,'no invented percentage');
    }
    for (const stage of ['preparing_source', 'downloading_source']) {
        first.state.currentJob.stage = stage;
        for (const progress of [0, 23.5, 100, null, undefined, '50', -1, 101]) {
            first.state.currentJob.progress = progress;
            first.intervals.find(item=>item.delay===5000).callback(); await settle();
            const valid = typeof progress === 'number' && progress >= 0 && progress <= 100;
            assert.equal(first.get('shorts-analysis-progress').value,valid ? progress : undefined,stage);
            const status = first.get('shorts-analysis-status').textContent;
            assert.ok(status.startsWith(`영상 다운로드 중 · ${analysisStages[stage]}`),stage);
            assert.equal(status.includes('%'),valid,'unknown progress never retains a previous percentage');
            if (valid) assert.ok(status.endsWith(` · ${progress}%`));
        }
    }
    first.state.currentJob.stage = 'unknown_future_stage';
    first.intervals.find(item=>item.delay===5000).callback(); await settle();
    assert.equal(first.get('shorts-analysis-status').textContent,'AI 구간 분석 중','unknown stages do not invent work');
    const analysisCount = first.posts().filter(item=>item.options.body.get?.('action') === 'analyze').length;
    await first.get('shorts-start-analysis').fire('click');
    assert.equal(first.posts().filter(item=>item.options.body.get?.('action') === 'analyze').length,analysisCount,'currentJob prevents duplicate analysis');
    delete first.state.currentJob;
    const candidates = ['1','2','3'].map((id,index)=>({id,startSeconds:index*60,durationSeconds:40,
        previewFile:`preview-${id}.mp4`,musicId:'none',speed:1,backgroundId:'sky',captionsRevision:0,
        captions:[{start:0,end:2,text:'첫 자막'},{start:2,end:4,text:'다음 자막'}]}));
    first.state.items[0] = {...first.state.items[0],status:'awaiting_selection',candidates};
    first.intervals.find(item=>item.delay===5000).callback(); await settle();
    const cards = first.get('shorts-candidates').children;
    assert.equal(cards.length,3);
    assert.equal(new Set(cards.map(card=>card.querySelectorAll('video')[0].src)).size,3);
    assert.ok(cards.every(card=>card.querySelectorAll('video')[0].src.includes('action=preview&id=') && !card.querySelectorAll('video')[0].src.includes('previewFile')));
    const reviewVideo = cards[1].querySelectorAll('video')[0];
    assert.equal(reviewVideo.playbackRate,1.2, 'review defaults to browser 1.2x');
    assert.equal(reviewVideo.muted,false); assert.equal(reviewVideo.defaultMuted,false); assert.equal(reviewVideo.volume,1);
    assert.equal(cards[1].querySelectorAll('select').length,1,'STEP02 only has review speed, not final styling');
    const speed = cards[1].querySelectorAll('select')[0];
    assert.deepEqual(speed.children.map(option => Number(option.value)),[1,1.1,1.2,1.3,1.4,1.5,1.6,1.7,1.8]);
    for (const value of ['1','1.3','1.8']) { speed.value=value; await speed.fire('change'); assert.equal(reviewVideo.playbackRate,Number(value)); }
    for (const value of ['','no','0.9','1.85','1.9']) { speed.value=value; await speed.fire('change'); assert.equal(reviewVideo.playbackRate,1.8); }
    await cards[1].querySelectorAll('[aria-pressed]')[0].fire('click');
    assert.equal(reviewVideo.playbackRate,1.8,'selecting a scene does not reset its review rate');
    for (const [input,expected] of [[2,1.8],[0.5,1],[1.25,1.3],[1.8,1.8]]) {
        reviewVideo.playbackRate=input; await reviewVideo.fire('ratechange');
        assert.equal(reviewVideo.playbackRate,expected,'native video speed menu respects review limits');
    }
    await first.get('shorts-body-open').fire('click');
    const bg = first.get('shorts-body-background'); bg.value='forest'; await bg.fire('change');
    await first.get('shorts-body-close').fire('click');
    await first.get('shorts-music-summary').click();
    const musicOption = first.get('shorts-music-list').querySelectorAll('button[data-music-id]').find(button=>button.dataset.musicId === 'inc-usuan1100626');
    await musicOption.click();
    assert.ok(first.get('shorts-music-license').textContent.includes('Kevin MacLeod'));
    await first.get('shorts-music-apply').click();
    first.intervals.find(item=>item.delay===2000).callback(); await settle();
    assert.deepEqual(first.state.draft.selection.candidateIds,['2']);
    assert.equal(first.state.draft.selection.backgroundId,'forest');
    await cards[0].querySelectorAll('[aria-pressed]')[0].fire('click');
    await cards[1].querySelectorAll('[aria-pressed]')[0].fire('click');
    first.intervals.find(item=>item.delay===2000).callback(); await settle();
    assert.deepEqual(first.state.draft.selection.candidateIds,['2'], 'selection replaces previous scene');
    assert.equal(first.state.draft.selection.speed, 1.8, 'chosen review speed transfers into saved selection');
    const speedApp = app(clone(first.state)); await settle();
    const speedCard = speedApp.get('shorts-candidates').children[1];
    const speedVideo = speedCard.querySelectorAll('video')[0];
    const speedSelect = speedCard.querySelectorAll('select')[0];
    await speedApp.get('shorts-body-open').click();
    await speedApp.get('shorts-body-render').click();
    assert.equal(speedApp.state.preview.request.speed, 1.8, 'body request uses saved review speed');
    speedApp.state.preview.status = 'completed';
    speedApp.intervals.find(item=>item.delay===3000).callback(); await settle();
    assert.equal(speedApp.get('shorts-next-final').disabled, false);
    speedSelect.value = '1.5'; await speedSelect.fire('change');
    assert.equal(speedApp.get('shorts-submit').disabled, false, 'saved selection can render directly');
    assert.equal(speedApp.get('shorts-body-preview').hidden, true);
    speedApp.intervals.find(item=>item.delay===2000).callback(); await settle();
    assert.equal(speedApp.state.draft.selection.speed, 1.5);
    assert.equal(speedApp.state.draft.selection.bodyPreviewRevision, undefined);
    await speedApp.get('shorts-body-open').click(); await speedApp.get('shorts-body-render').click();
    speedApp.state.preview.status = 'completed';
    speedApp.intervals.find(item=>item.delay===3000).callback(); await settle();
    speedVideo.playbackRate = 1.6; await speedVideo.fire('ratechange');
    assert.equal(speedApp.get('shorts-submit').disabled, false, 'native speed does not require intermediate render');
    assert.equal(speedApp.get('shorts-body-speed').value, '1.6', 'native ratechange also updates open body controls');
    for (const [rate, expected] of [[1,1],[1.3,1.3],[1.8,1.8],[0.5,1],[2,1.8],[NaN,1.2]]) {
        speedVideo.playbackRate = rate; await speedVideo.fire('ratechange');
        speedApp.intervals.find(item=>item.delay===2000).callback(); await settle();
        assert.equal(speedSelect.value, String(expected), 'native controls synchronize selector');
        assert.equal(speedApp.state.draft.selection.speed, expected, 'native controls persist normalized speed');
    }
    speedSelect.value = '1.7'; await speedSelect.fire('change');
    await speedApp.get('shorts-body-open').click(); await speedApp.get('shorts-body-render').click();
    speedApp.state.preview.status = 'completed';
    speedApp.intervals.find(item=>item.delay===3000).callback(); await settle();
    await speedApp.get('shorts-next-final').click(); await speedApp.form.fire('submit');
    assert.equal(speedApp.posts().find(post=>post.options.body.get?.('action')==='finalizeDirect').options.body.get('speed'),'1.7');

    const endingState = clone(first.state);
    endingState.items[0].candidates[1].endingSuggestions = ['오늘도 말씀 안에서 걸어가세요.', '받은 은혜를 이웃과 나누세요.'];
    endingState.draft.endingTexts = ['기존 하나', '기존 둘', '기존 셋'];
    endingState.draft.endingBackgroundIds = ['sky','forest',null];
    endingState.draft.endingFontIds = ['nanum-myeongjo',null,null];
    endingState.draft.endingFontSizes = [72,64,54];
    endingState.draft.endingDurations = [4,5,6];
    endingState.draft.endingTransitions = ['fade','slideleft',null];
    endingState.draft.storyboardOrder = ['intro','ending-1','body','ending-0','ending-2'];
    endingState.draft.projectId = 'f'.repeat(32); endingState.draft.projectRevision = 4;
    endingState.draft.selection.musicVolume = 0;
    const endingsAI = app(clone(endingState)); await settle();
    const originalEnding = endingsAI.get('shorts-slides').children[0].cardText();
    assert.equal(endingsAI.get('shorts-ai-ending-open').disabled, false);
    assert.ok(panel.indexOf('id="shorts-ai-ending-open"') < panel.indexOf('id="shorts-common-open"'));
    assert.doesNotMatch(panel, /id="shorts-ai-ending-preview"|AI 엔딩 예시 적용/);
    await endingsAI.get('shorts-ai-ending-open').click(); await settle();
    assert.equal(endingsAI.get('shorts-ai-ending-open').disabled,true,'real pending request disables duplicates');
    assert.equal(endingsAI.get('shorts-ai-ending-open').getAttribute('aria-busy'),'true');
    assert.equal(endingsAI.get('shorts-ai-ending-status').textContent,
        'AI 자동화 진행 중입니다. 완료 전까지 잠시 기다려주세요.');
    assert.equal(endingsAI.get('shorts-ai-ending-status').hidden, false);
    assert.equal(endingsAI.get('shorts-slides').children[0].cardText(),originalEnding,'pending preserves all old cards');
    await endingsAI.get('shorts-ai-ending-open').click();
    assert.equal(endingsAI.posts().filter(item=>item.options.body.get('action')==='requestAiDesign').length,1);
    const pendingState = clone(endingsAI.state);
    const completeDesign = target => {
        target.state.aiResult = {backgroundId:'forest',musicId:'none',musicStartSeconds:0,musicVolume:0.9,
            endingTexts:['사랑을 나누세요 <script>alert(1)</script>','은혜 안에 머무세요'],endingBackgroundIds:['forest','sky'],reason:'원본 말씀을 반영했습니다.'};
        target.state.aiStatus = {revision:'e'.repeat(32),status:'completed'};
    };
    completeDesign(endingsAI);
    endingsAI.intervals.find(item=>item.delay===2500).callback(); await settle();
    assert.equal(endingsAI.posts().filter(item=>item.options.body.get('action')==='applyAiDesign').length,1);
    assert.equal(endingsAI.state.draft.aiDesign.status,'applied');
    assert.match(panel, /AI 자동화 <span id="shorts-ai-design-count">0\/5회<\/span><\/button>/);
    assert.match(endingsAI.get('shorts-ai-ending-status').textContent,/AI 자동화 완료.*저장/);
    assert.equal(endingsAI.get('shorts-ai-ending-status').hidden,false);
    assert.equal(endingsAI.get('shorts-slides').children[0].cardText(),'사랑을 나누세요 <script>alert(1)</script>','AI text remains literal, never HTML');
    assert.equal(endingsAI.state.draft.selection.bodyPreviewRevision,undefined,'design invalidates stale body preview');
    assert.equal(endingsAI.state.draft.title,endingState.draft.title);
    assert.equal(endingsAI.state.draft.selection.musicVolume,0,'AI does not overwrite manual muted volume');
    assert.deepEqual(endingsAI.state.draft.endingFontSizes,[72,64]);
    assert.deepEqual(endingsAI.state.draft.storyboardOrder,['intro','ending-1','body','ending-0']);
    const recovered = app(clone(pendingState)); await settle();
    completeDesign(recovered); recovered.intervals.find(item=>item.delay===2500).callback(); await settle();
    assert.equal(recovered.posts().filter(item=>item.options.body.get('action')==='requestAiDesign').length,0,'refresh resumes reference without paying twice');
    assert.equal(recovered.posts().filter(item=>item.options.body.get('action')==='applyAiDesign').length,1);
    const appliedReload = app(clone(endingsAI.state)); await settle();
    appliedReload.intervals.find(item=>item.delay===2500).callback(); await settle();
    assert.equal(appliedReload.posts().filter(item=>item.options.body.get('action')==='applyAiDesign').length,0,'applied result never reapplies on refresh');
    await appliedReload.get('shorts-music-summary').click();
    assert.equal(appliedReload.get('shorts-music-volume').value,'0','AI result reload preserves zero');
    await appliedReload.get('shorts-music-cancel').click();
    for (const kind of ['title','candidate','caption','project']) {
        const isolated = app(clone(pendingState)); await settle();
        if (kind === 'title') { isolated.form.elements.title.value='대기 중 편집'; await isolated.form.elements.title.fire('input'); }
        else if (kind === 'candidate') await isolated.get('shorts-candidates').children[0].querySelectorAll('[aria-pressed]')[0].click();
        else if (kind === 'caption') {
            const card = isolated.get('shorts-candidates').children[1];
            await card.querySelectorAll('button').find(button=>button.textContent==='타임스탬프 자막 검수 · 수정').click();
            const text=card.querySelectorAll('textarea')[0];text.value='대기 중 자막';await text.fire('input');
        } else { await isolated.get('shorts-project-new').click(); }
        completeDesign(isolated); isolated.intervals.find(item=>item.delay===2500).callback(); await settle();
        assert.equal(isolated.posts().filter(item=>item.options.body.get('action')==='applyAiDesign').length,0,kind+' isolation');
    }
    for (const status of [{status:'failed',error:'AI 응답 실패'}, {status:'invalid'}]) {
        const failed = app(clone(pendingState)); await settle();
        failed.state.aiStatus = {revision:'e'.repeat(32),...status};
        failed.intervals.find(item=>item.delay===2500).callback(); await settle();
        assert.equal(failed.get('shorts-slides').children[0].cardText(),originalEnding);
        assert.equal(failed.posts().filter(item=>item.options.body.get('action')==='applyAiDesign').length,0);
        assert.match(failed.get('shorts-ai-ending-status').textContent,/기존 설정|실패/);
    }
    for (const storedStatus of ['stale', 'failed']) {
        const restoredState = clone(pendingState);
        restoredState.draft.aiDesign.status = storedStatus;
        restoredState.draft.projectRevision += 1;
        restoredState.aiStatus = {revision:'e'.repeat(32), status:'failed', error:'AI 처리 실패 · 기존 설정을 유지합니다.'};
        const restoredFailure = app(restoredState); await settle();
        restoredFailure.intervals.find(item=>item.delay===2500).callback(); await settle();
        assert.match(restoredFailure.get('shorts-ai-ending-status').textContent,/AI 처리 실패/,
            'reload reports real failure even when later edits marked the reference stale');
        assert.equal(restoredFailure.posts().filter(item=>item.options.body.get('action')==='applyAiDesign').length,0);
        assert.equal(restoredFailure.posts().filter(item=>item.options.body.get('action')==='requestAiDesign').length,0);
        assert.equal(restoredFailure.get('shorts-slides').children[0].cardText(),originalEnding);
    }
    for (const httpStatus of [401,403,409,500]) {
        const failureResponse = {ok:false,status:httpStatus,json:async()=>({error:'AI 요청 또는 적용 실패'})};
        const deniedRequest = app({...clone(endingState),aiRequestResponse:failureResponse}); await settle();
        await deniedRequest.get('shorts-ai-ending-open').click(); await settle();
        assert.equal(deniedRequest.get('shorts-slides').children[0].cardText(),originalEnding,'request error preserves ending');
        assert.equal(deniedRequest.get('shorts-ai-ending-open').getAttribute('aria-busy'),'false');
        const deniedApply = app({...clone(pendingState),aiApplyResponse:failureResponse}); await settle();
        completeDesign(deniedApply); deniedApply.intervals.find(item=>item.delay===2500).callback(); await settle();
        assert.equal(deniedApply.get('shorts-slides').children[0].cardText(),originalEnding,'apply error preserves ending');
        assert.match(deniedApply.get('shorts-ai-ending-status').textContent,/기존 설정/);
    }
    let resolveAiRequest;
    const delayedAi = app({...clone(endingState),aiRequestResponse:new Promise(resolve=>{resolveAiRequest=resolve;})}); await settle();
    const delayedClick = delayedAi.get('shorts-ai-ending-open').click(); await settle();
    delayedAi.form.elements.title.value='요청 중 편집 유지'; await delayedAi.form.elements.title.fire('input');
    resolveAiRequest({ok:true,status:202,json:async()=>({draft:clone(pendingState.draft)})});
    await delayedClick; await settle();
    completeDesign(delayedAi); delayedAi.intervals.find(item=>item.delay===2500).callback(); await settle();
    assert.equal(delayedAi.form.elements.title.value,'요청 중 편집 유지');
    assert.equal(delayedAi.posts().filter(item=>item.options.body.get('action')==='applyAiDesign').length,0,'late request response cannot overwrite pending local edits');
    const capped = app({...clone(endingState),draft:{...clone(endingState.draft),aiDesignUsed:5,analysisUsed:5}}); await settle();
    assert.equal(capped.get('shorts-ai-ending-open').disabled,true);
    assert.equal(capped.get('shorts-start-analysis').disabled,true);
    assert.match(capped.get('shorts-ai-design-count').textContent,/5\/5/);
    assert.match(capped.get('shorts-analysis-count').textContent,/5\/5/);
    const bodyLayout = vm.runInNewContext(code.slice(code.indexOf('    function bodyTextUnits('),
        code.indexOf('    function fitSequenceBody(')) + '\n({bodyTitleLayout, bodyTextUnits});');
    const shortBodyTitle = bodyLayout.bodyTitleLayout('낮은 곳으로');
    assert.equal(shortBodyTitle.text,'낮은 곳으로','body title prefers one line');
    assert.ok(shortBodyTitle.size < 180 && shortBodyTitle.size >= 24);
    assert.equal(bodyLayout.bodyTitleLayout('첫째 줄\n둘째 줄').text,'첫째 줄\n둘째 줄','explicit title newline remains deliberate');
    const explicitBodyTitle = '[너는복이될지라]\n5.영적 알츠하이머';
    for (const title of [explicitBodyTitle,explicitBodyTitle.replace('\n','\r\n'),explicitBodyTitle.normalize('NFD')]) {
        assert.equal(bodyLayout.bodyTitleLayout(title).text,explicitBodyTitle,'LF/CRLF/NFD titles remain two lines');
        assert.equal(bodyLayout.bodyTitleLayout(title,null,80).size,80,'saved manual size is retained when it fits');
    }
    assert.equal(bodyLayout.bodyTitleLayout('말씀').size,180);
    for (const text of ['가'.repeat(100), 'A long English title with words and punctuation.'.repeat(2),
        '첫째 줄\n둘째 줄\n셋째 줄', '낮은 곳으로']) {
        const layout = bodyLayout.bodyTitleLayout(text);
        const lines = layout.text.split('\n');
        assert.ok(lines.length * layout.size * 1.3 <= 480,'title fits upper safe band height');
        assert.ok(lines.every(line => bodyLayout.bodyTextUnits(line) * layout.size * 0.55 <= 920), 'title fits width');
        assert.equal(layout.text.replace(/\s/g,''),text.normalize('NFC').replace(/\s/g,''),'NFC title text preserved');
    }
    assert.ok(bodyLayout.bodyTitleLayout('가'.repeat(100)).size < shortBodyTitle.size);
    const wideGlyphTitle = bodyLayout.bodyTitleLayout('W'.repeat(40), (text, size) => text.length * size);
    assert.ok(wideGlyphTitle.text.split('\n').every(line => line.length * wideGlyphTitle.size <= 920),
        'loaded font metrics also protect wide Latin glyphs, not only conservative Korean estimates');
    for (const value of [null,undefined,42,'']) assert.equal(bodyLayout.bodyTitleLayout(value).text,'');
    const captionFunctionSource = fs.readFileSync('web/shorts-admin.js','utf8');
    const captionFunction = vm.runInNewContext(captionFunctionSource.slice(captionFunctionSource.indexOf('    function captionPages('),
        captionFunctionSource.indexOf('    function captionEditor(')) + '\ncaptionPages;');
    const measure = text=>Array.from(text).length*10;
    for (const sourceText of ['짧은 문장입니다. 다음 문장입니다! 마지막입니다?',
        '한 문장이 아주 길어도 단어와 글자 경계를 따라 끝까지 표시해야 합니다.'.repeat(15),
        '가'.repeat(2000), '첫째\n둘째\n셋째\n넷째', '🙂'.repeat(100), 'CRLF\r\n다음 줄', '', '...!!!']) {
        for (const width of [30,180,320]) {
            const cue = {start:3,end:12,text:sourceText};
            const pages = captionFunction(cue,width,measure);
            assert.equal(pages.map(page=>page.text).join('').replace(/\s/g,''),sourceText.replace(/\s/g,''),'pagination preserves every source character');
            assert.equal(cue.text,sourceText,'source cue not mutated');
            assert.equal(JSON.stringify(pages),JSON.stringify(captionFunction(cue,width,measure)),'page timing deterministic');
            pages.forEach((page,index)=>{
                assert.ok(page.text.split('\n').length<=3);
                assert.ok(page.start>=3 && page.end<=12 && page.end>page.start);
                if (index) assert.equal(page.start,pages[index-1].end,'no timing gaps');
                page.text.split('\n').forEach(line=>assert.ok(measure(line)<=width,'measured wrapping fits line width'));
            });
            if (pages.length) { assert.equal(pages[0].start,3); assert.equal(pages.at(-1).end,12); }
        }
    }
    const sentencePages = captionFunction({start:0,end:8,text:'첫 문장입니다. 다음 문장입니다.'},1000,measure);
    assert.equal(sentencePages.length,2,'sentence boundary prioritized even when both fit');
    for (const cue of [null,{}, {start:0,end:0,text:'bad'}, {start:2,end:1,text:'bad'}, {start:0,end:2,text:null}]) {
        assert.equal(captionFunction(cue,180,measure).length,0,'missing/invalid display cue safe');
    }
    const observedPages = vm.runInNewContext(code.slice(code.indexOf('    function observedCaptionPages('),
        code.indexOf('    function captionPages(')) + '\nobservedCaptionPages;');
    const observedSource = [{start:0,end:120,text:'첫 말씀 다음 말씀',sourceCue:7}];
    const observedCandidate = {durationSeconds:120,captions:clone(observedSource),timedCaptionsSource:clone(observedSource),
        timedCaptions:[{start:0.2,end:1.8,text:'첫 말씀'},{start:119,end:120,text:'다음 말씀'}]};
    const strippedSource = observedSource.map(({start,end,text})=>({start,end,text}));
    assert.equal(observedPages(observedCandidate,strippedSource)[1].start,119,'editor metadata does not disable valid speech timing');
    assert.equal(observedPages(observedCandidate,strippedSource)[1].end,120,'full 120-second source timing retained');
    assert.equal(observedPages(observedCandidate,[{...strippedSource[0],text:strippedSource[0].text.normalize('NFD')}]).length,2,
        'canonical Unicode comparison keeps speech timing without rewriting editor text');
    for (const timedCaptions of [null,[],[null],[{start:0,end:1,text:'첫 말씀'}],
        [{start:0,end:120,text:'첫 말씀 다른 말씀'}],[{start:-1,end:120,text:'첫 말씀 다음 말씀'}],
        [{start:0,end:121,text:'첫 말씀 다음 말씀'}],[{start:0,end:NaN,text:'첫 말씀 다음 말씀'}],
        [{start:2,end:1,text:'첫 말씀 다음 말씀'}],[{start:0,end:120,text:'첫\n말씀\n다음\n말씀'}],
        [{start:0,end:120,text:'   '}],[...observedCandidate.timedCaptions].reverse()]) {
        assert.equal(observedPages({...observedCandidate,timedCaptions},strippedSource),null,'invalid or incomplete observations rejected');
    }
    for (const candidate of [null,{}, {...observedCandidate,timedCaptionsSource:null}, {...observedCandidate,durationSeconds:NaN}]) {
        assert.equal(observedPages(candidate,strippedSource),null,'missing or invalid timing is a safe source fallback');
    }
    for (const changed of [{...strippedSource[0],text:'수동 교정한 말씀'}, {...strippedSource[0],start:1}]) {
        assert.equal(observedPages(observedCandidate,[changed]),null,'manual text or timing edits invalidate observations');
    }
    const captionState = clone(first.state);
    const observedState = clone(captionState);
    observedState.draft.storyboardOrder = ['body']; observedState.draft.introEnabled = false; observedState.draft.endingEnabled = false;
    observedState.draft.title = explicitBodyTitle.replace('\n','\r\n').normalize('NFD');
    Object.assign(observedState.items[0].candidates[1],clone(observedCandidate));
    observedState.draft.sourcePublishedDate = '2026-12-13';
    observedState.draft.introChurchName = '사용자 교회';
    const observedApp = app(observedState); await settle();
    const observedCard = observedApp.get('shorts-candidates').children[1];
    const observedVideo = observedCard.children[0].children[0], observedTitle = observedCard.children[0].children[1];
    const observedDisplay = observedCard.children[0].children[2];
    const observedDate = observedCard.children[0].children[3];
    assert.equal(observedDate.textContent,'2026.12.13');
    assert.equal(observedDate.hidden,false);
    const dateInput = observedApp.form.elements.sourcePublishedDate;
    dateInput.value = ''; await dateInput.fire('input');
    assert.equal(observedDate.hidden,true);
    assert.equal(observedCard.children[0].children[4].textContent,'사용자 교회','STEP02 church remains without date');
    dateInput.value = '2026-12-20'; await dateInput.fire('input');
    assert.equal(observedDate.textContent,'2026.12.20');
    assert.equal(observedTitle.textContent,explicitBodyTitle,'STEP02 preserves exact two title lines');
    for (const [time,text] of [[0,''],[0.5,'첫 말씀'],[2,''],[119.5,'다음 말씀'],[120,'']]) {
        observedVideo.currentTime=time; await observedVideo.fire('timeupdate');
        assert.equal(observedDisplay.textContent,text,'STEP02 uses complete observed speech pages, preserving actual gaps');
    }
    await observedCard.querySelectorAll('button').find(button=>button.textContent==='타임스탬프 자막 검수 · 수정').click();
    observedVideo.currentTime=119.5; await observedVideo.fire('timeupdate');
    assert.equal(observedDisplay.textContent,'다음 말씀','modal preserves late speech timestamp through metadata-free fields');
    assert.equal(observedTitle.textContent,explicitBodyTitle,'modal retains explicit title lines');
    await observedCard.querySelectorAll('button').find(button=>button.textContent==='취소').click();
    await observedApp.get('shorts-next-final').click();
    assert.equal(observedApp.get('shorts-sequence-date').textContent,'2026.12.20');
    assert.equal(observedApp.get('shorts-sequence-date').hidden,false);
    assert.equal(observedApp.get('shorts-sequence-church').textContent,'사용자 교회');
    assert.equal(observedApp.get('shorts-sequence-church').hidden,false);
    const observedSequence = observedApp.get('shorts-sequence-video');
    for (const [time,text] of [[0.5,'첫 말씀'],[2,''],[119.5,'다음 말씀'],[120,'']]) {
        observedSequence.currentTime=time; await observedSequence.fire('timeupdate');
        assert.equal(observedApp.get('shorts-sequence-captions').textContent,text,'STEP04 uses the same complete source clock');
        assert.equal(observedApp.get('shorts-sequence-title').textContent,explicitBodyTitle,'STEP04 matches STEP02 title lines');
    }
    assert.deepEqual(observedApp.state.items[0].candidates[1].captions,observedSource,'display leaves raw source timestamps and metadata intact');
    const incompleteState = clone(observedState);
    incompleteState.items[0].candidates[1].timedCaptions.pop();
    const incompleteApp = app(incompleteState); await settle();
    const incompleteCard = incompleteApp.get('shorts-candidates').children[1];
    const incompleteVideo = incompleteCard.children[0].children[0], incompleteDisplay = incompleteCard.children[0].children[2];
    incompleteVideo.currentTime=119.5; await incompleteVideo.fire('timeupdate');
    assert.match(incompleteDisplay.textContent,/다음 말씀/,'partial observed pages never silently drop the remaining source phrase');
    await incompleteApp.get('shorts-next-final').click();
    incompleteApp.get('shorts-sequence-video').currentTime=119.5;
    await incompleteApp.get('shorts-sequence-video').fire('timeupdate');
    assert.match(incompleteApp.get('shorts-sequence-captions').textContent,/다음 말씀/,'STEP04 also falls back to complete source text');
    const cancelCaptionApp = app(clone(captionState)); await settle();
    const cancelCaptionCard = cancelCaptionApp.get('shorts-candidates').children[1];
    const cancelCaptionVideo = cancelCaptionCard.children[0].children[0];
    const cancelOriginal = clone(cancelCaptionApp.state.items[0].candidates[1].captions);
    const otherOriginal = clone(cancelCaptionApp.state.items[0].candidates[0].captions);
    const modalLaunch = cancelCaptionCard.querySelectorAll('button').find(button=>button.textContent==='타임스탬프 자막 검수 · 수정');
    await modalLaunch.click();
    const discardText = cancelCaptionCard.querySelectorAll('textarea')[0];
    discardText.value='저장하지 않을 원문'; await discardText.fire('input');
    const discardTime = cancelCaptionCard.querySelectorAll('input')[2]; discardTime.value='1.5'; await discardTime.fire('input');
    await cancelCaptionCard.querySelectorAll('button').find(button=>button.textContent==='취소').click();
    assert.equal(cancelCaptionCard.querySelectorAll('dialog')[0].open,false);
    assert.equal(cancelCaptionCard.children[0].children[0],cancelCaptionVideo);
    assert.equal(cancelCaptionApp.get('shorts-finalize').disabled,false,'cancel releases dirty navigation gate');
    assert.deepEqual(cancelCaptionApp.state.items[0].candidates[1].captions,cancelOriginal,'cancel keeps original text and timestamps');
    assert.deepEqual(cancelCaptionApp.state.items[0].candidates[0].captions,otherOriginal,'candidate isolation');
    assert.equal(cancelCaptionApp.posts().filter(post=>post.options.body.get?.('action')==='saveCandidateCaptions').length,0);
    await modalLaunch.click();
    assert.equal(cancelCaptionCard.querySelectorAll('textarea')[0].value,cancelOriginal[0].text,'reopen discards canceled edit');
    await cancelCaptionCard.querySelectorAll('dialog')[0].fire('cancel');
    assert.equal(cancelCaptionCard.querySelectorAll('dialog')[0].open,false,'Escape cancels modal without native unguarded close');
    const longCueState = clone(captionState);
    const longCueText = '첫째 줄\n둘째 줄\n셋째 줄\n넷째 줄\n마지막 줄';
    longCueState.items[0].candidates[1].captions = [
        {start:0,end:3,text:longCueText}, {start:1,end:2,text:'겹친 자막도 원문 유지'}, {start:3,end:4,text:'다음 자막'}];
    const longCues = app(longCueState); await settle();
    const longCard = longCues.get('shorts-candidates').children[1];
    const longVideo = longCard.children[0].children[0], longDisplay = longCard.children[0].children[2];
    const shownPages = new Set();
    for (let tick=0;tick<160;tick++) {
        longVideo.currentTime = tick/40; await longVideo.fire('timeupdate');
        shownPages.add(longDisplay.textContent);
        assert.ok(longDisplay.textContent.split('\n').length<=3,'overlapping cues never exceed three display lines');
        if (tick<40 || tick>=80) assert.ok(!longDisplay.textContent.includes('겹친'),'overlap stays inside original cue range');
    }
    for (const phrase of [...longCueText.split('\n'),'겹친 자막도 원문 유지','다음 자막']) {
        assert.ok([...shownPages].some(text=>text.includes(phrase)),'display pages omit no original phrase: '+phrase);
    }
    assert.equal(longDisplay.tabIndex,0,'caption pages remain keyboard focusable');
    assert.equal(longDisplay.getAttribute('role'),'region');
    assert.equal(longCard.querySelectorAll('textarea')[0].value,longCueText,'display pagination never rewrites original text');
    await longCard.querySelectorAll('button').find(button=>button.textContent==='타임스탬프 자막 검수 · 수정').click();
    assert.equal(longCard.querySelectorAll('textarea').length,3,'opening editor keeps raw cue count, not synthetic page count');
    assert.equal(longCard.querySelectorAll('textarea')[0].value,longCueText,'opening editor preserves full long cue');
    assert.equal(Number(longCard.querySelectorAll('input')[3].value),3,'opening editor preserves original end timestamp');
    await longCard.querySelectorAll('button').find(button=>button.textContent==='자막 저장').click();
    assert.deepEqual(longCues.state.items[0].candidates[1].captions,longCueState.items[0].candidates[1].captions,
        'save without edits preserves every raw timestamp and text');
    assert.match(longDisplay.getAttribute('aria-label'),/페이지/);
    const captionCSS = panel.match(/\.shorts-review-caption \{([^}]+)\}/)[1];
    assert.match(captionCSS,/min-height:4\.5em/); assert.match(captionCSS,/line-height:1\.5/);
    assert.doesNotMatch(captionCSS,/overflow|line-clamp/,'display pages do not hide text behind scroll/clipping');
    assert.match(panel,/\.shorts-caption-layout \{[^}]*grid-template-columns:/,'desktop media and editor side by side');
    assert.match(panel,/\.shorts-caption-dialog \.shorts-caption-rows \{[^}]*max-height:none[^}]*flex:1 1 0[^}]*overflow-y:auto/, 'rows fill modal without old fixed cap');
    assert.match(panel,/\.shorts-caption-footer \.shorts-caption-save \{[^}]*margin-inline-start:auto/, 'save/cancel align right, add stays left');
    assert.match(code,/editor\.append\(heading, layout, footer, status\)/, 'footer outside independently scrolling columns');
    assert.match(panel,/@media\(max-width:700px\)[\s\S]*?\.shorts-caption-layout \{[^}]*grid-template-rows:auto minmax\(0,1fr\)/,'mobile modal stacks media and editor');
    assert.doesNotMatch(panel,/작업 대기 → 영상 파일 준비|AI가 실제로 선택하고 렌더링한 서로 다른 구간/,'requested redundant STEP02 descriptions removed');
    const canonicalState = clone(captionState);
    canonicalState.draft.storyboardOrder = ['body'];
    canonicalState.draft.introEnabled = false;
    canonicalState.draft.endingEnabled = false;
    canonicalState.items[0].candidates[1].captions = [
        {start:0,end:21.42,text:'낮은 곳에서 주님을 따르며 서로를 사랑합니다. '.repeat(8)},
        {start:21.54,end:40,text:'오래된 원본의 두 번째 자막입니다. '.repeat(8)}
    ];
    const canonical = app(canonicalState); await settle();
    canonical.form.elements.title.value = '낮은 곳으로';
    canonical.get('shorts-sequence-slide').clientWidth = 360;
    await canonical.get('shorts-next-final').click();
    assert.equal(canonical.get('shorts-sequence-church').textContent,'라이트하우스 순천 더교회');
    const canonicalVideo = canonical.get('shorts-sequence-video');
    canonicalVideo.currentTime = 10; await canonicalVideo.fire('timeupdate');
    const canonicalText = canonical.get('shorts-sequence-captions').textContent;
    assert.ok(canonicalText, 'long production-shaped cue produces a visible page');
    assert.ok(canonicalText.split('\n').length <= 3);
    assert.equal(canonical.get('shorts-sequence-title').style.fontSize,`${shortBodyTitle.size * (360 / 1080)}px`);
    assert.equal(canonical.get('shorts-sequence-captions').style.fontSize,'26px');
    canonical.get('shorts-sequence-slide').clientWidth = 270;
    canonical.get('shorts-sequence-captions').clientWidth = 243;
    canonical.windowEvents.get('resize')();
    await canonicalVideo.fire('timeupdate');
    assert.equal(canonical.get('shorts-sequence-title').style.fontSize,`${shortBodyTitle.size / 4}px`);
    assert.equal(canonical.get('shorts-sequence-captions').style.fontSize,'19.5px');
    assert.equal(canonical.get('shorts-sequence-captions').textContent,canonicalText,
        'responsive scale never changes canonical wrapping or the page clock');
    canonicalVideo.currentTime = 21.48; await canonicalVideo.fire('timeupdate');
    assert.equal(canonical.get('shorts-sequence-captions').textContent,'','real source gap is not filled by an offset');
    assert.deepEqual(canonical.state.items[0].candidates[1].captions,canonicalState.items[0].candidates[1].captions);
    assert.match(panel,/글자 수 기준 추정이며 실제 발화 정렬이 아닙니다/);
    const captionApp = app(clone(captionState)); await settle();
    const captionCard = captionApp.get('shorts-candidates').children[1];
    const captionVideo = captionCard.children[0].children[0], captionDisplay = captionCard.children[0].children[2];
    const captionLaunch = captionCard.querySelectorAll('button').find(button=>button.textContent==='타임스탬프 자막 검수 · 수정');
    assert.equal(captionLaunch.getAttribute('aria-haspopup'),'dialog');
    captionVideo.currentTime=1; captionVideo.playbackRate=1.6;
    await captionVideo.fire('ratechange'); await captionLaunch.click();
    const captionDialog = captionCard.querySelectorAll('dialog')[0];
    assert.equal(captionDialog.open,true); assert.equal(captionVideo.parent.className,'shorts-candidate-frame'); assert.equal(captionVideo.parent.parent.className,'shorts-caption-media');
    assert.equal(captionVideo.currentTime,1); assert.equal(captionVideo.playbackRate,1.6,'same actual media preserves review speed');
    assert.equal(captionCard.querySelectorAll('video').length,1,'modal moves rather than duplicates media');
    const captionSave = captionCard.querySelectorAll('button').find(button => button.textContent === '자막 저장');
    const captionFields = captionCard.querySelectorAll('textarea');
    for (const [time,text] of [[0,'첫 자막'],[1.9,'첫 자막'],[2,'다음 자막'],[4,'']]) {
        captionVideo.currentTime = time; await captionVideo.fire('timeupdate'); assert.equal(captionDisplay.textContent,text);
    }
    captionVideo.currentTime = 2.5; captionVideo.playbackRate = 1.8;
    await captionVideo.fire('seeking'); assert.equal(captionDisplay.textContent,'다음 자막','cue uses unsped currentTime');
    captionFields[1].value = '교정된 자막'; await captionFields[1].fire('input');
    assert.equal(captionDisplay.textContent,'교정된 자막');
    assert.equal(captionApp.get('shorts-finalize').disabled,true,'unsaved corrections block advancing');
    const cueStart = captionCard.querySelectorAll('input')[2];
    cueStart.value = ''; await cueStart.fire('input'); await captionSave.fire('click');
    assert.equal(captionApp.posts().filter(post => post.options.body.get?.('action') === 'saveCandidateCaptions').length,0,'missing time rejected');
    for (const invalid of ['-1','2','NaN','41']) {
        cueStart.value = invalid; await cueStart.fire('input'); await captionSave.fire('click');
        assert.equal(captionApp.posts().filter(post => post.options.body.get?.('action') === 'saveCandidateCaptions').length,0);
    }
    cueStart.value = '0'; await cueStart.fire('input');
    captionFields[0].value = ''; await captionFields[0].fire('input'); await captionSave.fire('click');
    assert.equal(captionApp.posts().filter(post => post.options.body.get?.('action') === 'saveCandidateCaptions').length,0,'empty text rejected');
    captionFields[0].value = '<script>literal text</script>'; await captionFields[0].fire('input'); await captionSave.fire('click');
    const savedCaptionPost = captionApp.posts().find(post => post.options.body.get?.('action') === 'saveCandidateCaptions');
    assert.equal(savedCaptionPost.options.body.get('captionsRevision'),'0');
    assert.equal(savedCaptionPost.options.body.get('candidateId'),'2');
    assert.equal(JSON.parse(savedCaptionPost.options.body.get('captions'))[1].text,'교정된 자막');
    assert.equal(captionApp.get('shorts-finalize').disabled,false);
    assert.equal(captionDialog.open,false,'successful modal save closes');
    assert.equal(captionCard.children[0].children[0],captionVideo,'original video returned after save');
    assert.equal(captionCard.children[0].children[2],captionDisplay,'caption pages returned with video');
    captionApp.intervals.find(item=>item.delay===2000).callback(); await settle();
    assert.equal(captionApp.state.draft.selection.captionsRevision,1);
    const captionsRestored = app(clone(captionApp.state)); await settle();
    assert.equal(captionsRestored.get('shorts-candidates').children[1].querySelectorAll('textarea')[1].value,'교정된 자막','saved captions restore');
    await captionsRestored.get('shorts-body-open').fire('click'); await captionsRestored.get('shorts-body-render').fire('click');
    const correctedPreview = captionsRestored.posts().find(post => post.options.body.get?.('action') === 'bodyPreview');
    assert.equal(correctedPreview.options.body.get('captionsRevision'),'1','render pins caption revision');
    for (const status of [401,403,409]) {
        const denied = app({...clone(captionState),captionResponse:{ok:false,status,json:async()=>({error:'caption conflict'})}}); await settle();
        const card = denied.get('shorts-candidates').children[1];
        await card.querySelectorAll('button').find(button=>button.textContent==='타임스탬프 자막 검수 · 수정').click();
        const text = card.querySelectorAll('textarea')[0]; text.value='pending'; await text.fire('input');
        await card.querySelectorAll('button').find(button=>button.textContent==='자막 저장').fire('click');
        assert.equal(denied.get('shorts-finalize').disabled,true,'save failure preserves dirty gating');
        assert.equal(text.value,'pending','save failure does not discard corrections');
        assert.equal(card.querySelectorAll('dialog')[0].open,true,'401/403/409 keeps modal edits for retry/cancel');
        const message = card.querySelectorAll('p').find(note=>note.className === 'shorts-caption-status').textContent;
        assert.ok(message && message !== '자막 저장 중…');
        if (status === 409) assert.match(message,/caption conflict/);
    }
    let finishCaptionSave;
    const pendingSave = app({...clone(captionState),captionResponse:new Promise(resolve=>{finishCaptionSave=resolve;})}); await settle();
    const pendingCard = pendingSave.get('shorts-candidates').children[1];
    await pendingCard.querySelectorAll('button').find(button=>button.textContent==='타임스탬프 자막 검수 · 수정').click();
    const pendingText = pendingCard.querySelectorAll('textarea')[0]; pendingText.value='pending save'; await pendingText.fire('input');
    const pendingButton = pendingCard.querySelectorAll('button').find(button=>button.textContent==='자막 저장');
    const pendingClick = pendingButton.fire('click'); await settle();
    assert.equal(pendingButton.disabled,true); assert.equal(pendingText.disabled,true,'freeze inputs while save is in flight');
    await pendingCard.querySelectorAll('dialog')[0].fire('cancel');
    assert.equal(pendingCard.querySelectorAll('dialog')[0].open,true,'pending save prevents Escape dismissal');
    await pendingButton.fire('click');
    assert.equal(pendingSave.posts().filter(post=>post.options.body.get?.('action')==='saveCandidateCaptions').length,1,'double save suppressed');
    assert.equal(pendingSave.get('shorts-finalize').disabled,true,'pending save blocks final navigation');
    finishCaptionSave({ok:true,status:200,json:async()=>({candidateId:'2',captions:[{start:0,end:2,text:'pending save'}],captionsRevision:1})});
    await pendingClick; assert.equal(pendingButton.disabled,false);
    const emptyCaptions = clone(captionState); emptyCaptions.items[0].candidates.forEach(candidate=>delete candidate.captions);
    const missingCues = app(emptyCaptions); await settle();
    const missingCard = missingCues.get('shorts-candidates').children[1];
    assert.equal(missingCard.querySelectorAll('textarea').length,0,'legacy metadata without cues is safe');
    await missingCard.querySelectorAll('button').find(button=>button.textContent==='자막 저장').fire('click');
    assert.deepEqual(missingCues.state.items[0].candidates[1].captions,[],'empty correction explicitly supported');
    const oldState = clone(first.state);
    oldState.draft.selection = {...oldState.draft.selection, candidateId:'2'};
    delete oldState.draft.selection.candidateIds;
    const old = app(oldState); await settle();
    assert.equal(old.get('shorts-candidates').children[1].querySelectorAll('[aria-pressed]')[0].getAttribute('aria-pressed'), 'true');
    const restored = app(clone(first.state)); await settle();
    assert.equal(restored.get('shorts-intro-enabled').checked, true, 'saved intro survives refresh');
    restored.get('shorts-intro-enabled').checked = false;
    await restored.get('shorts-intro-enabled').fire('change');
    restored.intervals.find(item=>item.delay===2000).callback(); await settle();
    assert.equal(restored.state.draft.introEnabled, false, 'disabled intro autosaved');
    assert.equal(restored.get('shorts-intro-preview-panel').hidden, false);
    assert.equal(restored.get('shorts-candidates').children[1].attributes['aria-pressed'],undefined);
    assert.equal(restored.get('shorts-candidates').children[1].querySelectorAll('select')[0].value,'1.8', 'chosen review speed survives reload');
    assert.equal(restored.get('shorts-candidates').children[1].querySelectorAll('video')[0].playbackRate,1.8);
    assert.equal(restored.get('shorts-candidates').children[1].querySelectorAll('select').length,1);
    assert.equal(restored.form.elements.source.files.length,0);
    await restored.get('shorts-finalize').fire('click');
    assert.equal(restored.get('shorts-step-2').hidden, false);
    await restored.form.fire('submit');
    assert.equal(restored.posts().some(item=>item.options.body.get?.('action')==='finalizeDirect'), false, 'unrendered settings block final');
    await restored.get('shorts-body-open').fire('click');
    assert.ok(!restored.get('shorts-body-editor').open, 'body card never opens options');
    assert.equal(restored.get('shorts-step-3').hidden, false, 'body button returns to STEP02');
    await restored.get('shorts-finalize').click();
    await restored.get('shorts-body-reselect').click();
    assert.equal(restored.get('shorts-step-3').hidden, false, 'body card also returns to STEP02');
    await restored.get('shorts-finalize').click();
    await restored.get('shorts-next-final').click(); await settle();
    assert.equal(restored.get('shorts-step-4').hidden, false);
    assert.equal(restored.posts().some(item=>item.options.body.get?.('action')==='bodyPreview'), false, 'STEP04 never renders body automatically');
    assert.equal(restored.get('shorts-submit').disabled,false, 'explicit final submission is available without body render');
    const sequenceBefore = restored.posts().length;
    const sequenceAudio = restored.get('shorts-sequence-music');
    assert.match(sequenceAudio.src, /\/DKEngine\/shorts-music.php\?id=/, 'final preview uses authenticated selected music');
    sequenceAudio.duration = 12;
    await sequenceAudio.fire('loadedmetadata');
    const sequenceOrder = restored.state.draft.storyboardOrder.filter(token => token === 'body'
        || token === 'intro' && restored.state.draft.introEnabled !== false
        || token.startsWith('ending-') && restored.state.draft.endingEnabled !== false);
    const slideSeconds = (draft, token) => token === 'intro'
        ? draft.introDurationSeconds ?? ((draft.introTransition ?? draft.transitionEffect) === 'none' ? 2 : 2.8)
        : draft.endingDurations?.[Number(token.slice(7))] ?? draft.endingDurationSeconds ?? 5;
    await restored.get('shorts-sequence-play').click();
    for (const [index, token] of sequenceOrder.entries()) {
        assert.equal(sequenceAudio.volume, restored.state.draft.selection.musicVolume ?? 0.25,
            `uniform selected volume on ${token}`);
        assert.match(restored.get('shorts-sequence-status').textContent, new RegExp(`^${index+1}/`), 'active storyboard order');
        if (token === 'body') {
            const video = restored.get('shorts-sequence-video');
            assert.equal(video.hidden, false); assert.equal(video.playbackRate, restored.state.draft.selection.speed);
            assert.match(video.src, /action=preview&/);
            await restored.get('shorts-sequence-play').click(); assert.equal(video.paused, true);
            await restored.get('shorts-sequence-play').click(); assert.equal(video.paused, false);
            await video.fire('ended');
        } else {
            restored.advance(slideSeconds(restored.state.draft, token) * 1000 - 1); restored.intervals.find(item=>item.delay===100).callback();
            assert.match(restored.get('shorts-sequence-status').textContent, new RegExp(`^${index+1}/`), 'slide stays for its saved duration');
            restored.advance(1); restored.intervals.find(item=>item.delay===100).callback();
        }
    }
    assert.match(restored.get('shorts-sequence-status').textContent, /완료/);
    assert.equal(restored.posts().length, sequenceBefore, 'sequence controls perform zero server mutations');
    await restored.get('shorts-sequence-restart').click();
    assert.match(restored.get('shorts-sequence-status').textContent, /^1\//);
    assert.equal(sequenceAudio.paused, false, 'user play starts selected music');
    await restored.get('shorts-sequence-play').click();
    assert.equal(sequenceAudio.paused, true, 'pause stops music');
    const seek = restored.get('shorts-sequence-seek');
    const bodyIndex = sequenceOrder.indexOf('body');
    const beforeBody = sequenceOrder.slice(0, bodyIndex).reduce((sum, token) => sum + slideSeconds(restored.state.draft, token), 0);
    seek.value = String(beforeBody + 2);
    await seek.fire('input');
    assert.equal(restored.get('shorts-sequence-video').currentTime, 2 * restored.state.draft.selection.speed);
    assert.equal(restored.get('shorts-sequence-title').hidden, false);
    assert.equal(restored.get('shorts-sequence-title').textContent, bodyLayout.bodyTitleLayout(restored.form.elements.title.value).text);
    assert.equal(sequenceAudio.paused, true, 'seeking while paused does not autoplay');
    assert.ok(Math.abs(sequenceAudio.currentTime - ((Number(restored.state.draft.selection.musicStartSeconds) || 0) + beforeBody + 2) % 12) < 0.001);
    await restored.get('shorts-sequence-play').click();
    restored.advance(600); restored.intervals.find(item=>item.delay===100).callback();
    assert.equal(sequenceAudio.volume, restored.state.draft.selection.musicVolume ?? 0.25,
        'body music uses the same selected volume, without speech ducking');
    await restored.get('shorts-sequence-video').fire('waiting');
    assert.equal(sequenceAudio.paused, true, 'buffering pauses music');
    await restored.get('shorts-sequence-video').fire('playing');
    assert.equal(sequenceAudio.paused, false, 'music resumes with body');
    seek.value = seek.max; await seek.fire('input');
    assert.equal(sequenceAudio.paused, true, 'seeking to end stops music');
    seek.value = 'NaN'; await seek.fire('input');
    assert.equal(sequenceAudio.paused, true, 'invalid seek does not start playback');
    await restored.get('shorts-sequence-restart').click();
    seek.value = '0.5'; await seek.fire('input');
    assert.equal(restored.get('shorts-sequence-title').hidden, sequenceOrder[0] !== 'body');
    await restored.get('shorts-go-2').click();
    assert.equal(sequenceAudio.paused, true, 'leaving final preview stops music');
    assert.equal(restored.get('shorts-sequence-video').paused, true, 'navigation stops sequence');
    await restored.get('shorts-next-final').click();

    assert.ok(!restored.get('shorts-navigation-help').textContent.includes('본편 카드를 열어'));
    restored.get('shorts-body-silence').checked = true;
    restored.get('shorts-body-background').value = 'forest';
    assert.match(restored.get('shorts-body-music-summary').textContent, /Calm fixture/);
    for (const value of ['1','1.3','1.8','1.2']) {
        restored.get('shorts-body-speed').value = value; await restored.get('shorts-body-speed').fire('change');
        restored.intervals.find(item=>item.delay===2000).callback(); await settle();
        assert.equal(restored.state.draft.selection.speed,Number(value));
    }
    for (const value of ['','1.9','1.25','no']) {
        restored.get('shorts-body-speed').value = value; await restored.get('shorts-body-speed').fire('change');
        assert.match(restored.get('shorts-body-status').textContent,/1~1.8/);
    }
    restored.get('shorts-body-speed').value = '1.2';
    await restored.get('shorts-body-render').fire('click');
    assert.equal(restored.get('shorts-body-preview').hidden, true, 'pending never shows old video');
    restored.state.preview.status = 'completed';
    restored.intervals.find(item=>item.delay===3000).callback(); await settle();
    assert.equal(restored.get('shorts-body-preview').hidden, false);
    assert.match(restored.get('shorts-body-preview').src, /action=bodyPreview&/);
    assert.equal(restored.get('shorts-body-preview').playbackRate, 1);
    restored.get('shorts-body-silence').checked = false;
    await restored.get('shorts-body-silence').fire('change');
    assert.equal(restored.get('shorts-body-preview').hidden, true, 'changed settings invalidate rendered preview');
    await restored.get('shorts-body-render').fire('click');
    restored.state.preview.status = 'failed'; restored.state.preview.error = 'render failed';
    restored.intervals.find(item=>item.delay===3000).callback(); await settle();
    assert.equal(restored.get('shorts-body-status').textContent, 'render failed');
    await restored.get('shorts-body-render').fire('click');
    restored.state.preview.status = 'completed';
    restored.intervals.find(item=>item.delay===3000).callback(); await settle();
    assert.equal(restored.get('shorts-next-final').disabled, false);
    await restored.get('shorts-next-final').fire('click');
    assert.equal(restored.get('shorts-step-4').hidden, false);
    restored.get('shorts-auto-upload').checked = true;
    await restored.get('shorts-auto-upload').fire('change');
    await restored.form.fire('submit');
    assert.equal(restored.state.draft.autoUploadYoutube,true);
    const finalize = restored.posts().find(item=>item.options.body.get?.('action')==='finalizeDirect');
    assert.equal(finalize.options.body.get('candidateId'),'2');
    assert.equal(finalize.options.body.get('candidateIds'),null);
    assert.equal(finalize.options.body.get('removeSilence'),'false');
    assert.equal(finalize.options.body.get('bodyPreviewRevision'),null, 'direct render never fabricates a preview revision');
    assert.equal(finalize.options.body.get('speed'),'1.2');
    assert.equal(finalize.options.body.get('backgroundId'),'forest');
    assert.equal(finalize.options.body.get('musicId'),'inc-usuan1100626');
    assert.equal(finalize.options.body.get('musicVolume'), String(restored.state.draft.selection.musicVolume),
        'final direct request carries the selected volume');
    assert.equal(restored.get('shorts-step-4').hidden,false);
    restored.state.items[0].status='rendering'; restored.state.items[0].progress=37;
    restored.state.items[0].results=[{candidateId:'1',id:'child-complete'}];
    restored.intervals.find(item=>item.delay===5000).callback(); await settle();
    assert.equal(restored.get('shorts-progress').value,37,'only real worker progress');
    assert.equal(restored.get('shorts-completed-panel').hidden,true,'partial child result does not redirect');
    for (const index of [1, 2, 3, 4]) {
        await restored.get(`shorts-go-${index}`).fire('click');
        assert.equal(restored.get(`shorts-step-${index}`).hidden, false);
    }
    restored.state.items[0].status='completed';
    restored.intervals.find(item=>item.delay===5000).callback(); await settle();
    assert.equal(restored.get('shorts-progress').value,100);
    assert.equal(restored.get('shorts-completed-panel').hidden,true, 'remain on full composed preview');
    assert.equal(restored.get('shorts-final-preview').hidden,false);
    assert.match(restored.get('shorts-final-preview').src,/action=finalPreview&/);
    await restored.get('shorts-create-tab').fire('click');
    restored.intervals.find(item=>item.delay===5000).callback(); await settle();
    assert.equal(restored.get('shorts-create-panel').hidden,false,'completion redirects only once');
    const uploadRestored = app({draft:{...clone(first.state.draft),autoUploadYoutube:true}}); await settle();
    assert.equal(uploadRestored.get('shorts-auto-upload').checked,true);
    assert.match(uploadRestored.get('shorts-upload-capability').textContent,/연결 필요/);
    const endingOffDraft = {...clone(first.state.draft),endingEnabled:false};
    const endings = app({draft:endingOffDraft}); await settle();
    assert.equal(endings.get('shorts-ending-enabled').checked,false);
    assert.match(endings.get('shorts-ending-state').textContent,/미사용/);
    assert.match(endings.get('shorts-slides').children[0].className,/shorts-intro-inactive/);
    const retainedText = endings.get('shorts-slides').children[0].querySelectorAll('textarea')[0].value;
    endings.get('shorts-ending-enabled').checked = true;
    await endings.get('shorts-ending-enabled').fire('change');
    assert.equal(endings.get('shorts-slides').children[0].querySelectorAll('textarea')[0].value,retainedText);
    assert.doesNotMatch(endings.get('shorts-slides').children[0].className,/shorts-intro-inactive/);
    endings.get('shorts-ending-enabled').checked = false;
    await endings.get('shorts-ending-enabled').fire('change');
    endings.intervals.find(item=>item.delay===2000).callback(); await settle();
    assert.equal(endings.state.draft.endingEnabled,false,'ending toggle persisted');
    assert.deepEqual(endings.state.draft.storyboardOrder,endingOffDraft.storyboardOrder,'ending toggle preserves order');
    const legacyEndings = app({draft:{...endingOffDraft,endingEnabled:undefined}}); await settle();
    assert.equal(legacyEndings.get('shorts-ending-enabled').checked,true,'legacy endings default enabled');
    const completedQueue = {id:'a'.repeat(32),title:'done',status:'completed',canManage:true};
    const lifecycleDraft = {...clone(first.state.draft),id:completedQueue.id,step:4};
    assert.doesNotMatch(panel, /제작 대기열|shorts-queue-list/, 'bottom queue removed entirely');
    const finalJob = {...completedQueue,status:'rendering',finalProducing:true,progress:37.5};
    const producingOptions = {items:[finalJob,
        {...finalJob,id:'b'.repeat(32),status:'analyzing',finalProducing:false},
        {...finalJob,id:'c'.repeat(32),status:'awaiting_selection',finalProducing:false}],reviewItems:[]};
    const producing = app(producingOptions); await settle();
    assert.equal(producing.get('shorts-list').children.length,1,'only actual final production shown');
    assert.equal(producing.get('shorts-list').querySelectorAll('progress')[0].value,37.5);
    await producing.get('shorts-completed-tab').click();
    const completedPoll = producing.intervals.filter(item=>item.delay===5000).at(-1);
    producing.state.items[0].progress = null;
    completedPoll.callback(); await settle();
    assert.equal(producing.get('shorts-list').querySelectorAll('progress')[0].value,'','missing measurement stays indeterminate');
    for (const badProgress of [-1,101,'52',null]) {
        producing.state.items[0].progress = badProgress;
        completedPoll.callback(); await settle();
        assert.equal(producing.get('shorts-list').querySelectorAll('progress')[0].value,'','invalid percentage never fabricated');
    }
    producingOptions.reviewItems = [{...reviewItem,sourceJobId:finalJob.id}];
    completedPoll.callback(); await settle();
    assert.equal(producing.get('shorts-list').children.length,1,'completion race deduplicates still-rendering job');
    const retainedVideo = producing.get('shorts-list').querySelectorAll('video')[0];
    completedPoll.callback(); await settle();
    assert.equal(producing.get('shorts-list').querySelectorAll('video')[0],retainedVideo,'poll preserves video playback element');
    const noCancel = app({items:[finalJob],confirm:false}); await settle();
    await noCancel.get('shorts-list').querySelectorAll('button')[0].click();
    assert.equal(noCancel.posts().length,0,'destructive cancellation requires confirmation');
    const cancel = app({items:[finalJob]}); await settle();
    await cancel.get('shorts-list').querySelectorAll('button')[0].click();
    assert.equal(cancel.posts().at(-1).options.body.get('action'),'cancelProduction');
    assert.equal(cancel.posts().at(-1).options.headers['X-CSRF-Token'],'token');
    assert.equal(cancel.get('shorts-list').children.length,0,'canceled production disappears after persisted API success');
    const deniedCancel = app({items:[finalJob],cancelResponse:{ok:false,status:403,json:async()=>({error:'forbidden'})}}); await settle();
    await deniedCancel.get('shorts-list').querySelectorAll('button')[0].click();
    assert.equal(deniedCancel.get('shorts-list').children.length,1,'failed cancellation never optimistically hides');
    assert.ok(deniedCancel.get('shorts-list').querySelectorAll('p').some(item=>item.textContent==='forbidden'));
    const foreignProduction = app({items:[{...finalJob,canManage:false}]}); await settle();
    assert.equal(foreignProduction.get('shorts-list').querySelectorAll('button')[0].disabled,true);
    assert.ok(fs.readFileSync('web/shorts-panel.html','utf8').includes('>영상 다운로드</button>') && panel.includes('>AI 분석</button>'));
    assert.ok(!panel.includes('영상 파일 준비 → 서버에 원본 저장'),'long explanatory copy removed, live progress still tested below');
    for (const stage of ['preparing_source', 'downloading_source']) {
        for (const progress of [null, 0, 62.5, 100]) {
            const activeOnly = app({draft:{...lifecycleDraft,step:3},items:[],
                currentJob:{...completedQueue,status:'analyzing',stage,progress}});
            await settle();
            assert.equal(activeOnly.get('shorts-step-3').hidden,false,'restore active analysis from currentJob');
            assert.ok(activeOnly.get('shorts-analysis-status').textContent.includes(analysisStages[stage]));
            assert.equal(activeOnly.get('shorts-analysis-progress').value,progress ?? undefined);
            const refreshed = app(clone(activeOnly.state)); await settle();
            assert.equal(refreshed.get('shorts-analysis-status').textContent,activeOnly.get('shorts-analysis-status').textContent);
            assert.equal(refreshed.get('shorts-analysis-progress').value,progress ?? undefined,'refresh preserves only real progress');
            await activeOnly.get('shorts-start-analysis').click();
            assert.equal(activeOnly.posts().filter(item => item.options.body.get?.('action') === 'analyze').length,0);
            activeOnly.state.currentJob = {...activeOnly.state.currentJob,status:'failed',error:undefined};
            activeOnly.intervals.find(item=>item.delay===5000).callback(); await settle();
            const status = activeOnly.get('shorts-analysis-status').textContent;
            const failedStage = `실패 단계: ${analysisStages[stage].replace(/ 중$/, '')}`;
            assert.ok(status.includes(failedStage));
            assert.ok(status.includes('서버에서 작업을 완료하지 못했습니다.'));
            assert.ok(!status.includes('%'),'failure clears stale measured progress');
            assert.equal(activeOnly.get('shorts-analysis-progress').hidden,true);
            assert.equal(activeOnly.get('shorts-analysis-progress').value,undefined);
            assert.equal(activeOnly.get('shorts-analysis-status').getAttribute('aria-busy'),'false');
            const actions = activeOnly.get('shorts-analysis-actions');
            assert.ok(actions.querySelectorAll('p')[0].textContent.startsWith(failedStage));
            assert.equal(actions.querySelectorAll('button').length,1,'only existing retry action');
            await actions.querySelectorAll('button')[0].click();
            assert.equal(activeOnly.posts().filter(item => item.options.body.get?.('action') === 'analyze').length,1);
            assert.equal(activeOnly.get('shorts-analysis-progress').hidden,false);
            assert.equal(activeOnly.get('shorts-analysis-progress').value,undefined,'retry never inherits failed progress');
            assert.equal(activeOnly.get('shorts-analysis-status').textContent,'작업 대기 · 작업 대기');
            assert.equal(activeOnly.get('shorts-analysis-actions').children.length,0);
        }
    }
    const failedQueue = {...completedQueue,status:'failed',error:'<script>untrusted error</script>'};
    const retryQueue = app({draft:{...lifecycleDraft,step:3},items:[failedQueue]}); await settle();
    assert.equal(retryQueue.get('shorts-analysis-progress').hidden,true,'failure stops the activity indicator');
    assert.equal(retryQueue.get('shorts-analysis-status').getAttribute('aria-busy'),'false');
    assert.ok(retryQueue.get('shorts-analysis-status').textContent.includes(failedQueue.error),'failure rendered as text');
    assert.equal(retryQueue.get('shorts-analysis-actions').querySelectorAll('button').length,1,'existing retry available in analysis screen');
    const hiddenFailure = app({draft:{...lifecycleDraft,step:3},items:[],currentJob:failedQueue}); await settle();
    assert.equal(hiddenFailure.get('shorts-analysis-progress').hidden,true);
    await hiddenFailure.get('shorts-analysis-actions').querySelectorAll('button')[0].click();
    assert.equal(hiddenFailure.posts().filter(item => item.options.body.get('action') === 'analyze').length,1,'failed analysis retries cached source through explicit analysis endpoint');
    assert.equal(hiddenFailure.get('shorts-analysis-progress').hidden,false,'retry resumes real queued activity');
    assert.equal(retryQueue.get('shorts-list').children.length,0,'failed analysis is not final production');
    const unavailable = app({aiConfigured:false}); await settle(); unavailable.images[0].onload();
    await unavailable.get('shorts-start-analysis').fire('click');
    assert.equal(unavailable.posts().filter(item=>item.options.body.get('action')==='analyze').length,0,'AI unavailable keeps paid action disabled');
    const stageProjects = app({draft:{},editorOpen:false,projects:[
        {projectId:'a'.repeat(32),title:'디자인 작업',status:'awaiting_selection',step:3},
        {projectId:'b'.repeat(32),title:'완료 작업',status:'completed',step:4},
        {projectId:'c'.repeat(32),title:'이전 초안',status:'draft',step:99}
    ]}); await settle();
    const stageCards = stageProjects.get('shorts-project-list').children;
    assert.ok(stageCards[0].querySelectorAll('p')[0].textContent.includes('STEP 03 · 인트로·엔딩'));
    assert.ok(stageCards[1].querySelectorAll('p')[0].textContent.includes('STEP 04 · 최종 제작'));
    assert.equal(stageCards[1].querySelectorAll('button')[0].textContent, '수정 후 다시 제작');
    assert.ok(stageCards[2].querySelectorAll('p')[0].textContent.includes('STEP 01'));
    const projects = app({draft:{},editorOpen:false,projects:[]}); await settle();
    assert.equal(projects.get('shorts-projects').hidden,false,'create tab initially shows unfinished project list');
    assert.equal(projects.get('shorts-editor').hidden,true,'four-step wizard starts hidden on landing');
    assert.equal(projects.posts().length,0,'landing never starts paid work or creates unsolicited projects');
    await projects.get('shorts-project-new').click();
    const firstProjectId = projects.state.draft.projectId;
    assert.equal(projects.get('shorts-editor').hidden,false);
    projects.form.elements.title.value = '첫 번째 분석 전 프로젝트'; await projects.form.elements.title.fire('input');
    await projects.get('shorts-project-back').click();
    assert.equal(projects.get('shorts-projects').hidden,false);
    assert.equal(projects.state.projectDrafts[firstProjectId].title,'첫 번째 분석 전 프로젝트','back saves before showing list');
    assert.ok(projects.posts().filter(item=>item.options.body.values?.action==='saveDraft').every(item=>item.options.body.values.projectId===firstProjectId),'autosave explicitly associates project');
    await projects.get('shorts-project-new').click();
    const secondProjectId = projects.state.draft.projectId;
    assert.notEqual(firstProjectId,secondProjectId);
    projects.form.elements.title.value = '두 번째 프로젝트'; await projects.form.elements.title.fire('input');
    await projects.get('shorts-project-back').click();
    assert.equal(projects.state.projectDrafts[firstProjectId].title,'첫 번째 분석 전 프로젝트','second project preserves first');
    const openFirst = projects.get('shorts-project-list').children.find(card=>card.querySelectorAll('h5')[0].textContent==='첫 번째 분석 전 프로젝트').querySelectorAll('button')[0];
    await openFirst.click();
    assert.equal(projects.form.elements.title.value,'첫 번째 분석 전 프로젝트','resume opens correct saved wizard');
    const projectReload = app(clone(projects.state)); await settle();
    assert.equal(projectReload.get('shorts-editor').hidden,false,'reload retains selected editor');
    assert.equal(projectReload.form.elements.title.value,'첫 번째 분석 전 프로젝트');
    await projects.get('shorts-project-back').click();
    projects.state.deletePending = true;
    const deleteFirst = projects.get('shorts-project-list').children.find(card=>card.querySelectorAll('h5')[0].textContent==='첫 번째 분석 전 프로젝트').querySelectorAll('button').find(button=>button.textContent==='삭제');
    await deleteFirst.click();
    assert.ok(projects.get('shorts-project-list').querySelectorAll('p').some(element=>element.textContent.includes('서버에서 원본·전사·미리보기 정리 중')),'asynchronous cleanup stays visible');
    assert.ok(projects.get('shorts-project-status').textContent.includes('정리가 끝날 때까지'));
    const cancelDelete = app({...clone(projects.state),confirm:false}); await settle();
    await cancelDelete.get('shorts-project-list').querySelectorAll('button').find(button=>button.textContent==='삭제').click();
    assert.equal(cancelDelete.posts().filter(item=>item.options.body.get?.('action')==='deleteProject').length,0,'delete requires confirmation');
    assert.equal(projects.posts().filter(item=>['analyze','finalize'].includes(item.options.body.get?.('action'))).length,0,'new/open/save/list/delete never automatically analyze or render');
    const automated = app({adminAutomation:true,draft:{},editorOpen:false,
        reeditDraft:{id:'a'.repeat(32),cloneFromAutomation:true,title:'자동 말씀',step:3,
            selection:{candidateIds:['2'],speed:1.4,backgroundId:'sky',musicId:'none'}},
        items:[{id:'a'.repeat(32),status:'awaiting_selection',candidates:clone(candidates)}]});
    await settle();
    const autoId = 'a070feed'+'1'.repeat(24);
    await automated.browser.openShortsAutomationEdit(autoId); await settle();
    assert.equal(automated.posts()[0].options.body.get('sourceId'),autoId);
    assert.equal(automated.posts()[0].options.body.get('action'),'reeditAutomation');
    assert.match(automated.get('shorts-edit-state').textContent,/장면 2 선택/);
    assert.equal(automated.get('shorts-edit-buttons').children.length,5);
    assert.equal(automated.get('shorts-edit-buttons').children[0].disabled,false);
    assert.equal(automated.get('shorts-auto-upload').checked,false);
    const shortcuts = automated.get('shorts-edit-buttons').children;
    await shortcuts[0].click(); assert.equal(automated.get('shorts-candidates').scrolled,true);
    await shortcuts[2].click(); assert.equal(automated.get('shorts-step-2').hidden,false);
    await shortcuts[4].click(); assert.equal(automated.get('shorts-step-4').hidden,false);
    await shortcuts[3].click(); assert.equal(automated.get('shorts-music-dialog').open,true);
    automated.get('shorts-music-dialog').close();
    await shortcuts[1].click();
    assert.equal(automated.get('shorts-candidates').children[1].querySelector('.shorts-caption-dialog').open,true);
    const cloneUI = app({draft:{},editorOpen:false,projects:[],reviewItems:[{id:'completed-one',title:'원본 완성본',completedAt:'2025-01-01T00:00:00Z'}],reeditDraft:{title:'복사된 디자인',endingTexts:['이전 엔딩'],step:3,selection:{candidateIds:['2'],speed:1.4}}}); await settle();
    await cloneUI.get('shorts-list').querySelectorAll('button').find(button=>button.textContent==='수정 후 다시 제작').click();
    assert.equal(cloneUI.form.elements.title.value,'복사된 디자인');
    assert.equal(cloneUI.get('shorts-editor').hidden,false);
    assert.equal(cloneUI.state.reviewItems.length,1,'reedit never removes original review');
    assert.equal(cloneUI.get('shorts-auto-upload').checked,false);
    assert.equal(cloneUI.posts().filter(item=>['analyze','finalize'].includes(item.options.body.get?.('action'))).length,0,'review clone submits only reedit contract');
    let releaseProjectSave;
    const delayedSave = app({draft:{},editorOpen:false,projects:[],postGate:body=>body.action==='saveDraft' ? new Promise(resolve=>{releaseProjectSave=resolve;}) : undefined}); await settle();
    await delayedSave.get('shorts-project-new').click();
    delayedSave.form.elements.title.value='저장 중 프로젝트'; await delayedSave.form.elements.title.fire('input');
    const leavePending = delayedSave.get('shorts-project-back').click(); await settle();
    assert.equal(delayedSave.get('shorts-editor').hidden,false,'cannot leave editor until its own save finishes');
    assert.equal(delayedSave.posts().filter(item=>item.options.body.get?.('action')==='closeProject').length,0);
    releaseProjectSave(); await leavePending;
    assert.equal(delayedSave.get('shorts-editor').hidden,true);
    assert.match(panel, /STEP 03<\/span>인트로·엔딩·배경음악/);
    assert.ok(panel.indexOf('id="shorts-music-summary"') > panel.indexOf('id="shorts-all-backgrounds"'));
    assert.doesNotMatch(panel, /id="shorts-body-music"/);
    const musicFixture = {
        draft:{id:'a'.repeat(32), title:'음악 테스트', step:2, sourceType:'upload', sourceUploaded:true,
            introEnabled:true, endingEnabled:true, introDurationSeconds:4, endingDurationSeconds:3,
            endingTexts:['마침',''], endingDurations:[3,10], transitionEffect:'fade',
            storyboardOrder:['intro','body','ending-0','ending-1'],
            selection:{candidateIds:['1'],speed:1.6,backgroundId:'sky',musicId:'none',removeSilence:true}},
        items:[{id:'a'.repeat(32),status:'awaiting_selection',candidates:clone(candidates)}],
        music:[{id:'none',label:'음악 없음'}, {id:'cc0-test',label:'검증 음악',license:'CC0-1.0',durationSeconds:30},
            {id:'cc0-unknown',label:'길이 확인 전',license:'CC0-1.0'}]
    };
    const savedExcluded = clone(musicFixture);
    savedExcluded.draft.selection.musicId = 'cc0-test';
    savedExcluded.savedMusic = savedExcluded.music.find(track => track.id === 'cc0-test');
    savedExcluded.music = savedExcluded.music.filter(track => track.id !== 'cc0-test');
    const historicMusicUI = app(savedExcluded); await settle();
    await historicMusicUI.get('shorts-music-summary').click();
    assert.equal(historicMusicUI.get('shorts-music-audio').src, '/DKEngine/shorts-music.php?id=cc0-test',
        'excluded saved track keeps authenticated playback metadata');
    assert.equal(historicMusicUI.get('shorts-music-audio').hidden, false);
    assert.ok(!historicMusicUI.get('shorts-music-list').querySelectorAll('button[data-music-id]')
        .some(button => button.dataset.musicId === 'cc0-test'), 'excluded saved track is not a future choice');
    await historicMusicUI.get('shorts-music-refresh').click();
    assert.equal(historicMusicUI.get('shorts-music-audio').hidden, false,
        'eligible-list refresh does not disable historic playback');
    await historicMusicUI.get('shorts-music-cancel').click();
    assert.equal(historicMusicUI.state.draft.selection.musicId, 'cc0-test');
    const musicUI = app(clone(musicFixture)); await settle();
    const openMusic = async () => musicUI.get('shorts-music-summary').click();
    const chooseTrack = async id => musicUI.get('shorts-music-list').querySelectorAll('button[data-music-id]').find(button=>button.dataset.musicId===id).click();
    const startMusic = async value => {
        musicUI.get('shorts-music-start').value = value; await musicUI.get('shorts-music-start').fire('input');
    };
    const audio = musicUI.get('shorts-music-audio');
    await openMusic();
    assert.equal(musicUI.get('shorts-music-dialog').open,true);
    assert.equal(audio.hidden,true,'none never loads music');
    assert.equal(musicUI.get('shorts-music-volume').value,'25','missing volume defaults to 25 percent');
    assert.match(musicUI.get('shorts-music-duration').textContent,/0:31\.2/,'blank endings omitted, speed and 0.4s outgoing overlaps applied');
    assert.match(musicUI.get('shorts-music-duration').textContent,/처리 전 추정/);
    await chooseTrack('cc0-test');
    assert.equal(audio.src,'/DKEngine/shorts-music.php?id=cc0-test','authenticated same-origin allowlist endpoint only');
    assert.equal(audio.paused,true,'opening/changing music never starts playback');
    const playingVideo = new Element('video');
    playingVideo.paused = false;
    musicUI.get('shorts').append(playingVideo);
    await audio.fire('play');
    assert.equal(playingVideo.paused,true,'music playback pauses competing video audio');
    await startMusic('5.125');
    assert.equal(audio.currentTime,5.125,'numeric start seeks without playback');
    assert.equal(musicUI.get('shorts-music-warning').hidden,false,'insufficient chosen tail explains renderer looping');
    for (const invalid of ['', '-1', '86401', 'Infinity', 'wat', '30']) {
        await startMusic(invalid);
        assert.equal(musicUI.get('shorts-music-apply').disabled,true,`invalid offset ${invalid}`);
        assert.equal(musicUI.get('shorts-music-start').value,invalid,'no automatic clipping or fallback');
    }
    await startMusic('8.25');
    const volumeInput = musicUI.get('shorts-music-volume');
    const volumeRange = musicUI.get('shorts-music-volume-range');
    for (const invalid of ['', '-1', '101', 'NaN', 'Infinity']) {
        volumeInput.value = invalid; await volumeInput.fire('input');
        assert.equal(musicUI.get('shorts-music-apply').disabled,true,`invalid volume ${invalid}`);
    }
    volumeRange.value='60'; await volumeRange.fire('input');
    assert.equal(volumeInput.value,'60'); assert.equal(audio.volume,0.6);
    audio.paused = false;
    await musicUI.get('shorts-music-cancel').click();
    assert.equal(audio.paused,true,'cancel stops audio');
    assert.equal(musicUI.state.draft.selection.musicId,'none','cancel is transactional');
    await openMusic();
    assert.equal(volumeInput.value,'25','cancel discards volume edit');
    await chooseTrack('cc0-test'); await startMusic('4.5');
    musicUI.get('shorts-music-range').value='6.5'; await musicUI.get('shorts-music-range').fire('input');
    assert.equal(audio.currentTime,6.5,'range seeks music');
    audio.currentTime=7.125; await musicUI.get('shorts-music-use-position').click();
    assert.equal(musicUI.get('shorts-music-start').value,'7.125','native controls seeking can become exact selected start');
    audio.paused = false; await chooseTrack('cc0-unknown');
    assert.equal(audio.paused,true,'changing track stops old audio');
    assert.equal(musicUI.get('shorts-music-start').value,'0','new track resets offset explicitly');
    assert.match(musicUI.get('shorts-music-window').textContent,/곡 길이 확인 전/);
    await startMusic('10'); audio.duration=9; await audio.fire('loadedmetadata');
    assert.equal(musicUI.get('shorts-music-apply').disabled,true,'browser verified shorter duration rejects saved start');
    assert.equal(musicUI.get('shorts-music-start').value,'10','metadata does not clip invalid start');
    await chooseTrack('cc0-test'); await startMusic('5');
    volumeInput.value='62.5'; await volumeInput.fire('input');
    assert.equal(volumeRange.value,'62.5'); assert.equal(audio.volume,0.625);
    await musicUI.get('shorts-music-apply').click();
    musicUI.intervals.find(item=>item.delay===2000).callback(); await settle();
    assert.equal(musicUI.state.draft.selection.musicStartSeconds,5,'exact start persisted with selection');
    assert.equal(musicUI.state.draft.selection.musicVolume,0.625,'exact volume persisted with selection');
    assert.equal(musicUI.state.draft.selection.musicId,'cc0-test');
    assert.match(musicUI.get('shorts-body-music-summary').textContent,/검증 음악/,'old body dropdown replaced by synchronized summary');
    const musicReload = app(clone(musicUI.state)); await settle();
    await musicReload.get('shorts-music-summary').click();
    assert.equal(musicReload.get('shorts-music-start').value,'5','start survives refresh');
    assert.equal(musicReload.get('shorts-music-volume').value,'62.5','volume survives refresh');
    assert.equal(musicReload.get('shorts-music-audio').volume,0.625);
    let musicEscapePrevented = false;
    await musicReload.get('shorts-music-dialog').fire('cancel', {preventDefault() { musicEscapePrevented = true; }});
    assert.equal(musicEscapePrevented,true); assert.equal(musicReload.get('shorts-music-audio').paused,true);
    await musicUI.get('shorts-body-open').click(); await musicUI.get('shorts-body-render').click();
    assert.equal(musicUI.state.preview.request.musicStartSeconds,5,'immutable body request includes offset without adding music to candidate URLs');
    assert.equal(musicUI.state.preview.request.musicVolume,0.625,'immutable body request includes volume');
    musicUI.state.preview.status='completed'; musicUI.state.preview.bodyDurationSeconds=10;
    musicUI.intervals.find(item=>item.delay===3000).callback(); await settle();
    await musicUI.get('shorts-body-close').click(); await openMusic();
    assert.match(musicUI.get('shorts-music-duration').textContent,/0:16\.2/);
    assert.match(musicUI.get('shorts-music-duration').textContent,/처리 후 실측/);
    assert.equal(musicUI.get('shorts-music-warning').hidden,true,'measured trimmed body replaces pre-trim estimate');
    await musicUI.get('shorts-music-cancel').click();
    musicUI.state.preview.request.musicVolume=0.25;
    await musicUI.get('shorts-body-open').click();
    musicUI.intervals.find(item=>item.delay===3000).callback(); await settle();
    assert.equal(musicUI.get('shorts-body-preview').hidden,true,'volume-only mismatch hides stale body');
    musicUI.state.preview.request.musicStartSeconds=6;
    await musicUI.get('shorts-body-open').click();
    musicUI.intervals.find(item=>item.delay===3000).callback(); await settle();
    assert.equal(musicUI.get('shorts-submit').disabled,false,'direct final does not depend on stale body preview');
    await openMusic(); await chooseTrack('none'); await musicUI.get('shorts-music-apply').click();
    musicUI.intervals.find(item=>item.delay===2000).callback(); await settle();
    assert.equal(musicUI.state.draft.selection.musicId,'none');
    assert.equal(musicUI.state.draft.selection.musicStartSeconds,0);
    for (const volume of [0, 0.625, 1]) {
        const volumeFixture = clone(musicFixture);
        volumeFixture.draft.selection.musicId = 'cc0-test';
        const volumeUI = app(volumeFixture); await settle();
        await volumeUI.get('shorts-music-summary').click();
        volumeUI.get('shorts-music-volume').value = String(volume * 100);
        await volumeUI.get('shorts-music-volume').fire('input');
        await volumeUI.get('shorts-music-apply').click();
        volumeUI.intervals.find(item=>item.delay===2000).callback(); await settle();
        assert.equal(volumeUI.state.draft.selection.musicVolume,volume,'manual volume applied including zero/full');
        await volumeUI.get('shorts-candidates').children[1].querySelectorAll('[aria-pressed]')[0].click();
        volumeUI.intervals.find(item=>item.delay===2000).callback(); await settle();
        assert.equal(volumeUI.state.draft.selection.musicVolume,volume,'candidate change retains manual volume');
        const volumeReload = app(clone(volumeUI.state)); await settle();
        await volumeReload.get('shorts-music-summary').click();
        assert.equal(volumeReload.get('shorts-music-volume').value,String(volume * 100),'reload retains manual volume');
        await volumeReload.get('shorts-music-cancel').click();
        volumeReload.form.elements.title.value = '위쪽 제목 첫째 줄\n둘째 줄';
        await volumeReload.form.elements.title.fire('input');
        assert.equal(volumeReload.get('shorts-project-title').textContent,
            '위쪽 제목 첫째 줄\n둘째 줄', 'edited title immediately updates project header');
        await volumeReload.get('shorts-next-final').click();
        await volumeReload.get('shorts-sequence-restart').click();
        const uniformAudio = volumeReload.get('shorts-sequence-music');
        for (const [index, token] of ['intro','body','ending-0'].entries()) {
            assert.match(volumeReload.get('shorts-sequence-status').textContent,new RegExp(`^${index+1}/`));
            assert.equal(uniformAudio.volume,volume,`${token} uses uniform volume ${volume}`);
            assert.equal(volumeReload.get('shorts-sequence-title').hidden,token !== 'body');
            if (token === 'body') {
                assert.equal(volumeReload.get('shorts-sequence-title').textContent,
                    bodyLayout.bodyTitleLayout('위쪽 제목 첫째 줄\n둘째 줄').text,
                    'body title preserves explicit breaks and adds fitted wrapping in centered block');
                volumeReload.advance(600); volumeReload.intervals.find(item=>item.delay===100).callback();
                assert.equal(uniformAudio.volume,volume,'speech does not duck music');
                await volumeReload.get('shorts-sequence-video').fire('ended');
            } else {
                volumeReload.advance(slideSeconds(volumeReload.state.draft, token) * 1000); volumeReload.intervals.find(item=>item.delay===100).callback();
            }
        }
        await volumeReload.form.fire('submit');
        assert.equal(volumeReload.posts().find(item=>item.options.body.get?.('action')==='finalizeDirect')
            .options.body.get('musicVolume'),String(volume),'final request retains manual volume');
    }
    const calibratedFixture = (speech = -20, music = -29, manual = 0.25) => {
        const fixture = clone(musicFixture);
        fixture.items[0].candidates[0].speechLoudnessDb = speech;
        fixture.items[0].candidates[1].speechLoudnessDb = -30;
        fixture.music[1].loudnessDb = music;
        fixture.music[2].loudnessDb = -17;
        Object.assign(fixture.draft.selection,{musicId:'cc0-test',musicVolume:manual});
        return fixture;
    };
    const audioHarness = (rejectResume = false) => {
        const graphs = new Map(); const contexts = [];
        class AudioContext {
            constructor() { this.state = 'suspended'; this.destination = {}; contexts.push(this); }
            resume() {
                if (rejectResume) return Promise.reject(new Error('browser blocked audio'));
                this.state = 'running'; return Promise.resolve();
            }
            suspend() { this.state = 'suspended'; return Promise.resolve(); }
            createGain() {
                const events = [];
                return {gain:{value:1,events,
                    cancelScheduledValues(time) { events.push(['cancel',time]); },
                    setValueAtTime(value,time) { this.value=value; events.push(['set',value,time]); },
                    linearRampToValueAtTime(value,time) { events.push(['ramp',value,time]); }},connect() {}};
            }
            createMediaElementSource(element) {
                assert.ok(!graphs.has(element),'media source is constructed only once per audio element');
                return {connect(gain) { graphs.set(element,gain); }};
            }
        }
        return {AudioContext,graphs,contexts};
    };
    const amplification = audioHarness();
    const calibrated = app({...calibratedFixture(),AudioContext:amplification.AudioContext}); await settle();
    const calibratedAudio = calibrated.get('shorts-music-audio');
    assert.equal(amplification.contexts.length,0,'loading app never creates an audio context');
    await calibrated.get('shorts-music-summary').click(); await settle();
    const gain = () => amplification.graphs.get(calibratedAudio).gain.value;
    assert.ok(Math.abs(gain() - 10 ** (6 / 20)) < 1e-12,'quiet track amplified relative to selected speech');
    assert.equal(calibratedAudio.volume,1,'WebAudio handles gain beyond native volume limit');
    assert.equal(calibratedAudio.paused,true,'unlocking audio context does not autoplay');
    assert.match(calibrated.get('shorts-music-level-status').textContent,/선택한 말소리 기준 자동 보정.*기본 25% = −3dB/);
    assert.match(panel,/말소리보다 3dB 낮은 강한 음악 기준/);
    assert.match(panel,/음악이 말소리를 가릴 수 있습니다/);
    const quietAmplification = audioHarness();
    const quietTrack = app({...calibratedFixture(-20,-42),AudioContext:quietAmplification.AudioContext});
    await settle(); await quietTrack.get('shorts-music-summary').click(); await settle();
    assert.equal(quietAmplification.graphs.get(quietTrack.get('shorts-music-audio')).gain.value,4,
        'quiet track reaches cap at default manual volume under stronger -3dB target');
    assert.equal(quietTrack.get('shorts-music-volume').value,'25','automatic cap never replaces manual volume');
    await quietTrack.get('shorts-music-cancel').click();
    await calibrated.get('shorts-music-list').querySelectorAll('button[data-music-id]').find(button=>button.dataset.musicId==='cc0-unknown').click();
    assert.ok(Math.abs(gain() - 10 ** (-6 / 20)) < 1e-12,'louder music uses a lower gain with the same manual value');
    calibrated.get('shorts-music-volume').value='0'; await calibrated.get('shorts-music-volume').fire('input');
    assert.equal(gain(),0,'manual zero remains exact mute after normalization');
    await calibrated.get('shorts-music-cancel').click();
    assert.equal(calibratedAudio.paused,true);
    await calibrated.get('shorts-music-summary').click(); await settle();
    assert.equal(calibrated.get('shorts-music-volume').value,'25','cancel discards manual adjustment');
    assert.match(calibratedAudio.src,/id=cc0-test$/,'cancel discards track choice');
    calibrated.get('shorts-music-volume').value='100'; await calibrated.get('shorts-music-volume').fire('input');
    assert.equal(gain(),4,'maximum manual adjustment caps normalized gain at four');
    assert.match(calibrated.get('shorts-music-level-status').textContent,/최대 4배 제한/);
    await calibrated.get('shorts-music-cancel').click();
    assert.equal(amplification.contexts.length,1,'reopen and edits reuse one audio context');
    assert.equal(amplification.graphs.size,1,'track changes reuse media element source');
    calibrated.get('shorts-sequence-video').volume = 1; // Native media default in this DOM double.
    await calibrated.get('shorts-next-final').click();
    await calibrated.get('shorts-sequence-restart').click(); await settle();
    const sequenceGain = amplification.graphs.get(calibrated.get('shorts-sequence-music'));
    assert.ok(sequenceGain,'sequence also uses WebAudio when amplification is needed');
    for (const [index, token] of ['intro','body','ending-0'].entries()) {
        assert.match(calibrated.get('shorts-sequence-status').textContent,new RegExp(`^${index+1}/`));
        assert.ok(Math.abs(sequenceGain.gain.value - 10 ** (6 / 20)) < 1e-12,`${token} uses same speech-relative gain`);
        if (token === 'body') {
            assert.equal(calibrated.get('shorts-sequence-video').volume,1,'speech is not normalized or attenuated');
            await calibrated.get('shorts-sequence-video').fire('ended');
        } else {
            calibrated.advance(slideSeconds(calibrated.state.draft, token) * 1000); calibrated.intervals.find(item=>item.delay===100).callback();
        }
    }
    await calibrated.get('shorts-candidates').children[1].querySelectorAll('[aria-pressed]')[0].click();
    await calibrated.get('shorts-music-summary').click();
    assert.ok(Math.abs(gain() - 10 ** (-4 / 20)) < 1e-12,'new selected candidate supplies the speech reference');
    assert.ok(calibrated.get('shorts-candidates').children.every(card=>card.querySelectorAll('video')[0].volume===1),
        'STEP02 speech preview volume is unchanged');
    for (const [speech, music, expected, message] of [
        [-20,-20,10 ** (-3 / 20),'automatic -3dB baseline works without WebAudio'],
        [-20,-42,0.25,'unsupported amplification falls back to manual gain'],
        [null,-42,0.25,'missing speech'], [-20,null,0.25,'missing track'],
        ['-20',-42,0.25,'numeric string is invalid'], [false,-42,0.25,'boolean is invalid'],
        [-Infinity,-42,0.25,'silent speech'], [-20,-Infinity,0.25,'silent music'],
        [NaN,-42,0.25,'NaN is invalid'], [-20,Infinity,0.25,'infinity is invalid']
    ]) {
        const fallback = app(calibratedFixture(speech,music)); await settle();
        await fallback.get('shorts-music-summary').click();
        assert.ok(Math.abs(fallback.get('shorts-music-audio').volume - expected) < 1e-12,message);
        if (expected === 0.25) assert.match(fallback.get('shorts-music-level-status').textContent,/사용 불가|측정 정보 없음/);
    }
    const legacyFixture = calibratedFixture();
    delete legacyFixture.items[0].candidates[0].speechLoudnessDb;
    delete legacyFixture.music[1].loudnessDb;
    const legacyMusic = app(legacyFixture); await settle(); await legacyMusic.get('shorts-music-summary').click();
    assert.equal(legacyMusic.get('shorts-music-audio').volume,0.25,'absent fields retain legacy manual gain');
    assert.match(legacyMusic.get('shorts-music-level-status').textContent,/측정 정보 없음/);
    calibrated.windowEvents.get('pagehide')();
    assert.equal(calibratedAudio.paused,true,'pagehide stops modal audio');
    assert.equal(calibrated.get('shorts-sequence-music').paused,true,'pagehide stops sequence music');
    assert.equal(amplification.contexts[0].state,'suspended','pagehide releases active audio processing');
    await calibrated.get('shorts-music-summary').click(); await settle();
    assert.equal(amplification.contexts[0].state,'running','explicit reopen resumes existing context');
    assert.equal(amplification.graphs.size,3,'return from pagehide reuses music and speech source graphs');
    const rejected = audioHarness(true);
    const blocked = app({...calibratedFixture(),AudioContext:rejected.AudioContext}); await settle();
    await blocked.get('shorts-music-summary').click(); await settle();
    assert.equal(blocked.get('shorts-music-audio').volume,0.25,'resume rejection leaves native manual audio available');
    assert.equal(rejected.graphs.size,0,'blocked context does not steal audio into a silent graph');
    assert.match(blocked.get('shorts-music-level-status').textContent,/브라우저 증폭 사용 불가/);
    console.log('PASS: speech-relative LUFS gain, differing tracks/candidates, missing/invalid/silent fallback, exact mute/cap4, transactional cancel, no autoplay, WebAudio source/context reuse and blocked/unsupported fallback; uniform intro/body/endings and unchanged speech (DOM/audio doubles, not browser proof)');
    assert.match(panel,/for="shorts-music-volume"/,'number input has a label');
    assert.match(panel,/id="shorts-music-volume-range"[^>]+aria-label=/,'slider has an accessible name');
    console.log('PASS: STEP03 music volume default/0/full/fraction, slider/number invalid bounds, transactional apply/cancel, draft/candidate/reload/AI preservation, immutable body/final volume, uniform intro/body/endings with no speech ducking; exact offsets, measured timing, stale music revision (DOM doubles, not browser proof)');
    console.log('PASS: final-production-only cards, measured/indeterminate progress, open-tab polling, completion deduplication/playback preservation, confirmed CSRF cancellation/error retention; multiline intro card/modal/save; STEP02 previous/next and bordered explicit-analysis panel (DOM doubles, not browser proof)');
    console.log('PASS: project landing/new/save/back/resume/reload/isolation/explicit association/no automatic paid work/confirmed asynchronous deletion/reedit copy/save-before-switch; automatic AI design pending/apply/refresh/conflict retention, common-settings cancel');
    console.log('PASS: selected review speed transfer/reload/native ratechange/preview invalidation/final request; caption modal save/cancel/Escape, original-media transfer/speed, candidate isolation, source-preserving timed three-line pages/sentence boundaries/overlap handling; AI design pending/duplicate/refresh/no-reapply/edit/candidate/caption/project isolation/error/styles/order/5-attempt UI; latest30 title/date/link and escaping');
    console.log('PASS: transition-aware duration defaults, saved/custom preservation, nullable ending inheritance, invalid timing, cancel restoration; latest autofill, saved/user-edit preservation, delayed restore/reset, missing/invalid/failure fallback; 103 backgrounds, crop/stale/error handling, ordered slides, server-source refresh, three authenticated previews, selection refresh, audible review 1.2x/1..1.8 limits, currentTime caption sync/edit/validation/restore/pending-save race/401/403/409 gating, preserved final background/music, real progress, missing AI (DOM doubles, not browser proof)');
})().catch(error=>{console.error(error);process.exitCode=1;});
