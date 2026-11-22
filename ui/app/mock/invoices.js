/* Made-up invoices for the browser preview (tests, screenshots, the cloud): about 60, every status, several flags,
   multi-PO lines, a credit memo, CAD and EUR, a Void, one with no PDF, and history. Vendors and people are invented;
   nothing here is real. The shapes are those of ap.app.services (invoice_row, invoice_detail). */
(function () {
  var AP = window.AP = window.AP || {};
  var TODAY = '2026-11-22';
  var COMPANIES = { '1279': '1279 - Tech US', '1280': '1280 - Puerto Rico', '1320': '1320 - Quebec', '1391': '1391 - US' };
  var VENDORS = [
    ['100101', 'Made Up Cloud'], ['100102', 'Sample Supplies Ltd.'], ['100103', 'Example Freight Co.'], ['100104', 'Placeholder Labs'],
    ['100105', 'Fictional Fasteners'], ['100106', 'Demo Telecom'], ['100107', 'Test Tooling Inc.'], ['100108', 'Mockingbird Services'],
    ['100109', 'Specimen Software GmbH'], ['100110', 'Pretend Power & Light'], ['100111', 'Imaginary Insurance'], ['100112', 'Fabricated Furniture']
  ];
  var PEOPLE = ['Pat Example', 'Sam Sample', 'Alex Placeholder', 'Robin Testcase', 'Jordan Demo'];
  var DESCS = ['Hosting, November', 'Office supplies', 'Freight to depot', 'Lab consumables', 'Fasteners, assorted', 'Mobile data plan', 'Tooling repair',
    'Managed services, Q4', 'Licences, annual', 'Electricity, October', 'Liability cover', 'Desks and chairs'];
  var seed = 2026, rnd = function () { seed = (seed * 1103515245 + 12345) % 2147483648; return seed / 2147483648; };
  var pick = function (a) { return a[Math.floor(rnd() * a.length)]; };
  function addDays(iso, d) { var t = new Date(iso + 'T00:00:00Z'); t.setUTCDate(t.getUTCDate() + d); return t.toISOString().slice(0, 10); }
  function ageOf(iso) { return Math.round((new Date(TODAY) - new Date(iso)) / 864e5); }
  var LABEL = { no_gr: 'No GR', no_po: 'No PO', pr_pending_approval: 'PR Pending Approval', po_pending_approval: 'PO Pending Approval', vendor_not_set_up: 'Vendor Not Set Up',
    partial_gr: 'Partial GR', pdf_not_found: 'PDF Not Found', new_po_needed: 'New PO Needed', manual: 'Manual Flag', not_reviewed: 'Not Reviewed' };
  var NOTE = { no_gr: 'Goods or service not received in SAP yet', no_po: 'No PO on the invoice; ask the requestor', pr_pending_approval: 'The PR is waiting for approval',
    po_pending_approval: 'The PO is waiting for approval', vendor_not_set_up: 'The vendor is not set up in SAP', partial_gr: 'Received less than invoiced',
    pdf_not_found: 'No file in the folders is named like this invoice', new_po_needed: 'The PO has no money left', manual: 'Checked by hand', not_reviewed: 'Imported; nobody has reviewed it yet' };

  var list = [], docSeq = 0, histSeq = 0, history = {};
  function hist(id, at, by, action, field, label, oldV, newV) {
    (history[id] = history[id] || []).push({ id: ++histSeq, at: at, by: by, action: action, field: field, field_label: label, old: oldV, new: newV, note: null });
  }

  /* [status, flags, extras] for each invoice, in a fixed spread over the statuses */
  var PLAN = [];
  function plan(n, status, flagSets) { for (var i = 0; i < n; i++) PLAN.push([status, flagSets[i % flagSets.length]]); }
  plan(10, 'Pending', [['no_po'], ['no_gr'], ['pr_pending_approval'], ['po_pending_approval'], ['vendor_not_set_up'], ['no_gr', 'partial_gr'], ['new_po_needed']]);
  plan(10, 'Pending', [['no_gr'], ['no_gr'], ['no_po'], []]);
  plan(12, 'Ready to Record', [[]]);
  plan(14, 'Recorded', [[]]);
  plan(10, 'Paid', [[]]);
  plan(3, 'Void', [[]]);

  PLAN.forEach(function (p, k) {
    var id = k + 1, v = VENDORS[k % VENDORS.length], status = p[0], co = pick(['1391', '1391', '1279', '1320', '1280']);
    var received = addDays(TODAY, -(status === 'Paid' ? 20 + Math.floor(rnd() * 40) : status === 'Void' ? 15 + Math.floor(rnd() * 10) : 1 + Math.floor(rnd() * 44)));
    var invDate = addDays(received, -(2 + Math.floor(rnd() * 12)));
    var cents = Math.floor(rnd() * 99), whole = Math.floor(80 + rnd() * rnd() * 24000);
    var amount = whole + '.' + (cents < 10 ? '0' : '') + cents, cur = co === '1320' ? (rnd() < 0.6 ? 'CAD' : 'USD') : 'USD';
    var number = String(80000 + Math.floor(rnd() * 9999)), po = '45' + String(10000000 + Math.floor(rnd() * 899999)).slice(0, 8);
    var req = pick(PEOPLE), desc = DESCS[k % DESCS.length], flags = p[1].slice(), docs = [], lines = [];
    var prpo = po;
    if (flags.indexOf('no_po') >= 0 || flags.indexOf('pr_pending_approval') >= 0) prpo = flags.indexOf('no_po') >= 0 ? 'No' : 'PR 2000' + (100000 + Math.floor(rnd() * 8e5));
    var inv = {
      id: id, invoice_number: number, vendor_name: v[1], vendor_id: v[0], company: co, company_label: COMPANIES[co], invoice_date: invDate, date_received: received,
      age_days: ageOf(received), amount: amount, currency: cur, pr_po: prpo, description: desc, status: status, requestor: req, sap_doc: null, has_pdf: true,
      gl: pick(['600100', '600200', '610300', '640010']), cost_center: pick(['CC-1001', 'CC-1002', 'WBS-2201']), service_period: pick(['Nov 2026', 'Oct 2026', '']) || null, passthrough: null, project: null,
      recorder: null, date_recorded: null, paid_by: null, payment_date: null, sap_payment: null, follow_up_attempts: rnd() < 0.3 ? 1 + Math.floor(rnd() * 3) : null,
      follow_up_date: null, tax: null, gst: null, qst: null, gr: null, gr_variance: null, last_update: received, reviewed_by: null, notes: null,
      passthrough_month: null, unread_cells: {}, source_row: 100 + id
    };
    if (status === 'Recorded' || status === 'Paid') {
      inv.recorder = 'Pat Example'; inv.date_recorded = addDays(received, 3 + Math.floor(rnd() * 5)); inv.sap_doc = '55000' + (10000 + id * 7);
    }
    if (status === 'Paid') { inv.paid_by = 'Sam Sample'; inv.payment_date = addDays(inv.date_recorded, 8 + Math.floor(rnd() * 20)); if (inv.payment_date > TODAY) inv.payment_date = addDays(TODAY, -2); inv.sap_payment = '15000' + (20000 + id * 3); }
    if (status === 'Ready to Record') inv.gr = 'Yes';
    if (co === '1320') { inv.gst = (Math.round(whole * 5) / 100).toFixed(2); inv.qst = (Math.round(whole * 9.975) / 100).toFixed(2); }
    if (id === 5) { inv.vendor_name = 'Imaginary Insurance'; inv.invoice_number = 'CM-3301'; inv.amount = '-412.50'; inv.description = 'Credit memo, overbilled premium'; }
    if (id === 7) { inv.currency = 'EUR'; inv.vendor_name = 'Specimen Software GmbH'; inv.company = '1279'; inv.company_label = COMPANIES['1279']; inv.amount = '5840.00'; }
    if (id === 12) { inv.amount = '13428.10'; }
    if (id === 1) { inv.vendor_name = 'Made Up Cloud'; inv.invoice_number = '82737'; inv.vendor_id = '100101'; inv.amount = '6112.40'; inv.notes = 'Vendor asked for a call before the due date.'; }
    /* lines: one per PO; two invoices carry several */
    var split = id === 2 || id === 13 || id === 29;
    if (split) {
      var half = (parseFloat(inv.amount) / 2).toFixed(2), rest = (Math.round((parseFloat(inv.amount) - parseFloat(half)) * 100) / 100).toFixed(2);
      lines = [{ id: id * 10 + 1, line_no: 1, po: '4500' + (100000 + id), pr: null, minor_pr: false, no_po_needed: false, amount: half, requestor: req, gl: inv.gl, cost_center: inv.cost_center, note: null },
        { id: id * 10 + 2, line_no: 2, po: '4500' + (200000 + id), pr: null, minor_pr: false, no_po_needed: false, amount: rest, requestor: pick(PEOPLE), gl: inv.gl, cost_center: inv.cost_center, note: 'Second PO for the same invoice' }];
      inv.pr_po = lines[0].po + ' / ' + lines[1].po;
    } else if (/^45/.test(inv.pr_po)) {
      lines = [{ id: id * 10 + 1, line_no: 1, po: inv.pr_po, pr: null, minor_pr: false, no_po_needed: false, amount: inv.amount, requestor: req, gl: inv.gl, cost_center: inv.cost_center, note: null }];
    }
    /* PDFs: all but one (the one with no PDF carries the flag) */
    if (id === 9) { inv.has_pdf = false; flags = ['pdf_not_found']; if (inv.status !== 'Pending') { inv.status = 'Pending'; } }
    if (inv.has_pdf) docs.push({ doc_id: 'doc-' + id + '-' + (++docSeq), name: inv.vendor_name + ' Inv. ' + inv.invoice_number + '.pdf', folder: inv.company + '/Vendors Invoices Not Recorded In SAP', role: 'invoice', size: 48213, added_at: received + 'T09:15:00+00:00', added_by: 'AP' });
    inv.flags = flags.map(function (c) { return { code: c, label: LABEL[c], note: NOTE[c], manual: c === 'manual' }; });
    inv.lines = lines; inv.documents = docs;
    inv.created_at = received + 'T09:15:00+00:00'; inv.updated_at = inv.created_at;
    /* history */
    hist(id, inv.created_at, 'AP', 'created', null, null, null, null);
    if (inv.date_recorded) { hist(id, inv.date_recorded + 'T14:02:00+00:00', 'Pat Example', 'status', 'status', 'Status', 'Ready to Record', 'Recorded'); hist(id, inv.date_recorded + 'T14:02:00+00:00', 'Pat Example', 'edited', 'sap_doc', 'SAP Doc #', null, inv.sap_doc); }
    if (inv.payment_date) hist(id, inv.payment_date + 'T10:30:00+00:00', 'Sam Sample', 'status', 'status', 'Status', 'Recorded', 'Paid');
    if (inv.notes) hist(id, addDays(received, 2) + 'T11:20:00+00:00', 'Pat Example', 'edited', 'notes', 'Notes', null, inv.notes);
    if (status === 'Void') hist(id, addDays(received, 4) + 'T16:45:00+00:00', 'Pat Example', 'status', 'status', 'Status', 'Pending', 'Void');
    list.push(inv);
  });

  function row(inv) {
    var r = {};
    ['id', 'invoice_number', 'vendor_name', 'vendor_id', 'company', 'company_label', 'invoice_date', 'date_received', 'age_days', 'amount', 'currency', 'pr_po', 'description', 'status',
      'flags', 'requestor', 'sap_doc', 'has_pdf', 'gl', 'cost_center', 'service_period', 'passthrough', 'project', 'recorder', 'date_recorded', 'paid_by', 'payment_date', 'sap_payment',
      'follow_up_attempts'].forEach(function (k) { r[k] = inv[k]; });
    return r;
  }
  AP.mockData = AP.mockData || {};
  AP.mockData.invoices = { today: TODAY, list: list, history: history, row: row, counts: function () {
    var c = { 'Pending': 0, 'Ready to Record': 0, 'Recorded': 0, 'Paid': 0, 'Void': 0 }; list.forEach(function (i) { c[i.status]++; }); return c; } };
})();
