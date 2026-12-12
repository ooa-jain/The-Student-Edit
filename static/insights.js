/* Live insights renderer, shared by the admin Insights tab and the public share page.
   Insights.render(container, data) — all text is escaped before it goes into HTML. */
(function () {
  'use strict';
  var VIEW = 'overview';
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
  var TABS = [['overview', 'Overview'], ['wellbeing', 'Wellbeing'], ['support', 'Support & future']];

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
      : '<div class="ins-empty">No submitted responses yet. This page fills in as students submit the survey.</div>';
    el.innerHTML = '<div class="ins">' + head + body + '<p class="ins-foot">Anonymous summary of submitted surveys. No names, contact details, written answers or gender are shown here. ' +
      'Averages use every valid answer to each item, so counts vary slightly by question.</p></div>';
    el.querySelectorAll('.ins-seg button').forEach(function (b) {
      b.onclick = function () { VIEW = b.dataset.v; render(el, d, opts); };
    });
    animate(el);
  }

  window.Insights = { render: render };
})();
