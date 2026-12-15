// Native DOM doubles only. Parent integration owns real-browser appearance verification.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const code = fs.readFileSync('web/shorts-automation.js', 'utf8');
const tick = async () => { for (let i = 0; i < 8; i++) await new Promise(resolve => setImmediate(resolve)); };
class Element {
    constructor() { this.children = []; this.listeners = {}; this.attributes = {}; this.dataset = {}; this.hidden = false; this.value = ''; }
    addEventListener(name, callback) { this.listeners[name] = callback; }
    async fire(name, data = {}) { await this.listeners[name]?.({preventDefault() {}, ...data}); await tick(); }
    replaceChildren(...nodes) { this.children = nodes; }
    append(...nodes) { this.children.push(...nodes); }
    setAttribute(name, value) { this.attributes[name] = value; }
    focus() { this.focused = true; }
    reportValidity() { return true; }
}
const defaults = () => ({version:1,enabled:false,pollIntervalMinutes:10,daysOfWeek:[0,1,2,3,4,5,6],settings:{
    speed:1,musicId:'none',musicStartSeconds:0,musicVolume:0.25,backgroundId:'sky',introEnabled:true,endingEnabled:true,removeSilence:false}});
function app(role = true) {
    const elements = new Map();
    const get = id => { if (!elements.has(id)) elements.set(id, new Element()); return elements.get(id); };
    const form = get('shorts-automation-form');
    form.elements = Object.fromEntries(['enabled','days','pollIntervalMinutes',...Object.keys(defaults().settings)].map(name=>[name,new Element()]));
    const requests = []; const intervals = [];
    const state = {config:defaults(),configValid:true,history:[],backgrounds:['sky','forest'],music:[{id:'none',label:'None'}],
        state:{status:'not_ready',fresh:false,updatedAt:null,lastPollAt:null,readiness:{ready:false,oauth:false,telegram:false,pipeline:false,discovery:false,storage:false}}};
    const runtime = {window:{adminAutomation:role,adminCsrf:'csrf-fixture',setInterval:callback=>intervals.push(callback)},
        document:{getElementById:get,createElement:()=>new Element()},URLSearchParams,
        fetch:async (url,options) => { requests.push({url,options}); return {ok:!state.error,status:state.error || 200,json:async()=>JSON.parse(JSON.stringify(state))}; }};
    vm.runInNewContext(code,runtime);
    return {get,form,requests,state,intervals,window:runtime.window};
}
(async () => {
    const denied = app(false); await tick(); assert.equal(denied.requests.length,0,'other roles never load automation');
    const ui = app(); await tick();
    assert.equal(ui.form.elements.enabled.disabled,true,'missing readiness cannot enable');
    assert.equal(ui.form.elements.speed.value,1);
    assert.match(ui.get('shorts-automation-worker').textContent,/준비 필요/);
    assert.match(ui.get('shorts-automation-history').children[0].textContent,/없습니다/);
    Object.keys(ui.state.state.readiness).forEach(key=>ui.state.state.readiness[key]=true);
    ui.state.state.fresh=true; ui.state.state.status='idle';
    ui.form.elements.speed.value='1.4';
    await ui.get('shorts-automation-refresh').fire('click');
    assert.equal(ui.form.elements.speed.value,'1.4','status refresh preserves edited options');
    assert.equal(ui.form.elements.enabled.disabled,false);
    ui.form.elements.enabled.checked=true; ui.form.elements.days.value='sunday';
    await ui.form.fire('submit');
    const post=ui.requests.at(-1); const payload=JSON.parse(post.options.body.get('config'));
    assert.equal(post.options.method,'POST'); assert.equal(post.options.headers['X-CSRF-Token'],'csrf-fixture');
    assert.equal(payload.enabled,true); assert.equal(payload.settings.speed,1.4); assert.deepEqual(payload.daysOfWeek,[0]);
    ui.state.history=Array.from({length:55},(_,i)=>({title:'<script>unsafe</script> '+i,completedAt:'2026-01-01T00:00:00Z',
        sourceVideoId:'abcdefghijk',youtubeVideoId:'12345678901',reviewUrl:'javascript:alert(1)'}));
    await ui.get('shorts-automation-refresh').fire('click');
    const cards=ui.get('shorts-automation-history').children;
    assert.equal(cards.length,50,'UI defense caps history');
    assert.equal(cards[0].children[0].textContent,'<script>unsafe</script> 0','title uses text only');
    assert.ok(cards[0].children.slice(2).every(link=>link.href.startsWith('https://') && link.rel==='noopener noreferrer'));
    assert.equal(cards[0].children[4].href,'https://studio.youtube.com/video/12345678901/edit');
    const refresh = () => ui.get('shorts-automation-refresh').fire('click');
    const copy = () => ui.get('shorts-automation-delivery').textContent;
    const badges = () => ui.get('shorts-automation-readiness').children.map(node=>node.textContent).join(' ');
    assert.match(copy(),/YouTube 비공개 업로드/);
    assert.match(badges(),/OAuth/);
    ui.state.state.delivery='telegram';
    ui.state.state.readiness.oauth=false;
    const reviewUrl='/DKEngine/shorts-review.php?action=video&id=auto-'+'a'.repeat(24)+'-analysis';
    const delivered={...ui.state.history[0],delivery:'telegram',youtubeVideoId:null,youtubeUrl:null,reviewUrl};
    ui.state.history=[delivered,ui.state.history[1],{...delivered,youtubeVideoId:'12345678901',reviewUrl:'https://bad.invalid'+reviewUrl}];
    await refresh();
    assert.match(copy(),/자동 감지.*진행.*완성된 영상.*Telegram.*직접/);
    assert.match(copy(),/승인.*YouTube.*않습니다/);
    assert.doesNotMatch(badges(),/OAuth/);
    assert.equal(ui.get('shorts-automation-readiness').children.length,4);
    assert.equal(ui.form.elements.enabled.disabled,false);
    const [telegram,legacy,unsafe]=ui.get('shorts-automation-history').children;
    assert.match(telegram.children[1].textContent,/Telegram 전송 완료/);
    assert.deepEqual(telegram.children.slice(2).map(link=>link.href),['https://www.youtube.com/watch?v=abcdefghijk',reviewUrl]);
    assert.match(legacy.children[4].href,/studio.youtube.com/);
    assert.equal(unsafe.children.length,3,'no off-origin review or upload links for Telegram');
    const sourceId='a070feed'+'b'.repeat(24);
    ui.state.history=[{...delivered,reviewUrl:'/DKEngine/shorts-review.php?action=video&id='+sourceId}];
    await refresh();
    const [edit,feedback]=ui.get('shorts-automation-history').children[0].children.at(-1).children;
    assert.equal(edit.textContent,'수정 후 다시 제작');
    ui.window.openShortsAutomationEdit=async id=>{ assert.equal(id,sourceId); throw new Error('편집 자료가 없습니다.'); };
    await edit.fire('click'); assert.equal(feedback.textContent,'편집 자료가 없습니다.'); assert.equal(edit.disabled,false);
    await ui.form.fire('submit');
    assert.deepEqual(JSON.parse(ui.requests.at(-1).options.body.get('config')),defaults(),'delivery is not a setting');
    ui.state.state.readiness.ready=false;
    ui.state.state.readiness.storage=false;
    await refresh();
    assert.equal(ui.form.elements.enabled.disabled,true);
    assert.doesNotMatch(ui.get('shorts-automation-enable-hint').textContent,/OAuth/);
    ui.state.state.delivery='unknown';
    await refresh();
    assert.match(badges(),/OAuth/);
    assert.match(copy(),/YouTube 비공개 업로드/);
    ui.state.configValid=false; ui.state.storedEnabled=true;
    await ui.get('shorts-automation-refresh').fire('click');
    assert.match(ui.get('shorts-automation-worker').textContent,/저장된 설정: 켜짐/,'invalid options do not imply automation is off');
    ui.state.storedEnabled=null; await ui.get('shorts-automation-refresh').fire('click');
    assert.match(ui.get('shorts-automation-worker').textContent,/저장된 설정: 확인 필요/);
    ui.state.error=403; await ui.get('shorts-automation-refresh').fire('click');
    assert.match(ui.get('shorts-automation-message').textContent,/권한/);
    ui.state.error=401; await ui.get('shorts-automation-refresh').fire('click');
    assert.match(ui.get('shorts-automation-message').textContent,/만료/);
    // Exercise the actual generic subtab code for 4-tab keyboard navigation and role-safe restore.
    const main=fs.readFileSync('web/shorts-admin.js','utf8');
    const tabsCode=main.slice(0,main.indexOf('    const list ='))+'})();';
    for (const automation of [true,false]) {
        const elements=new Map(); const saved=new Map([['church-shorts-subtab','automation']]);
        const get=id=>{if(!elements.has(id)) elements.set(id,new Element());return elements.get(id);};
        const window={adminAutomation:automation,addEventListener(){},localStorage:{getItem:key=>saved.get(key),setItem:(key,value)=>saved.set(key,value)}};
        vm.runInNewContext(tabsCode,{window,document:{readyState:'loading',getElementById:get}});
        assert.equal(get(automation?'shorts-automation-panel':'shorts-create-panel').hidden,false);
        if(automation){
            await get('shorts-automation-tab').fire('keydown',{key:'ArrowRight'});
            assert.equal(get('shorts-create-panel').hidden,false);
            await get('shorts-create-tab').fire('keydown',{key:'End'});
            assert.equal(get('shorts-automation-panel').hidden,false);
            await get('shorts-automation-tab').fire('keydown',{key:'ArrowLeft'});
            assert.equal(get('shorts-archive-panel').hidden,false);
            await get('shorts-archive-tab').fire('keydown',{key:'ArrowLeft'});
            assert.equal(get('shorts-completed-panel').hidden,false);
        }
    }
    const markup=fs.readFileSync('web/shorts-panel.html','utf8');
    assert.ok(markup.indexOf('id="shorts-automation-tab"')>markup.indexOf('id="shorts-completed-tab"'));
    assert.match(markup,/<\?php if \(admin_has_automation_role\(\)\): \?>\s*<button id="shorts-archive-tab"/);
    console.log('PASS: automation role-safe tab/keyboard, readiness, settings/CSRF, preserve edits, errors, safe review links/history50 (DOM doubles; not browser proof)');
})().catch(error=>{console.error(error);process.exitCode=1;});
