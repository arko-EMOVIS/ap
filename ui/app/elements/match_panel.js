/* The Match panel (AP_Design.md §6.3, Decisions 48): for one invoice, the POs on it and the vendor's other POs from the
   last loaded SAP exports (each line's Ordered, Delivered, Invoiced and Open GR, and the PO's goods receipts). The person
   ticks PO line(s) and receipt(s); as they pick, Python's calculation says in words whether the picked GR covers the
   invoice's net amount within the tolerance (sapdata_match_check: exact, the engine's, never worked out here).
   Use This Match (sapdata_match_pick) makes the picked POs the invoice's lines; when the GR covers it the invoice becomes
   Ready to Record at once. When it does not, Mark Ready to Record by Hand (set_status_by_hand) is offered; History says
   "Set by hand". Every pick can be undone. Recorded, Paid and Void invoices are shown read-only.

   AP.matchPanel.mount(el, { onPicked, quiet }) -> { load(invoiceId), loadDraft(draft), data() }  (quiet: Use This Match is tonal)
   AP.matchPanel.offer(el, invoiceId, label): the Inbox's "Match Now" step for an invoice just added. */
(function () {
  var AP = window.AP = window.AP || {};
  var esc = function (t) { return t == null ? '' : AP.esc(t); };
  var uid = 0;

  function money(v, cur) { return v == null ? '<span class="ap-sd-quiet">—</span>' : AP.moneyHtml(v, cur); }
  function dateText(iso) { return AP.invoices ? AP.invoices.dateText(iso) : (iso || ''); }
  function statusPill(s) { return AP.invoices ? AP.invoices.statusPill(s) : '<span class="s4-status">' + esc(s) + '</span>'; }
  function poStatus(list) {
    return (list && list.length ? list : ['Unknown']).map(function (s) {
      var ok = /^(approved|without release strategy)$/i.test(s);
      return '<span class="s4-status"' + (ok ? '' : ' data-tone="warning"') + '>' + esc(s) + '</span>';
    }).join(' ');
  }
  function movement(t) { return t === '102' ? 'Cancellation (102)' : t === '101' ? 'Receipt (101)' : esc(t); }
  function verdict(c) {
    if (c && c.covers === true) return '<span class="s4-status" data-tone="success">Covers</span>';
    if (c && c.covers === false) return '<span class="s4-status" data-tone="warning">Does Not Cover</span>';
    return '<span class="s4-status">Not Checked</span>';
  }
  function stripEnd(t) { return String(t).replace(/[.\s]+$/, ''); }
  function say(text, extra) { S4.snackbar(Object.assign({ text: text, multiline: text.length > 80 }, extra || {})); }

  function mount(el, opts) {
    opts = opts || {};
    var n = ++uid, data = null, target = null, token = 0, timer = null, busy = false;

    function poBlock(b, cur, editable, several) {
      var dis = editable ? '' : ' disabled';
      var lines = b.lines.map(function (ln) {
        return '<tr>' + (editable || ln.picked ? '<td data-check><label class="s4-checkbox"><input type="checkbox" data-mp-line="' + esc(b.po) + '|' + esc(ln.item) + '"' + (ln.picked ? ' checked' : '') + dis +
            ' aria-label="Use PO ' + esc(b.po) + ' line ' + esc(ln.item) + '"><span class="s4-checkbox-box"></span></label></td>' : '<td data-check></td>') +
          '<td data-wrap><span class="s4-num">' + esc(ln.item) + '</span><span class="ap-sd-quiet ap-sd-sub">' + esc(ln.short_text) + '</span></td>' +
          '<td class="s4-num">' + money(ln.ordered, b.currency) + '</td><td class="s4-num">' + money(ln.delivered, b.currency) + '</td>' +
          '<td class="s4-num">' + money(ln.invoiced, b.currency) + '</td><td class="s4-num">' + money(ln.open, b.currency) + '</td></tr>';
      }).join('');
      var receipts = b.receipts.length ? '<table class="s4-table ap-mp-table" data-density="compact"><caption class="s4-visually-hidden">Goods receipts on PO ' + esc(b.po) + '</caption><thead><tr>' +
          '<th scope="col" data-check><span class="s4-visually-hidden">Use</span></th><th scope="col" class="s4-num">Goods Receipt</th><th scope="col" class="s4-num">Posted</th><th scope="col">Movement</th><th scope="col" class="s4-num">Amount</th></tr></thead><tbody>' +
          b.receipts.map(function (r) {
            return '<tr><td data-check><label class="s4-checkbox"><input type="checkbox" data-mp-rec="' + esc(b.po) + '|' + esc(r.ref) + '"' + (r.picked ? ' checked' : '') + dis +
                ' aria-label="Use goods receipt ' + esc(r.material_document) + '"><span class="s4-checkbox-box"></span></label></td>' +
              '<td class="s4-num">' + esc(r.material_document) + '</td><td class="s4-num">' + esc(dateText(r.posting_date)) + '</td><td>' + movement(r.movement_type) + '</td>' +
              '<td class="s4-num">' + money(r.amount, r.currency) + '</td></tr>';
          }).join('') + '</tbody></table>' : '<p class="ap-sd-note">No goods receipt for this PO in the Material Documents export.</p>';
      var others = b.other_invoices.length ? '<p class="ap-mp-others">Other open invoices on this PO: ' + b.other_invoices.map(function (o) {
        return '<button type="button" class="s4-table-link" data-open-invoice="' + o.id + '" data-label="' + esc(o.label) + '">' + esc(o.label) + '</button> (' + esc(o.status) + ')';
      }).join(', ') + '</p>' : '';
      var amount = editable ? '<div class="s4-text-field ap-mp-amount" data-mp-amount-box' + (several && b.picked ? '' : ' hidden') + '><label for="mp' + n + '-amt-' + esc(b.po) + '">Amount on PO ' + esc(b.po) + '</label>' +
        '<input id="mp' + n + '-amt-' + esc(b.po) + '" inputmode="decimal" autocomplete="off" data-mp-amount="' + esc(b.po) + '" value="' + esc(b.amount || '') + '"></div>' : '';
      return '<section class="ap-mp-po" aria-label="PO ' + esc(b.po) + '">' +
        '<div class="ap-mp-po-head"><h4 class="s4-title-small s4-num">PO ' + esc(b.po) + '</h4>' +
          (b.named ? '<span class="s4-status" data-tone="primary">On the Invoice</span>' : '<span class="s4-status">Same Vendor</span>') + poStatus(b.statuses) +
          '<span class="ap-mp-po-sum s4-num">Open GR ' + money(b.open_gr, b.currency) + ' · Left to Invoice ' + money(b.funds_left, b.currency) + '</span></div>' +
        '<div class="s4-table-wrap"><table class="s4-table ap-mp-table" data-density="compact"><caption class="s4-visually-hidden">PO ' + esc(b.po) + ' lines</caption><thead><tr>' +
          '<th scope="col" data-check><span class="s4-visually-hidden">Use</span></th><th scope="col">Line</th><th scope="col" class="s4-num">Ordered</th><th scope="col" class="s4-num">Delivered</th>' +
          '<th scope="col" class="s4-num">Invoiced</th><th scope="col" class="s4-num">Open GR</th></tr></thead><tbody>' + lines + '</tbody></table>' + receipts + '</div>' +
        amount + others + '</section>';
    }

    function checkHtml(c) {
      c = c || { words: [] };
      return '<div class="ap-mp-check-head"><h4 class="s4-title-small">Picked PO and GR</h4>' + verdict(c) + '</div>' +
        '<ul class="ap-mp-words">' + (c.words || []).map(function (w) { return '<li>' + esc(w) + '</li>'; }).join('') + '</ul>';
    }

    function render() {
      var m = data, inv = m.invoice, editable = m.can_pick;
      var picked = {}; (m.picked.lines || []).forEach(function (p) { picked[p[0]] = 1; });
      var several = Object.keys(picked).length > 1;
      var asOf = m.exports ? 'SAP exports of ' + dateText(m.exports.as_of) + (m.exports.fresh ? '' : ' (not today’s)') : 'No SAP exports loaded';
      var head = '<div class="ap-mp-head"><h3 class="s4-title-medium" id="mp' + n + '-title">Match PO and GR</h3>' + statusPill(inv.status) +
        '<span class="ap-mp-meta s4-num">Net ' + money(inv.net, inv.currency) + ' · ' + esc(asOf) + '</span></div>';
      var note = inv.read_only ? '<p class="ap-sd-note"><span class="s4-icon" data-icon="lock"></span>' + esc(inv.read_only) + '</p>' :
        inv.draft ? '<p class="ap-sd-note"><span class="s4-icon" data-icon="info"></span>Add the invoice first; then its PO and GR can be picked here.</p>' :
        editable ? '<p class="ap-sd-note"><span class="s4-icon" data-icon="info"></span>Tick the PO line or lines this invoice is for. AP works out on each PO’s open GR (Delivered − Invoiced, older invoices first) whether it covers the invoice; if it does, Use This Match marks it Ready to Record. Ticking a goods receipt records which GR the invoice is for; it does not change the answer.</p>' : '';
      var offer = inv.vendor_offer && editable && m.exports ? inv.vendor_offer : null;
      var vendorBox = offer ? '<div class="s4-banner ap-mp-vendor" role="status" data-tone="warning" data-mp-vendor><span class="s4-icon" data-icon="warning"></span>' +
        '<p class="s4-banner-text"><b>Vendor ID missing.</b> This invoice has no SAP vendor ID. PO ' + esc(offer.po) + ' is for ' +
        (offer.vendor_name ? esc(offer.vendor_name) + ' (SAP vendor ID <span class="s4-num">' + esc(offer.vendor_id) + '</span>)' : 'SAP vendor ID <span class="s4-num">' + esc(offer.vendor_id) + '</span>') +
        '. Use it only if that is who sent this invoice; AP never sets it by itself.</p>' +
        '<div class="s4-banner-actions"><button class="s4-button" data-variant="tonal" type="button" data-mp-vendor-use><span class="s4-icon" data-icon="check"></span>Use This Vendor</button></div></div>' : '';
      var body;
      if (!m.exports) {
        body = AP.views.empty({ icon: 'refresh', title: 'No SAP Exports Loaded', text: m.message || 'Load today’s exports on SAP Data.' });
      } else {
        body = vendorBox + (m.pos.length ? m.pos.map(function (b) { return poBlock(b, inv.currency, editable, several); }).join('') :
          '<p class="ap-sd-note">' + (inv.vendor_id ? 'The vendor has no PO in the PO list.' : 'The invoice has no SAP vendor ID, so only the POs named on it can be shown.') + '</p>') +
          (m.missing_pos && m.missing_pos.length ? '<p class="ap-sd-note"><span class="s4-icon" data-icon="warning"></span>Named on the invoice but not in the PO list: ' + esc(m.missing_pos.join(', ')) + '.</p>' : '') +
          (m.more_pos ? '<p class="ap-sd-note">' + m.more_pos + ' more POs of this vendor are not shown.</p>' : '');
      }
      var actions = '';
      if (!inv.draft && (editable || m.can_mark_ready || m.undo)) {
        actions = '<div class="ap-mp-actions">' +
          (editable && m.exports ? '<button class="s4-button" data-variant="' + (opts.quiet ? 'tonal' : 'filled') + '" type="button" data-mp-use><span class="s4-icon" data-icon="check"></span>Use This Match</button>' : '') +
          (m.can_mark_ready ? '<button class="s4-button" data-variant="' + (editable && m.exports ? 'text' : 'tonal') + '" type="button" data-mp-hand' + (m.check && m.check.covers === true ? ' hidden' : '') + '><span class="s4-icon" data-icon="edit"></span>Mark Ready to Record by Hand</button>' : '') +
          (m.undo ? '<button class="s4-button" data-variant="text" type="button" data-mp-undo><span class="s4-icon" data-icon="undo"></span>Undo Last Pick</button>' : '') + '</div>';
      }
      el.innerHTML = '<section class="ap-match" aria-labelledby="mp' + n + '-title">' + head + note +
        '<div class="ap-mp-grid"><div class="ap-mp-pos">' + body + '</div>' +
        '<div class="ap-mp-side"><div class="ap-mp-check" role="status" aria-live="polite" data-mp-check>' + checkHtml(m.check) + '</div>' + actions + '</div></div></section>';
      S4.init(el);
      syncUse();
    }

    function picks() {
      var out = { lines: [], receipts: [], amounts: [] };
      el.querySelectorAll('[data-mp-line]:checked').forEach(function (c) { var p = c.getAttribute('data-mp-line').split('|'); out.lines.push({ po: p[0], item: p.slice(1).join('|') }); });
      el.querySelectorAll('[data-mp-rec]:checked').forEach(function (c) { var p = c.getAttribute('data-mp-rec').split('|'); out.receipts.push({ po: p[0], ref: p.slice(1).join('|') }); });
      var pos = {}; out.lines.forEach(function (l) { pos[l.po] = 1; });
      if (Object.keys(pos).length > 1) {
        el.querySelectorAll('[data-mp-amount]').forEach(function (i) {
          var po = i.getAttribute('data-mp-amount');
          if (pos[po] && i.value.trim()) out.amounts.push({ po: po, amount: i.value.trim() });
        });
      }
      return out;
    }
    function syncUse() {
      var p = picks(), pos = {};
      p.lines.forEach(function (l) { pos[l.po] = 1; });
      var several = Object.keys(pos).length > 1;
      el.querySelectorAll('[data-mp-amount-box]').forEach(function (box) {
        var i = box.querySelector('[data-mp-amount]'); box.hidden = !(several && pos[i.getAttribute('data-mp-amount')]);
      });
      var b = el.querySelector('[data-mp-use]'); if (b) b.disabled = busy || !p.lines.length;
      var v = el.querySelector('[data-mp-vendor-use]'); if (v) v.disabled = busy;
    }
    function showCheck(c) {
      if (data) data.check = c;
      var box = el.querySelector('[data-mp-check]'); if (box) box.innerHTML = checkHtml(c);
      var hand = el.querySelector('[data-mp-hand]'); if (hand) hand.hidden = !!(c && c.covers === true);
    }
    function check() {
      clearTimeout(timer);
      timer = setTimeout(function () {
        if (!data) return;
        var mine = ++token, p = picks();
        var call = target.draft ? AP.api.sapdata_match_check(null, p, target.draft) : AP.api.sapdata_match_check(target.id, p);
        call.then(function (c) {
          if (mine !== token) return;
          if (AP.isError(c)) { showCheck({ covers: null, words: [c.error.message] }); return; }
          showCheck(c);
        });
      }, 200);
    }

    function draw(m) {
      data = m;
      render();
    }
    function fail(r) {
      data = null;
      el.innerHTML = '<section class="ap-match">' + AP.views.empty({ icon: 'warning', title: 'Couldn’t Open Match', text: r.error.message }) + '</section>';
      S4.init(el);
    }
    function load(id) {
      target = { id: id }; var mine = ++token;
      return AP.api.sapdata_match_candidates(id).then(function (m) { if (mine !== token) return; if (AP.isError(m)) fail(m); else draw(m); });
    }
    function loadDraft(draft) {
      target = { draft: draft }; var mine = ++token;
      return AP.api.sapdata_match_candidates(null, draft).then(function (m) { if (mine !== token) return; if (AP.isError(m)) fail(m); else draw(m); });
    }
    function changed(what) {
      if (opts.onPicked) opts.onPicked(what);
      AP.emit('lines-changed', target.id);
      AP.emit('record-changed', { source: 'sapdata', from: 'match', id: target.id });
      if (AP.invoices && AP.invoices.reload) AP.invoices.reload();
    }

    function use() {
      if (!data || busy || !target.id) return;
      busy = true; syncUse();
      var id = target.id;
      AP.api.sapdata_match_pick(id, picks()).then(function (r) {
        busy = false;
        if (AP.isError(r)) { say(r.error.message); syncUse(); return; }
        draw(r);
        var res = r.result || {};
        say(res.ready ? 'Ready to Record: the picked GR covers it.' : 'Lines set; it stays Pending: ' + stripEnd(res.why || (res.words || [])[0] || 'see Match for the reason') + '.',
          { action: 'Undo', duration: 10000, onAction: undo });
        changed(r);
      });
    }
    function undo() {
      if (!target || !target.id) return;
      AP.api.sapdata_match_undo(target.id).then(function (r) {
        if (AP.isError(r)) { say(r.error.message); return; }
        draw(r); say('Match pick undone.'); changed(r);
      });
    }
    function useVendor() {
      if (!data || busy || !target.id) return;
      busy = true; syncUse();
      var id = target.id;
      AP.api.sapdata_use_vendor(id).then(function (r) {
        busy = false;
        if (AP.isError(r)) { say(r.error.message); syncUse(); return; }
        draw(r);
        say('Vendor ID set to ' + ((r.vendor || {}).vendor_id || '') + ' from the PO.', { action: 'Undo', duration: 10000, onAction: undoVendor });
        changed(r); check();
      });
    }
    function undoVendor() {
      if (!target || !target.id) return;
      AP.api.sapdata_undo_vendor(target.id).then(function (r) {
        if (AP.isError(r)) { say(r.error.message); return; }
        draw(r); say('Vendor ID put back.'); changed(r);
      });
    }
    function byHand() {
      if (!data || !target.id) return;
      var id = target.id, why = (data.check && data.check.words || []).filter(function (w) { return !/^It stays Pending/.test(w); }).join(' ');
      var note = ('Marked in Match. ' + why).slice(0, 480);
      AP.api.set_status_by_hand(id, 'Ready to Record', note, false).then(function (r) {
        if (AP.isError(r)) { say(r.error.message); return; }
        say('Marked Ready to Record by hand.', { action: 'Undo', duration: 10000, onAction: function () {
          AP.api.undo_status_by_hand(id).then(function (u) { if (AP.isError(u)) say(u.error.message); else { say('Status set by hand undone.'); load(id); changed(u); } });
        } });
        load(id); changed(r);
      });
    }

    el.addEventListener('change', function (e) {
      if (!e.target.matches('[data-mp-line], [data-mp-rec]')) return;
      if (e.target.matches('[data-mp-rec]') && e.target.checked) {   /* a receipt is for a PO: tick its line(s) too */
        var po = e.target.getAttribute('data-mp-rec').split('|')[0], any = false;
        el.querySelectorAll('[data-mp-line^="' + po + '|"]').forEach(function (c) { if (c.checked) any = true; });
        if (!any) el.querySelectorAll('[data-mp-line^="' + po + '|"]').forEach(function (c) { c.checked = true; });
      }
      if (e.target.matches('[data-mp-line]') && !e.target.checked) {  /* no line of the PO left: its receipts go too */
        var p2 = e.target.getAttribute('data-mp-line').split('|')[0], left = false;
        el.querySelectorAll('[data-mp-line^="' + p2 + '|"]').forEach(function (c) { if (c.checked) left = true; });
        if (!left) el.querySelectorAll('[data-mp-rec^="' + p2 + '|"]').forEach(function (c) { c.checked = false; });
      }
      syncUse(); check();
    });
    el.addEventListener('input', function (e) { if (e.target.matches('[data-mp-amount]')) check(); });
    el.addEventListener('click', function (e) {
      if (e.target.closest('[data-mp-vendor-use]')) useVendor();
      else if (e.target.closest('[data-mp-use]')) use();
      else if (e.target.closest('[data-mp-hand]')) byHand();
      else if (e.target.closest('[data-mp-undo]')) undo();
      var o = e.target.closest('[data-open-invoice]');
      if (o && el.contains(o) && AP.sapdata) AP.sapdata.openInvoice(+o.getAttribute('data-open-invoice'), o.getAttribute('data-label'));
    });
    return { load: load, loadDraft: loadDraft, data: function () { return data; } };
  }

  /* the Inbox: right after Add Invoice, a short step offers to match the new invoice there and then */
  function offer(el, id, label) {
    if (!el || !id) return;
    el.innerHTML = '<section class="s4-pane ap-mp-offer" aria-label="Match the invoice just added">' +
      '<div class="ap-mp-offer-row"><span class="s4-icon" data-icon="check"></span>' +
        '<span class="ap-mp-offer-text"><b>' + esc(label || 'The invoice') + '</b> is added. Match it with its PO and goods receipt now?</span>' +
        '<button class="s4-button" data-variant="tonal" type="button" data-mp-open aria-expanded="false"><span class="s4-icon" data-icon="link"></span>Match Now</button>' +
        '<button class="s4-button" data-variant="text" type="button" data-mp-close>Close</button></div>' +
      '<div class="ap-mp-host" data-mp-host hidden></div></section>';
    S4.init(el);
    var host = el.querySelector('[data-mp-host]'), panel = null, open = el.querySelector('[data-mp-open]');
    open.addEventListener('click', function () {
      var show = host.hidden;
      host.hidden = !show; open.setAttribute('aria-expanded', String(show));
      open.lastChild.textContent = show ? 'Hide Match' : 'Match Now';
      if (show && !panel) { panel = mount(host, { quiet: true }); panel.load(id); }   /* quiet: Add Invoice stays the screen's one filled button */
    });
    el.querySelector('[data-mp-close]').addEventListener('click', function () { el.innerHTML = ''; });
    return { open: function () { if (host.hidden) open.click(); } };
  }

  AP.matchPanel = { mount: mount, offer: offer };
})();
