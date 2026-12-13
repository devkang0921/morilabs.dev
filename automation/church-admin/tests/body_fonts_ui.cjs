const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('web/shorts-admin.js','utf8');
class Element {
    constructor(tag, className = '', text = '') {
        Object.assign(this, {tag, className, textContent:text, children:[], style:{}, listeners:{},
            value:'', clientWidth:280, scrollTop:0, currentTime:0, paused:true, open:false});
        this.classList = {toggle(){}};
    }
    append(...nodes) { for (const node of nodes) { node.parent?.removeChild(node); node.parent=this; this.children.push(node); } }
    removeChild(node) { this.children = this.children.filter(child=>child!==node); }
    insertBefore(node, before) { node.parent?.removeChild(node); node.parent=this; this.children.splice(before ? this.children.indexOf(before) : 0,0,node); }
    replaceChildren(...nodes) { this.children=[]; this.append(...nodes); }
    addEventListener(name, fn) { this.listeners[name]=fn; }
    setAttribute() {}
    setCustomValidity(message) { this.validityMessage=message; }
    reportValidity() { return !this.validityMessage; }
    getBoundingClientRect() { return {width:this.clientWidth,top:0,bottom:500}; }
    querySelectorAll(tag) { return this.children.flatMap(child=>[...(child.tag===tag ? [child] : []),...child.querySelectorAll(tag)]); }
    pause() { this.paused=true; }
    showModal() { this.open=true; }
    close() { this.open=false; this.listeners.close?.(); }
    focus() {}
}
const nodes = [];
const node = (...args) => {const element = new Element(...args); nodes.push(element); return element;};
const canvasContext = {font:'',measureText:text=>({width:Array.from(text).length * Number.parseFloat(canvasContext.font) * .65})};
const calls = [];
const fixture = [{start:0,end:4,text:'원본 자막 타이밍 유지'}];
const context = {
    node, document:{createElement:()=>({getContext:()=>canvasContext})}, window:{getComputedStyle:()=>({font:'78px test',fontSize:'78',paddingLeft:'0',paddingRight:'0'})},
    introChurchName:'라이트하우스 순천 더교회', bodyTitleFontSize:null, bodyCaptionFontSize:78, fontSelect:{value:'test'}, fontFamilies:{test:'test'},
    form:{elements:{sourcePublishedDate:{value:''},title:{value:'제목 자동 맞춤'}}}, draft:{id:'job'}, selected:{candidateIds:[]},
    observedCaptionPages:()=>null, candidateCues:c=>c.captions, captionLineBreak:(text)=>text, finite:(value,fallback=0)=>Number.isFinite(Number(value))?Number(value):fallback,
    unsavedCaptions:new Set(), captionDisplays:new Map(), captionSavers:new Map(), activeCaptionEditor:null, requestAnimationFrame:fn=>fn(),
    previewTimeline:null, sequenceSegment:'', sequencePlaying:false, isBody:()=>false,
    pauseSequence(){}, updateNavigation(){}, previewSummary(){}, invalidateBodyPreview(){},
    changed(){calls.push('changed');}, saveDraft:async()=>calls.push('saveDraft'), fitSequenceBody(){},
    post:async(action,payload)=>{calls.push({action,payload});return {candidate:{captions:JSON.parse(payload.captions),captionsRevision:1}};}
};
vm.createContext(context);
vm.runInContext(source.slice(source.indexOf('    function bodyTextUnits('), source.indexOf('    function fitSequenceBody(')),context);
vm.runInContext(source.slice(source.indexOf('    function captionPages('), source.indexOf('    function drawCandidates(')),context);
const explicitTitle = '[너는복이될지라]\n5.영적 알츠하이머';
for (const title of [explicitTitle, explicitTitle.replace('\n','\r\n'), explicitTitle.normalize('NFD')]) {
    const layout = context.bodyTitleLayout(title);
    assert.equal(layout.text,explicitTitle,'hard title lines survive LF, CRLF and NFD input');
    assert.equal(layout.text.split('\n').length,2);
    assert.ok(layout.size * 2 * 1.3 <= 480);
}
for (const size of [null,24,80,180]) {
    const layout = context.bodyTitleLayout('첫 줄\n둘째 줄\n셋째 줄\n넷째 줄',null,size);
    assert.equal(layout.text,'첫 줄\n둘째 줄\n셋째 줄\n넷째 줄','explicit lines are not auto-wrap limits');
    assert.ok(layout.size <= (size??180));
    assert.ok(layout.size * 4 * 1.3 <= 480);
    const wrapped = context.bodyTitleLayout('자동으로 긴 제목을 화면 안에 맞춥니다 '.repeat(3),null,size);
    assert.ok(wrapped.text.split('\n').length<=3);
}
const dated = context.bodyTitleLayout('말씀\n기도',null,180,356);
assert.ok(dated.size * 2 * 1.3 <= 356,'dated title stays below the reserved header');
assert.equal(context.bodyTitleLayout('짧은 제목',null,80).size,80,'manual size remains unchanged when it fits');
assert.equal(context.bodyTitleLayout(explicitTitle,null,80).size,80,'manual size also fits deliberate two-line titles');
assert.equal(context.bodyTitleLayout('한 줄 제목').text,'한 줄 제목','no hard break still prefers one line');
for (const missing of [null,undefined,{},42,'','   ']) {
    assert.equal(context.bodyTitleLayout(missing).text,'','missing or invalid title is safe');
}
const candidate = {id:1,start:0,end:4,durationSeconds:4,captions:structuredClone(fixture),captionsRevision:0};
const card=node('article'), frame=node('div'), video=node('video'), display=node('div'), speed=node('div'), title=node('div');
frame.append(video,title,display); card.append(frame,speed);
context.captionEditor({id:'job'},candidate,video,display,()=>{},card,speed,frame,title);
const find = className=>nodes.find(node=>node.className===className);
const dialog=find('shorts-caption-dialog'), launch=nodes.find(node=>node.textContent==='타임스탬프 자막 검수 · 수정');
const [titleSize,captionSize]=find('shorts-body-font-controls').querySelectorAll('input');
const cancel=nodes.find(node=>node.textContent==='취소');
(async()=>{
    launch.listeners.click(); assert.equal(dialog.open,true);
    titleSize.value='80'; titleSize.listeners.input(); captionSize.value='96'; captionSize.listeners.input();
    assert.equal(context.bodyTitleFontSize,80); assert.equal(context.bodyCaptionFontSize,96);
    assert.equal(context.unsavedCaptions.size,1);
    cancel.listeners.click(); assert.equal(dialog.open,false);
    assert.equal(context.bodyTitleFontSize,null); assert.equal(context.bodyCaptionFontSize,78);
    assert.equal(context.unsavedCaptions.size,0); assert.equal(frame.parent,card);
    assert.deepEqual(candidate.captions,fixture); assert.equal(calls.length,0,'cancel never writes');
    launch.listeners.click(); captionSize.value='121'; captionSize.listeners.input();
    await find('shorts-button shorts-caption-save').listeners.click(); assert.equal(calls.length,0,'invalid size cannot save');
    captionSize.value='96'; captionSize.listeners.input(); titleSize.value='80'; titleSize.listeners.input();
    await find('shorts-button shorts-caption-save').listeners.click();
    assert.equal(dialog.open,false,find('shorts-caption-status').textContent); assert.equal(context.bodyTitleFontSize,80); assert.equal(context.bodyCaptionFontSize,96);
    assert.equal(calls[0].action,'saveCandidateCaptions');
    assert.deepEqual(JSON.parse(calls[0].payload.captions),fixture,'font edits preserve original cue IDs, timing, text and sourceCue');
    assert.deepEqual(calls.slice(1),['changed','saveDraft']);
    assert.match(source,/body.append\('bodyTitleFontSize'/); assert.match(source,/body.append\('bodyCaptionFontSize'/);
    assert.match(source,/sequenceCaptions.style.fontSize = `\$\{bodyCaptionFontSize \* scale\}px`/);
    console.log('PASS: explicit LF/CRLF/NFD title lines, automatic max3 fit, explicit sizes, validation, modal cancel restoration, saved draft, original cue/timing preservation, STEP04 size wiring');
})().catch(error=>{console.error(error);process.exitCode=1;});
