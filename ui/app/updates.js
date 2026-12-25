/* Updates of AP itself: a button in the title bar once a new version is ready, and a category in Settings.
   Python looks, downloads and checks by itself (src/ap/updates.py); the key never comes back to the page. */
(function () {
  var AP = window.AP, h = AP.h, S = AP.store, now = { supported: false }, typing = false, added = false;

  function says() {
    var v = 'AP Beta ' + now.version;
    if (now.state === 'checking') return 'Checking for updates.';
    if (now.state === 'downloading') return 'Downloading ' + v + ', ' + Math.round(now.part * 100) + '%.';
    if (now.state === 'testing') return 'Checking that ' + v + ' works on this computer.';
    if (now.state === 'ready') return v + ' is ready. It is installed when AP closes.';
    if (now.state === 'current') return 'AP is up to date.';
    return now.state === 'problem' ? '' : 'AP checks for updates by itself.';
  }
  function busy() { return ['checking', 'downloading', 'testing'].indexOf(now.state) >= 0; }
  function draw(el) {
    var ready = now.state === 'ready';
    /* two parts: news of a check never draws over the key a person is typing */
    AP.draw(el, h`<div class="am-update-part" id="update-now"></div><div class="am-update-part" id="update-key"></div>`);
    AP.draw(AP.$('update-now'), h`<section class="s4-pane" aria-label="Updates"><div class="am-line"><div class="am-grow"><h2 class="s4-pane-title">Updates</h2>
        <p class="am-muted" role="status">${says()}</p>${now.checked_at ? h`<p class="am-muted">Last checked ${AP.when(now.checked_at, S.today)}. Installed: ${(S.info.build || '').replace(/^beta/, 'AP Beta')}.</p>` : ''}</div>
        ${ready ? h`<button class="s4-button" type="button" data-update-restart>Restart to Update</button>` : h`<button class="s4-button" data-variant="tonal" data-color="neutral" type="button" id="update-check" ${busy() ? h`disabled` : ''}>Check for Updates</button>`}</div>
        ${now.message ? h`<p class="am-warn">${AP.icon('warning')}<span>${now.message}</span></p>` : ''}</section>`);
    AP.draw(AP.$('update-key'), h`<section class="s4-pane" aria-label="GitHub Key"><h2 class="s4-pane-title">GitHub Key</h2>
        <p class="am-muted">Required while the AP repository is private. Use a key that can only read that repository. Windows keeps it encrypted on this computer.</p>
        ${now.key && !typing ? h`<div class="am-line"><div class="am-grow"><span class="s4-status">Key Saved</span></div><button class="s4-button" data-variant="tonal" data-color="neutral" type="button" id="key-replace">Replace</button><button class="s4-button" data-variant="text" data-color="neutral" type="button" id="key-remove">Remove</button></div>`
          : h`<form id="key-form" class="am-line"><div class="s4-text-field am-grow"><input type="password" id="key-box" autocomplete="off" spellcheck="false"><label for="key-box">Key</label></div><button class="s4-button" data-variant="tonal" type="submit">Save Key</button></form>`}</section>`);
  }
  function take(s) {
    if (!s || AP.isError(s)) return;
    now = s;
    AP.$('update-ready').hidden = now.state !== 'ready';
    if (now.supported && !added) { added = true; AP.settings.add({ id: 'updates', label: 'Updates', icon: 'download', draw: draw }, 'about'); }
    if (added) AP.settings.redraw('updates');
    S4.commands.refresh();
  }
  AP.updates = {
    can: function () { return now.supported; },
    check: function () { return AP.api.check_updates().then(function (r) { if (AP.isError(r)) AP.say(r.error.message); else take(r); }); }
  };
  AP.on('update', take);
  AP.ready.then(function (b) { if (b !== 'none') AP.api.update_status().then(take); });

  document.addEventListener('click', function (e) {
    if (e.target.closest('#update-check')) AP.updates.check();
    else if (e.target.closest('#key-replace')) { typing = true; AP.settings.redraw('updates'); }
    else if (e.target.closest('#key-remove')) AP.api.remove_update_key().then(function (r) { if (AP.isError(r)) return AP.say(r.error.message); take(r); AP.say('Key removed'); });
    else if (e.target.closest('[data-update-restart]')) {
      if (document.activeElement) document.activeElement.blur();   /* a box that saves when it is left */
      setTimeout(function () { AP.api.restart_to_update().then(function (r) { if (AP.isError(r)) AP.say(r.error.message); }); }, 300);
    }
  });
  document.addEventListener('submit', function (e) {
    if (e.target.id !== 'key-form') return;
    e.preventDefault();
    var box = AP.$('key-box'), send = e.target.querySelector('[type="submit"]'), key = box.value.trim();
    if (!key || send.disabled) return;
    send.disabled = true;
    AP.api.save_update_key(key).then(function (r) {
      send.disabled = false;
      if (AP.isError(r)) return AP.say(r.error.message);
      box.value = ''; typing = false; take(r); AP.say('Key saved');
    });
  });
})();
