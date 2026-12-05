/* MTU Study Hub: student accounts and saved items
   Load order on every page: api.js, then auth.js, then common.js, then the page's own script.

   Accounts now live on the SERVER (see backend/app/routers/accounts.py), so they work on every
   device. Logging in gives the browser an HttpOnly cookie: JavaScript cannot read it, which means
   a script injected into a page cannot steal someone's login.

   Pages only call HubAuth.* and HubSaved.* below. Everything that talks to the server returns a
   Promise. Two things answer instantly instead, because the header and the Save buttons need them
   while the page is drawing:
     HubAuth.cached()      who is logged in, remembered from the last check (refreshed in the background)
     HubSaved.isSaved()    from the list of saved items loaded when the page opened

   SECURITY NOTES
   - The server checks everything again. The checks here are only for quick messages while typing.
   - Everything a user types is shown with textContent, never innerHTML.
   - The "next" page after logging in must be one of our own pages (no open redirect).
*/
(function () {
  'use strict';

  /* ---------- Settings: keep the same as the server (backend/.env) ---------- */
  var CONFIG = {
    EMAIL_DOMAINS: ['mtu.edu.ng'],
    MATRIC_PATTERN: /^[A-Za-z0-9\/-]{6,20}$/,
    MATRIC_HINT: 'Use your matric number as printed on your ID card (letters, numbers, / or -).',
    MIN_PASSWORD: 8
  };

  var API = window.HubAPI;
  var KEY_ME = 'hub-me-v2';            // a copy of "who is logged in", only so the header can draw instantly

  /* ---------- small storage helpers that never crash the page ---------- */
  function readMe() {
    try { var raw = sessionStorage.getItem(KEY_ME); return raw ? JSON.parse(raw) : null; } catch (e) { return null; }
  }
  function writeMe(u) {
    try { if (u) { sessionStorage.setItem(KEY_ME, JSON.stringify(u)); } else { sessionStorage.removeItem(KEY_ME); } } catch (e) { /* ignore */ }
  }
  // Clean up the old browser-only accounts from the first version, if any are left on this device.
  try { ['hub-accounts-v1', 'hub-session-v1', 'hub-login-lock-v1'].forEach(function (k) { localStorage.removeItem(k); }); } catch (e) { /* ignore */ }

  /* ---------- quick checks while typing (the server checks again) ---------- */
  var RESERVED = /^(admin|administrator|moderator|mod|staff|mtu|support|anonymous|sample student|system)$/i;
  function cleanName(n) { return String(n || '').replace(/\s+/g, ' ').trim(); }
  function checkEmail(email) {
    email = String(email || '').trim().toLowerCase();
    if (!email) { return 'Enter your school email.'; }
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email) || email.length > 120) { return 'That email address does not look right.'; }
    var domain = email.split('@')[1];
    var ok = CONFIG.EMAIL_DOMAINS.some(function (d) { return domain === d || domain.slice(-(d.length + 1)) === '.' + d; });
    return ok ? '' : 'Use your MTU school email (it ends with @' + CONFIG.EMAIL_DOMAINS[0] + ').';
  }
  function checkMatric(m) {
    m = String(m || '').trim();
    if (!m) { return 'Enter your matric number.'; }
    return CONFIG.MATRIC_PATTERN.test(m) ? '' : 'That matric number does not look right. ' + CONFIG.MATRIC_HINT;
  }
  function checkName(n) {
    n = cleanName(n);
    if (!n) { return 'Choose a display name. This is what other students see.'; }
    if (n.length < 2 || n.length > 30) { return 'Your display name should be 2 to 30 characters.'; }
    if (!/^[A-Za-z0-9 ._'-]+$/.test(n)) { return 'Use only letters, numbers, spaces and . _ \' - in your display name.'; }
    if (RESERVED.test(n)) { return 'That name is reserved, so nobody can pretend to be staff. Please pick another.'; }
    return '';
  }
  function checkPassword(pw) {
    if (!pw) { return 'Choose a password.'; }
    if (pw.length < CONFIG.MIN_PASSWORD) { return 'Your password needs at least ' + CONFIG.MIN_PASSWORD + ' characters.'; }
    if (pw.length > 128) { return 'That password is too long (128 characters at most).'; }
    return '';
  }
  function fail(message) { return Promise.reject(new Error(message)); }

  /* ---------- who is logged in ---------- */
  var me = readMe();
  var listeners = [];
  function changed() {
    listeners.forEach(function (fn) { try { fn(me); } catch (e) { /* one bad listener must not break others */ } });
  }
  function setMe(u) {
    var before = JSON.stringify(me);
    me = u || null;
    writeMe(me);
    if (!me) { savedKeys = null; savedLoaded = Promise.resolve(); }
    if (JSON.stringify(me) !== before) { changed(); }
  }

  /* Ask the server who is logged in. Network trouble keeps the last answer; only a clear
     "not logged in" (401) logs you out on this page. */
  function refresh() {
    if (!API) { return Promise.resolve(me); }
    return API.get('/api/auth/status').then(function (d) {
      setMe(d && d.user);
      if (me) { loadSaved(); }
      return me;
    }, function () { return me; });
  }

  /* Any request that comes back "please log in" means the login expired. */
  function guard(promise) {
    return promise.catch(function (err) {
      if (err.status === 401) { setMe(null); err.message = 'Your login has expired. Please log in again.'; }
      throw err;
    });
  }

  window.HubAuth = {
    config: CONFIG,
    localOnly: false,
    check: { email: checkEmail, matric: checkMatric, name: checkName, password: checkPassword },

    cached: function () { return me; },
    current: refresh,
    onChange: function (fn) { listeners.push(fn); },

    signUp: function (form) {
      var problem = checkEmail(form.email) || checkMatric(form.matric) || checkName(form.displayName) || checkPassword(form.password);
      if (problem) { return fail(problem); }
      if (form.password !== form.confirm) { return fail('The two passwords do not match.'); }
      return API.post('/api/auth/signup', {
        email: form.email, matric: form.matric, displayName: cleanName(form.displayName), password: form.password
      }).then(function (u) { setMe(u); loadSaved(); return u; });
    },

    logIn: function (identifier, password) {
      if (!String(identifier || '').trim() || !password) { return fail('Enter your email or matric number, and your password.'); }
      return API.post('/api/auth/login', { identifier: String(identifier).trim(), password: password })
        .then(function (u) { setMe(u); loadSaved(); return u; });
    },

    logOut: function () {
      return API.post('/api/auth/logout', {}).catch(function () { /* still log out on this page */ })
        .then(function () { setMe(null); });
    },

    updateDisplayName: function (name) {
      var problem = checkName(name);
      if (problem) { return fail(problem); }
      return guard(API.put('/api/me/name', { displayName: cleanName(name) })).then(function (u) { setMe(u); return u; });
    },

    changePassword: function (oldPw, newPw, confirm) {
      var problem = checkPassword(newPw);
      if (problem) { return fail(problem); }
      if (newPw !== confirm) { return fail('The two new passwords do not match.'); }
      return guard(API.post('/api/me/password', { current: String(oldPw || ''), new: newPw }));
    },

    deleteAccount: function (password) {
      return guard(API.post('/api/me/delete', { password: String(password || '') })).then(function () { setMe(null); });
    },

    loginUrl: function (reason) {
      var here = (location.pathname.split('/').pop() || 'index.html') + location.hash;
      return 'account.html?next=' + encodeURIComponent(here) + (reason ? '&why=' + encodeURIComponent(reason) : '');
    },
    safeNext: function (next) {
      return /^[a-z-]+\.html(#[A-Za-z0-9_-]*)?$/.test(next || '') ? next : 'saved.html';
    },
    initial: function (name) { return (cleanName(name).charAt(0) || '?').toUpperCase(); }
  };

  /* ==========================================================
     Saved items, kept on the server per account
     Item: { kind, id, title, subtitle, url, savedAt }
     ========================================================== */
  var KINDS = [
    { id: 'pq', name: 'Past questions', page: 'past-questions.html' },
    { id: 'course', name: 'Courses', page: 'courses.html' },
    { id: 'book', name: 'Textbooks', page: 'courses.html#textbooks' },
    { id: 'site', name: 'Learning sites', page: 'learn.html' },
    { id: 'post', name: 'Discussion posts', page: 'discussion.html' }
  ];
  var savedKeys = null;               // Set-like object of "kind:id" for the Save buttons
  var savedLoaded = Promise.resolve();
  var savedFetch = null;              // stops two pages parts asking for the same list at once
  function itemKey(kind, id) { return kind + ':' + String(id); }

  function loadSaved() {
    if (!me || !API) { savedKeys = null; return Promise.resolve([]); }
    if (savedFetch) { return savedFetch; }
    savedFetch = savedLoaded = API.get('/api/me/saved').then(function (d) {
      savedFetch = null;
      savedKeys = {};
      d.items.forEach(function (x) { savedKeys[itemKey(x.kind, x.id)] = true; });
      changed();
      return d.items;
    }, function (err) { savedFetch = null; if (err.status === 401) { setMe(null); } return []; });
    return savedLoaded;
  }

  /* One listener repaints every Save button on the page; buttons removed from the page are dropped. */
  var liveButtons = [];
  window.HubAuth.onChange(function () {
    liveButtons = liveButtons.filter(function (x) { return document.body.contains(x.el); });
    liveButtons.forEach(function (x) { x.paint(); });
  });

  window.HubSaved = {
    KINDS: KINDS,
    list: function (kind) {
      if (!me) { return Promise.resolve([]); }
      return guard(API.get('/api/me/saved', { kind: kind && kind !== 'all' ? kind : 'all' })).then(function (d) { return d.items; });
    },
    isSaved: function (kind, id) { return !!(savedKeys && savedKeys[itemKey(kind, id)]); },
    save: function (item) {
      if (!me) { return fail('Log in to save items.'); }
      return guard(API.put('/api/me/saved', {
        kind: item.kind, id: String(item.id), title: String(item.title || '').slice(0, 300),
        subtitle: String(item.subtitle || '').slice(0, 400), url: item.url || ''
      })).then(function () {
        savedKeys = savedKeys || {};
        savedKeys[itemKey(item.kind, item.id)] = true;
        changed();
        return true;
      });
    },
    remove: function (kind, id) {
      if (!me) { return fail('Log in to manage saved items.'); }
      return guard(API.del('/api/me/saved', { kind: kind, id: String(id) })).then(function () {
        if (savedKeys) { delete savedKeys[itemKey(kind, id)]; }
        changed();
        return false;
      });
    },

    /* A ready-made "Save" button for any row. item = { kind, id, title, subtitle, url } */
    button: function (item) {
      var b = document.createElement('button');
      b.type = 'button';
      b.className = 'btn neo small save-btn';
      function paint() {
        var on = !!me && window.HubSaved.isSaved(item.kind, item.id);
        b.textContent = on ? 'Saved' : 'Save';
        b.setAttribute('aria-pressed', on ? 'true' : 'false');
        b.setAttribute('aria-label', (on ? 'Remove from saved: ' : 'Save: ') + item.title);
      }
      paint();
      b.addEventListener('click', function () {
        if (!me) { location.href = window.HubAuth.loginUrl('save'); return; }
        var on = window.HubSaved.isSaved(item.kind, item.id);
        b.disabled = true;
        (on ? window.HubSaved.remove(item.kind, item.id) : window.HubSaved.save(item))
          .then(paint, function (err) {
            if (!me) { location.href = window.HubAuth.loginUrl('save'); return; }
            b.textContent = 'Try again';
            b.title = err.message;
          })
          .then(function () { b.disabled = false; });
      });
      liveButtons.push({ el: b, paint: paint });
      return b;
    }
  };

  // Check with the server once per page load (the header first draws from the remembered copy).
  refresh();
})();
