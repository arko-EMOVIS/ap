/* AP.queue: a list beside its open item, worked from the keyboard. Today, Files, Purchase Orders and Shared Invoices all
   use it, so what a person learns on one screen works on the next.
     AP.queue({ list, sections, open, keys, none })
   sections() → [{ title, items: [{ id, title, text, amount, note, tone }] }]; open(id) draws the item (null: none);
   keys: { Enter, d, w, u } → functions. Up and Down open the next item at once. When the open item leaves the list, the
   one that took its place opens by itself. */
(function () {
  var AP = window.AP, h = AP.h;

  function row(x, on) {
    return h`<li role="none"><div class="s4-list-item" role="option" data-value="${x.id}" data-split-open tabindex="${on ? 0 : -1}" aria-selected="${on}">
      <span class="s4-list-content"><span class="s4-list-headline">${x.title}</span><span class="s4-list-supporting">${x.text}</span></span>
      <span class="s4-list-trailing"><span class="s4-list-amount">${x.amount}</span><span class="am-note" data-tone="${x.tone || ''}">${x.note}</span></span></div></li>`;
  }

  AP.queue = function (o) {
    var q = { current: null, order: [], off: false, acted: false, took: false }, list = AP.$(o.list), split = list.closest('.am-split'), shown = null;
    /* open the item, and keep the keyboard somewhere: drawing the pane again throws away the button that had the focus. After an
       act it goes to the open row, so the next key works on the next item; after a refresh, back to the same button */
    q.show = function (id, from) {
      var a = from || document.activeElement, inside = split.contains(a) && !list.contains(a), aid = a.id, same = id === shown && !q.acted;
      q.acted = false; shown = id; o.open(id);
      q.took = inside && document.activeElement === document.body;
      if (!q.took) return;
      var to = (same && aid && AP.$(aid)) || q.el() || split.querySelector('[data-not-twins]');
      if (to && to.getClientRects().length) { to.focus({ preventScroll: true }); q.took = document.activeElement === document.body; }
    };

    q.visible = function () {
      return !list.closest('.s4-view').hidden && !S4.pages.current(AP.app()) && !document.querySelector('dialog[open]') && AP.store.phase === 'ready';
    };
    q.render = function () {
      var secs = o.sections().filter(function (s) { return s.items.length; });
      var order = [].concat.apply([], secs.map(function (s) { return s.items.map(function (x) { return x.id; }); }));
      if (q.off) q.current = null;
      else if (order.indexOf(q.current) < 0) {
        /* the item that came after the one that left, still in the list; else the one before it */
        var at = q.order.indexOf(q.current), after = at < 0 ? [] : q.order.slice(at + 1).concat(q.order.slice(0, at).reverse());
        q.current = after.filter(function (id) { return order.indexOf(id) >= 0; })[0] || order[0] || null;
      }
      q.order = order;
      var from = document.activeElement, had = list.contains(from), top = list.scrollTop;
      var changed = AP.draw(list, h`${secs.map(function (s) {
        return h`<li class="s4-list-subheader">${s.title} <span class="am-sub">${s.items.length}</span></li>${s.items.map(function (x) { return row(x, x.id === q.current); })}`;
      })}${!order.length && o.none ? h`<li class="am-none" role="none">${o.none()}</li>` : ''}`);
      if (changed) { list.scrollTop = top; var el = q.el(); if (el) { if (had) el.focus({ preventScroll: true }); AP.reveal(el); } }
      q.show(q.current, from);
    };
    q.el = function () { return list.querySelector('[aria-selected="true"]'); };
    q.select = function (id, focus) {
      if (q.order.indexOf(id) < 0) return false;
      q.current = id; q.off = false;
      list.querySelectorAll('[role="option"]').forEach(function (x) { var on = x.dataset.value === id; x.setAttribute('aria-selected', String(on)); x.tabIndex = on ? 0 : -1; });
      list._apHtml = null;                       /* the marks on screen moved without a redraw */
      var el = q.el(); if (focus && el) el.focus({ preventScroll: true });
      AP.reveal(el); q.show(id);
      return true;
    };
    /* nothing in the list is open: the pane shows something of its own (Today's double entries) */
    q.clear = function () { q.off = true; q.current = null; list._apHtml = null; q.render(); };
    /* the open row folds away, then the list closes up: after() draws the new list */
    q.leave = function (after) {
      var el = q.el(), li = el && el.closest('li');
      if (!li || !list.offsetParent) return after();
      Promise.resolve(S4.transition.reveal(li, { open: false })).then(after, after);
    };
    list.addEventListener('s4-change', function (e) { if (e.target === list && e.detail.value !== q.current) q.select(e.detail.value); });

    var OWN = '[role="menu"], .s4-button-group, table, .am-viewer-pages, .s4-split-grip, .s4-nav-rail, .am-people';
    document.addEventListener('keydown', function (e) {
      if (e.defaultPrevented || e.ctrlKey || e.metaKey || e.altKey || AP.typing(e) || !q.visible()) return;
      var t = e.target, key = e.key.length === 1 ? e.key.toLowerCase() : e.key;
      if ((key === 'ArrowDown' || key === 'ArrowUp') && !t.closest(OWN)) {
        var i = q.order.indexOf(q.current) + (key === 'ArrowDown' ? 1 : -1);
        e.preventDefault(); e.stopPropagation();
        if (q.order[i]) q.select(q.order[i], true); else if (i < 0 && q.current && o.above) o.above();
        return;
      }
      var act = o.keys && o.keys[key]; if (!act || e.repeat) return;
      /* Enter on a control is that control's; but the menu link of the screen already open leads nowhere, so after a click on it Enter
         does what the button says */
      if (key === 'Enter' && t.closest('button, a, summary, table, .s4-nav-rail') && !t.closest('.s4-nav-rail [aria-current]')) return;
      e.preventDefault(); e.stopPropagation(); act();
    }, true);
    return q;
  };

  /* AP.twoStep: copying is the first act, saying it is done is the second. The filled button is always the next of the two,
     and Enter presses it. */
  AP.twoStep = function () {
    var copied = {}, at = 0;
    return {
      is: function (k) { return !!copied[k]; },
      copied: function (k) { copied[k] = true; at = Date.now(); },
      clear: function (k) { delete copied[k]; },
      ready: function () { return Date.now() - at > 700; }            /* a double press never marks something done */
    };
  };

  /* The note a person writes when a suggestion is wrong. It opens under the buttons, keeps what was typed (by key) through
     refreshes and other items, and Claude reads it in its next run. */
  var drafts = {};
  AP.wrongNote = function (id, key, label) {
    return h`<div class="s4-expand" id="${id}" data-variant="inset" hidden><form class="s4-expand-body" data-wrong="${key}">
      <div class="s4-text-field"><textarea id="${id}-note" rows="2"></textarea><label for="${id}-note">What Is Wrong? (Optional)</label></div>
      <p class="am-muted">${label}</p>
      <div class="s4-expand-actions"><button class="s4-button" data-variant="text" data-color="neutral" type="button" data-expand-close="cancel">Cancel</button><button class="s4-button" data-variant="tonal" data-color="neutral" type="submit">Mark Wrong</button></div></form></div>`;
  };
  AP.askWrong = function (id) { S4.expand.open(id); setTimeout(function () { var t = AP.$(id + '-note'); if (t) t.focus({ preventScroll: true }); AP.reveal(t); }, 60); };
  /* draw a pane that holds a note: an open note stays open, with its words and its cursor, when the pane is drawn again */
  AP.drawWithNote = function (el, html, id) {
    var t = AP.$(id + '-note'), f = t && t.closest('form'), was = f && !AP.$(id).hidden ? f.dataset.wrong : null, typing = was && document.activeElement === t, at = typing ? t.selectionStart : 0;
    if (!AP.draw(el, html)) return false;
    t = AP.$(id + '-note'); if (!t) return true;
    f = t.closest('form'); t.value = drafts[f.dataset.wrong] || '';
    if (was === f.dataset.wrong) { AP.$(id).hidden = false; if (typing) { t.focus({ preventScroll: true }); t.setSelectionRange(at, at); } }
    return true;
  };
  document.addEventListener('input', function (e) { var f = e.target.closest('form[data-wrong]'); if (f) drafts[f.dataset.wrong] = e.target.value; });
  document.addEventListener('keydown', function (e) {
    /* Enter marks it, Shift+Enter starts a new line */
    var f = e.key === 'Enter' && !e.shiftKey && !e.isComposing && e.target.closest('form[data-wrong] textarea') && e.target.closest('form');
    if (f) { e.preventDefault(); f.requestSubmit(); }
  });
  /* the note folds away: back to the button it came from */
  function back(form) {
    var box = form.closest('.s4-expand'), b = AP.$(box.id.replace('-wrong', '-bad'));
    setTimeout(function () { var a = document.activeElement; if (b && b.isConnected && (a === document.body || box.contains(a))) b.focus({ preventScroll: true }); }, 0);
  }
  document.addEventListener('s4-close', function (e) { var f = e.target.querySelector && e.target.querySelector(':scope > form[data-wrong]'); if (f) back(f); });
  AP.draft = { take: function (key) { var d = drafts[key] || ''; delete drafts[key]; return d.trim(); } };
})();
