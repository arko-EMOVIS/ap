/* AP.queue: a list beside its open item, worked from the keyboard. Today, Files, Purchase Orders and Shared Invoices all
   use it, so what a person learns on one screen works on the next.
     AP.queue({ list, sections, open, keys, none })
   sections() → [{ title, items: [{ id, title, text, amount, note, tone }] }]; open(id) draws the item (null: none);
   an item's bar is drawn under its two lines. keys: { Enter, d, w } → functions. Up and Down open the next item at once. When the open item leaves the list, the
   one that took its place opens by itself. */
(function () {
  var AP = window.AP, h = AP.h;

  function row(x, on) {
    return h`<li role="none"><div class="s4-list-item" role="option" data-value="${x.id}" data-split-open tabindex="${on ? 0 : -1}" aria-selected="${on}">
      <span class="s4-list-content"><span class="s4-list-headline">${x.title}</span><span class="s4-list-supporting">${x.text}</span></span>
      <span class="s4-list-trailing"><span class="s4-list-amount">${x.amount}</span><span class="am-note" data-tone="${x.tone || ''}">${x.note}</span></span>${x.bar || ''}</div></li>`;
  }

  AP.queue = function (o) {
    var q = { current: null, order: [], off: false, acted: false, mine: null, took: false }, list = AP.$(o.list), pane = list.closest('.am-scroll') || list, split = list.closest('.am-split'), shown = null;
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

    /* the open item was swapped by a refresh, not by the person: what they press next was meant for the one that left. Keys and
       Done wait for a moment; after typing a note they wait until the person chooses something */
    var MOMENT = 1200, heldTo = 0;
    /* q.mine: the item the person is settling. Two changes are two marks and two redraws, and it only leaves at the second */
    q.held = function () { return Date.now() < heldTo; };
    function hold(typing) { heldTo = typing ? Infinity : Date.now() + MOMENT; }
    document.addEventListener('pointerdown', function () { if (heldTo === Infinity) heldTo = 0; }, true);

    q.visible = function () {
      return !list.closest('.s4-view').hidden && !list.closest('[role=tabpanel][hidden]') && !S4.pages.current(AP.app()) && !document.querySelector('dialog[open]') && AP.store.phase === 'ready';
    };
    q.render = function () {
      var secs = o.sections().filter(function (s) { return s.items.length; });
      var order = [].concat.apply([], secs.map(function (s) { return s.items.map(function (x) { return x.id; }); }));
      if (q.off) q.current = null;
      else if (order.indexOf(q.current) < 0) {
        /* the item that came after the one that left, still in the list; else the one before it */
        var at = q.order.indexOf(q.current), after = at < 0 ? [] : q.order.slice(at + 1).concat(q.order.slice(0, at).reverse());
        if (q.current && o.keys && !q.acted && q.mine !== q.current) {
          var at2 = document.activeElement, typing = split.contains(at2) && at2.matches('textarea'); hold(typing);
          if (typing) AP.say('That item is no longer in the list, so the note was not saved.');
        }
        q.current = after.filter(function (id) { return order.indexOf(id) >= 0; })[0] || order[0] || null; q.mine = null;
      }
      q.order = order;
      var from = document.activeElement, had = list.contains(from), top = pane.scrollTop;
      var changed = AP.draw(list, h`${secs.map(function (s) {
        return h`<li class="s4-list-subheader">${s.title} <span class="am-sub">${s.items.length}</span></li>${s.items.map(function (x) { return row(x, x.id === q.current); })}`;
      })}${!order.length && o.none ? h`<li class="am-none" role="none">${o.none()}</li>` : ''}`);
      if (changed) { pane.scrollTop = top; var el = q.el(); if (el) { if (had) el.focus({ preventScroll: true }); AP.reveal(el); } }
      q.show(q.current, from);
    };
    q.el = function () { return list.querySelector('[aria-selected="true"]'); };
    q.select = function (id, focus) {
      if (q.order.indexOf(id) < 0) return false;
      if (focus) heldTo = 0;
      q.current = id; q.off = false; q.mine = null;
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
    list.addEventListener('s4-change', function (e) { if (e.target === list && e.detail.value !== q.current) { heldTo = 0; q.select(e.detail.value); } });

    var OWN = '[role="menu"], .s4-button-group, table, .am-viewer-pages, .s4-split-grip, .s4-nav-rail, .am-people';
    /* an open menu has the keyboard */
    function menuOpen(e) {
      return !!e.target.closest('[role="menu"], [role="menubar"]') || Array.prototype.some.call(document.querySelectorAll('[role="menu"]'), function (m) { return m.getClientRects().length > 0; });
    }
    document.addEventListener('keydown', function (e) {
      if (e.defaultPrevented || e.ctrlKey || e.metaKey || e.altKey || AP.typing(e) || !q.visible() || menuOpen(e)) return;
      var t = e.target, key = e.key.length === 1 ? e.key.toLowerCase() : e.key;
      if ((key === 'ArrowDown' || key === 'ArrowUp') && !t.closest(OWN)) {
        var i = q.order.indexOf(q.current) + (key === 'ArrowDown' ? 1 : -1);
        e.preventDefault(); e.stopPropagation(); heldTo = 0;
        if (q.order[i]) q.select(q.order[i], true); else if (i < 0 && q.current && o.above) o.above();
        return;
      }
      var act = o.keys && o.keys[key]; if (!act || e.repeat) return;
      /* Enter on a control is that control's; but the menu link of the screen already open leads nowhere, so after a click on it Enter
         does what the button says */
      if (key === 'Enter' && t.closest('button, a, summary, table, .s4-nav-rail') && !t.closest('.s4-nav-rail [aria-current]')) return;
      e.preventDefault(); e.stopPropagation();
      if (q.held()) { if (heldTo !== Infinity) hold(); return; }
      act();
    }, true);
    return q;
  };

  AP.exportButton = h`<button class="s4-button" data-variant="text" data-color="neutral" type="button" data-cmd="export">${AP.icon('export')}Export</button>`;

  /* The foot of a list: what was done today and what was marked wrong before, each with a way back. AP.foot(el, fields) returns
     the function that draws it; fields are the kinds of mark that belong to the screen, kinds the acts of today that do. */
  var S = AP.store;
  function takeBack(keys) {
    AP.foot.busy = true;
    return keys.reduce(function (go, k) {
      return go.then(function () {
        var act = S.acts.filter(function (a) { return !a.undone && a.undo && a.undo.do === 'mark' && a.undo.key === k; })[0];
        if (act) return S.undo(act.id);
        return S.unmark(k).then(function (ok) { if (ok) { AP.say('Undone. If it still applies, it shows now or after Claude’s next run.'); S.recheck(); } });
      });
    }, Promise.resolve()).then(function () { AP.foot.busy = false; }, function () { AP.foot.busy = false; });
  }
  function told(k) { var f = S.field(k); return S.isTax(f) ? (f + ' ' + S.said(k)).trim() : f === 'TAX' ? 'No GST or QST' : f === 'GR' || f === 'PR/PO' ? f + ' ' + S.said(k) : f === 'DUP' ? 'Not a duplicate' : f === 'FILE' ? '' : 'GR request'; }
  AP.foot = function (el, fields, kinds) {
    var rows = [], old = el.id + '-old';
    el.innerHTML = '<div></div><div hidden><button class="s4-button" data-variant="text" data-color="neutral" type="button" data-expand="' + old + '"></button><div class="s4-expand" id="' + old + '" hidden><div class="s4-expand-body"></div></div></div>';
    var now = el.children[0], before = el.children[1], body = before.querySelector('.s4-expand-body');
    function buttons() { return Array.prototype.filter.call(el.querySelectorAll('[data-take-back]'), function (b) { return b.getClientRects().length; }); }
    function one(r) {
      if (r.act) return h`<li><div class="s4-list-item am-past"><span class="s4-list-content"><span class="s4-list-headline">${r.act.text}</span><span class="s4-list-supporting">${AP.when(r.act.at, S.today)}</span></span><button class="s4-button" data-size="xs" data-variant="text" data-color="neutral" type="button" data-take-back="${rows.push(r) - 1}" aria-label="Undo: ${r.act.text}">Undo</button></div></li>`;
      var k = r.keys[0], p = k.split('|'), i = S.inv[p[0] + '|' + p[1]], m = S.marks[k], wrong = m.status === 'wrong', at = +m.at.slice(0, 4) > 2000 ? AP.when(r.today ? m.at : AP.local(m.at).slice(0, 10), S.today) : 'Before AP';
      return h`<li><div class="s4-list-item am-past"><span class="s4-list-content"><span class="s4-list-headline">${i ? i.vendor : p[0] || String(m.label || 'Vendor ' + p[1])}</span><span class="s4-list-supporting">${[wrong && p[0] ? 'Dismissed' : '', i ? i.number : '', r.keys.map(told).filter(Boolean).join(', '), at].filter(Boolean).join(', ')}</span>${m.note ? h`<q class="s4-list-supporting">${m.note}</q>` : ''}</span><button class="s4-button" data-size="xs" data-variant="text" data-color="neutral" type="button" data-take-back="${rows.push(r) - 1}" aria-label="Undo ${i ? i.vendor + ' ' + i.number : p[0]}">Undo</button></div></li>`;
    }
    el.addEventListener('click', function (e) { var b = e.target.closest('[data-take-back]'); var r = b && rows[+b.dataset.takeBack]; if (r && r.act) { b.disabled = true; S.takeBack(r.act).then(function (ok) { if (!ok) b.disabled = false; }); } else if (r) takeBack(r.keys); });
    return function () {
      var late = S.late('change').concat(S.late('file')).map(function (c) { return c.key; }), list = [], seen = {};
      Object.keys(S.marks).filter(function (k) { var s = S.marks[k].status; return (s === 'done' || s === 'wrong') && fields.indexOf(S.field(k)) >= 0 && late.indexOf(k) < 0; })
        .sort(function (a, b) { return AP.local(S.marks[a].at) < AP.local(S.marks[b].at) ? 1 : -1; }).forEach(function (k) {
          var m = S.marks[k], today = AP.local(m.at).slice(0, 10) === S.today, id = k.split('|').slice(0, 2).join('|') + m.status + today;
          if (!today && m.status !== 'wrong') return;
          if (seen[id] && fields.length > 1) seen[id].keys.unshift(k); else list.push(seen[id] = { keys: [k], today: today });
        });
      if (kinds) S.acts.filter(function (a) { return kinds.indexOf(a.kind) >= 0 && a.undo && !a.undone && AP.local(a.at).slice(0, 10) === S.today; }).forEach(function (a) { list.push({ act: a, keys: [], today: true }); });
      var had = buttons().indexOf(document.activeElement), a = list.filter(function (r) { return r.today; }), b = list.filter(function (r) { return !r.today; });
      rows = [];
      var drew = AP.draw(now, a.length ? h`<ul class="s4-list" data-style="segmented" aria-label="Done today"><li class="s4-list-subheader">Completed Today <span class="am-sub">${a.length}</span></li>${a.map(one)}</ul>` : h``);
      before.hidden = !b.length; before.firstChild.textContent = b.length + ' Previously Dismissed';
      drew = AP.draw(body, b.length ? h`<ul class="s4-list" data-style="segmented" aria-label="Dismissed before">${b.map(one)}</ul>` : h``) || drew;
      /* on to the next one, so several can go back in a row */
      if (drew && had >= 0) { var left = buttons(), to = left[Math.min(had, left.length - 1)]; if (to) to.focus({ preventScroll: true }); }
      return list.length;
    };
  };

  /* The note a person writes when a suggestion is wrong. It opens under the buttons, keeps what was typed (by key) through
     refreshes and other items, and Claude reads it in its next run. */
  var drafts = {};
  /* parts: what can be wrong by itself, when it is more than one thing: [[value, label], …] */
  AP.wrongNote = function (id, key, label, parts) {
    return h`<div class="s4-expand" id="${id}" data-variant="inset" hidden><form class="s4-expand-body" data-wrong="${key}">
      ${parts ? h`<div class="s4-chip-set" data-select="multi" data-wrong-parts aria-label="What to dismiss">${parts.map(function (p) { return h`<button class="s4-chip" data-type="filter" type="button" value="${p[0]}" aria-pressed="true">${p[1]}</button>`; })}</div>` : ''}<div class="s4-text-field am-wrong-field"><textarea id="${id}-note" rows="2"></textarea><label for="${id}-note">Reason (Optional)</label></div>
      <p class="am-muted">${label}</p>
      <div class="s4-expand-actions"><button class="s4-button" data-variant="text" data-color="neutral" type="button" data-expand-close="cancel">Cancel</button><button class="s4-button" data-variant="tonal" data-color="neutral" type="submit">Dismiss</button></div></form></div>`;
  };
  AP.askWrong = function (id) { S4.expand.open(id); setTimeout(function () { var t = AP.$(id + '-note'); if (!t) return; t.dispatchEvent(new Event('input', { bubbles: true })); t.focus({ preventScroll: true }); AP.reveal(t.closest('form')); }, 60); };
  /* draw a pane that holds a note: an open note stays open, with its words and its cursor, when the pane is drawn again */
  AP.drawWithNote = function (el, html, id) {
    var t = AP.$(id + '-note'), f = t && t.closest('form'), was = f && !AP.$(id).hidden ? f.dataset.wrong : null, typing = was && document.activeElement === t, at = typing ? t.selectionStart : 0,
      off = was ? Array.prototype.map.call(f.querySelectorAll('[data-wrong-parts] [aria-pressed="false"]'), function (b) { return b.value; }) : [];
    if (!AP.draw(el, html)) return false;
    t = AP.$(id + '-note'); if (!t) return true;
    f = t.closest('form'); t.value = drafts[f.dataset.wrong] || '';
    if (was === f.dataset.wrong) {
      f.querySelectorAll('[data-wrong-parts] button').forEach(function (b) { if (off.indexOf(b.value) >= 0) b.setAttribute('aria-pressed', 'false'); });
      AP.$(id).hidden = false; if (typing) { t.focus({ preventScroll: true }); t.setSelectionRange(at, at); } }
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
