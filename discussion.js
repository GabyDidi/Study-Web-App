/* MTU Study Hub: discussion page script

   HOW POSTS ARE STORED
   Posts live in the back end database (see /backend), so everyone sees the same posts.
   This file talks to it through api.js (window.HubAPI):
     GET  /api/discussion/categories        categories and how many posts each has
     GET  /api/posts                        posts (search, category, sort and paging are done by the server)
     POST /api/posts                        start a post
     POST /api/posts/{id}/replies           reply to a post
     PUT / DELETE /api/posts/{id}/helpful   mark / unmark "Helpful" (once per browser)

   ACCOUNTS
   If the student is logged in (auth.js), their display name is filled in for them, they can
   Save a post, and a saved post opens at discussion.html#post-<id>.

   SECURITY NOTE
   Everything a user types is added to the page with textContent, never
   innerHTML. That stops people from injecting HTML or scripts (XSS) through
   a post. The back end stores text exactly as typed, so keep doing this.
*/
(function () {
  'use strict';

  var PAGE_SIZE = 20;

  var cats = [];            // [{ id, name, desc, count }] from the server
  var totalPosts = 0;       // number of posts in all categories
  var state = { cat: 'all', sort: 'new', q: '' };
  var posts = [];           // posts on screen right now
  var matching = 0;         // how many posts match the current category / search (may be more than shown)
  var openThreads = {};
  var requestNo = 0;        // lets us ignore an old answer that arrives after a newer request
  var loadFailed = false;
  var retryAction = null;
  var posting = false;
  var focusPostId = null;   // from a link like discussion.html#post-12 (used by the Saved page)

  function $(id) { return document.getElementById(id); }
  var catList = $('catList'), catTitle = $('catTitle'), catDesc = $('catDesc');
  var threadsEl = $('threads'), emptyEl = $('emptyState'), statusEl = $('status');
  var filterText = $('filterText'), sortBy = $('sortBy');
  var postForm = $('postForm'), formError = $('formError'), compose = $('compose');
  var postCat = $('postCat'), eventField = $('eventField'), postDate = $('postDate');

  /* ---------- helpers ---------- */
  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) { node.className = cls; }
    if (text !== undefined) { node.textContent = text; }
    return node;
  }

  function ago(t) {
    var s = Math.floor((Date.now() - t) / 1000);
    if (s < 60) { return 'just now'; }
    var m = Math.floor(s / 60);
    if (m < 60) { return m + (m === 1 ? ' minute ago' : ' minutes ago'); }
    var h = Math.floor(m / 60);
    if (h < 24) { return h + (h === 1 ? ' hour ago' : ' hours ago'); }
    var d = Math.floor(h / 24);
    return d + (d === 1 ? ' day ago' : ' days ago');
  }

  function prettyDate(iso) {
    var d = new Date(iso + 'T00:00:00');
    if (isNaN(d.getTime())) { return ''; }
    return d.toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric' });
  }

  function catById(id) {
    for (var i = 0; i < cats.length; i++) { if (cats[i].id === id) { return cats[i]; } }
    return null;
  }

  /* A "Try again" button that shows up only when the server could not be reached. */
  var retryBtn = el('button', 'btn neo small', 'Try again');
  retryBtn.type = 'button';
  retryBtn.hidden = true;
  retryBtn.addEventListener('click', function () { if (retryAction) { retryAction(); } });
  statusEl.parentNode.insertBefore(retryBtn, statusEl.nextSibling);

  function say(msg) { statusEl.textContent = msg; }

  /* The logged-in student's display name, or '' if nobody is logged in. */
  function myName() {
    var u = window.HubAuth ? HubAuth.cached() : null;
    return u ? u.displayName : '';
  }
  /* Logged in: the server always uses your display name, so the box shows it and is locked.
     Not logged in: type any name, or leave it empty to post as Anonymous. */
  function fillMyName() {
    var input = $('postName'), name = myName();
    input.readOnly = !!name;
    input.title = name ? 'You are logged in, so you post as ' + name + '.' : '';
    if (name) { input.value = name; input.dataset.auto = '1'; }
    else if (input.dataset.auto === '1') { input.value = ''; }
  }
  $('postName').addEventListener('input', function () { this.dataset.auto = '0'; });

  function fail(msg, retry) {
    loadFailed = true;
    retryAction = retry;
    say(msg);
    retryBtn.hidden = false;
    emptyEl.hidden = true;
  }

  function recovered() {
    if (loadFailed) { say(''); }
    loadFailed = false;
    retryBtn.hidden = true;
  }

  /* "Show more posts" appears when the server has more matches than we have loaded. */
  var moreWrap = el('div', 'thread-actions');
  var moreBtn = el('button', 'btn neo', 'Show more posts');
  moreBtn.type = 'button';
  moreWrap.appendChild(moreBtn);
  moreWrap.hidden = true;
  threadsEl.parentNode.insertBefore(moreWrap, emptyEl);
  moreBtn.addEventListener('click', function () { loadPosts(true); });

  /* ---------- talking to the server ---------- */
  function applyCategories(d) {
    cats = d.categories;
    totalPosts = d.total;
  }

  function refreshCounts() {
    HubAPI.get('/api/discussion/categories').then(function (d) {
      applyCategories(d);
      renderCats();
    }, function () { /* the counts are a nicety: ignore a failure here */ });
  }

  function loadPosts(append) {
    var mine = ++requestNo;
    moreBtn.disabled = true;
    HubAPI.get('/api/posts', {
      cat: state.cat === 'all' ? '' : state.cat,
      q: state.q,
      sort: state.sort,
      limit: PAGE_SIZE,
      offset: append ? posts.length : 0
    }).then(function (d) {
      if (mine !== requestNo) { return; }   // a newer search already replaced this one
      if (append) {
        var have = {};
        posts.forEach(function (p) { have[p.id] = true; });
        posts = posts.concat(d.items.filter(function (p) { return !have[p.id]; }));
      } else {
        posts = d.items;
      }
      matching = d.total;
      recovered();
      render();
      if (focusPostId && !append) { showFocusedPost(); }
    }, function (err) {
      if (mine !== requestNo) { return; }
      moreBtn.disabled = false;
      fail(err.message, function () { loadPosts(append); });
    });
  }

  /* Bring a saved post into view. If it is not in the list (older, or another category), fetch it. */
  function showFocusedPost() {
    var id = focusPostId;
    focusPostId = null;
    function reveal() {
      var node = document.getElementById('post-' + id);
      if (!node) { return; }
      openThreads[id] = true;
      render();
      node = document.getElementById('post-' + id);
      node.scrollIntoView({ block: 'start' });
      node.setAttribute('tabindex', '-1');
      node.focus({ preventScroll: true });
    }
    if (document.getElementById('post-' + id)) { reveal(); return; }
    HubAPI.get('/api/posts/' + id).then(function (p) {
      posts = [p].concat(posts.filter(function (x) { return x.id !== p.id; }));
      render();
      reveal();
    }, function (err) {
      say(err.status === 404 ? 'That post is no longer on the discussion board.' : err.message);
    });
  }

  /* ---------- category menu ---------- */
  function renderCats() {
    catList.innerHTML = '';
    var entries = [{ id: 'all', name: 'All posts', count: totalPosts }].concat(cats);
    entries.forEach(function (c) {
      var li = document.createElement('li');
      var b = el('button', 'cat-btn');
      b.type = 'button';
      b.setAttribute('aria-pressed', state.cat === c.id ? 'true' : 'false');
      b.appendChild(el('span', '', c.name));
      b.appendChild(el('span', 'n', String(c.count)));
      b.addEventListener('click', function () { setCategory(c.id); });
      li.appendChild(b);
      catList.appendChild(li);
    });

    var current = catById(state.cat);
    catTitle.textContent = current ? current.name : 'All posts';
    catDesc.textContent = current ? current.desc : 'Every conversation, newest first.';
  }

  function setCategory(id) {
    state.cat = id;
    try {
      history.replaceState(null, '', id === 'all' ? location.pathname : '#' + id);
    } catch (e) { /* some browsers block this on local files: ignore */ }
    if (id !== 'all') { postCat.value = id; toggleEventField(); }
    say('');
    renderCats();
    loadPosts(false);
  }

  /* ---------- form ---------- */
  function setupForm() {
    postCat.innerHTML = '';
    cats.forEach(function (c) {
      var o = el('option', '', c.name);
      o.value = c.id;
      postCat.appendChild(o);
    });
    postCat.value = state.cat !== 'all' ? state.cat : 'general';
    toggleEventField();
    fillMyName();
  }

  function toggleEventField() { eventField.hidden = postCat.value !== 'events'; }
  postCat.addEventListener('change', toggleEventField);

  postForm.addEventListener('submit', function (e) {
    e.preventDefault();
    if (posting) { return; }
    var title = $('postTitle').value.trim();
    var body = $('postBody').value.trim();
    var name = $('postName').value.trim();
    var cat = postCat.value;

    if (!cat) { formError.textContent = 'The categories have not loaded yet. Please try again in a moment.'; return; }
    if (!title) { formError.textContent = 'Add a title so people know what the post is about.'; return; }
    if (!body) { formError.textContent = 'Add some details so people can respond.'; return; }
    formError.textContent = '';

    posting = true;
    var submit = postForm.querySelector('button[type="submit"]');
    submit.disabled = true;

    HubAPI.post('/api/posts', {
      cat: cat, title: title, body: body, author: name,
      eventDate: cat === 'events' ? postDate.value : ''
    }).then(function () {
      $('postTitle').value = '';
      $('postBody').value = '';
      postDate.value = '';
      fillMyName();
      compose.open = false;

      filterText.value = ''; state.q = '';
      setCategory(state.cat === 'all' ? 'all' : cat);
      say('Posted in ' + catById(cat).name + '.');
      refreshCounts();
    }, function (err) {
      formError.textContent = err.message;   // the text they typed stays in the form
    }).then(function () {
      posting = false;
      submit.disabled = false;
    });
  });

  /* ---------- threads ---------- */
  function buildThread(p) {
    var art = el('article', 'thread glass');
    art.id = 'post-' + p.id;

    var head = el('div', 'thread-head');
    var c = catById(p.cat);
    if (c && state.cat === 'all') { head.appendChild(el('span', 'tag', c.name)); }
    if (p.sample) { head.appendChild(el('span', 'tag quiet', 'Sample')); }
    head.appendChild(el('span', '', p.author));
    head.appendChild(el('span', '', ago(p.time)));
    art.appendChild(head);

    art.appendChild(el('h3', 'thread-title', p.title));
    if (p.eventDate && prettyDate(p.eventDate)) {
      art.appendChild(el('p', 'event-date', 'Event date: ' + prettyDate(p.eventDate)));
    }
    art.appendChild(el('p', 'thread-body', p.body));

    var actions = el('div', 'thread-actions');

    // Problems with Helpful/Save show right under this post, not at the top of the page.
    var actionMsg = el('p', 'form-error');
    actionMsg.setAttribute('role', 'alert');

    var helpful = el('button', 'btn neo small', 'Helpful (' + p.helpful + ')');
    helpful.type = 'button';
    helpful.setAttribute('aria-pressed', p.likedByMe ? 'true' : 'false');
    helpful.addEventListener('click', function () {
      helpful.disabled = true;
      actionMsg.textContent = '';
      var call = p.likedByMe ? HubAPI.del : HubAPI.put;
      call('/api/posts/' + p.id + '/helpful').then(function (r) {
        p.helpful = r.helpful;
        p.likedByMe = r.likedByMe;
        helpful.textContent = 'Helpful (' + p.helpful + ')';
        helpful.setAttribute('aria-pressed', p.likedByMe ? 'true' : 'false');
      }, function (err) {
        actionMsg.textContent = err.message;
      }).then(function () { helpful.disabled = false; });
    });
    actions.appendChild(helpful);

    var repliesBtn = el('button', 'btn neo small', 'Replies (' + p.replies.length + ')');
    repliesBtn.type = 'button';
    var isOpen = !!openThreads[p.id];
    repliesBtn.setAttribute('aria-expanded', isOpen ? 'true' : 'false');
    repliesBtn.setAttribute('aria-pressed', isOpen ? 'true' : 'false');
    actions.appendChild(repliesBtn);
    if (window.HubSaved) {
      var snippet = p.body.length > 120 ? p.body.slice(0, 119) + '\u2026' : p.body;
      actions.appendChild(HubSaved.button({
        kind: 'post', id: p.id, title: p.title, subtitle: snippet + ' (by ' + p.author + ')',
        url: 'discussion.html#post-' + p.id
      }));
    }
    art.appendChild(actions);
    art.appendChild(actionMsg);

    var box = el('div', 'replies');
    box.hidden = !isOpen;

    p.replies.forEach(function (r) {
      var rep = el('div', 'reply');
      var who = el('div', 'who');
      who.appendChild(el('span', '', r.author));
      who.appendChild(el('span', '', ago(r.time)));
      rep.appendChild(who);
      rep.appendChild(el('p', '', r.body));
      box.appendChild(rep);
    });

    var rf = el('form', 'reply-form');
    rf.noValidate = true;
    var ta = el('textarea', 'neo-inset');
    ta.maxLength = 600;
    ta.placeholder = 'Write a reply';
    ta.setAttribute('aria-label', 'Your reply');
    var row = el('div', 'row');
    var nm = el('input', 'neo-inset');
    nm.type = 'text'; nm.maxLength = 30; nm.placeholder = 'Your name (optional)';
    nm.value = myName();
    nm.readOnly = !!myName();
    nm.setAttribute('aria-label', 'Your name (optional)');
    var send = el('button', 'btn btn-primary small', 'Reply');
    send.type = 'submit';
    row.appendChild(nm); row.appendChild(send);
    var replyError = el('p', 'form-error');
    replyError.setAttribute('role', 'alert');
    rf.appendChild(ta); rf.appendChild(row); rf.appendChild(replyError);
    rf.addEventListener('submit', function (e) {
      e.preventDefault();
      var text = ta.value.trim();
      if (!text) { ta.focus(); return; }
      if (send.disabled) { return; }
      send.disabled = true;
      replyError.textContent = '';
      HubAPI.post('/api/posts/' + p.id + '/replies', { body: text, author: nm.value.trim() })
        .then(function (r) {
          p.replies.push(r);
          p.replyCount = p.replies.length;
          openThreads[p.id] = true;
          render();
        }, function (err) {
          send.disabled = false;
          replyError.textContent = err.message;   // what they typed stays in the box
        });
    });
    box.appendChild(rf);
    art.appendChild(box);

    repliesBtn.addEventListener('click', function () {
      openThreads[p.id] = !openThreads[p.id];
      box.hidden = !openThreads[p.id];
      repliesBtn.setAttribute('aria-expanded', openThreads[p.id] ? 'true' : 'false');
      repliesBtn.setAttribute('aria-pressed', openThreads[p.id] ? 'true' : 'false');
    });

    return art;
  }

  function render() {
    threadsEl.innerHTML = '';
    posts.forEach(function (p) { threadsEl.appendChild(buildThread(p)); });
    emptyEl.hidden = loadFailed || posts.length > 0;
    moreWrap.hidden = posts.length >= matching;
    moreBtn.disabled = false;
    if (!moreWrap.hidden) { moreBtn.textContent = 'Show more posts (' + (matching - posts.length) + ' left)'; }
  }

  /* search waits until the person stops typing, so we do not ask the server on every key */
  var searchTimer = null;
  filterText.addEventListener('input', function () {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(function () {
      state.q = filterText.value.trim();
      loadPosts(false);
    }, 300);
  });
  sortBy.addEventListener('change', function () { state.sort = sortBy.value; loadPosts(false); });

  /* ---------- start ---------- */
  function start() {
    say('Loading posts...');
    retryBtn.hidden = true;
    HubAPI.get('/api/discussion/categories').then(function (d) {
      applyCategories(d);
      loadFailed = false;
      var fromHash = location.hash.replace('#', '');
      var postLink = /^post-(\d+)$/.exec(fromHash);
      if (postLink) { focusPostId = Number(postLink[1]); }
      else if (catById(fromHash)) { state.cat = fromHash; }
      say('');
      setupForm();
      renderCats();
      loadPosts(false);
    }, function (err) {
      fail(err.message, start);
    });
  }

  /* The address changed without a reload (Back button, or a #post- link on this page). */
  window.addEventListener('hashchange', function () {
    var h = location.hash.replace('#', ''), m = /^post-(\d+)$/.exec(h);
    if (m) { focusPostId = Number(m[1]); showFocusedPost(); }
    else if (catById(h) && h !== state.cat) { setCategory(h); }
  });

  if (window.HubAuth) { HubAuth.onChange(fillMyName); }
  start();
})();
