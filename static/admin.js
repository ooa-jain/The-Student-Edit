/* Student Pulse admin. All data is escaped with esc() before it is put in HTML. */
(function () {
  'use strict';
  var $ = function (id) { return document.getElementById(id); };
  var ME = null, TAB = 'ins', RPAGE = 1, APAGE = 1, QLOADED = false;

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function when(iso) {
    if (!iso) return '';
    var d = new Date(iso);
    return d.toLocaleString('en-IN', { timeZone: 'Asia/Kolkata', day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' });
  }
  function toast(t) { var e = $('toast'); e.textContent = t; e.classList.add('show'); clearTimeout(toast.t); toast.t = setTimeout(function () { e.classList.remove('show'); }, 2600); }

  function api(path, opts) {
    opts = opts || {};
    var h = { 'X-Requested-With': 'pulse-admin' };
    if (opts.body) h['Content-Type'] = 'application/json';
    return fetch('/api/admin' + path, { method: opts.method || 'GET', headers: h, credentials: 'same-origin',
      body: opts.body ? JSON.stringify(opts.body) : undefined })
      .then(function (r) {
        if (r.status === 401 && path !== '/login' && path !== '/me') { view('login'); throw new Error('Please sign in'); }
        return r.json().catch(function () { return {}; }).then(function (j) {
          if (!r.ok) { var m = j.detail; throw new Error(typeof m === 'string' ? m : 'Something went wrong (' + r.status + ')'); }
          return j;
        });
      });
  }

  function filters() {
    var p = new URLSearchParams();
    if ($('fQ').value.trim()) p.set('q', $('fQ').value.trim());
    if ($('fFrom').value) p.set('date_from', $('fFrom').value);
    if ($('fTo').value) p.set('date_to', $('fTo').value);
    return p;
  }

  /* ---------------- views ---------------- */
  function view(v) {
    $('loginView').hidden = v !== 'login'; $('pwView').hidden = v !== 'pw'; $('appView').hidden = v !== 'app';
    $('who').hidden = v === 'login';
    if (v === 'login') setTimeout(function () { $('loginForm').username.focus(); }, 0);
  }
  function signedIn(me) {
    ME = me; $('whoName').textContent = me.name + ' · ' + me.role;
    document.querySelectorAll('[data-admin]').forEach(function (b) { b.hidden = me.role !== 'admin'; });
    if (me.must_change) { view('pw'); return; }
    view('app'); tab(TAB);
  }

  function tab(t) {
    TAB = t;
    document.querySelectorAll('#tabs button').forEach(function (b) { b.classList.toggle('on', b.dataset.tab === t); });
    document.querySelectorAll('[data-view]').forEach(function (s) { s.hidden = s.dataset.view !== t; });
    $('filters').hidden = ['ins', 'users', 'audit', 'acct', 'drafts', 'supp'].indexOf(t) > -1;
    ({ ins: loadInsights, dash: loadDash, resp: loadResp, ques: loadQuestions, supp: loadSupport, drafts: loadDrafts, users: loadUsers, audit: loadAudit }[t] || function () {})();
  }

  function bar(label, val, max, shown, color) {
    var pct = max ? Math.round(val / max * 100) : 0;
    return '<div class="bar"><span class="lbl" title="' + esc(label) + '">' + esc(label) + '</span><span class="trk"><i style="width:' + pct + '%' +
      (color ? ';background:' + color : '') + '"></i></span><span class="val">' + esc(shown == null ? val : shown) + '</span></div>';
  }

  /* ---------------- insights + share link ---------------- */
  var INS = null, INS_OPTS = {
    named: true,
    api: function (p) { return api('/insights' + p); },
    active: function () { return TAB === 'ins' && !$('appView').hidden; },
    onData: function (d) { shareBar(d.share); }
  };
  function loadInsights() {
    INS_OPTS.onAddRound = INS_OPTS.onDeleteRound = null;
    if (ME && ME.role === 'admin') {
      INS_OPTS.onAddRound = function (name, start) {
        if (!name || !start) return;
        api('/insights/rounds', { method: 'POST', body: { name: name, start: start } })
          .then(function () { toast('Round added'); INS.reload(); }).catch(function (e) { toast(e.message); });
      };
      INS_OPTS.onDeleteRound = function (id) {
        if (!confirm('Remove this round? No responses are deleted; they are just no longer grouped under it.')) return;
        api('/insights/rounds/' + encodeURIComponent(id), { method: 'DELETE' })
          .then(function () { toast('Round removed'); INS.reload(); }).catch(function (e) { toast(e.message); });
      };
    }
    if (INS) INS.reload(); else INS = Insights.mount($('insOut'), INS_OPTS);
  }
  function copyText(t) {
    if (navigator.clipboard && window.isSecureContext) return navigator.clipboard.writeText(t);
    var i = document.createElement('textarea'); i.value = t; document.body.appendChild(i); i.select();
    try { document.execCommand('copy'); } finally { i.remove(); }
    return Promise.resolve();
  }
  function shareBar(s) {
    if (s) s = { url: location.origin + new URL(s.url).pathname };   // the address the admin is really using (behind nginx/Cloudflare)
    var el = $('shareBar'), admin = ME && ME.role === 'admin';
    var ic = '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><circle cx="18" cy="5.5" r="2.5"/><circle cx="6" cy="12" r="2.5"/><circle cx="18" cy="18.5" r="2.5"/><path d="m8.2 10.8 7.6-4.1M8.2 13.2l7.6 4.1"/></svg>';
    if (s) {
      el.innerHTML = '<span class="t">' + ic + 'Share link on</span><input id="shareUrl" readonly value="' + esc(s.url) + '" aria-label="Share link">' +
        '<button class="btn small" id="shareCopy" type="button">Copy link</button>' +
        '<a class="btn small ghost" href="' + esc(s.url) + '" target="_blank" rel="noopener">Open</a>' +
        (admin ? '<button class="btn small ghost" id="shareNew" type="button">New link</button><button class="btn small ghost" id="shareOff" type="button">Turn off</button>' : '');
      $('shareCopy').onclick = function () { copyText(s.url).then(function () { toast('Link copied. Anyone with it can see this analysis, without names.'); }); };
      $('shareUrl').onclick = function () { this.select(); };
    } else {
      el.innerHTML = '<span class="t">' + ic + 'Share analysis</span><span class="muted">' +
        (admin ? 'Create a read-only link to the overview and the individual analysis. Students appear as numbers; names, contacts and written answers are not included. You can turn it off any time.'
               : 'No share link yet. Ask an admin to create one.') + '</span>' +
        (admin ? '<button class="btn small" id="shareNew" type="button">Create share link</button>' : '');
    }
    if ($('shareNew')) $('shareNew').onclick = function () {
      if (s && !confirm('Make a new link? The current link will stop working.')) return;
      api('/insights/share', { method: 'POST' }).then(function (r) {
        shareBar({ url: r.url }); copyText(r.url).then(function () { toast('Share link created and copied'); });
      }).catch(function (e) { toast(e.message); });
    };
    if ($('shareOff')) $('shareOff').onclick = function () {
      if (!confirm('Turn off the share link? Anyone who has it will no longer see the analysis.')) return;
      api('/insights/share', { method: 'DELETE' }).then(function () { shareBar(null); toast('Share link turned off'); }).catch(function (e) { toast(e.message); });
    };
  }

  /* ---------------- dashboard ---------------- */
  function loadDash() {
    api('/dashboard?' + filters()).then(function (d) {
      var k = d.kpis;
      var cards = [
        ['Responses', k.responses, 'var(--orange)'],
        ['Today', k.today == null ? '–' : k.today, 'var(--gold)'],
        ['Started', k.started, 'var(--navy-2)'],
        ['Finish rate', k.completion_rate == null ? '–' : k.completion_rate + '%', 'var(--maroon)'],
        ['Median minutes', k.median_minutes == null ? '–' : k.median_minutes, 'var(--orange)'],
        ['New counsellor requests', k.support_new + ' / ' + k.support_total, 'var(--warn)']
      ];
      $('kpis').innerHTML = cards.map(function (c) { return '<div class="kpi" style="--k:' + c[2] + '"><b>' + esc(c[1]) + '</b><span>' + esc(c[0]) + '</span></div>'; }).join('');
      var maxD = Math.max.apply(null, d.daily.map(function (x) { return x.count; }).concat(1));
      $('daily').innerHTML = d.daily.map(function (x) { return '<div style="height:' + (x.count / maxD * 100) + '%" data-t="' + esc(x.date + ': ' + x.count) + '"></div>'; }).join('');
      $('dailyX').innerHTML = '<span>' + esc(d.daily[0].date) + '</span><span>' + esc(d.daily[d.daily.length - 1].date) + '</span>';
      var top = d.funnel.length ? d.funnel[0].reached : 0;
      $('funnel').innerHTML = d.funnel.map(function (f) { return bar(f.step + '. ' + f.title, f.reached, top); }).join('') +
        bar('Submitted', d.submitted, top, null, 'var(--navy)');
      $('blocks').innerHTML = d.blocks.length ? d.blocks.map(function (b) { return bar(b.title, b.mean, 5, b.mean.toFixed(2), 'var(--navy-2)'); }).join('') : '<p class="muted">No responses yet.</p>';
      var maxP = d.programmes.length ? d.programmes[0].count : 1;
      $('progs').innerHTML = d.programmes.map(function (p) { return bar(p.programme, p.count, maxP); }).join('') || '<p class="muted">No responses yet.</p>';
      var dev = Object.keys(d.devices), maxV = Math.max.apply(null, dev.map(function (x) { return d.devices[x]; }).concat(1));
      $('devices').innerHTML = dev.map(function (x) { return bar(x, d.devices[x], maxV, null, 'var(--maroon)'); }).join('') || '<p class="muted">–</p>';
      var b = $('suppBadge'); b.hidden = !k.support_new; b.textContent = k.support_new;
    }).catch(function (e) { toast(e.message); });
  }

  /* ---------------- responses ---------------- */
  function loadResp() {
    var p = filters(); p.set('page', RPAGE); if ($('fSupport').checked) p.set('support', 'yes');
    api('/responses?' + p).then(function (d) {
      $('respCount').textContent = d.total + ' response' + (d.total === 1 ? '' : 's');
      $('respRows').innerHTML = d.items.map(function (r) {
        return '<tr><td>' + esc(when(r.submitted_at)) + '</td><td><b>' + esc(r.name) + '</b></td><td>' + esc(r.programme) + '</td><td class="num">' +
          esc(r.minutes == null ? '' : r.minutes) + '</td><td>' + esc(r.device || '') + '</td><td>' + (r.support ? '<span class="pill-s ' + esc(r.support) + '">' + esc(r.support) + '</span>' : '') +
          '</td><td><button class="linkbtn" data-open="' + esc(r.id) + '">View</button>' +
          (ME.role === 'admin' ? ' &nbsp;<button class="linkbtn danger" data-del="' + esc(r.id) + '" data-name="' + esc(r.name) + '">Delete</button>' : '') + '</td></tr>';
      }).join('') || '<tr><td colspan="7" class="muted">No responses match.</td></tr>';
      pager($('respPager'), RPAGE, Math.ceil(d.total / d.size), function (n) { RPAGE = n; loadResp(); });
    }).catch(function (e) { toast(e.message); });
  }

  function pager(el, page, pages, go) {
    if (pages <= 1) { el.innerHTML = ''; return; }
    el.innerHTML = '<button class="btn small ghost" ' + (page <= 1 ? 'disabled' : '') + ' data-p="' + (page - 1) + '">Prev</button><span>Page ' + page + ' of ' + pages +
      '</span><button class="btn small ghost" ' + (page >= pages ? 'disabled' : '') + ' data-p="' + (page + 1) + '">Next</button>';
    el.onclick = function (e) { var b = e.target.closest('[data-p]'); if (b && !b.disabled) go(+b.dataset.p); };
  }

  function openResponse(id) {
    api('/responses/' + id).then(function (r) {
      $('dTitle').textContent = r.name + ' · ' + r.programme;
      var secs = r.section_seconds.map(function (s, i) { return s ? esc(r.sections[i]) + ' ' + Math.round(s / 6) / 10 + ' min' : ''; }).filter(Boolean).join(' · ');
      var sup = r.support && r.support.requested ? '<p class="note"><b>Counsellor requested.</b> Contact: ' + esc(r.support.contact) + ' · Status: ' + esc(r.support.status) +
        (r.support.note ? ' · Note: ' + esc(r.support.note) : '') + '</p>' : '';
      $('dBody').innerHTML = '<p class="muted small">Submitted ' + esc(when(r.submitted_at)) + (r.started_at ? ' · started ' + esc(when(r.started_at)) : '') +
        (r.minutes ? ' · ' + esc(r.minutes) + ' min' : '') + ' · ' + esc(r.meta.device || '') + '</p>' +
        (secs ? '<p class="muted small">Time per section: ' + secs + '</p>' : '') + sup +
        '<dl class="qa">' + r.answers.map(function (a) { return '<dt>' + esc(a.q) + '</dt><dd>' + (a.a ? esc(a.a) : '<span class="muted">–</span>') + '</dd>'; }).join('') + '</dl>';
      $('detail').showModal();
    }).catch(function (e) { toast(e.message); });
  }

  /* ---------------- question explorer ---------------- */
  function loadQuestions() {
    if (QLOADED) { loadQuestion(); return; }
    api('/questions').then(function (qs) {
      var groups = {}, html = '';
      qs.forEach(function (q) { var g = q.group || 'Questions'; (groups[g] = groups[g] || []).push(q); });
      Object.keys(groups).forEach(function (g) {
        html += '<optgroup label="' + esc(g) + '">' + groups[g].map(function (q) { return '<option value="' + esc(q.code) + '">' + esc(q.text.slice(0, 110)) + '</option>'; }).join('') + '</optgroup>';
      });
      $('qSel').innerHTML = html || '<option value="">No responses yet</option>';
      QLOADED = qs.length > 0; loadQuestion();
    }).catch(function (e) { toast(e.message); });
  }
  function loadQuestion() {
    var c = $('qSel').value; if (!c) { $('qOut').innerHTML = '<p class="muted">Questions appear once the first response is in.</p>'; return; }
    api('/questions/' + encodeURIComponent(c) + '?' + filters()).then(function (s) {
      var head = '<p class="muted small">' + esc(s.answered) + ' of ' + esc(s.total) + ' responses answered' + (s.mean != null ? ' · mean <b>' + esc(s.mean) + '</b>' : '') + '</p>';
      if (s.kind === 'text') {
        $('qOut').innerHTML = head + '<div class="texts">' + (s.texts.map(function (t) { return '<blockquote>' + esc(t.a) + '<small>' + esc(t.programme) + ' · ' + esc(when(t.at)) + '</small></blockquote>'; }).join('') || '<p class="muted">No answers yet.</p>') + '</div>';
        return;
      }
      var max = Math.max.apply(null, s.counts.map(function (x) { return x.count; }).concat(1));
      var base = s.kind === 'checkbox' ? s.answered : s.counts.reduce(function (a, x) { return a + x.count; }, 0);
      $('qOut').innerHTML = head + (s.kind === 'checkbox' ? '<p class="muted small">Students could pick more than one; % is of students who answered.</p>' : '') +
        s.counts.map(function (x) { return bar(x.value, x.count, max, x.count + ' · ' + (base ? Math.round(x.count / base * 100) : 0) + '%'); }).join('');
    }).catch(function (e) { toast(e.message); });
  }

  /* ---------------- counsellor requests ---------------- */
  function loadSupport() {
    var st = $('suppStatus').value;
    api('/support' + (st ? '?status=' + st : '')).then(function (list) {
      $('suppList').innerHTML = list.map(function (s) {
        return '<div class="supp"><div class="who"><b>' + esc(s.name) + '</b>' + esc(s.programme) + ' · ' + esc(when(s.submitted_at)) +
          '<div class="contact">' + esc(s.contact) + '</div></div><div><span class="pill-s ' + esc(s.status) + '">' + esc(s.status) + '</span>' +
          (s.updated_by ? '<div class="muted small">by ' + esc(s.updated_by) + ', ' + esc(when(s.updated_at)) + '</div>' : '') + '</div>' +
          '<form data-supp="' + esc(s.id) + '"><select name="status">' + ['new', 'contacted', 'closed'].map(function (o) { return '<option' + (o === s.status ? ' selected' : '') + '>' + o + '</option>'; }).join('') +
          '</select><input name="note" maxlength="2000" placeholder="Follow-up note" value="' + esc(s.note) + '"><button class="btn small" type="submit">Save</button>' +
          ' <button class="linkbtn" type="button" data-open="' + esc(s.id) + '">View answers</button></form></div>';
      }).join('') || '<p class="muted">No requests' + (st ? ' with this status' : '') + '.</p>';
    }).catch(function (e) { toast(e.message); });
  }

  /* ---------------- unfinished ---------------- */
  function loadDrafts() {
    api('/drafts').then(function (list) {
      $('draftRows').innerHTML = list.map(function (d) {
        return '<tr><td>' + esc(when(d.updated_at)) + '</td><td>' + (d.name ? '<b>' + esc(d.name) + '</b>' : '<span class="muted">not given yet</span>') + '</td><td>' + esc(d.programme) +
          '</td><td>' + esc(d.step_max + '. ' + d.section) + '</td><td class="num">' + esc(d.answered) + '</td><td>' + esc(d.device || '') + '</td></tr>';
      }).join('') || '<tr><td colspan="6" class="muted">No unfinished surveys.</td></tr>';
    }).catch(function (e) { toast(e.message); });
  }

  /* ---------------- users & audit ---------------- */
  function loadUsers() {
    api('/users').then(function (list) {
      $('userRows').innerHTML = list.map(function (u) {
        return '<tr><td><b>' + esc(u.username) + '</b></td><td>' + esc(u.name) + '</td><td>' + esc(u.role) + '</td><td>' + esc(when(u.last_login)) +
          (u.must_change ? ' <span class="pill-s">password not set</span>' : '') + '</td><td>' +
          (u.username === ME.username ? '<span class="muted small">you</span>' : '<button class="linkbtn" data-reset="' + esc(u.username) + '">Reset password</button> &nbsp;<button class="linkbtn danger" data-rmuser="' + esc(u.username) + '">Remove</button>') + '</td></tr>';
      }).join('');
    }).catch(function (e) { toast(e.message); });
  }
  function showPw(r) {
    var p = $('userPw'); p.hidden = false;
    p.innerHTML = 'Temporary password for <b>' + esc(r.username) + '</b>: <code>' + esc(r.password) + '</code><br><span class="small">Share it privately. It is shown only once; they must choose their own at first sign-in.</span>';
  }
  function loadAudit() {
    api('/audit?page=' + APAGE).then(function (d) {
      $('auditRows').innerHTML = d.items.map(function (a) { return '<tr><td>' + esc(when(a.at)) + '</td><td>' + esc(a.user) + '</td><td>' + esc(a.action.replace(/_/g, ' ')) + '</td><td class="small">' + esc(a.detail) + '</td></tr>'; }).join('');
      pager($('auditPager'), APAGE, Math.ceil(d.total / 50), function (n) { APAGE = n; loadAudit(); });
    }).catch(function (e) { toast(e.message); });
  }

  /* ---------------- events ---------------- */
  $('loginForm').addEventListener('submit', function (e) {
    e.preventDefault(); $('loginErr').textContent = '';
    api('/login', { method: 'POST', body: { username: this.username.value, password: this.password.value } })
      .then(function (me) { $('loginForm').reset(); signedIn(me); })
      .catch(function (er) { $('loginErr').textContent = er.message; });
  });
  function pwSubmit(form, err) {
    form.addEventListener('submit', function (e) {
      e.preventDefault(); $(err).textContent = '';
      api('/password', { method: 'POST', body: { current: form.current.value, new: form.new.value } })
        .then(function () { form.reset(); toast('Password saved'); ME.must_change = false; signedIn(ME); })
        .catch(function (er) { $(err).textContent = er.message; });
    });
  }
  pwSubmit($('pwForm'), 'pwErr'); pwSubmit($('pwForm2'), 'pwErr2');
  $('logout').onclick = function () { api('/logout', { method: 'POST' }).finally(function () { ME = null; view('login'); }); };
  $('tabs').addEventListener('click', function (e) { var b = e.target.closest('button[data-tab]'); if (b) tab(b.dataset.tab); });

  var deb;
  function refilter() { clearTimeout(deb); deb = setTimeout(function () { RPAGE = 1; tab(TAB); }, 300); }
  $('fQ').addEventListener('input', refilter); $('fFrom').addEventListener('change', refilter); $('fTo').addEventListener('change', refilter);
  $('fSupport').addEventListener('change', refilter);
  $('fClear').onclick = function () { $('fQ').value = $('fFrom').value = $('fTo').value = ''; refilter(); };
  $('qSel').addEventListener('change', loadQuestion);
  $('suppStatus').addEventListener('change', loadSupport);
  function download(kind) {
    var p = filters(); if (TAB === 'resp' && $('fSupport').checked) p.set('support', 'yes');
    location.href = '/api/admin/export.' + kind + '?' + p;
  }
  $('xXlsx').onclick = function () { download('xlsx'); };
  $('xCsv').onclick = function () { download('csv'); };
  $('dClose').onclick = function () { $('detail').close(); };

  document.addEventListener('click', function (e) {
    var t = e.target;
    if (t.dataset.open) openResponse(t.dataset.open);
    if (t.dataset.del && confirm('Delete the response from ' + t.dataset.name + '? This cannot be undone.')) {
      api('/responses/' + t.dataset.del, { method: 'DELETE' }).then(function () { toast('Response deleted'); loadResp(); }).catch(function (er) { toast(er.message); });
    }
    if (t.dataset.reset && confirm('Reset the password for ' + t.dataset.reset + '?')) {
      api('/users/' + encodeURIComponent(t.dataset.reset) + '/reset', { method: 'POST' }).then(function (r) { showPw(r); loadUsers(); }).catch(function (er) { toast(er.message); });
    }
    if (t.dataset.rmuser && confirm('Remove admin user ' + t.dataset.rmuser + '?')) {
      api('/users/' + encodeURIComponent(t.dataset.rmuser), { method: 'DELETE' }).then(function () { toast('User removed'); loadUsers(); }).catch(function (er) { toast(er.message); });
    }
  });
  document.addEventListener('submit', function (e) {
    var f = e.target;
    if (f.dataset.supp) {
      e.preventDefault();
      api('/support/' + f.dataset.supp, { method: 'PATCH', body: { status: f.status.value, note: f.note.value } })
        .then(function () { toast('Saved'); loadSupport(); }).catch(function (er) { toast(er.message); });
    }
    if (f.id === 'userForm') {
      e.preventDefault();
      api('/users', { method: 'POST', body: { username: f.username.value, name: f.name.value, role: f.role.value } })
        .then(function (r) { f.reset(); showPw(r); loadUsers(); }).catch(function (er) { toast(er.message); });
    }
  });

  api('/me').then(signedIn).catch(function () { view('login'); });
})();
