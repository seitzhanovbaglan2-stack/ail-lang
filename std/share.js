// What a browser does with the pages of std/share: it sends what was pressed and typed, and takes over the picture that comes back.
'use strict';
(function () {
  var door = document.getElementById('door'), key = location.hash.replace(/\D/g, '');
  if (location.hash) history.replaceState(null, '', location.pathname);     // the code does not stay in the address
  if (door) {
    if (key.length === 8 && !door.querySelector('.err')) { door.code.value = key; door.submit(); }
    addEventListener('hashchange', function () { location.reload(); });
    return;
  }
  var app = document.getElementById('app'), lost = document.getElementById('lost'), note = document.getElementById('note');
  var busy = false, ops = [], typed = {}, timer = 0, noteTimer = 0, tab = '';
  try { tab = sessionStorage.getItem('tab') || ''; } catch (e) { }
  if (tab.length !== 24) {
    crypto.getRandomValues(new Uint8Array(12)).forEach(function (b) { tab += (b + 256).toString(16).slice(1); });
    try { sessionStorage.setItem('tab', tab); } catch (e) { }
  }

  // --- talking to the program: one request after another ---
  function ask(path, body, headers) {
    headers = Object.assign({ 'X-Tab': tab }, headers);
    return fetch(path, { method: 'POST', body: body, headers: headers }).then(function (r) {
      if (r.status === 401) { location.reload(); throw 0; }
      lost.hidden = true;
      return r.text().then(function (t) { return { ok: r.ok, text: t }; });
    });
  }
  function op(name, value) { ops.push(encodeURIComponent(name) + '=' + encodeURIComponent(value)); }
  function flush(left) {                      // what stands in fields and was not sent yet
    clearTimeout(timer);
    for (var id in typed) op((left ? 'left.' : 'type.') + id, typed[id]);
    typed = {};
  }
  function send() {
    if (busy || !ops.length) return;
    busy = true;
    var body = 'n=' + app.dataset.n + '&at=' + where() + '&' + ops.join('&'), had = ops;
    ops = [];
    ask('/do', body, { 'Content-Type': 'application/x-www-form-urlencoded' }).then(function (r) {
      busy = false;
      if (r.ok) show(r.text);
      send();
    }, function () {
      busy = false;
      lost.hidden = false;
      ops = had.concat(ops);
      setTimeout(send, 2000);
    });
  }
  function act(name, value) { flush(true); op(name, value); send(); }

  // --- the new picture: only what is different is touched, so the cursor stays where it is ---
  function show(text) {
    var box = document.createElement('template');
    box.innerHTML = text;
    var now = box.content.firstElementChild, panels = +app.dataset.p || 0, page = where();
    if (!now) return;
    match(app, now);
    if (where() !== page) scrollTo(0, 0);
    if (+app.dataset.p > panels) { note.hidden = true; begin(); }
    if (app.dataset.note) say(app.dataset.note);
    if (app.dataset.get) {
      var a = document.createElement('a');
      a.href = app.dataset.get;
      a.download = '';
      document.body.append(a);
      a.click();
      a.remove();
    }
    draw();
  }
  function where() { var b = app.querySelector('nav .on'); return b ? b.dataset.v : ''; }      // the page: the program may have been started anew
  function begin() {                          // the first field of a new panel; a phone would open its keyboard, so not there
    if (!matchMedia('(pointer:fine)').matches) return;
    var all = app.querySelectorAll('.panel:not([inert])'), p = all[all.length - 1];
    var f = p && (p.querySelector('[data-f]') || p.querySelector('input,select,textarea,.main'));
    if (f) { f.focus(); if (f.select && f.type !== 'date') f.select(); }
  }
  function match(a, b) {
    if (a.nodeType !== b.nodeType || a.nodeName !== b.nodeName || a.id !== b.id || a.nodeType === 1 && a.dataset.k !== b.dataset.k) { a.replaceWith(b); return; }
    if (a.nodeType !== 1) { if (a.data !== b.data) a.data = b.data; return; }
    if (a.classList.contains('plot') && a.dataset.c === b.dataset.c) return;
    var i, list = b.attributes;
    for (i = 0; i < list.length; i++) if (a.getAttribute(list[i].name) !== list[i].value) a.setAttribute(list[i].name, list[i].value);
    for (i = a.attributes.length - 1; i >= 0; i--) if (!b.hasAttribute(a.attributes[i].name)) a.removeAttribute(a.attributes[i].name);
    if (a.classList.contains('plot')) { a.textContent = ''; return; }
    var x = a.firstChild, y = b.firstChild;
    while (x && y) { var nx = x.nextSibling, ny = y.nextSibling; match(x, y); x = nx; y = ny; }
    while (x) { nx = x.nextSibling; x.remove(); x = nx; }
    while (y) { ny = y.nextSibling; a.append(y); y = ny; }
    if (a.id in typed) return;                // something newer was typed meanwhile
    if (a.nodeName === 'INPUT' && a.type === 'checkbox') a.checked = b.hasAttribute('checked');
    else if (a.nodeName === 'INPUT' && a.type !== 'file') { if (a.value !== b.getAttribute('value')) a.value = b.getAttribute('value') || ''; }
    else if (a.nodeName === 'TEXTAREA') { if (a.value !== b.value) a.value = b.value; }
    else if (a.nodeName === 'SELECT') a.selectedIndex = b.selectedIndex;
  }
  function say(text) {
    note.textContent = text;
    note.hidden = false;
    clearTimeout(noteTimer);
    noteTimer = setTimeout(function () { note.hidden = true; }, 2600);
  }

  // --- what people do ---
  document.addEventListener('click', function (e) {
    var b = e.target.closest('[data-do]');
    if (!b || b.closest('[inert]')) return;
    var what = b.dataset.do, box = b.closest('[id]');
    if (what === 'go' || what === 'close' || what === 'nofile' || what === 'corner') act(what, b.dataset.v || '');
    else if (what === 'click' || what === 'more' || what === 'sort' || what === 'row') act(what + '.' + box.id, b.dataset.v || '');
    if (what === 'go' && b.classList.contains('on')) scrollTo({ top: 0, behavior: 'smooth' });
  });
  document.addEventListener('input', function (e) {
    var f = e.target;
    if (f.dataset.do !== 'type') return;
    typed[f.id] = f.value;
    clearTimeout(timer);
    timer = setTimeout(function () { flush(false); send(); }, 250);
  });
  document.addEventListener('change', function (e) {
    var f = e.target, what = f.dataset.do;
    if (f.id === 'file' && f.files[0]) return give(f.files[0]);
    if (what === 'pick') act('pick.' + f.id, f.value);
    else if (what === 'tick') act('tick.' + f.id, f.checked ? '1' : '0');
    else if (what === 'type') { typed[f.id] = f.value; flush(true); send(); }
  });
  document.addEventListener('keydown', function (e) {
    var f = e.target;
    if (e.key === 'Escape' && +app.dataset.p) { e.preventDefault(); act(app.querySelector('#file') ? 'nofile' : 'close', ''); }
    else if (e.key === 'Enter' && !e.isComposing) {
      if (f.nodeName === 'TR') act('row.' + f.closest('[id]').id, f.dataset.v);
      else if (f.nodeName === 'INPUT' && f.type === 'search') f.blur();
      else if (f.nodeName === 'INPUT' && f.dataset.do === 'type') { e.preventDefault(); typed[f.id] = f.value; act('enter.' + f.id, ''); }
    }
  });
  function give(file) {
    if (file.size > 10000000) return say('> 10 MB');
    busy = true;
    ask('/file', file, { 'X-Name': encodeURIComponent(file.name), 'Content-Type': 'application/octet-stream' }).then(function (r) {
      busy = false;
      if (r.ok) show(r.text);
      send();
    }, function () { busy = false; lost.hidden = false; });
  }
  // "Back" of the phone closes the panel, then goes to the first page, then leaves
  history.pushState(1, '');
  addEventListener('popstate', function () {
    var first = app.querySelector('nav button');
    if (app.querySelector('#file')) act('nofile', '');
    else if (+app.dataset.p) act('close', '');
    else if (first && !first.classList.contains('on')) act('go', first.dataset.v);
    else return history.back();
    history.pushState(1, '');
  });

  // --- did somebody else change something ---
  function look() {
    if (document.hidden || busy || ops.length || Object.keys(typed).length) return;
    ask('/new', '').then(function (r) {
      if (r.text === '1' && !+app.dataset.p && !busy) { op('fresh', ''); send(); }
    }, function (e) { if (e !== 0) lost.hidden = false; });
  }
  setInterval(look, 3000);
  document.addEventListener('visibilitychange', look);

  // --- charts ---
  var NS = 'http://www.w3.org/2000/svg';
  function make(name, more, into) {
    var e = document.createElementNS(NS, name);
    for (var k in more) if (k === 'text') e.textContent = more[k]; else e.setAttribute(k, more[k]);
    into.append(e);
    return e;
  }
  function html(name, cls, text, into) {
    var e = document.createElement(name);
    if (cls) e.className = cls;
    if (text) e.textContent = text;
    into.append(e);
    return e;
  }
  function plain(x, c) { return String(Math.round(x * 100) / 100).replace('.', c.comma).replace(/\B(?=(\d{3})+(?!\d))/g, c.comma === ',' || x >= 1000 ? ' ' : ''); }
  function short(x, c) {
    var u = c.units.split('|'), gap = c.units === 'K|M' ? '' : ' ';
    if (Math.abs(x) >= 999999.5) return plain(x / 1e6, c) + gap + u[1];
    if (Math.abs(x) >= 9999.5) return plain(x / 1000, c) + gap + u[0];
    return plain(x, c);
  }
  function draw() {
    var all = Array.from(app.querySelectorAll('.plot')).filter(function (p) { return p.clientWidth > 40; });
    if (all.every(function (p) { return p.firstChild && p.drawn === p.clientWidth; })) return;
    all.forEach(function (p) { p.textContent = ''; p.c = JSON.parse(p.dataset.c); });
    all.forEach(function (p) { if (p.c.kind === 'pie') pie(p, p.c); });
    all.forEach(function (p) { if (p.c.kind !== 'pie') axes(p, p.c, p.clientWidth); p.drawn = p.clientWidth; });      // as high as what stands beside it
  }
  function tip(p, head, rows) {
    var t = p.querySelector('.tip') || html('div', 'tip', '', p);
    t.textContent = '';
    html('span', '', head, t);
    rows.forEach(function (r) { var l = html('div', '', '', t); html('i', '', '', l).style.background = 'var(--c' + r[0] + ')'; html('b', '', r[1], l); });
    return t;
  }
  function axes(p, c, w) {
    var n = c.names.length, h = Math.min(Math.max(240, p.clientHeight), 460), most = 0, least = 0;
    if (c.lines.length > 1) {
      var key = html('div', 'key', '', p);
      c.lines.forEach(function (l, i) { var k = html('span', '', '', key); html('i', '', '', k).style.background = 'var(--c' + i % 8 + ')'; k.append(l.name); });
      h = Math.max(240, h - key.offsetHeight - 8);
    }
    c.lines.forEach(function (l) { l.v.forEach(function (v) { most = Math.max(most, v); least = Math.min(least, v); }); });
    if (most === least) most = 1;
    var rough = (most - least) / 4, size = Math.pow(10, Math.floor(Math.log10(rough))), step = size;
    [2, 5, 10].forEach(function (m) { if (step < rough * 0.999) step = size * m; });
    var high = Math.ceil(most / step - 1e-4) * step, low = Math.floor(least / step + 1e-4) * step, steps = Math.round((high - low) / step);
    var s = make('svg', { width: w, height: h, role: 'img', 'aria-label': c.names.map(function (x, i) { return x + ': ' + c.lines[0].t[i]; }).join(', ') }, p), side = 0, i, texts = [];
    for (i = 0; i <= steps; i++) {
      texts.push(make('text', { text: short(low + step * i, c), 'text-anchor': 'end' }, s));
      side = Math.max(side, texts[i].getComputedTextLength());
    }
    var left = side + 10, wide = w - left, tall = h - 34, top = 8;
    function y(v) { return top + tall - tall * (v - low) / (high - low); }
    texts.forEach(function (t, i) {
      var at = y(low + step * i);
      t.setAttribute('x', side);
      t.setAttribute('y', at + 4);
      make('line', { x1: left, x2: w, y1: at, y2: at, 'class': Math.abs(low + step * i) < step / 1e6 ? 'zero' : '' }, s);
    });
    var each = wide / n, last = -1e9;
    c.names.forEach(function (name, i) {
      var t = make('text', { text: name, 'text-anchor': 'middle', x: left + each * (i + 0.5), y: h - 6 }, s), half = t.getComputedTextLength() / 2, x = left + each * (i + 0.5);
      if (x - half < last + 6 || x + half > w + 4) t.remove(); else last = x + half;
    });
    if (c.kind === 'line') c.lines.forEach(function (l, k) {
      make('polyline', { points: l.v.map(function (v, i) { return left + each * (i + 0.5) + ',' + y(v); }).join(' '), style: 'stroke:var(--c' + k % 8 + ')' }, s);
      if (n === 1) make('circle', { cx: left + each / 2, cy: y(l.v[0]), r: 4, style: 'fill:var(--c' + k % 8 + ')' }, s);
    });
    else {
      var bar = Math.max(Math.min((each * 0.7 - 2 * (c.lines.length - 1)) / c.lines.length, 28), 1), all = bar * c.lines.length + 2 * (c.lines.length - 1);
      c.lines.forEach(function (l, k) {
        l.v.forEach(function (v, i) {
          if (!v) return;
          var x = left + each * (i + 0.5) - all / 2 + k * (bar + 2), r = Math.min(4, bar / 2, Math.abs(y(v) - y(0))), a = y(0), b = y(v), d = v > 0 ? 1 : -1;
          make('path', { d: 'M' + x + ' ' + a + 'V' + (b + r * d) + 'Q' + x + ' ' + b + ' ' + (x + r) + ' ' + b + 'H' + (x + bar - r) + 'Q' + (x + bar) + ' ' + b + ' ' + (x + bar) + ' ' + (b + r * d) + 'V' + a + 'Z', style: 'fill:var(--c' + k % 8 + ')', 'data-i': i }, s);
        });
      });
    }
    var cross = make('line', { 'class': 'cross', y1: top, y2: top + tall, opacity: 0 }, s);
    s.onpointermove = s.onpointerdown = function (e) {
      var i = Math.max(Math.min(Math.floor((e.clientX - s.getBoundingClientRect().left - left) / each), n - 1), 0), x = left + each * (i + 0.5);
      var t = tip(p, c.names[i], c.lines.map(function (l, k) { return [k % 8, (c.lines.length > 1 ? l.name + '  ' : '') + l.t[i]]; }));
      if (c.kind === 'line') { cross.setAttribute('x1', x); cross.setAttribute('x2', x); cross.setAttribute('opacity', 1); }
      s.querySelectorAll('path').forEach(function (b) { b.style.opacity = b.dataset.i == i ? 1 : 0.45; });
      t.style.left = Math.max(Math.min(x - t.offsetWidth / 2, w - t.offsetWidth), 0) + 'px';
      t.style.top = (c.lines.length > 1 ? 26 : 0) + 'px';
    };
    s.onpointerleave = function () {
      var t = p.querySelector('.tip');
      if (t) t.remove();
      cross.setAttribute('opacity', 0);
      s.querySelectorAll('path').forEach(function (b) { b.style.opacity = 1; });
    };
  }
  function pie(p, c) {
    var v = [], names = [], texts = [], sum = 0, rest = 0, many = c.lines[0].v.length;
    c.lines[0].v.forEach(function (x, i) {
      if (x <= 0) return;
      sum += x;
      if (v.length < 6 || many <= 7) { v.push(x); names.push(c.names[i]); texts.push(c.lines[0].t[i]); } else rest += x;
    });
    if (rest) { v.push(rest); names.push(c.rest); texts.push(c.zero.replace('0', plain(rest, c))); }
    if (!sum) return;
    p.classList.add('round');
    var s = make('svg', { width: 190, height: 190, viewBox: '0 0 190 190', 'aria-hidden': 'true' }, p), turn = 0;
    v.forEach(function (x, i) {
      var part = x / sum, from = turn, to = turn + part * 2 * Math.PI, big = part > 0.5 ? 1 : 0;
      turn = to;
      function at(r, a) { return (95 + r * Math.sin(a)).toFixed(2) + ' ' + (95 - r * Math.cos(a)).toFixed(2); }
      if (part > 0.9999) make('circle', { cx: 95, cy: 95, r: 74, style: 'fill:none;stroke-width:40;stroke:var(--c' + i % 8 + ')' }, s);
      else make('path', { d: 'M' + at(94, from) + 'A94 94 0 ' + big + ' 1 ' + at(94, to) + 'L' + at(54, to) + 'A54 54 0 ' + big + ' 0 ' + at(54, from) + 'Z', style: 'fill:var(--c' + i % 8 + ')', 'class': 'slice' }, s);
    });
    make('text', { x: 95, y: 101, 'text-anchor': 'middle', 'class': 'sum', text: short(sum, c) }, s);
    var list = html('ul', '', '', p);
    v.forEach(function (x, i) {
      var l = html('li', '', '', list);
      html('i', '', '', l).style.background = 'var(--c' + i % 8 + ')';
      html('span', '', names[i], l);
      html('em', '', texts[i], l);
      html('b', '', Math.round(x / sum * 100) + '%', l);
    });
  }
  addEventListener('resize', draw);

  op('fresh', '');
  send();
})();
