(() => {
    const links = new Map([
        ['/', 'home'], ['/index', 'home'], ['/#youtube', 'youtube'], ['/#map', 'map'],
        ['/thechurch','thechurch'], ['/gallery','gallery'], ['/app','app']
    ]);
    const external = new Map([['www.youtube.com','yt'],['www.instagram.com','ig'],
        ['blog.naver.com','blog'],['lhm.kr','lhm']]);
    function category(target) {
        const item = target.closest('[data-bs-target],a[href]');
        if (!item) return;
        const id = item.getAttribute('data-bs-target')?.slice(1);
        if (id) return /^(modal-([1-9]|1[012])|seminaCollapse)$/.test(id) ? id : null;
        if (item.getAttribute('onclick')?.includes('openRssModal')) return 'rss';
        const url = new URL(item.href, location.href);
        if (url.hostname === 'www.youtube.com' && url.pathname.startsWith('/embed/')) {
            return item.closest('[id^="swiper-"]')?.id;
        }
        if (url.origin !== location.origin) return external.get(url.hostname);
        return links.get(url.pathname.replace(/\.php$/, '') + url.hash);
    }
    document.addEventListener('click', event => {
        if (!event.isTrusted || !(event.target instanceof Element)) return;
        const key = category(event.target);
        if (!key) return;
        fetch('/DKEngine/index-clicks.php', {
            method:'POST', credentials:'omit', referrerPolicy:'no-referrer', keepalive:true,
            headers:{'X-Index-Click':'1'}, body:new URLSearchParams({key})
        }).catch(() => {});
    }, true);
})();
