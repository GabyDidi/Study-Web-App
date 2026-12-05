/* MTU Study Hub: the Saved page
   Lists what the logged-in student saved, with a tab for each type.
   The data comes from window.HubSaved (auth.js). Text is added with textContent only. */
(function () {
  'use strict';

  var Auth = window.HubAuth, Saved = window.HubSaved;
  var tabsEl = document.getElementById('savedTabs');
  var listEl = document.getElementById('savedList');
  var KIND_NAME = {};
  Saved.KINDS.forEach(function (k) { KIND_NAME[k.id] = k; });

  var fromHash = location.hash.replace('#', '');
  var active = KIND_NAME[fromHash] ? fromHash : 'all';

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) { n.className = cls; }
    if (text !== undefined) { n.textContent = text; }
    return n;
  }

  function when(t) {
    return 'Saved ' + new Date(t).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });
  }

  function row(item) {
    var kind = KIND_NAME[item.kind] || { name: 'Item', page: 'index.html' };
    var r = el('div', 'index-row');
    var h = el('h3', '', item.title);
    if (active === 'all') { h.appendChild(el('span', 'tag', kind.name)); }
    r.appendChild(h);

    var body = el('div');
    if (item.subtitle) { body.appendChild(el('p', '', item.subtitle)); }
    var meta = el('div', 'meta');
    meta.appendChild(el('span', 'saved-when', when(item.savedAt)));
    body.appendChild(meta);
    r.appendChild(body);

    var actions = el('div', 'row-actions');
    var url = item.url || kind.page;
    var open = el('a', 'go', item.kind === 'post' ? 'Open post' : 'Open');
    open.href = url;
    if (/^https?:\/\//i.test(url)) {
      open.target = '_blank';
      open.rel = 'noopener noreferrer';
      open.setAttribute('aria-label', 'Open ' + item.title + ' (opens in a new tab)');
    }
    actions.appendChild(open);

    var remove = el('button', 'btn neo small', 'Remove');
    remove.type = 'button';
    remove.setAttribute('aria-label', 'Remove ' + item.title + ' from saved');
    remove.addEventListener('click', function () {
      remove.disabled = true;
      Saved.remove(item.kind, item.id).then(function () {
        lastAll = lastAll.filter(function (x) { return !(x.kind === item.kind && x.id === item.id); });
        show(lastAll);
      }, function (err) { remove.disabled = false; remove.title = err.message; });
    });
    actions.appendChild(remove);
    r.appendChild(actions);
    return r;
  }

  function drawTabs(all) {
    tabsEl.innerHTML = '';
    var counts = {};
    all.forEach(function (x) { counts[x.kind] = (counts[x.kind] || 0) + 1; });
    [{ id: 'all', name: 'All' }].concat(Saved.KINDS).forEach(function (k) {
      var n = k.id === 'all' ? all.length : (counts[k.id] || 0);
      var b = el('button', 'btn neo small', k.name + ' (' + n + ')');
      b.type = 'button';
      b.setAttribute('aria-pressed', active === k.id ? 'true' : 'false');
      b.addEventListener('click', function () {
        active = k.id;
        try { history.replaceState(null, '', k.id === 'all' ? location.pathname : '#' + k.id); } catch (e) { /* ignore */ }
        show(lastAll);   // switching tabs needs no new request
      });
      tabsEl.appendChild(b);
    });
  }

  function emptyMessage(text, linkText, href) {
    var p = el('p', 'index-empty', text + ' ');
    if (linkText) {
      var a = el('a', 'btn neo small', linkText);
      a.href = href;
      p.appendChild(a);
    }
    listEl.appendChild(p);
  }

  var drawCount = 0;
  var lastAll = [];   // the list comes from the server; only the newest answer is drawn

  function draw() {
    var mine = ++drawCount;
    if (!Auth.cached()) {
      listEl.innerHTML = '';
      tabsEl.innerHTML = '';
      emptyMessage('Log in to see the things you saved.', 'Log in or create an account', 'account.html?next=saved.html');
      return;
    }
    if (!listEl.children.length) { listEl.appendChild(el('p', 'index-empty', 'Loading your saved items...')); }
    Saved.list().then(function (all) {
      if (mine !== drawCount) { return; }   // a newer request is on its way
      lastAll = all;
      show(all);
    }, function (err) {
      if (mine !== drawCount) { return; }
      listEl.innerHTML = '';
      emptyMessage(err.message);
    });
  }

  function show(all) {
    listEl.innerHTML = '';
    drawTabs(all);
    var shown = active === 'all' ? all : all.filter(function (x) { return x.kind === active; });
    if (shown.length === 0) {
      var kind = KIND_NAME[active];
      if (kind) { emptyMessage('You have not saved any ' + kind.name.toLowerCase() + ' yet.', 'Browse ' + kind.name.toLowerCase(), kind.page); }
      else { emptyMessage('Nothing saved yet. Press Save next to a past question, course, site or post.', 'Find past questions', 'past-questions.html'); }
      return;
    }
    shown.forEach(function (item) { listEl.appendChild(row(item)); });
  }

  Auth.onChange(draw);   // saving or logging out in another tab updates this list
  draw();
})();
