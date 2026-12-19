(() => {
    const drawer = document.querySelector('#workspace-menu');
    if (!drawer) return;

    const mobile = window.matchMedia('(max-width: 960px)');
    const trigger = document.querySelector('.mobile-menu-btn');
    const close = drawer.querySelector('.drawer-close');
    const background = document.querySelectorAll('.mobile-topbar, main.app-main');
    drawer.querySelector('.sidebar-link.active')?.setAttribute('aria-current', 'page');

    function toggle(open, restore = true) {
        document.body.classList.toggle('sidebar-open', open);
        trigger.setAttribute('aria-expanded', String(open));
        drawer.inert = mobile.matches && !open;
        background.forEach(element => { element.inert = open; });
        if (open) close.focus();
        else if (restore && mobile.matches) trigger.focus();
    }

    trigger.addEventListener('click', () => toggle(true));
    close.addEventListener('click', () => toggle(false));
    document.querySelector('.sidebar-overlay').addEventListener('click', () => toggle(false));
    drawer.addEventListener('keydown', event => {
        if (event.key === 'Escape' && mobile.matches) {
            event.preventDefault();
            toggle(false);
        }
    });
    mobile.addEventListener('change', () => toggle(false, drawer.contains(document.activeElement)));
    window.addEventListener('pageshow', () => toggle(false, false));
    toggle(false, false);
})();
