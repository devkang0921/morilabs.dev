const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync(require.resolve('../web/shorts-admin.js'), 'utf8');
const helper = source.slice(source.indexOf('    function bindCaptionClock('), source.indexOf('    function sequenceCaption('));
for (const framed of [true, false]) {
    const events = {}, callbacks = new Map(), updates = [];
    let serial = 0;
    const request = callback => { callbacks.set(++serial, callback); return serial; };
    const cancel = id => callbacks.delete(id);
    const video = {
        paused: true, ended: false, currentTime: 0,
        addEventListener(name, fn) { (events[name] ||= []).push(fn); },
        ...(framed ? {requestVideoFrameCallback: request, cancelVideoFrameCallback: cancel} : {}),
    };
    const window = {requestAnimationFrame: request, cancelAnimationFrame: cancel, addEventListener() {}};
    vm.runInNewContext(`${helper}\nbindCaptionClock(video, update);`, {window, video, update: value => updates.push(value)});
    const fire = name => (events[name] || []).forEach(fn => fn());
    fire('playing'); assert.equal(callbacks.size, 0);
    video.paused = false; fire('playing'); fire('playing'); assert.equal(callbacks.size, 1);
    video.currentTime = 1.25;
    const [id, callback] = callbacks.entries().next().value;
    callbacks.delete(id); callback(1000, framed ? {mediaTime: 1.2} : undefined);
    assert.equal(updates.at(-1), framed ? 1.2 : 1.25, 'updates without timeupdate, using presented frame');
    assert.equal(callbacks.size, 1);
    video.paused = true; fire('pause'); assert.equal(callbacks.size, 0);
    video.currentTime = 8; fire('seeked'); assert.equal(updates.at(-1), 8);
    video.currentTime = 0; fire('seeking'); assert.equal(updates.at(-1), 0);
    video.paused = false; fire('playing'); fire('waiting'); assert.equal(callbacks.size, 0);
    fire('playing'); video.ended = true; fire('ended'); assert.equal(callbacks.size, 0);
}
console.log('PASS: frame-timed captions, animation fallback, no duplicate loops, pause/seek/buffer/end cleanup');
