/* MTU Study Hub: account page (log in, create account, profile)
   All the real work is in auth.js (window.HubAuth). This file only wires up the forms.
   Everything shown on the page uses textContent, never innerHTML. */
(function () {
  'use strict';

  function $(id) { return document.getElementById(id); }
  var Auth = window.HubAuth;
  var params = new URLSearchParams(location.search);
  var next = Auth.safeNext(params.get('next'));

  if (params.get('why') === 'save') { $('whyNotice').hidden = false; }
  $('matricHint').textContent = Auth.config.MATRIC_HINT;

  /* Turn a form button into "Please wait..." while something slow happens, and back again. */
  function busy(form, on, text) {
    var b = form.querySelector('button[type="submit"]');
    if (on) { b.dataset.label = b.textContent; b.textContent = text || 'Please wait...'; }
    else if (b.dataset.label) { b.textContent = b.dataset.label; }
    b.disabled = on;
  }

  /* Show / hide password buttons */
  Array.prototype.forEach.call(document.querySelectorAll('.show-pw'), function (btn) {
    btn.addEventListener('click', function () {
      var input = $(btn.getAttribute('data-for'));
      var show = input.type === 'password';
      input.type = show ? 'text' : 'password';
      btn.textContent = show ? 'Hide' : 'Show';
      btn.setAttribute('aria-pressed', show ? 'true' : 'false');
    });
  });

  /* ---------- Logged-out view ---------- */
  function showTab(which) {
    var login = which === 'login';
    $('loginForm').hidden = !login;
    $('signupForm').hidden = login;
    $('tabLogin').setAttribute('aria-pressed', login ? 'true' : 'false');
    $('tabSignup').setAttribute('aria-pressed', login ? 'false' : 'true');
    $('authSwitch').setAttribute('data-mode', login ? 'login' : 'signup');   // slides the toggle
    (login ? $('loginId') : $('suEmail')).focus();
  }
  $('tabLogin').addEventListener('click', function () { showTab('login'); });
  $('tabSignup').addEventListener('click', function () { showTab('signup'); });
  // "New here? Create an account" / "Already have an account? Log in" links under each form
  Array.prototype.forEach.call(document.querySelectorAll('[data-go]'), function (b) {
    b.addEventListener('click', function () { showTab(b.getAttribute('data-go')); });
  });

  /* After logging in: go back to the page they came from, or to Saved. */
  function done() {
    if (params.get('next')) { location.href = next; } else { render(); window.scrollTo(0, 0); }
  }

  $('loginForm').addEventListener('submit', function (e) {
    e.preventDefault();
    var form = this, msg = $('loginMsg');
    if (form.querySelector('button[type="submit"]').disabled) { return; }
    msg.textContent = '';
    busy(form, true, 'Checking...');
    Auth.logIn($('loginId').value, $('loginPw').value).then(function () {
      $('loginPw').value = '';
      done();
    }, function (err) {
      msg.textContent = err.message;
      $('loginPw').value = '';
      $('loginPw').focus();
    }).then(function () { busy(form, false); });
  });

  $('signupForm').addEventListener('submit', function (e) {
    e.preventDefault();
    var form = this, msg = $('signupMsg');
    if (form.querySelector('button[type="submit"]').disabled) { return; }
    msg.textContent = '';
    busy(form, true, 'Creating your account...');
    Auth.signUp({
      email: $('suEmail').value, matric: $('suMatric').value, displayName: $('suName').value,
      password: $('suPw').value, confirm: $('suPw2').value
    }).then(function () {
      form.reset();
      done();
    }, function (err) {
      msg.textContent = err.message;   // what they typed stays in the form
    }).then(function () { busy(form, false); });
  });

  /* ---------- Logged-in view ---------- */
  function maskMatric(m) {
    // Show only the end, in case someone is looking over your shoulder.
    return m.length <= 4 ? m : m.slice(0, 2) + '•'.repeat(Math.max(2, m.length - 5)) + m.slice(-3);
  }

  function render() {
    var user = Auth.cached();
    $('guestView').hidden = !!user;
    $('userView').hidden = !user;
    $('pageHead').classList.toggle('auth-mode', !user);   // logged out: the welcome text is the heading
    if (!user) {
      $('pageTitle').textContent = 'Your account';
      $('pageLead').textContent = 'Log in to save past questions, courses, sites and posts in one place.';
      return;
    }
    $('whyNotice').hidden = true;
    $('pageTitle').textContent = 'Hello, ' + user.displayName;
    $('pageLead').textContent = 'Manage your account here. Your saved items are on the Saved page.';
    $('profileInitial').textContent = Auth.initial(user.displayName);
    $('profileName').textContent = user.displayName;
    $('profileEmail').textContent = user.email;
    $('profileMatric').textContent = maskMatric(user.matric);
    $('profileJoined').textContent = new Date(user.created).toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric' });
    $('pwUser').value = user.email;          // helps password managers know which account this is
    if (document.activeElement !== $('newName')) { $('newName').value = user.displayName; }
  }

  $('logoutBtn').addEventListener('click', function () {
    Auth.logOut().then(function () { showTab('login'); });
  });

  $('nameForm').addEventListener('submit', function (e) {
    e.preventDefault();
    var msg = $('nameMsg');
    Auth.updateDisplayName($('newName').value).then(function (u) {
      msg.textContent = 'Saved. You now appear as ' + u.displayName + '.';
    }, function (err) { msg.textContent = err.message; });
  });

  $('pwForm').addEventListener('submit', function (e) {
    e.preventDefault();
    var form = this, msg = $('pwMsg');
    if (form.querySelector('button[type="submit"]').disabled) { return; }
    msg.textContent = '';
    busy(form, true);
    Auth.changePassword($('oldPw').value, $('newPw').value, $('newPw2').value).then(function () {
      form.reset();
      msg.textContent = 'Your password has been changed.';
    }, function (err) { msg.textContent = err.message; })
      .then(function () { busy(form, false); });
  });

  $('deleteForm').addEventListener('submit', function (e) {
    e.preventDefault();
    var form = this, msg = $('delMsg');
    if (form.querySelector('button[type="submit"]').disabled) { return; }
    msg.textContent = '';
    busy(form, true, 'Deleting...');
    Auth.deleteAccount($('delPw').value).then(function () {
      form.reset();
      showTab('signup');
    }, function (err) { msg.textContent = err.message; })
      .then(function () { busy(form, false); });
  });

  Auth.onChange(render);   // logging out in another tab updates this page too
  render();
  if (!Auth.cached() && params.get('tab') === 'signup') { showTab('signup'); }
})();
