import test from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import fs from 'node:fs';

class Element {
    children = [];
    style = {};
    textContent = '';
    append(...items) {
        for (const item of items) {
            if (item instanceof Element) item.parentNode = this;
            this.children.push(item);
        }
    }
    prepend(item) { this.children.unshift(item); }
    replaceChildren(...items) { this.children = []; this.append(...items); }
    get lastElementChild() { return this.children.at(-1); }
    setAttribute(key, value) { this[key] = value; }
    addEventListener(type, fn) { this[type] = fn; }
    createTHead() { return new Element(); }
    createTBody() { return new Element(); }
    insertRow() { return new Element(); }
    get text() { return this.textContent + this.children.map(child => child.text ?? child).join(' '); }
    find(label) {
        if (this.textContent === label) return this;
        for (const child of this.children) {
            const match = child.find?.(label);
            if (match) return match;
        }
    }
}

function setup() {
    const root = new Element();
    const requests = [];
    const charts = [];
    const window = { adminCsrf: 'token', Chart: class {
        constructor(canvas, config) { this.config = config; charts.push(this); }
        destroy() { this.destroyed = true; }
    } };
    vm.runInNewContext(fs.readFileSync(new URL('./admin-stats.js', import.meta.url), 'utf8'), {
        window, URLSearchParams,
        document: { getElementById: id => id === 'admin-stats' && root, createElement: () => new Element() },
        fetch: (url, options) => new Promise(resolve => requests.push({ url, options,
            reply: data => resolve({ ok: !!data, json: async () => data }) }))
    });
    return { root, requests, charts, load: window.loadStatistics };
}

const totals = { visitors: 13, views: 42, bots: 8 };
const sample = {
    period: '7', asOf: '2026-03-01 10:00:00', startDate: '2026-02-21',
    today: totals, yesterday: totals, allTime: totals, current: totals, previous: totals,
    trend: [{ date: '2026-03-01', ...totals }], pages: [{ label: '<svg onload=bad()>', count: 42 }],
    sources: [], devices: [], os: []
};

test('POST contract, literal labels, partial comparisons and distinct chart metrics', async () => {
    const { load, requests, charts, root } = setup();
    const pending = load();
    const { url, options, reply } = requests[0];
    assert.equal(url, '/DKEngine/ajax.php?v=2');
    assert.equal(options.method, 'POST');
    assert.equal(options.headers['X-CSRF-Token'], 'token');
    assert.equal(String(options.body), 'action=get_visitor_stats&period=7');
    reply(sample);
    await pending;
    assert.ok(root.find(sample.pages[0].label));
    assert.match(root.text, /직전 7일 기록 부족/);
    assert.match(root.text, /어제 13/);
    assert.match(root.text, /봇 요청 8건/);
    assert.deepEqual(Array.from(charts[0].config.data.datasets, d => d.data[0]), [13, 42]);
    const refresh = root.find('새로고침').click();
    requests[1].reply({ ...sample, startDate: '2026-02-16' });
    await refresh;
    assert.ok(charts[0].destroyed);
    assert.equal(root.find('새로고침').parentNode.parentNode.className, 'vs-head');
    assert.match(root.text, /직전 7일 13/);
});

test('latest period wins over delayed responses, retry handles empty logs', async () => {
    const { load, requests, root } = setup();
    const initial = load();
    const month = root.find('30일').click();
    const year = root.find('12개월').click();
    assert.equal(requests[2].options.body.get('period'), '12m');
    requests[2].reply(null);
    requests[1].reply({ ...sample, period: '30' });
    requests[0].reply(sample);
    await Promise.all([initial, month, year]);
    const retry = root.find('다시 시도').click();
    requests[3].reply({ ...sample, period: '12m', startDate: null });
    await retry;
    assert.match(root.text, /아직 방문 기록이 없습니다/);
});
