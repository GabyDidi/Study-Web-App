/* MTU Study Hub: talks to the back end (the Python API in /backend)
   Every page that needs data loads this file before its own script.

   WHERE IS THE API?
   - Open the site at http://localhost:8000 (the back end serves the pages too): nothing to set.
   - Pages opened from another localhost port, such as VS Code Live Server (:5500): the API is
     assumed to be on port 8000 of the same machine. That site address must be in CORS_ORIGINS.
   - Site hosted somewhere else (GitHub Pages, Netlify...): put the API address in API_URL below,
     for example 'https://mtu-study-hub-api.onrender.com', and add the site's address to CORS_ORIGINS.
   - Do not double-click the .html files: browsers block that. Start the back end and use the address above.

   FOR SLOW OR UNSTABLE WI-FI
   - Every request has a time limit, so a page never sits on "Loading..." forever.
   - If loading something fails because of the connection, it is tried once more by itself.
     (Only loading. Posting, replying and uploading are never repeated automatically,
     so nothing can be posted twice.)
*/
(function () {
  'use strict';

  var API_URL = '';   // leave '' unless the API is on a different address from the site

  var TIMEOUT = { read: 20000, write: 30000, upload: 180000 };   // milliseconds

  /* Fetch with a time limit. Old browsers without AbortController just wait normally. */
  function fetchWithTimeout(url, init, ms) {
    if (!window.AbortController) { return fetch(url, init); }
    var ctrl = new AbortController(), timer = setTimeout(function () { ctrl.abort(); }, ms);
    init.signal = ctrl.signal;
    return fetch(url, init).then(function (res) { clearTimeout(timer); return res; },
      function (e) { clearTimeout(timer); throw e; });
  }

  /* WHERE IS THE API? Worked out once, the first time a page needs it.
     If the back end is serving this page (on ANY port, 8000 or not), use this same address.
     Only if it is not (for example VS Code Live Server on :5500) fall back to port 8000. */
  var findBase;
  var isLocal = /^(localhost|127\.0\.0\.1|\[::1\])$/.test(location.hostname);
  if (API_URL || !isLocal || location.port === '8000' || location.protocol === 'file:') {
    findBase = Promise.resolve(API_URL);
  } else {
    var fallback = location.protocol + '//' + location.hostname + ':8000';
    findBase = fetchWithTimeout('/api/health', { cache: 'no-store' }, 4000)
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (j) { return j && j.status === 'ok' ? '' : fallback; }, function () { return fallback; });
  }
  var BASE = API_URL;
  findBase.then(function (b) { BASE = b; if (window.HubAPI) { window.HubAPI.base = b; } });

  /* A random id for this browser, so "Helpful" counts once per person.
     It is not a login and holds no personal data. */
  function makeId() {
    try { if (window.crypto && crypto.randomUUID) { return crypto.randomUUID(); } } catch (e) { /* use fallback */ }
    var bytes = new Uint8Array(16), id = '';
    (window.crypto || window.msCrypto).getRandomValues(bytes);
    for (var i = 0; i < bytes.length; i++) { id += ('0' + bytes[i].toString(16)).slice(-2); }
    return id;
  }

  var clientId = null;
  try { clientId = localStorage.getItem('hub-client'); } catch (e) { /* storage blocked */ }
  if (!clientId || !/^[A-Za-z0-9_-]{8,64}$/.test(clientId)) {
    clientId = makeId();
    try { localStorage.setItem('hub-client', clientId); } catch (e) { /* just use it for this visit */ }
  }

  /* Turn whatever went wrong into one sentence a student can read. */
  function friendly(status, body) {
    var d = body && body.detail;
    if (typeof d === 'string') { return d; }
    if (Array.isArray(d) && d.length) {
      var field = d[0].loc && d[0].loc.length ? String(d[0].loc[d[0].loc.length - 1]) : '';
      var msg = String(d[0].msg || 'Please check what you typed.').replace(/^Value error, /, '');
      return field && field !== 'body' ? field + ': ' + msg : msg;
    }
    if (status === 429) { return 'Too many requests. Please wait a minute and try again.'; }
    if (status === 502 || status === 503 || status === 504) { return 'The server is busy or restarting. Please try again in a moment.'; }
    if (status >= 500) { return 'The server had a problem. Please try again in a moment.'; }
    return 'Something went wrong (error ' + status + ').';
  }

  function connectionError(e) {
    var msg;
    if (location.protocol === 'file:') {
      msg = 'Cannot reach the server. Start the back end, then open the site at http://localhost:8000 instead of opening the file directly.';
    } else if (navigator.onLine === false) {
      msg = 'You are offline. Check your Wi-Fi or mobile data, then try again.';
    } else if (e && e.name === 'AbortError') {
      msg = 'The server is taking too long to answer. Your connection may be slow. Please try again.';
    } else {
      msg = 'Cannot reach the server. Check your internet connection and try again.';
    }
    var err = new Error(msg);
    err.status = 0;
    return err;
  }

  function wait(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }

  function request(method, path, options) {
    options = options || {};
    var canRetry = method === 'GET';
    return findBase.then(function () { return attempt(method, path, options); })
      .catch(function (err) {
        // A read that failed because of the connection gets ONE more try after a short pause.
        if (canRetry && (err.status === 0 || err.status === 502 || err.status === 503 || err.status === 504) && navigator.onLine !== false) {
          return wait(1500).then(function () { return attempt(method, path, options); });
        }
        throw err;
      });
  }

  function attempt(method, path, options) {
    var headers = { 'X-Client-Id': clientId };
    // credentials: 'include' sends the login cookie, also when the pages run on another port (Live Server).
    var init = { method: method, headers: headers, credentials: 'include' };
    if (options.json !== undefined) {
      headers['Content-Type'] = 'application/json';
      init.body = JSON.stringify(options.json);
    } else if (options.form) {
      init.body = options.form;   // FormData: the browser sets the multipart header itself
    }

    var url = BASE + path;
    if (options.query) {
      var parts = [];
      Object.keys(options.query).forEach(function (k) {
        var v = options.query[k];
        if (v !== undefined && v !== null && v !== '') { parts.push(encodeURIComponent(k) + '=' + encodeURIComponent(v)); }
      });
      if (parts.length) { url += '?' + parts.join('&'); }
    }

    var ms = options.form ? TIMEOUT.upload : (method === 'GET' ? TIMEOUT.read : TIMEOUT.write);
    return fetchWithTimeout(url, init, ms).then(function (res) {
      if (res.status === 204) { return null; }
      return res.json().catch(function () { return null; }).then(function (body) {
        if (!res.ok) {
          var err = new Error(friendly(res.status, body));
          err.status = res.status;
          throw err;
        }
        return body;
      });
    }, function (e) {
      throw connectionError(e);
    });
  }

  window.HubAPI = {
    base: BASE,
    clientId: clientId,
    get: function (path, query) { return request('GET', path, { query: query }); },
    post: function (path, json) { return request('POST', path, { json: json }); },
    put: function (path, json) { return request('PUT', path, json ? { json: json } : {}); },
    del: function (path, query) { return request('DELETE', path, { query: query }); },
    upload: function (path, formData) { return request('POST', path, { form: formData }); }
  };
})();
