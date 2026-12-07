// Actual application with shared existing DOM/audio doubles; not browser/media appearance proof.
const assert = require('node:assert/strict');
const {app, settle, clone} = require('./background_ui.cjs');
const projectId = 'b'.repeat(32), jobId = 'a'.repeat(32), preparationId = 'e'.repeat(32);
const candidates = ['1','2','3'].map((id,index)=>({id,startSeconds:index*60,durationSeconds:60,
    backgroundId:'sky',speed:1.6,musicId:'none',captionsRevision:0,captions:[{start:0,end:1,text:'말씀 '+id}]}));
const fixture = {editorOpen:true,aiConfigured:true,draft:{projectId,projectRevision:7,id:jobId,title:'검수할 설교',
    sourceType:'youtube',youtubeUrl:'https://youtu.be/dQw4w9WgXcQ',sourceReady:true,step:2,
    fontId:'nanum-barun-gothic',endingTextAlign:'left',introDurationSeconds:4,endingDurationSeconds:3,
    endingTexts:['저장된 설교 엔딩'],endingTitles:[''],endingFontSizes:[65],endingEnabled:true,
    selection:{candidateIds:['1'],captionsRevision:0,speed:1.6,backgroundId:'sky',musicId:'cc0-test',musicVolume:.37},
    reviewPreparation:{state:'design',preparationId,optIn:true},
    aiDesign:{id:jobId,revision:preparationId,candidateId:'1',captionsRevision:0,projectRevision:7,status:'queued'}},
    items:[{id:jobId,status:'awaiting_selection',candidates}],
    music:[{id:'none',label:'음악 없음'},{id:'cc0-test',label:'검증 음악',durationSeconds:120,license:'CC0-1.0'}],
    aiStatus:{revision:preparationId,status:'completed'}};
(async()=>{
    const preparing=app({...clone(fixture),editorOpen:false,locationSearch:'?projectId='+projectId}); await settle();
    assert.ok(preparing.requests.some(item=>item.url.endsWith('?projectId='+projectId)),'sanitized review deep link is consumed');
    assert.equal(preparing.get('shorts-editor').hidden,false);
    assert.match(preparing.get('shorts-preparation-status').textContent,/엔딩 준비/);
    assert.equal(preparing.get('shorts-ai-ending-open').disabled,true);
    preparing.intervals.find(item=>item.delay===2500).callback(); await settle();
    assert.equal(preparing.posts().length,0,'restore never applies, charges or renders in browser');
    preparing.state.draft.projectRevision=8;
    preparing.state.draft.reviewPreparation.state='ready';
    preparing.state.draft.endingTexts=['서버에서 저장한 설교 엔딩'];
    preparing.intervals.find(item=>item.delay===5000).callback(); await settle();
    assert.equal(preparing.get('shorts-slides').children[0].cardText(),'서버에서 저장한 설교 엔딩');
    assert.match(preparing.get('shorts-preparation-status').textContent,/검수 준비 완료/);
    assert.equal(preparing.posts().length,0,'ready still requires human explicit final render');
    const edited=app(clone(fixture)); await settle();
    edited.form.elements.title.value='대기 중 내 편집'; await edited.form.elements.title.fire('input');
    edited.state.draft.projectRevision=8; edited.state.draft.title='늦은 서버 결과';
    edited.state.draft.reviewPreparation.state='ready';
    edited.intervals.find(item=>item.delay===5000).callback(); await settle();
    assert.equal(edited.form.elements.title.value,'대기 중 내 편집','refresh preserves unsaved local edits');
    for (const terminal of ['failed','stale','cancelled']) {
        const input=clone(fixture); input.draft.reviewPreparation.state=terminal;
        const ended=app(input); await settle();
        assert.equal(ended.get('shorts-preparation-cancel').hidden,true);
        assert.equal(ended.get('shorts-preparation-retry').hidden,false);
        assert.doesNotMatch(ended.get('shorts-preparation-status').textContent,/검수 준비 완료/);
    }
    const reviewInput=clone(fixture);
    reviewInput.telegramReviewConfigured=true;
    reviewInput.draft.reviewPreparation.state='stale';
    reviewInput.draft.step=4;
    const review=app(reviewInput); await settle();
    assert.equal(review.get('shorts-send-telegram').disabled,false);
    await review.get('shorts-send-telegram').click(); await settle();
    assert.equal(review.posts().filter(p=>p.options.body.get('action')==='sendTelegramReview').length,1);
    assert.equal(review.posts().filter(p=>['finalizeDirect','startPreparation','requestAiDesign'].includes(p.options.body.get('action'))).length,0);
    const disconnected=app({...reviewInput,telegramReviewConfigured:false}); await settle();
    assert.equal(disconnected.get('shorts-send-telegram').disabled,true);
    const invalid=app({locationSearch:'?projectId=../../unowned'}); await settle();
    assert.ok(!invalid.requests.some(item=>item.url.includes('projectId=')));
    assert.equal(preparing.get('shorts-font').value,'nanum-barun-gothic','explicit new default font restored');
    await preparing.get('shorts-edit-intro').click();
    assert.equal(preparing.get('shorts-card-church').value,'라이트하우스 순천 더교회','missing church name exact new default');
    await preparing.get('shorts-card-cancel').click();

    const musicFixture=clone(fixture); delete musicFixture.draft.reviewPreparation; delete musicFixture.draft.aiDesign;
    musicFixture.musicLibrary={configured:true,deletionConfigured:false,items:clone(fixture.music)};
    const library=app(clone(musicFixture)); await settle(); await library.get('shorts-music-summary').click(); await settle();
    library.get('shorts-music-volume').value='37'; await library.get('shorts-music-volume').fire('input');
    await library.get('shorts-music-more').click(); await settle();
    const downloads=library.posts().filter(item=>item.url.includes('shorts-music-library'));
    assert.equal(downloads.length,1); assert.equal(downloads[0].options.body.get('csrf'),'token');
    assert.equal(downloads[0].options.body.get('action'),'collect'); assert.equal(downloads[0].options.body.get('url'),null);
    assert.equal(library.get('shorts-music-more').disabled,true,'pending collect prevents duplicate request');
    library.state.musicLibrary.operation.status='completed';
    library.state.musicLibrary.items.push({id:'cc0-added',label:'추가된 검증 음악',durationSeconds:90});
    library.intervals.find(item=>item.delay===5000 && item.callback.toString().includes('refreshMusicLibrary')).callback(); await settle();
    assert.ok(library.get('shorts-music-list').querySelectorAll('button[data-music-id]').some(button=>button.dataset.musicId==='cc0-added'));
    assert.equal(library.get('shorts-music-volume').value,'37');
    assert.equal(library.get('shorts-music-audio').src,'/DKEngine/shorts-music.php?id=cc0-test');
    const noDelete=app({...clone(musicFixture),musicLibrary:{...clone(musicFixture.musicLibrary),deletionConfigured:true},confirm:false}); await settle(); await noDelete.get('shorts-music-summary').click();
    await noDelete.get('shorts-music-delete').click();
    assert.equal(noDelete.posts().filter(item=>item.url.includes('shorts-music-library')).length,0,'delete requires confirmation');
    const used=app({...clone(musicFixture),musicLibrary:{...clone(musicFixture.musicLibrary),deletionConfigured:true},
        maintenanceResponse:{ok:false,status:409,json:async()=>({error:'사용 중인 음악은 삭제할 수 없습니다.'})}});
    await settle(); await used.get('shorts-music-summary').click(); await used.get('shorts-music-delete').click(); await settle();
    assert.match(used.get('shorts-music-maintenance-status').textContent,/사용 중/);
    assert.ok(used.get('shorts-music-list').querySelectorAll('button[data-music-id]').some(button=>button.dataset.musicId==='cc0-test'),'failed deletion retains music');

    const selectable = app({...clone(musicFixture),musicLibrary:{...clone(musicFixture.musicLibrary),deletionConfigured:true}});
    await settle(); await selectable.get('shorts-music-summary').click();
    assert.match(selectable.get('shorts-music-summary').textContent,/검증 음악.*37%/,'saved BGM and manual volume restore visibly');
    assert.match(selectable.get('shorts-music-catalog-status').textContent,/1곡/);
    const selectedRow = selectable.get('shorts-music-list').children.find(row => row.children[0].dataset.musicId === 'cc0-test');
    assert.equal(selectedRow.children[0].getAttribute('aria-pressed'),'true');
    await selectedRow.children[1].click();
    assert.equal(selectable.get('shorts-music-audio').src,'/DKEngine/shorts-music.php?id=cc0-test');
    assert.equal(selectable.get('shorts-music-audio').paused,false,'explicit per-track listen starts native player');
    assert.equal(selectable.posts().length,0,'listen never saves/finalizes/charges');
    await selectedRow.children[2].click();
    const deletion = selectable.posts().filter(item=>item.url.includes('shorts-music-library'));
    assert.equal(deletion.length,1);
    assert.equal(deletion[0].options.body.get('musicId'),'cc0-test');
    assert.equal(deletion[0].options.body.get('action'),'delete');
    assert.equal(deletion[0].options.body.get('csrf'),'token');
    assert.equal(selectable.state.draft.selection.musicId,'cc0-test','delete request does not silently replace saved selection');
    const missing = app(clone(musicFixture)); await settle(); await missing.get('shorts-music-summary').click();
    missing.state.musicLibrary.items = [{id:'none',label:'음악 없음'}];
    await missing.get('shorts-music-refresh').click();
    assert.match(missing.get('shorts-music-summary').textContent,/cc0-test.*확인할 수 없음/);
    assert.match(missing.get('shorts-music-catalog-status').textContent,/사용 가능한 음악이 없습니다/);
    assert.equal(missing.get('shorts-music-audio').paused,true,'removed catalogue item stops stale playback');
    assert.equal(missing.get('shorts-music-apply').disabled,true,'missing saved music cannot silently apply none');
    assert.equal(missing.state.draft.selection.musicId,'cc0-test');
    const invalidLibrary = app(clone(musicFixture)); await settle(); await invalidLibrary.get('shorts-music-summary').click();
    invalidLibrary.state.musicLibrary = {configured:true,deletionConfigured:true,items:'invalid'};
    await invalidLibrary.get('shorts-music-refresh').click();
    assert.match(invalidLibrary.get('shorts-music-maintenance-status').textContent,/응답을 확인할 수 없습니다/);
    assert.ok(invalidLibrary.get('shorts-music-list').querySelectorAll('button[data-music-id]').some(button=>button.dataset.musicId==='cc0-test'));
    assert.equal(invalidLibrary.state.draft.selection.musicVolume,.37);
    const mutedFixture = clone(musicFixture); mutedFixture.draft.selection.musicVolume = 0;
    const muted = app(mutedFixture); await settle(); assert.match(muted.get('shorts-music-summary').textContent,/음소거/);

    const aiId = 'ai-lyria-' + 'a'.repeat(32);
    const generatedTrack = {id:aiId,label:'따뜻한 AI 연주곡',durationSeconds:90,
        license:'LicenseRef-Google-Lyria',licenseUrl:'https://ai.google.dev/gemini-api/terms',
        provenance:{type:'ai-generated',provider:'openrouter',model:'google/lyria-3-pro-preview'}};
    const generationFixture = {...clone(musicFixture),musicLibrary:{...clone(musicFixture.musicLibrary),generationConfigured:true}};
    for (const generationConfigured of [undefined, false, 'true', 1]) {
        const disabled = app({...clone(musicFixture),musicLibrary:{...clone(musicFixture.musicLibrary),generationConfigured}});
        await settle(); await disabled.get('shorts-music-summary').click(); await disabled.get('shorts-music-generate').click();
        assert.equal(disabled.posts().length,0,'missing/invalid/disabled capability cannot generate');
        assert.equal(disabled.get('shorts-music-generate').disabled,true);
    }
    const cancelled = app({...clone(generationFixture),confirm:false});
    await settle(); await cancelled.get('shorts-music-summary').click(); await cancelled.get('shorts-music-generate').click();
    assert.equal(cancelled.posts().length,0,'paid generation requires confirmation');
    const generating = app(clone(generationFixture)); await settle(); await generating.get('shorts-music-summary').click();
    generating.get('shorts-music-volume').value='41'; await generating.get('shorts-music-volume').fire('input');
    const originalSelection = clone(generating.state.draft.selection);
    const originalSrc = generating.get('shorts-music-audio').src;
    await generating.get('shorts-music-generate').click(); await settle();
    const generationPosts = generating.posts().filter(item=>item.url.includes('shorts-music-library'));
    assert.equal(generationPosts.length,1); assert.equal(generationPosts[0].options.body.get('action'),'generate');
    assert.equal(generationPosts[0].options.body.get('csrf'),'token');
    assert.match(generationPosts[0].options.body.get('revision'),/^[a-f0-9]{32}$/);
    assert.deepEqual(Object.keys(generationPosts[0].options.body.values).sort(),['action','csrf','revision']);
    assert.match(generating.get('shorts-music-maintenance-status').textContent,/AI 생성 대기/);
    assert.equal(generating.get('shorts-music-more').disabled,true,'one shared pending lock for collect and generate');
    await generating.get('shorts-music-generate').click();
    assert.equal(generating.posts().length,1,'pending generation never duplicates paid work');
    generating.state.musicLibrary.operation.status='processing';
    await generating.get('shorts-music-refresh').click();
    assert.match(generating.get('shorts-music-maintenance-status').textContent,/AI 생성 진행/);
    generating.state.musicLibrary.operation.status='completed';
    generating.state.musicLibrary.items.push(generatedTrack);
    generating.intervals.find(item=>item.delay===5000 && item.callback.toString().includes('refreshMusicLibrary')).callback();
    await settle();
    assert.match(generating.get('shorts-music-maintenance-status').textContent,/AI 생성 완료/);
    const generatedButton = generating.get('shorts-music-list').querySelectorAll('button[data-music-id]').find(button=>button.dataset.musicId===aiId);
    assert.match(generatedButton.textContent,/AI 생성 · CC0 아님/);
    assert.equal(generating.get('shorts-music-volume').value,'41','manual unsaved volume survives result refresh');
    assert.equal(generating.get('shorts-music-audio').src,originalSrc);
    assert.equal(generating.get('shorts-music-audio').paused,true,'generation never auto-plays');
    assert.deepEqual(generating.state.draft.selection,originalSelection,'generation never changes current project');
    await generatedButton.click();
    assert.match(generating.get('shorts-music-license').textContent,/AI 생성.*CC0 아님.*제공자 이용 조건/);
    assert.equal(generating.get('shorts-music-audio').paused,true,'explicit selection alone is not playback');
    assert.deepEqual(generating.state.draft.selection,originalSelection,'selection alone does not persist new music');
    const failedGeneration = app({...clone(generationFixture),maintenanceResponse:{ok:false,status:503,
        json:async()=>({error:'AI 음악 생성이 준비되지 않았습니다.'})}});
    await settle(); await failedGeneration.get('shorts-music-summary').click(); await failedGeneration.get('shorts-music-generate').click();
    assert.match(failedGeneration.get('shorts-music-maintenance-status').textContent,/준비되지/);
    assert.equal(failedGeneration.get('shorts-music-generate').disabled,false,'failed request can be explicitly retried');
    generating.state.musicLibrary.operation.status='failed'; generating.state.musicLibrary.operation.error='생성 실패 · 다시 확인해 주세요.';
    await generating.get('shorts-music-refresh').click();
    assert.match(generating.get('shorts-music-maintenance-status').textContent,/생성 실패/);
    assert.equal(generating.get('shorts-music-generate').disabled,false);
    console.log('PASS Lyria UI: strict readiness, confirmation, fixed request, shared pending lock, queued/processing/failure/completion, AI-not-CC0, no autoplay/project replacement, manual edits preserved');

    const graphs=new Map();
    class AudioContext {
        constructor(){this.state='suspended';this.currentTime=0;this.destination={};}
        resume(){this.state='running';return Promise.resolve();}
        suspend(){this.state='suspended';return Promise.resolve();}
        createGain(){const events=[];return {gain:{value:1,events,cancelScheduledValues(time){events.push(['cancel',time]);},
            setValueAtTime(value,time){events.push(['set',value,time]);},linearRampToValueAtTime(value,time){events.push(['ramp',value,time]);}},connect(){}};}
        createMediaElementSource(element){assert.ok(!graphs.has(element));return {connect:gain=>graphs.set(element,gain)};}
    }
    const continuous=app({...clone(musicFixture),AudioContext}); await settle();
    await continuous.get('shorts-next-final').click();
    const speech=continuous.get('shorts-sequence-video'),bgm=continuous.get('shorts-sequence-music');
    speech.duration=60; speech.volume=1; await speech.fire('loadedmetadata'); await continuous.get('shorts-sequence-play').click(); await settle();
    let bgmTime=8,seekWrites=0;
    Object.defineProperty(bgm,'currentTime',{configurable:true,get:()=>bgmTime,set:value=>{seekWrites++;bgmTime=value;}});
    continuous.advance(4000); continuous.intervals.find(item=>item.delay===100).callback(); await speech.fire('playing');
    assert.equal(seekWrites,0,'natural intro/body transition must not seek BGM');
    const events=graphs.get(speech).gain.events;
    assert.ok(events.some(event=>event[0]==='ramp'&&event[1]===1&&Math.abs(event[2]-.08)<1e-8),'speech .08s fade-in in output time');
    assert.ok(events.some(event=>event[0]==='set'&&event[1]===1&&Math.abs(event[2]-(60/1.6-.15))<1e-8),'speech .15s fade-out accounts for playback speed');
    assert.ok(events.some(event=>event[0]==='ramp'&&event[1]===0&&Math.abs(event[2]-60/1.6)<1e-8));
    assert.equal(speech.volume,1,'speech normalization/user volume is unchanged');
    await speech.fire('ended'); assert.equal(seekWrites,0,'body/ending boundary does not seek BGM');
    await continuous.get('shorts-sequence-pause').click(); await continuous.get('shorts-sequence-play').click();
    assert.equal(seekWrites,0,'pause/resume keeps music position');
    continuous.get('shorts-sequence-seek').value='2'; await continuous.get('shorts-sequence-seek').fire('input');
    assert.equal(seekWrites,1,'explicit user seek alone adjusts BGM');
    console.log('PASS preparation UI: deep-link/server-ready restore/no browser apply/no auto render/stale local edit/terminal retry; defaults; music confirmed async request/dedupe/refresh/volume/failure; output-time speech .08/.15 fades and continuous BGM boundaries (DOM/audio doubles)');
})().catch(error=>{console.error(error);process.exitCode=1;});
