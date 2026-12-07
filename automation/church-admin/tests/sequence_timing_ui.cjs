// Real application handlers with the existing deterministic DOM/clock harness.
const assert = require('node:assert/strict');
const {app, settle} = require('./background_ui.cjs');
const jobId = 'a'.repeat(32);
const fixture = (overrides = {}) => ({
    editorOpen: true,
    aiConfigured: true,
    draft: {
        projectId: 'b'.repeat(32), projectRevision: 1, id: jobId, step: 2,
        title: '시간 검수', sourceType: 'youtube', sourceReady: true,
        youtubeUrl: 'https://youtu.be/dQw4w9WgXcQ',
        introEnabled: true, endingEnabled: true, introDurationSeconds: 2,
        endingDurationSeconds: 5, endingDurations: [null, 7, null],
        endingTexts: ['첫 엔딩', '둘째 엔딩', ''], endingTitles: ['', '', ''],
        storyboardOrder: ['intro', 'body', 'ending-0', 'ending-1', 'ending-2'],
        selection: {candidateIds: ['1'], speed: 1.2, musicId: 'none', backgroundId: 'sky'},
        ...overrides,
    },
    items: [{id: jobId, status: 'awaiting_selection', candidates: [
        {id: '1', durationSeconds: 60, startSeconds: 0, captionsRevision: 0, captions: []},
    ]}],
});
(async () => {
    const a = app(fixture()); await settle();
    await a.get('shorts-next-final').click();
    const video = a.get('shorts-sequence-video'), seek = a.get('shorts-sequence-seek');
    video.duration = 60; await video.fire('loadedmetadata');
    assert.equal(Number(seek.max), 64, '2 + 60/1.2 + 5 + 7; blank ending omitted');
    const posts = a.posts().length;
    const tick = milliseconds => { a.advance(milliseconds); a.intervals.find(x => x.delay === 100).callback(); };
    await a.get('shorts-sequence-play').click();
    tick(1999); assert.match(a.get('shorts-sequence-status').textContent, /인트로 · 2초/);
    tick(1); assert.equal(video.hidden, false);
    await video.fire('ended');
    assert.match(a.get('shorts-sequence-status').textContent, /3\/4 · 엔딩 · 5초/);
    tick(3000); assert.match(a.get('shorts-sequence-status').textContent, /^3\/4/);
    await a.get('shorts-sequence-play').click();
    tick(9000); assert.match(a.get('shorts-sequence-status').textContent, /^3\/4/);
    await a.get('shorts-sequence-play').click();
    tick(1999); assert.match(a.get('shorts-sequence-status').textContent, /^3\/4/);
    tick(1); assert.match(a.get('shorts-sequence-status').textContent, /4\/4 · 엔딩 · 7초/);
    seek.value = '63'; await seek.fire('input');
    tick(999); assert.match(a.get('shorts-sequence-status').textContent, /^4\/4/);
    tick(1); assert.match(a.get('shorts-sequence-status').textContent, /완료/);
    assert.equal(Number(seek.value), 64);
    assert.equal(a.posts().length, posts, 'playback never renders or changes saved settings');
    for (const value of [undefined, null, 0, -1, 99, 'bad']) {
        const b = app(fixture({introEnabled: false, endingDurations: [null, null, null], endingDurationSeconds: value}));
        await settle(); await b.get('shorts-next-final').click();
        assert.equal(Number(b.get('shorts-sequence-seek').max), 60 / 1.2 + 10, 'missing/invalid ending duration uses 5s');
    }
    console.log('PASS: saved 2s/5s/7s playback, pause/resume, seek, total, blank/disabled slides, safe duration fallback; no render requests');
})().catch(error => { console.error(error); process.exitCode = 1; });
