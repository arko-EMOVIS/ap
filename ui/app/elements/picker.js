/* Selecting something by hand, when AP has no answer or not the right one: an invoice for a payment, a PDF, a vendor folder, a
   person. A search field with what fits best already under it. One is open at a time, in the slot with its key:
   <div data-slot="key"></div>. Call put() after a screen is drawn again, so an open one stays with what was typed. */
(function () {
  var AP = window.AP, h = AP.h, now = null, SHOWN = 6;
  var box = document.createElement('div'); box.className = 'am-picker';
  box.innerHTML = '<div class="am-picker-top"><div class="s4-search am-grow" role="search"><span class="s4-icon" data-icon="search"></span><input class="s4-search-input" type="text" id="picker-find" role="combobox" aria-expanded="true" aria-controls="picker-list" autocomplete="off" spellcheck="false"></div>' +
    '<button class="s4-icon-button" type="button" id="picker-cancel" aria-label="Cancel" data-tooltip="Cancel"><span class="s4-icon" data-icon="close"></span></button></div><div id="picker-list" role="listbox"></div>';
  var find = box.querySelector('input'), list = box.querySelector('[role="listbox"]'), hits = [], at = 0;

  function slot(root) { return Array.prototype.filter.call(root.querySelectorAll('[data-slot]'), function (s) { return s.dataset.slot === now.key; })[0]; }
  function aim(n) {
    if (!hits.length) return find.removeAttribute('aria-activedescendant');
    at = (n + hits.length) % hits.length;
    list.querySelectorAll('[data-pick]').forEach(function (b) { b.setAttribute('aria-selected', String(+b.dataset.pick === at)); });
    find.setAttribute('aria-activedescendant', 'pick-' + at);
  }
  function draw() {
    if (!now) return;
    if (!now.all) { hits = []; return AP.draw(list, h`<p class="am-muted am-picker-more" role="status">Loading…</p>`); }
    var hit = AP.matcher(find.value), fit = now.all.filter(function (x) { return hit(x.words || x.title + ' ' + (x.text || '')); }), more;
    hits = fit.slice(0, SHOWN); more = fit.length - hits.length;
    AP.draw(list, h`${hits.map(function (x, n) { return h`<button class="am-hit" type="button" role="option" tabindex="-1" id="pick-${n}" data-pick="${n}" aria-selected="false"><span><b>${x.title}</b>${x.text ? h`<small>${x.text}</small>` : ''}</span><span class="s4-num">${x.amount || ''}</span></button>`; })}
      ${!fit.length ? h`<p class="am-muted am-picker-more">No results.</p>` : more ? h`<p class="am-muted am-picker-more">${more.toLocaleString('en-US')} more. Type to narrow the list.</p>` : ''}`);
    aim(0);
  }
  function choose(n) { var x = hits[n], o = now; if (!x) return; AP.picker.close(); o.pick(x.id); }

  AP.picker = {
    key: function () { return now ? now.key : ''; },
    /* o: key, label, from() gives the list or a promise of it ([{ id, title, text, amount, words }], best first), pick(id), again() draws the screen */
    open: function (root, o) {
      now = o; find.value = ''; find.placeholder = o.label; find.setAttribute('aria-label', o.label); list.setAttribute('aria-label', o.label); o.back = document.activeElement;
      Promise.resolve(o.from()).then(function (all) { if (now === o) { if (all) { o.all = all; draw(); } else AP.picker.close(); } });
      draw(); AP.picker.put(root); find.focus({ preventScroll: true }); setTimeout(function () { if (now === o) AP.reveal(box); }, 60);
    },
    put: function (root) {
      if (!now) return; var s = slot(root), typing = document.activeElement === find || now.typing;
      if (!s) { if (box.isConnected && root.contains(box) || !box.isConnected) AP.picker.close(); return; }
      if (box.parentNode !== s) { s.appendChild(box); if (typing) find.focus({ preventScroll: true }); }
    },
    /* before a screen is drawn: taking the field off the page would lose the cursor */
    keep: function () { if (now) now.typing = document.activeElement === find; },
    close: function () { var o = now; now = null; box.remove(); if (o && o.back && o.back.isConnected) o.back.focus({ preventScroll: true }); }
  };
  find.addEventListener('input', draw);
  find.addEventListener('keydown', function (e) {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); aim(at + (e.key === 'ArrowDown' ? 1 : -1)); }
    else if (e.key === 'Enter') { e.preventDefault(); e.stopPropagation(); choose(at); }
    else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); AP.picker.close(); }
  });
  list.addEventListener('mousemove', function (e) { var b = e.target.closest('[data-pick]'); if (b && +b.dataset.pick !== at) aim(+b.dataset.pick); });
  list.addEventListener('mousedown', function (e) { e.preventDefault(); });
  box.addEventListener('click', function (e) {
    e.stopPropagation(); var b = e.target.closest('button'); if (!b) return;
    if (b.id === 'picker-cancel') AP.picker.close(); else if (b.dataset.pick) choose(+b.dataset.pick);
  });

  /* every invoice in the tracker. first(i) is smaller for what fits better */
  AP.invoiceChoices = function (some, first) {
    var S = AP.store;
    return some.map(function (i) { return [first(i), i]; }).sort(function (a, b) { return a[0] - b[0] || String(b[1].received || '').localeCompare(String(a[1].received || '')); }).map(function (x) {
      var i = x[1];
      return { id: i.id, title: i.vendor + ' ' + i.number, text: i.company + (i.invoice_date ? ', ' + AP.date(i.invoice_date) : '') + ', ' + S.STAGE[S.stage(i)], amount: S.amount(i),
        words: [i.vendor, i.number, i.company, i.vendor_id, i.prpo, i.requestor, AP.plain(i.amount), AP.money(i.amount, i.currency)].join(' ') };
    });
  };
})();
