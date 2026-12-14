// Focused execution of the production renderer; browser appearance is verified by integration.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('web/shorts-admin.js', 'utf8');
class Element {
    constructor(tag, className = '', text = '') {
        this.tag = tag; this.className = className; this.textContent = text;
        this.children = []; this.attributes = {}; this.listeners = {};
    }
    append(...nodes) { this.children.push(...nodes); }
    prepend(...nodes) { this.children.unshift(...nodes); }
    replaceChildren(...nodes) { this.children = nodes; }
    setAttribute(key, value) { this.attributes[key] = value; }
    addEventListener(key, value) { this.listeners[key] = value; }
}
const elements = new Map();
const context = {node:(...args)=>new Element(...args), $:id=>{
    if (!elements.has(id)) elements.set(id,new Element('div'));
    return elements.get(id);
}};
vm.createContext(context);
vm.runInContext(source.slice(source.indexOf('    const preparationLabels'), source.indexOf('    const preparationPending'))
    + source.slice(source.indexOf('    function renderProjects('), source.indexOf('    async function createProject(')),context);
const render = status => {
    context.renderProjects([{projectId:'test',title:'Project',step:2, ...status}]);
    return context.$('shorts-project-list').children;
};
let cards = render({status:'deleting',error:''});
assert.equal(cards.length,1);
assert.equal(cards[0].children.filter(node=>node.tag==='button').length,0,'pending deletion has no retry/confirmation action');
const progress = cards[0].children.find(node=>node.className==='shorts-delete-progress');
assert.equal(progress.textContent,'삭제 중입니다');
assert.equal(progress.attributes.role,'status');
assert.equal(progress.children[0].className,'shorts-delete-spinner');
cards = render({status:'deleting',error:'cleanup failed'});
assert.equal(cards[0].children.find(node=>node.tag==='button').textContent,'삭제 다시 시도');
assert.equal(render({status:'deleted'}).length,0,'next polling response removes completed deletion');
assert.match(source,/setInterval\(\(\) => \{ if \(initialized && !busy\) refreshQueue\(\); \}, 5000\)/);
console.log('PASS: project deletion spinner, pending has no action, failure-only retry, completed polling removal');

Object.assign(context, {endpoint:'queue.php', candidateKey:'', unsavedCaptions:new Set(), activeCaptionEditor:null});
vm.runInContext(source.slice(source.indexOf('    function drawRestorePreview('), source.indexOf('    function drawCandidates(')), context);
const queued = {id:'clone',restorePreview:{id:'original',candidates:['1','2','3'].map(id=>({id}))}};
context.drawRestorePreview(queued);
const previews = context.$('shorts-candidates').children;
assert.equal(previews.length,3);
assert.ok(previews.every(card=>card.children.map(child=>child.tag).join() === 'video,p'));
assert.equal(previews[0].children[0].src,'queue.php?action=preview&id=original&candidateId=1');
assert.equal(context.$('shorts-finalize').disabled,true);
context.drawRestorePreview(queued);
assert.equal(context.$('shorts-candidates').children[0],previews[0]);
console.log('PASS: queued cache preview uses original media without editing controls and preserves playback on polling');
