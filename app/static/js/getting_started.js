(() => {
    const invite = document.querySelector('.team-invite');
    if (invite) {
        const text = invite.querySelector('textarea');
        const status = invite.querySelector('[role=status]');
        const code = invite.querySelector('.invite-chip-code').textContent;
        const message = text.value;
        async function copy(full) {
            text.hidden = true;
            try {
                await navigator.clipboard.writeText(full ? message : code);
                status.textContent = full ? 'Invitation copied. Send it privately.' : 'Invite code copied.';
            } catch {
                text.value = full ? message : code;
                text.hidden = false;
                text.select();
                status.textContent = 'Copy the selected text manually.';
            }
        }
        invite.querySelector('[data-copy-code]').onclick = () => copy(false);
        invite.querySelector('[data-copy-invite]').onclick = () => copy(true);
    }

    const guide = document.querySelector('.start-guide');
    if (!guide) return;
    const key = 'hiveflow.tour.v1.' + guide.dataset.user;
    const steps = [...guide.querySelectorAll('.start-steps button')];
    const next = guide.querySelector('[data-next]');
    const back = guide.querySelector('[data-back]');
    let current = 0;

    function show(index) {
        current = index;
        steps.forEach((button, i) => {
            button.setAttribute('aria-pressed', String(i === current));
            document.getElementById(button.getAttribute('aria-controls')).hidden = i !== current;
        });
        back.disabled = current === 0;
        next.textContent = current === steps.length - 1 ? 'Finish' : 'Next';
    }

    function close() {
        guide.open = false;
        guide.querySelector('summary').focus();
    }

    // Store only a per-account dismissal flag on this browser.
    try {
        if (localStorage.getItem(key)) guide.open = false;
    } catch { /* Storage is optional. */ }
    guide.addEventListener('toggle', () => {
        if (!guide.open) {
            try { localStorage.setItem(key, 'closed'); } catch { /* Private mode. */ }
        }
    });
    steps.forEach((button, index) => button.onclick = () => show(index));
    guide.querySelector('[data-skip]').onclick = close;
    back.onclick = () => show(current - 1);
    next.onclick = () => current === steps.length - 1 ? close() : show(current + 1);
    guide.querySelector('.start-steps').hidden = false;
    guide.querySelector('.start-controls').hidden = false;
    show(Math.max(0, steps.findIndex(button => button.dataset.done === '0')));

    const title = document.querySelector('#new-task input[name=title]');
    if (title) {
        function focusTask() {
            guide.open = false;
            title.focus({preventScroll:true});
            title.scrollIntoView({block:'center'});
        }
        if (location.hash === '#new-task') focusTask();
        guide.querySelector('#step-1 a').onclick = event => {
            if (location.search || event.ctrlKey || event.metaKey) return;
            event.preventDefault();
            focusTask();
        };
    }
})();
