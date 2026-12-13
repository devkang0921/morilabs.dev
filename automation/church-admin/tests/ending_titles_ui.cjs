const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('web/shorts-admin.js', 'utf8');
const helpers = source.slice(source.indexOf('    function endingParts('), source.indexOf('    function drawPreview('));
const units = source.slice(source.indexOf('    function bodyTextUnits('), source.indexOf('    function bodyTitleLayout('));
const context = {};
vm.createContext(context);
vm.runInContext(`${helpers}\n${units}\nthis.api = {endingParts, drawEndingText};`, context);
const {endingParts, drawEndingText} = context.api;
const plain = value => JSON.parse(JSON.stringify(value));
for (const [text, title, expected] of [
    ['Heading\n\nBody\n\nSecond', undefined, {title:'Heading', body:'Body\n\nSecond'}],
    ['Heading\r\n \r\nBody', undefined, {title:'Heading', body:'Body'}],
    ['One\nTwo\n\nBody', undefined, {title:'', body:'One\nTwo\n\nBody'}],
    ['\n\nBody', undefined, {title:'', body:'\n\nBody'}],
    ['Heading\n\nBody', '', {title:'', body:'Heading\n\nBody'}],
    ['', 'Title only', {title:'Title only', body:''}],
    ['', '', {title:'', body:''}],
]) assert.deepEqual(plain(endingParts(text, title)), expected);
function render(title, body, size = 54, width = 1080) {
    const lines = [];
    const ctx = {
        font:'',
        measureText(text) {
            const size = Number(this.font.match(/([\d.]+)px/)[1]);
            return {width:Array.from(text).length * size * .55};
        },
        fillText(text, x, y) { lines.push({text,x,y,font:this.font}); },
    };
    drawEndingText(title, body, {width}, ctx, 'Test Font', size);
    return lines;
}
const current = render('Heading', 'Body', 76);
assert.match(current[0].font, /^bold 95px/);
assert.match(current[1].font, /^76px/);
const paired = render('Heading', 'Body');
assert.match(paired[0].font, /^bold 68px/);
assert.match(paired[1].font, /^54px/);
const firstTop = paired[0].y - 68 * 1.3 / 2;
const headingBottom = paired[0].y + 68 * 1.3 / 2;
const bodyTop = paired[1].y - 54 * 1.3 / 2;
const lastBottom = paired[1].y + 54 * 1.3 / 2;
assert.ok(Math.abs(bodyTop - headingBottom - 48) < .000001);
assert.ok(Math.abs((firstTop + lastBottom) / 2 - 960) < .000001);
assert.equal(render('Title only', '')[0].y, 960);
assert.equal(render('', 'Body only')[0].y, 960);
assert.deepEqual(render('', ''), []);
assert.equal(render('Heading\n\nnext', '')[0].text, 'Heading next');
const long = render('가'.repeat(100), '본문 말씀 '.repeat(50), 120);
const sizes = long.map(line => Number(line.font.match(/([\d.]+)px/)[1]));
assert.ok(sizes.every(size => size >= 24));
const top = long[0].y - sizes[0] * 1.3 / 2;
const bottom = long.at(-1).y + sizes.at(-1) * 1.3 / 2;
assert.ok(bottom - top <= 1300);
for (const [index,line] of long.entries()) {
    const units = Array.from(line.text).reduce((n,char) => n + (char.codePointAt(0) > 255 ? 2 : 1), 0);
    assert.ok(units * sizes[index] * .55 <= 980);
    assert.equal(line.x, 540);
}
const wide = render('WMWM@@ '.repeat(14), 'WMWM@@ '.repeat(30), 120);
for (const line of wide) {
    const size = Number(line.font.match(/([\d.]+)px/)[1]);
    const units = Array.from(line.text).reduce((n, char) => n + (/[A-Zmw@%&]/u.test(char) ? 2 : 1), 0);
    assert.ok(units * size * .55 <= 980);
}
const words = '예수님의 이 땅에 오심은 하나님의 계획과 약속에서 비롯되었다.';
assert.equal(render('', words, 120).map(line => line.text).join(' '), words);
const small = render('Heading', 'Body', 54, 180);
assert.equal(small[0].x, 90);
assert.ok(Math.abs(small[0].y * 6 - paired[0].y) < .000001);
console.log('PASS: ending legacy/explicit title contract, Unicode wrapping, bold1.25 heading, 48px conditional gap, centered title/body-only, shared sizing bounds, responsive canvas scale (logic checks; not browser proof)');

const oneLine = render('은혜를 기억하며 살아가는 사람', '본문', 65);
assert.equal(oneLine.filter(row => row.font.startsWith('bold ')).length, 1);
assert.equal(oneLine.find(row => row.text === '본문').font, '65px "Test Font", sans-serif');
