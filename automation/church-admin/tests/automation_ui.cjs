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
    return {get,form,requests,state,intervals};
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
    ui.state.configValid=false; ui.state.storedEnabled=true;
    await ui.get('shorts-automation-refresh').fire('click');
    assert.match(ui.get('shorts-automation-worker').textContent,/저장된 설정: 켜짐/,'invalid options do not imply automation is off');
    ui.state.storedEnabled=null; await ui.get('shorts-automation-refresh').fire('click');
    assert.match(ui.get('shorts-automation-worker').textContent,/저장된 설정: 확인 필요/);
    ui.state.error=403; await ui.get('shorts-automation-refresh').fire('click');
    assert.match(ui.get('shorts-automation-message').textContent,/권한/);
    ui.state.error=401; await ui.get('shorts-automation-refresh').fire('click');
    assert.match(ui.get('shorts-automation-message').textContent,/만료/);
    // Exercise the actual generic subtab code for 3-tab keyboard navigation and role-safe restore.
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
            assert.equal(get('shorts-completed-panel').hidden,false);
        }
    }
    const markup=fs.readFileSync('web/shorts-panel.html','utf8');
    assert.ok(markup.indexOf('id="shorts-automation-tab"')>markup.indexOf('id="shorts-completed-tab"'));
    assert.match(markup,/<\?php if \(admin_has_automation_role\(\)\): \?>\s*<button id="shorts-automation-tab"/);
    console.log('PASS: automation role-safe tab/keyboard, readiness, settings/CSRF, preserve edits, errors, safe review links/history50 (DOM doubles; not browser proof)');
})().catch(error=>{console.error(error);process.exitCode=1;});
