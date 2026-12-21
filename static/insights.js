/* Live insights renderer, shared by the admin Insights tab and the public share page.
   Insights.render(container, data) — all text is escaped before it goes into HTML. */
(function () {
  'use strict';
  var VIEW = 'overview', QLIST = null, QCODE = null, RANGE = { from: '', to: '' }, CUSTOM = false;
  function query() {
    var p = [];
    if (RANGE.from) p.push('date_from=' + RANGE.from);
    if (RANGE.to) p.push('date_to=' + RANGE.to);
    return p.length ? '?' + p.join('&') : '';
  }
  function day(s) {
    return new Date(s + 'T00:00:00').toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' });
  }
  function span(f, t) { return (f ? day(f) : 'Start') + ' – ' + (t ? day(t) : 'today'); }
  var POSITIVE = { Curious: 1, Excited: 1, Relaxed: 1, Free: 1 };
  var IC = {
    users: '<path d="M16 19v-1.5a3.5 3.5 0 0 0-3.5-3.5h-5A3.5 3.5 0 0 0 4 17.5V19"/><circle cx="10" cy="7.5" r="3.5"/><path d="M20 19v-1.5a3.5 3.5 0 0 0-2.5-3.35M15.5 4.2a3.5 3.5 0 0 1 0 6.6"/>',
    target: '<circle cx="12" cy="12" r="8.5"/><circle cx="12" cy="12" r="4.5"/><circle cx="12" cy="12" r="1"/>',
    heart: '<path d="M12 20s-7.5-4.4-7.5-10A4.3 4.3 0 0 1 12 7.4 4.3 4.3 0 0 1 19.5 10c0 5.6-7.5 10-7.5 10z"/>',
    clock: '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>',
    spark: '<path d="M12 3v4M12 17v4M3 12h4M17 12h4M6 6l2.5 2.5M15.5 15.5 18 18M18 6l-2.5 2.5M8.5 15.5 6 18"/>'
  };
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function icon(n) { return '<svg class="i" viewBox="0 0 24 24" aria-hidden="true">' + IC[n] + '</svg>'; }
  function dash(v, suf) { return v == null ? '–' : v + (suf || ''); }

  function card(cls, title, sub, body) {
    return '<div class="ins-card ' + cls + '"><h3>' + esc(title) + '</h3>' + (sub ? '<p class="sub">' + esc(sub) + '</p>' : '') + body + '</div>';
  }
  function scaleColor(m) { return m == null ? 'var(--rule)' : m >= 4 ? 'var(--navy)' : m >= 3.5 ? 'var(--orange)' : 'var(--maroon)'; }
  function scaleBars(rows) {
    return rows.map(function (r) {
      return '<div class="ins-bar" title="' + esc(r.label) + ' · ' + r.n + ' answers"><span class="l">' + esc(r.label) +
        '</span><span class="t mid"><i data-w="' + (r.mean ? r.mean / 5 * 100 : 0) + '" style="--c:' + scaleColor(r.mean) + '"></i></span>' +
        '<span class="v">' + (r.mean == null ? '–' : r.mean.toFixed(2)) + ' <small>/5</small></span></div>';
    }).join('');
  }
  function countBars(rows, total, color) {
    if (!rows.length) return '<p class="sub">No answers yet.</p>';
    var max = Math.max.apply(null, rows.map(function (r) { return r.count; }));
    return rows.map(function (r) {
      var pct = total ? Math.round(r.count / total * 100) : 0;
      return '<div class="ins-bar" title="' + esc(r.label) + ' · ' + r.count + '"><span class="l">' + esc(r.label) +
        '</span><span class="t"><i data-w="' + (r.count / max * 100) + '" style="--c:' + (color || 'var(--orange)') + '"></i></span>' +
        '<span class="v">' + pct + '%<small> · ' + r.count + '</small></span></div>';
    }).join('');
  }
  function donut(rows) {
    var cols = ['var(--navy)', 'var(--gold)', 'var(--orange)', 'var(--maroon)'];
    var total = rows.reduce(function (a, r) { return a + r.count; }, 0), off = 0, R = 15.9155, segs = '';
    rows.forEach(function (r, i) {
      var p = total ? r.count / total * 100 : 0;
      segs += '<circle r="' + R + '" cx="21" cy="21" fill="none" stroke="' + cols[i % 4] + '" stroke-width="6.5" stroke-dasharray="' +
        p + ' ' + (100 - p) + '" stroke-dashoffset="' + (25 - off) + '"/>';
      off += p;
    });
    var yes = rows.filter(function (r) { return r.label === 'Yes'; })[0];
    var pct = total && yes ? Math.round(yes.count / total * 100) : 0;
    return '<div class="ins-donut"><svg viewBox="0 0 42 42" role="img" aria-label="First choice ' + pct + '%">' +
      '<circle r="' + R + '" cx="21" cy="21" fill="none" stroke="var(--blush-2)" stroke-width="6.5"/>' + segs +
      '<text x="21" y="22.5" text-anchor="middle" class="big" style="font-size:9px">' + pct + '%</text>' +
      '<text x="21" y="27.5" text-anchor="middle" class="lbl" style="font-size:2.2px">FIRST CHOICE</text></svg>' +
      '<div class="ins-legend">' + rows.map(function (r, i) {
        return '<div><i style="background:' + cols[i % 4] + '"></i>' + esc(r.label) + '<b>' + r.count + '</b></div>';
      }).join('') + '</div></div>';
  }
  function gauge(value, max, color, label, note) {
    var p = value == null ? 0 : Math.max(0, Math.min(1, value / max));
    var a = Math.PI * (1 - p), x = 75 + 60 * Math.cos(a), y = 80 - 60 * Math.sin(a);
    return '<div class="ins-gauge"><svg viewBox="0 0 150 90" aria-hidden="true">' +
      '<path d="M15 80 A60 60 0 0 1 135 80" fill="none" stroke="var(--blush-2)" stroke-width="13" stroke-linecap="round"/>' +
      (p > 0 ? '<path d="M15 80 A60 60 0 0 1 ' + x.toFixed(1) + ' ' + y.toFixed(1) + '" fill="none" stroke="' + color + '" stroke-width="13" stroke-linecap="round"/>' : '') +
      '<text x="75" y="76" text-anchor="middle" class="num">' + dash(value) + '</text></svg><p><b>' + esc(label) + '</b><br>' + note + '</p></div>';
  }
  function spark(daily) {
    var max = Math.max.apply(null, daily.map(function (d) { return d.count; }).concat([1]));
    var fmt = function (s) { var d = new Date(s + 'T00:00:00'); return d.toLocaleDateString('en-IN', { day: '2-digit', month: 'short' }); };
    return '<div class="ins-spark">' + daily.map(function (d) {
      return '<div style="height:' + (d.count / max * 100) + '%" data-t="' + esc(fmt(d.date) + ' · ' + d.count) + '"></div>';
    }).join('') + '</div><div class="ins-spark-x"><span>' + fmt(daily[0].date) + '</span><span>' + fmt(daily[daily.length - 1].date) + '</span></div>';
  }
  function chips(rows, total) {
    if (!rows.length) return '<p class="sub">No answers yet.</p>';
    return '<div class="ins-chips">' + rows.map(function (r, i) {
      var cls = i < 3 ? (POSITIVE[r.label] ? 'warm' : 'hot') : '';
      return '<span class="' + cls + '">' + esc(r.label) + ' <b>' + (total ? Math.round(r.count / total * 100) : 0) + '%</b></span>';
    }).join('') + '</div>';
  }

  function notes(d) {
    var k = d.kpis, out = [];
    var ind = d.indicators.filter(function (r) { return r.mean != null; }).slice().sort(function (a, b) { return b.mean - a.mean; });
    if (k.first_choice_pct != null) out.push(['target', '<b>' + k.first_choice_pct + '%</b> say this course was their first choice.']);
    if (ind.length > 1) {
      out.push(['spark', 'Strongest: <b>' + esc(ind[0].label.toLowerCase()) + '</b> (' + ind[0].mean.toFixed(2) + '/5).']);
      out.push(['clock', 'Needs attention: <b>' + esc(ind[ind.length - 1].label.toLowerCase()) + '</b> (' + ind[ind.length - 1].mean.toFixed(2) + '/5).']);
    }
    if (d.supports[0] && d.supports[0].mean != null) out.push(['users', 'Most wanted support: <b>' + esc(d.supports[0].label.toLowerCase()) + '</b> (' + d.supports[0].mean.toFixed(2) + '/5 useful).']);
    if (d.pressures[0]) out.push(['heart', 'Biggest pressure this semester: <b>' + esc(d.pressures[0].label.toLowerCase()) + '</b>.']);
    if (k.counsellor) out.push(['heart', '<b>' + k.counsellor + '</b> student' + (k.counsellor === 1 ? '' : 's') + ' asked a counsellor to contact them.']);
    return '<ul class="ins-notes">' + out.slice(0, 6).map(function (n) { return '<li>' + icon(n[0]) + '<span>' + n[1] + '</span></li>'; }).join('') + '</ul>';
  }

  function kpis(d) {
    var k = d.kpis;
    var list = [
      ['Responses', k.responses, (k.last7 || 0) + ' in the last 7 days', 'var(--orange)', 'users'],
      ['First choice', k.first_choice, dash(k.first_choice_pct, '%') + ' of those who answered', 'var(--gold)', 'target'],
      ['Counsellor requests', k.counsellor, dash(k.counsellor_pct, '%') + ' of respondents', 'var(--maroon)', 'heart'],
      ['Unfinished', k.unfinished, 'Finish rate ' + dash(k.finish_rate, '%') + (k.median_minutes ? ' · ' + k.median_minutes + ' min median' : ''), 'var(--navy-2)', 'clock']
    ];
    return '<div class="ins-kpis">' + list.map(function (c) {
      return '<div class="ins-kpi" style="--k:' + c[3] + '">' + icon(c[4]) + '<span>' + c[0] + '</span><b>' + esc(c[1]) + '</b><small>' + esc(c[2]) + '</small></div>';
    }).join('') + '</div>';
  }

  var VIEWS = {
    overview: function (d) {
      return kpis(d) + '<div class="ins-grid">' +
        card('s5', 'Was this course your first choice?', 'Share of respondents · n = ' + d.first_choice.reduce(function (a, r) { return a + r.count; }, 0), donut(d.first_choice)) +
        card('s7', 'Student experience indicators', 'Average agreement, 1 to 5 · dashed line = neutral', scaleBars(d.indicators)) +
        card('s7', 'Responses per day', 'Last 30 days', spark(d.daily)) +
        card('s5', 'Key observations', 'Written from the live numbers', notes(d)) + '</div>';
    },
    wellbeing: function (d) {
      var n = d.kpis.responses, w = d.wellbeing, s = d.stress;
      return '<div class="ins-grid">' +
        card('s4', 'Wellbeing index', 'WHO-5 style score, 0 to 100 · n = ' + w.n,
          gauge(w.mean, 100, 'var(--navy)', 'Average ' + dash(w.mean), '<b>' + dash(w.low_pct, '%') + '</b> score below 50, a sign a check-in may help.')) +
        card('s4', 'Perceived stress', 'PSS-4 style score, 0 to 16 · higher is more stress · n = ' + s.n,
          gauge(s.mean, 16, 'var(--orange)', 'Average ' + dash(s.mean), '<b>' + dash(s.high_pct, '%') + '</b> score 10 or more.')) +
        card('s4', 'Belonging', 'Average agreement, 1 to 5', scaleBars(d.belonging)) +
        card('s6', 'How class usually feels', 'Words students picked · share of respondents', chips(d.feelings, n)) +
        card('s6', 'What has affected them this semester', 'Share of respondents', countBars(d.pressures, n, 'var(--maroon)')) + '</div>';
    },
    support: function (d) {
      var n = d.kpis.responses;
      return '<div class="ins-grid">' +
        card('s7', 'Support students would use', 'How useful, 1 to 5 · most wanted first', scaleBars(d.supports)) +
        card('s5', 'Three years from now, they want to be', 'Share of respondents', countBars(d.future, n, 'var(--navy)')) +
        card('s4', 'Activities they would join', 'Share of respondents', countBars(d.activities.slice(0, 6), n)) +
        card('s4', 'Who decided the course', 'Share of respondents', countBars(d.decided, n, 'var(--gold)')) +
        card('s4', 'Why class gets disrupted', 'Top reasons students gave', countBars(d.disruption, n, 'var(--maroon)')) + '</div>';
    }
  };
  VIEWS.question = function () {
    return '<div class="ins-card s12 ins-q"><div class="ins-q-top"><label><span>Question</span><select id="insQSel" aria-label="Question"><option>Loading…</option></select></label>' +
      '<div class="ins-q-nav"><button type="button" class="btn small ghost" id="insQPrev" aria-label="Previous question">&larr; Prev</button>' +
      '<button type="button" class="btn small" id="insQNext" aria-label="Next question">Next &rarr;</button></div></div><div id="insQOut"><div class="ins-empty">Loading…</div></div></div>';
  };
  function section(q) {
    if (q.group) return q.group;
    var b = q.code.charAt(0) === 'A' ? 'About you' : q.code.split('.')[0];
    return { C3: 'Real talk: class chaos', C4: 'Feelings', C5: 'Future', C6: 'Activities & leadership', C7: 'Support' }[b] || b;
  }
  function showQuestion(el, opts) {
    var out = el.querySelector('#insQOut');
    out.innerHTML = '<div class="ins-empty">Loading…</div>';
    opts.api('/questions/' + encodeURIComponent(QCODE) + query()).then(function (q) {
      if (!el.querySelector('#insQOut')) return;
      var base = q.multi ? q.responses : q.answered, top2 = null, stat;
      if (q.mean != null && q.options.length > 2) {
        var last = q.options.slice(-2).reduce(function (a, o) { return a + o.count; }, 0);
        top2 = base ? Math.round(last / base * 100) : 0;
      }
      stat = q.mean != null
        ? '<b>' + q.mean.toFixed(2) + '</b><span>average out of ' + q.scale_max + '</span>' + (top2 != null ? '<em>' + top2 + '% chose ' + esc(q.options[q.options.length - 2].label) + ' or ' + esc(q.options[q.options.length - 1].label) + '</em>' : '')
        : '<b>' + (q.options[0] ? Math.round(q.options[0].count / (base || 1) * 100) + '%' : '–') + '</b><span>' + (q.options[0] ? 'chose ' + esc(q.options[0].label) : 'no answers yet') + '</span>';
      out.innerHTML = '<div class="ins-q-body"><div class="ins-q-stat"><small>' + esc(q.code) + ' · ' + esc(section(q)) + '</small><h2>' + esc(q.text) + '</h2>' + stat +
        '<p>' + q.answered + ' of ' + q.responses + ' students answered' + (q.multi ? ' · they could pick more than one, so shares add up to more than 100%' : '') + '</p></div>' +
        '<div class="ins-q-bars">' + (q.options.length ? countBars(q.options, base, q.mean != null ? 'var(--navy)' : 'var(--orange)') : '<p class="sub">No answers yet.</p>') + '</div></div>';
      out.querySelectorAll('.ins-bar').forEach(function (b) { b.querySelector('.l').style.whiteSpace = 'normal'; });
      animate(out);
    }).catch(function (e) { out.innerHTML = '<div class="ins-empty">' + esc(e.message || 'Could not load this question') + '</div>'; });
  }
  function initQuestions(el, opts) {
    var sel = el.querySelector('#insQSel');
    var go = function (dir) {
      var i = QLIST.map(function (q) { return q.code; }).indexOf(QCODE) + dir;
      if (i < 0 || i >= QLIST.length) return;
      QCODE = QLIST[i].code; sel.value = QCODE; showQuestion(el, opts);
    };
    (QLIST ? Promise.resolve(QLIST) : opts.api('/questions')).then(function (list) {
      QLIST = list;
      if (!list.length) { el.querySelector('#insQOut').innerHTML = '<div class="ins-empty">No questions yet.</div>'; return; }
      var groups = [], html = '';
      list.forEach(function (q) { var g = section(q); if (groups.indexOf(g) < 0) groups.push(g); });
      groups.forEach(function (g) {
        html += '<optgroup label="' + esc(g) + '">' + list.filter(function (q) { return section(q) === g; }).map(function (q) {
          return '<option value="' + esc(q.code) + '">' + esc(q.code + ' · ' + (q.text.length > 90 ? q.text.slice(0, 88) + '…' : q.text)) + '</option>';
        }).join('') + '</optgroup>';
      });
      sel.innerHTML = html;
      if (!QCODE || !list.some(function (q) { return q.code === QCODE; })) QCODE = list[0].code;
      sel.value = QCODE;
      sel.onchange = function () { QCODE = sel.value; showQuestion(el, opts); };
      el.querySelector('#insQPrev').onclick = function () { go(-1); };
      el.querySelector('#insQNext').onclick = function () { go(1); };
      showQuestion(el, opts);
    }).catch(function (e) { el.querySelector('#insQOut').innerHTML = '<div class="ins-empty">' + esc(e.message || 'Could not load questions') + '</div>'; });
  }
  var TABS = [['overview', 'Overview'], ['wellbeing', 'Wellbeing'], ['support', 'Support & future'], ['question', 'Each question']];

  function animate(el) {
    requestAnimationFrame(function () { requestAnimationFrame(function () {
      el.querySelectorAll('.ins-bar .t i').forEach(function (i) { i.style.width = i.dataset.w + '%'; });
    }); });
  }

  function render(el, d, opts) {
    opts = opts || {};
    var upd = new Date(d.updated_at).toLocaleTimeString('en-IN', { timeZone: 'Asia/Kolkata', hour: '2-digit', minute: '2-digit' });
    var head = '<div class="ins-head"><div><div class="ins-eyebrow"><span class="ins-live"><i></i>Live</span>First-year student voice · ' +
      esc(d.academic_year) + ' · updated ' + esc(upd) + ' IST</div><h1>So far, <span class="o">so good?</span></h1>' +
      (opts.lede ? '<p>' + esc(opts.lede) + '</p>' : '') + '</div><div class="ins-seg" role="tablist">' +
      TABS.map(function (t) { return '<button type="button" role="tab" data-v="' + t[0] + '"' + (t[0] === VIEW ? ' class="on"' : '') + '>' + t[1] + '</button>'; }).join('') +
      '</div></div>';
    var body = d.kpis.responses ? '<div class="ins-view">' + VIEWS[VIEW](d) + '</div>'
      : '<div class="ins-empty">' + (RANGE.from || RANGE.to ? 'No surveys were submitted in this date range.' : 'No submitted responses yet. This page fills in as students submit the survey.') + '</div>';
    el.innerHTML = '<div class="ins">' + head + rangeBar(d, opts) + body + '<p class="ins-foot">Anonymous summary of submitted surveys. No names, contact details, written answers or gender are shown here. ' +
      'Averages use every valid answer to each item, so counts vary slightly by question.</p></div>';
    el.querySelectorAll('.ins-seg button').forEach(function (b) {
      b.onclick = function () { VIEW = b.dataset.v; render(el, d, opts); };
    });
    wireRange(el, d, opts);
    animate(el);
    if (VIEW === 'question' && d.kpis.responses && opts.api) initQuestions(el, opts);
  }

  /* ---------- date range and rounds ---------- */
  function rangeBar(d, opts) {
    var chips = [{ name: 'All responses', from: '', to: '', id: null, all: true }].concat(d.rounds || []);
    var isOn = function (c) { return !CUSTOM && c.from === RANGE.from && c.to === RANGE.to; };
    var html = chips.map(function (c, i) {
      return '<span class="ins-chip' + (isOn(c) ? ' on' : '') + '"><button type="button" data-i="' + i + '" title="' + esc(c.all ? 'Every submitted survey' : span(c.from, c.to)) + '">' +
        esc(c.name) + (c.all ? '' : '<small>' + esc(span(c.from, c.to)) + '</small>') + '</button>' +
        (c.id && opts.onDeleteRound ? '<button type="button" class="x" data-del="' + esc(c.id) + '" aria-label="Remove round ' + esc(c.name) + '">&times;</button>' : '') + '</span>';
    }).join('');
    var custom = CUSTOM || (!chips.some(isOn) && (RANGE.from || RANGE.to));
    return '<div class="ins-range"><div class="ins-chips-r">' + html +
      '<span class="ins-chip' + (custom ? ' on' : '') + '"><button type="button" data-custom="1">Pick dates</button></span>' +
      (opts.onAddRound ? '<span class="ins-chip add"><button type="button" data-add="1">+ New round</button></span>' : '') + '</div>' +
      '<form class="ins-dates"' + (custom ? '' : ' hidden') + '><label>From <input type="date" name="from" value="' + esc(RANGE.from) + '"></label>' +
      '<label>To <input type="date" name="to" value="' + esc(RANGE.to) + '"></label><button class="btn small" type="submit">Show</button></form>' +
      (opts.onAddRound ? '<form class="ins-dates ins-newround" hidden><label>Round name <input name="name" maxlength="60" required placeholder="e.g. Semester 2"></label>' +
        '<label>Counts responses from <input type="date" name="start" required></label><button class="btn small" type="submit">Add round</button>' +
        '<span class="hint">Responses are never moved or deleted. A round just groups them by the date they were submitted.</span></form>' : '') +
      '<p class="ins-showing">Showing <b>' + d.kpis.responses + '</b> submitted survey' + (d.kpis.responses === 1 ? '' : 's') + ' · ' +
      esc(RANGE.from || RANGE.to ? span(RANGE.from, RANGE.to) : 'all dates') + '</p></div>';
  }
  function wireRange(el, d, opts) {
    var chips = [{ from: '', to: '' }].concat(d.rounds || []), reload = opts.reload || function () {};
    el.querySelectorAll('.ins-range [data-i]').forEach(function (b) {
      b.onclick = function () { var c = chips[+b.dataset.i]; CUSTOM = false; RANGE = { from: c.from, to: c.to }; reload(); };
    });
    var dates = el.querySelector('.ins-range form:not(.ins-newround)'), nr = el.querySelector('.ins-newround');
    el.querySelector('[data-custom]').onclick = function () { dates.hidden = false; if (nr) nr.hidden = true; dates.from.focus(); };
    dates.onsubmit = function (e) {
      e.preventDefault();
      var f = dates.from.value, t = dates.to.value;
      if (f && t && f > t) { var x = f; f = t; t = x; }
      CUSTOM = true; RANGE = { from: f, to: t }; reload();
    };
    if (nr) {
      el.querySelector('[data-add]').onclick = function () { nr.hidden = false; dates.hidden = true; nr.name.focus(); };
      nr.onsubmit = function (e) { e.preventDefault(); opts.onAddRound(nr.name.value.trim(), nr.start.value); };
    }
    el.querySelectorAll('.ins-range [data-del]').forEach(function (b) {
      b.onclick = function () { opts.onDeleteRound(b.dataset.del); };
    });
  }

  /* Load, draw and keep fresh. opts.api(path) returns a promise of JSON. */
  function mount(el, opts) {
    var timer;
    function load() {
      return opts.api(query()).then(function (d) {
        if (opts.onData) opts.onData(d);
        render(el, d, opts);
      }).catch(function (e) { if (opts.onError) opts.onError(e); else el.innerHTML = '<div class="ins-empty">' + esc(e.message) + '</div>'; });
    }
    opts.reload = load;
    timer = setInterval(function () {
      if (!document.hidden && VIEW !== 'question' && (!opts.active || opts.active())) load();
    }, 60000);
    load();
    return { reload: load, stop: function () { clearInterval(timer); } };
  }

  window.Insights = { mount: mount, render: render, view: function () { return VIEW; } };
})();
