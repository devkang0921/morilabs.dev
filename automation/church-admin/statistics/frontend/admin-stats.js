(() => {
    'use strict';

    const periods = { '7': '7일', '30': '30일', '12m': '12개월' };
    const number = new Intl.NumberFormat('ko-KR');
    let period = '7';
    let request = 0;
    let chart;
    let panel;
    let switches;
    let toolbar;

    function node(tag, className, text) {
        const el = document.createElement(tag);
        if (className) el.className = className;
        if (text !== undefined) el.textContent = text;
        return el;
    }

    function icon(name) {
        const el = node('i', `bi bi-${name}`);
        el.setAttribute('aria-hidden', 'true');
        return el;
    }

    function heading(text, symbol) {
        const title = node('h3');
        title.append(icon(symbol), text);
        return title;
    }

    function button(text, action) {
        const el = node('button', '', text);
        el.type = 'button';
        el.addEventListener('click', action);
        return el;
    }

    function setup(root) {
        toolbar = node('div', 'vs-toolbar');
        const group = node('div', 'vs-periods');
        group.setAttribute('role', 'group');
        group.setAttribute('aria-label', '조회 기간');
        switches = Object.entries(periods).map(([value, label]) => {
            const control = button(label, () => {
                period = value;
                return loadStatistics();
            });
            group.append(control);
            return [value, control];
        });
        const refresh = button('새로고침', loadStatistics);
        refresh.prepend(icon('arrow-clockwise'));
        toolbar.append(group, refresh);
        panel = node('div', 'vs-panel');
        root.replaceChildren(node('h2', '', '방문 통계'), panel);
    }

    function notice(text, retry = false) {
        const el = node('div', 'vs-notice', text);
        el.setAttribute('role', retry ? 'alert' : 'status');
        if (retry) el.append(button('다시 시도', loadStatistics));
        return el;
    }

    // Use the server's calendar date, independent of the admin's browser timezone.
    function comparison(data, days) {
        const date = new Date(data.asOf.slice(0, 10) + 'T00:00:00Z');
        if (days === '12m') date.setUTCMonth(date.getUTCMonth() - 23, 1);
        else date.setUTCDate(date.getUTCDate() - (2 * Number(days) - 1));
        const full = data.startDate && data.startDate <= date.toISOString().slice(0, 10);
        return { label: days === '1' ? '어제' : `직전 ${periods[days]}`, full };
    }

    function reference(compare, value) {
        return `${compare.label} ${compare.full ? number.format(value) : '기록 부족'}`;
    }

    function summary(title, symbol, totals, previous, compare) {
        const card = node('section', 'vs-card vs-summary');
        card.append(heading(title, symbol));
        for (const [key, label] of [['visitors', '순방문자'], ['views', '조회수']]) {
            const metric = node('div', `vs-${key}`);
            metric.append(node('span', '', label), node('strong', '', number.format(totals[key])));
            if (compare) metric.append(node('small', '', reference(compare, previous[key])));
            card.append(metric);
        }
        return card;
    }

    function ranking(title, symbol, rows) {
        const card = node('section', 'vs-card');
        card.append(heading(title, symbol));
        if (!rows.length) {
            card.append(notice('집계된 항목이 없습니다.'));
            return card;
        }
        const list = node('ol', 'vs-list');
        const sorted = [...rows].sort((a, b) => b.count - a.count);
        for (const { label, count } of sorted) {
            const row = node('li');
            const bar = node('span', 'vs-bar');
            const fill = node('span');
            fill.style.width = `${100 * count / (sorted[0].count || 1)}%`;
            bar.append(fill);
            row.append(node('bdi', '', label || '알 수 없음'), node('strong', '', number.format(count)), bar);
            list.append(row);
        }
        card.append(list);
        return card;
    }

    function drawTrend(container, trend) {
        const canvas = node('canvas');
        canvas.setAttribute('aria-hidden', 'true');
        const accessibleData = node('div', 'vs-chart-data');
        const table = node('table');
        accessibleData.append(table);
        const header = table.createTHead().insertRow();
        for (const title of ['날짜', '순방문자', '조회수', '봇 요청']) header.append(node('th', '', title));
        const body = table.createTBody();
        for (const point of trend) {
            const row = body.insertRow();
            row.append(node('th', '', point.date));
            for (const key of ['visitors', 'views', 'bots']) row.append(node('td', '', number.format(point[key])));
        }
        container.append(canvas, accessibleData);
        try {
            chart = new window.Chart(canvas, {
                type: 'line',
                data: {
                    labels: trend.map(p => period === '12m' ? p.date : p.date.slice(5).replace('-', '/')),
                    datasets: [
                        { label: '순방문자', data: trend.map(p => p.visitors), borderColor: '#205ed5', backgroundColor: '#205ed51a', fill: true },
                        { label: '조회수', data: trend.map(p => p.views), borderColor: '#008477', borderDash: [6, 3] }
                    ]
                },
                options: {
                    responsive: true, maintainAspectRatio: false, animation: false,
                    interaction: { mode: 'index', intersect: false },
                    elements: { line: { borderWidth: 2.5 }, point: { radius: trend.length > 14 ? 0 : 3, hoverRadius: 5 } },
                    plugins: { legend: { display: false } },
                    scales: {
                        x: { grid: { display: false }, ticks: { maxTicksLimit: 8, maxRotation: 0 } },
                        y: { beginAtZero: true, ticks: { precision: 0, maxTicksLimit: 6 }, grid: { color: '#edf1f6' } }
                    }
                }
            });
        } catch {
            canvas.remove();
            container.className = 'vs-table-fallback';
            accessibleData.className = '';
        }
    }

    function render(data) {
        const range = `최근 ${periods[period]}`;
        const info = node('div', 'vs-info', `${data.asOf} 기준 · 오늘 포함, 집계 중`);
        if (!data.startDate) {
            panel.replaceChildren(info, toolbar, notice('아직 방문 기록이 없습니다.'));
            return;
        }
        const compare = comparison(data, period);
        const cards = node('div', 'vs-cards');
        cards.append(
            summary('오늘', 'sun', data.today, data.yesterday, comparison(data, '1')),
            summary(range, 'calendar3', data.current, data.previous, compare),
            summary('전체 누적', 'layers', data.allTime)
        );
        cards.lastElementChild.append(node('small', '', `${data.startDate}부터`));
        const note = node('div', 'vs-info', '순방문자는 각 기간 내 중복을 제외한 IP 수입니다. 비교 기준은 종료된 전체 기간입니다.');
        const trend = node('section', 'vs-card');
        const head = node('div', 'vs-head');
        head.append(heading(`${range} ${period === '12m' ? '월별' : '일별'} 추이`, 'graph-up'),
            node('span', 'vs-unique', '순방문자'), node('span', 'vs-hits', '조회수'), toolbar);
        const plot = node('div', 'vs-plot');
        const bots = node('div', 'vs-bots');
        bots.append(icon('robot'), `${range} 봇 요청`, node('strong', '', `${number.format(data.current.bots)}건`),
            node('small', '', reference(compare, data.previous.bots)));
        const active = data.current.views || data.current.visitors;
        trend.append(head, active && data.trend.length ? plot : notice('이 기간에 방문 기록이 없습니다.'), bots);
        const lists = node('div', 'vs-lists');
        if (active) lists.append(ranking('인기 페이지', 'file-earmark-text', data.pages),
            ranking('유입 경로', 'box-arrow-in-right', data.sources),
            ranking('기기', 'phone', data.devices), ranking('운영체제', 'display', data.os));
        const clicks = node('div', 'vs-lists');
        for (const [key, label] of [['menus','메인 메뉴 클릭'],['content','콘텐츠 클릭']]) {
            const rows = data.clicks?.[key];
            if (!rows) continue;
            const total = rows.reduce((n, row) => n + row.count, 0);
            clicks.append(ranking(`${label} · ${number.format(total)}회`, 'hand-index-thumb', rows));
        }
        panel.replaceChildren(info, cards, note, trend, clicks, lists);
        if (active && data.trend.length) drawTrend(plot, data.trend);
    }

    async function loadStatistics() {
        const root = document.getElementById('admin-stats');
        if (!root) return;
        if (panel?.parentNode !== root) setup(root);
        const id = ++request;
        for (const [value, control] of switches) control.setAttribute('aria-pressed', String(period === value));
        if (!panel.querySelector?.('.vs-plot')) panel.replaceChildren(toolbar, notice('통계를 불러오는 중입니다…'));
        panel.setAttribute('aria-busy', 'true');
        try {
            const response = await fetch('/DKEngine/ajax.php?v=2', {
                method: 'POST',
                headers: { 'X-CSRF-Token': window.adminCsrf, 'Content-Type': 'application/x-www-form-urlencoded' },
                body: new URLSearchParams({ action: 'get_visitor_stats', period })
            });
            if (!response.ok) throw new Error('HTTP error');
            const data = await response.json();
            if (id !== request) return;
            if (data.period !== period || !data.asOf || data.startDate === undefined) throw new Error('Invalid statistics');
            chart?.destroy();
            chart = null;
            render(data);
        } catch {
            if (id === request) panel.replaceChildren(toolbar, notice('통계를 불러오지 못했습니다.', true));
        } finally {
            if (id === request) panel.setAttribute('aria-busy', 'false');
        }
    }

    window.loadStatistics = loadStatistics;
})();
