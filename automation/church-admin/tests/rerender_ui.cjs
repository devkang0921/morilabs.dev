const assert = require('node:assert/strict');
const {app, settle, clone} = require('./background_ui.cjs');
const projectId = 'b'.repeat(32), id = 'a'.repeat(32);
const fixture = {editorOpen:true,draft:{projectId,projectRevision:7,id,title:'현재 디자인',
    sourceType:'youtube',youtubeUrl:'https://youtu.be/dQw4w9WgXcQ',sourceReady:true,step:4,
    selection:{candidateIds:['2'],captionsRevision:0,speed:1.6,backgroundId:'sky',musicId:'none',musicVolume:.37}},
    items:[{id,status:'completed',candidates:['1','2','3'].map((id,index)=>({id,startSeconds:index*60,
        durationSeconds:60,backgroundId:'sky',speed:1.6,musicId:'none',captionsRevision:0,
        captions:[{start:0,end:1,text:'말씀 '+id}]}))}]};
(async()=>{
    const cancelled=app({...clone(fixture),confirm:false}); await settle();
    assert.equal(cancelled.get('shorts-submit').textContent,'최종 영상 제작 시작');
    await cancelled.form.fire('submit'); await settle();
    assert.equal(cancelled.posts().length,0,'cancel has no side effects');
    const normal=app(clone(fixture)); await settle();
    await normal.form.fire('submit'); await settle();
    const posts=normal.posts().map(post=>post.options.body);
    assert.deepEqual(posts.map(body=>body.get('action')),['saveDraft','rerenderCompleted']);
    assert.equal(normal.posts()[1].options.headers['X-CSRF-Token'],'token');
    assert.equal(posts[1].get('projectId'),projectId);
    assert.equal(posts[1].get('projectRevision'),'8');
    assert.equal(posts[0].get('candidateIds'),'["2"]');
    assert.equal(posts[0].get('speed'),'1.6');
    assert.equal(normal.state.draft.autoUploadYoutube,false);
    await normal.form.fire('submit'); await settle();
    assert.equal(normal.posts().filter(post=>post.options.body.get('action')==='rerenderCompleted').length,1);
    console.log('PASS rerender UI: completed label, confirm/cancel, save-current-first, CSRF/revision, selected candidate/speed, no duplicate queued submit');
})().catch(error=>{console.error(error);process.exitCode=1;});
