document.addEventListener('click', async (event) => {
  if (event.target.closest('[data-print-report]')) {
    // Printing waits for the actual Arabic font, so the preview and paper match.
    await document.fonts.ready;
    window.print();
  }
});
document.querySelectorAll('#orders tbody tr').forEach((row) => {
  const reference = row.firstElementChild?.textContent;
  const target = row.dataset.drillTarget || (reference && 'order-' + reference);
  const detail = target && document.getElementById(target);
  if (!detail) return;
  const link = document.createElement('a');
  link.href = '#' + target;
  link.textContent = reference;
  link.addEventListener('click', () => { detail.open = true; });
  row.firstElementChild.replaceChildren(link);
});

// A previously opened online report must lose access along with the work session.
// Offline/file document rendering has no authenticated browser session to poll.
if (/^https?:$/.test(location.protocol)) {
  (() => {
    let revoked = false, scope = null, pending = null, accessExpiry;
    const style = document.createElement('style');
    style.textContent = 'html[data-report-access-pending] body{visibility:hidden!important;pointer-events:none!important}';
    document.head.append(style);
    const mask = () => document.documentElement.setAttribute('data-report-access-pending', '');
    const clear = () => document.documentElement.removeAttribute('data-report-access-pending');
    function revoke() {
      revoked = true;
      clearTimeout(accessExpiry);
      clearInterval(timer);
      const message = document.createElement('p');
      message.textContent = 'انتهى تصريح الدخول. سجّل الدخول بحساب مخوّل.';
      const link = document.createElement('a');
      link.href = '/ops'; link.textContent = 'الدخول';
      document.body.replaceChildren(message, link);
      clear();
    }
    async function check() {
      if (pending || revoked || document.hidden || window.navigator?.onLine === false) return;
      const controller = pending = new AbortController();
      const started = Date.now();
      const timeout = setTimeout(() => controller.abort(), 5000);
      const current = () => pending === controller && !document.hidden && !revoked;
      try {
        const response = await fetch('/api/session', {credentials:'same-origin', cache:'no-store',
          headers:{'Accept':'application/json','X-KPS-Context':'work'}, signal:controller.signal});
        if (!current()) return;
        if (response.status === 401 || response.status === 403) { revoke(); return; }
        if (!response.ok) throw Error('Access check unavailable');
        const session = await response.json();
        if (!current()) return;
        const user = session.user;
        if (!user?.id || user.active === false || user.role === 'customer' || !session.csrf_token || session.reauthentication_required) { revoke(); return; }
        const nextScope = JSON.stringify([user.id,user.role,user.brand_id,user.branch_ids,user.effective_permissions,user.operations_brands,user.central_operations,user.delivery_context]);
        if (scope !== null && scope !== nextScope) { revoke(); return; }
        const remaining = 8000 - (Date.now() - started);
        if (remaining <= 0 || controller.signal.aborted) { mask(); return; }
        scope = nextScope;
        clearTimeout(accessExpiry);
        accessExpiry = setTimeout(mask, remaining);
        clear();
      } catch { if (current()) mask(); }
      finally { clearTimeout(timeout); if (pending === controller) pending = null; }
    }
    function pause() {
      if (revoked) return;
      mask();
      clearTimeout(accessExpiry);
      pending?.abort(); pending = null;
    }
    function resume() { pause(); void check(); }
    document.addEventListener('visibilitychange', () => document.hidden ? pause() : resume());
    window.addEventListener('pagehide', pause);
    window.addEventListener('pageshow', event => { if (event.persisted) resume(); });
    window.addEventListener('online', resume);
    window.addEventListener('offline', pause);
    const timer = setInterval(check, 5000);
    resume();
  })();
}
