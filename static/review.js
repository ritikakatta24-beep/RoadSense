(function () {
  const realFetch = window.fetch.bind(window);
  const JOB = (document.cookie.match(/(?:^|; )rs_job=([^;]+)/) || [])[1]; const KEY = JOB ? 'rs_review_v1_' + JOB : 'rs_review_v1';
  const parse = t => {
    const L = t.trim().split('\n');
    const h = L[0].split(',').map(s => s.trim());
    return { head: h, rows: L.slice(1).filter(l => l.trim()).map(l => {
      const v = l.split(','); const o = {};
      h.forEach((k, i) => o[k] = (v[i] || '').trim());
      return o; }) };
  };
  const loadLocal = () => { try { return JSON.parse(localStorage.getItem(KEY)) || {}; } catch (e) { return {}; } };
  const R = window.RS_REVIEW = { head: [], all: [], fileState: {}, state: {}, counts: {}, rejected: [], csv: '', ready: null };

  R.recompute = function () {
    R.state = Object.assign({}, R.fileState, loadLocal());
    const kept = [];
    R.rejected = [];
    const c = { total: R.all.length, confirmed: 0, corrected: 0, rejected: 0, pending: 0 };
    R.all.forEach(orig => {
      const s = R.state[orig.track_id];
      const r = Object.assign({}, orig);
      if (!s || !s.status || s.status === 'pending') { c.pending++; kept.push(r); return; }
      if (s.status === 'rejected') { c.rejected++; R.rejected.push({ track_id: orig.track_id, type: orig.type, reason: s.reason }); return; }
      if (s.status === 'corrected' && s.corrected_type) { c.corrected++; r.type = s.corrected_type; }
      else c.confirmed++;
      kept.push(r);
    });
    c.kept = kept.length;
    R.counts = c;
    R.csv = [R.head.join(',')].concat(kept.map(r => R.head.map(k => r[k]).join(','))).join('\n');
  };

  R.set = function (id, entry) {
    const l = loadLocal(); l[id] = entry;
    try { localStorage.setItem(KEY, JSON.stringify(l)); } catch (e) {}
    R.recompute();
  };
  R.reset = function () { try { localStorage.removeItem(KEY); } catch (e) {} R.recompute(); };
  R.reviewCsv = function () {
    const rows = Object.keys(R.state).filter(id => R.state[id].status && R.state[id].status !== 'pending')
      .map(id => [id, R.state[id].status, (R.state[id].reason || '').replace(/,/g, ';'), R.state[id].corrected_type || ''].join(','));
    return ['track_id,status,reason,corrected_type'].concat(rows).join('\n') + '\n';
  };

  R.ready = (async () => {
    const rep = await realFetch('/data/report.csv', { cache: 'no-store' }).then(r => r.text());
    const rev = await realFetch('/data/review.csv', { cache: 'no-store' }).then(r => r.ok ? r.text() : '').catch(() => '');
    const p = parse(rep);
    R.head = p.head; R.all = p.rows;
    if (rev) parse(rev).rows.forEach(r => R.fileState[r.track_id] =
      { status: r.status, reason: r.reason || '', corrected_type: r.corrected_type || '' });
    R.recompute();
  })();

  window.fetch = function (url, opts) {
    if (typeof url === 'string' && url.split('?')[0] === '/data/report.csv') {
      return R.ready.then(() => new Response(R.csv, { headers: { 'Content-Type': 'text/csv' } }));
    }
    return realFetch(url, opts);
  };

  // ---- add a "Review" tab to the top bar of the other pages ----
  document.addEventListener('DOMContentLoaded', function () {
    if (location.pathname === '/review.html') return;
    const links = [...document.querySelectorAll('a[href="/"], a[href="/map.html"], a[href="/report.html"]')]
      .filter(a => a.closest('nav'));
    const report = links.find(a => new URL(a.href).pathname === '/report.html');
    const src = links.find(a => new URL(a.href).pathname !== location.pathname);
    if (!report || !src) return;
    const b = src.cloneNode(true);
    b.href = '/review.html';
    b.removeAttribute('aria-current');
    const icon = b.querySelector('.material-symbols-outlined');
    if (icon) icon.textContent = 'rule';
    const walker = document.createTreeWalker(b, NodeFilter.SHOW_TEXT);
    let n;
    while ((n = walker.nextNode())) {
      if (icon && icon.contains(n)) continue;
      if (n.textContent.trim()) { n.textContent = 'Review'; break; }
    }
    report.parentNode.insertBefore(b, report.nextSibling);
  });
})();

// ---- show the uploaded video's name and length instead of the demo text ----
window.addEventListener('load', async function () {
  const info = await (await fetch('/api/current')).json();
  if (!info.job) return;   // demo: keep the old text

  const name = info.name;
  const secs = Math.round(info.seconds) + ' s';
  // [old text, new text]
  const changes = [
    ['Bike video · rural road (83 s)', name + ' (' + secs + ')'],
    ['Bike video — Map & Statistics', name + ' — Map & Statistics'],
    ['Bike video · rural road', name],
    ['Rural road · 83 s analysed', secs + ' analysed'],
    ['an 83 s bike video', 'your uploaded video (' + secs + ')'],
    ['Bike video (01:23)', name + ' (' + secs + ')'],
    ['83 s · 30 fps', secs + ' · 30 fps']
  ];

  function replaceText() {
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    let node;
    while ((node = walker.nextNode())) {
      changes.forEach(([oldText, newText]) => {
        if (node.nodeValue.includes(oldText)) node.nodeValue = node.nodeValue.replace(oldText, newText);
      });
    }
  }
  replaceText();
  setTimeout(replaceText, 1500);   // again, for text that appears late
});
