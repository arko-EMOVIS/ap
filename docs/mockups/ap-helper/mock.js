/* AP mockup: made-up data, drawn into Orion 2.2.1. Nothing here is the app's code. */
S4.theme.restore('ap-mock-theme', { mode: 'system', seed: '#ce0057', variant: 'fidelity' }, { only: ['mode'] });
var $ = function (id) { return document.getElementById(id); };
var ico = function (n) { return '<span class="s4-icon" data-icon="' + n + '"></span>'; };
var say = function (t, undo) { S4.snackbar(undo ? { text: t, action: 'Undo', onAction: undo } : t); };

/* ---------- navigation, in Arko's order ---------- */
var NAV = [['today', 'Today', 'inbox'], ['orders', 'Purchase Orders', 'cart'], ['files', 'Files', 'folder'], ['shared', 'Shared Invoices', 'people'], ['invoices', 'Invoices', 'bills'], ['metrics', 'Metrics', 'chart']];
var nav = NAV.map(function (n, i) { return '<a class="s4-nav-item" href="#' + n[0] + '" data-view="' + n[0] + '"' + (i ? '' : ' aria-current="page"') + '><span class="s4-nav-indicator">' + ico(n[2]) + '</span><span class="s4-nav-label">' + n[1] + '</span></a>'; }).join('');
$('nav').innerHTML = nav; $('navbar').innerHTML = nav;

/* ---------- today ---------- */
var cp = function (l, v) { return '<button class="s4-copy" type="button"><span class="s4-copy-label">' + l + '</span><span class="s4-copy-value">' + v + '</span></button>'; };
/* each change carries its own proof: invoice against SAP, the PO, and every GR on that PO */
var ORCH = [['12/02/2026', '5000771201', '77031', 'Marcus Hale', '$3,960.00', '77031, paid'], ['12/04/2026', '5000771244', '77058', 'Marcus Hale', '$3,960.00', '77058, paid'], ['12/09/2026', '5000771310', '77092', 'Marcus Hale', '$3,960.00', '77092, recorded']];
var ITEMS = [
  { v: 'Halden Fiber', vid: '181204', inv: 'HF-20931', date: '12/02/2026', co: '1391', amt: '$8,412.50', f: 'PR/PO', col: 'N', row: 214, now: 'PR 2000990412', to: '4500990127', head: 'PR Became a PO', at: 2, who: 'Priya Nair',
    why: 'SAP converted this PR into a PO yesterday at 3:12 PM.', next: 'Priya Nair posts the GR.',
    cmp: [['PR', '2000990412', '2000990412', 1], ['Vendor ID', '181204', '181204', 1], ['Amount', '$8,412.50', '$8,412.50', 1]],
    po: ['4500990127', 'Approved', 'Fiber link, December 2026', '$8,412.50'], gr: [], left: [0, 8412.5, '$0.00 left after this invoice'] },
  { v: 'Orchard Staffing', vid: '180077', inv: '77120', date: '12/12/2026', co: '1279', amt: '$3,960.00', f: 'GR', col: 'O', row: 188, now: 'No', to: 'Yes', head: 'GR Posted', at: 3, who: 'Marcus Hale',
    why: 'A GR for this invoice was posted yesterday on PO 4500989974.', next: 'Ready to record in SAP.',
    cmp: [['PO', '4500989974', '4500989974', 1], ['Reference', '77120', '77120', 1], ['Amount', '$3,960.00', '$3,960.00', 1]],
    po: ['4500989974', 'Approved', 'Temporary staff, weeks 46 to 51', '$23,760.00'], gr: ORCH.concat([['12/20/2026', '5000771402', '77120', 'Marcus Hale', '$3,960.00', 'This invoice', 1]]), left: [7920, 23760, '$7,920.00 left, about 2 more invoices'] },
  { v: 'Quill & Marrow LLP', vid: '182630', inv: '40518', date: '12/07/2026', co: '1391', amt: '$12,300.00', f: 'PR/PO', col: 'N', row: 231, now: '4500990088-PA', to: '4500990088', head: 'PO Approved', at: 2, who: 'Elena Voss',
    why: 'The PO went from Awaiting Approval to Approved, so -PA comes off.', next: 'Elena Voss posts the GR.',
    cmp: [['PO', '4500990088', '4500990088', 1], ['Vendor ID', '182630', '182630', 1], ['Room on the PO', '$12,300.00', '$30,000.00', 1]],
    po: ['4500990088', 'Approved', 'Contract review, 2026', '$30,000.00'], gr: [], left: [17700, 30000, '$17,700.00 left, about 1 more invoice'] },
  { v: 'Tessera Print', vid: '179418', inv: 'TP-3308', date: '12/10/2026', co: '1320', amt: 'CAD$1,148.60', f: 'GR', col: 'O', row: 96, now: 'No', to: 'Partial', head: 'GR Covers Part', at: 2, who: 'Dana Whitlock',
    why: 'A GR was posted on PO 4500990102, but it is smaller than the invoice.', next: 'Dana Whitlock posts the other CAD$399.00.',
    cmp: [['PO', '4500990102', '4500990102', 1], ['Reference', 'TP-3308', 'TP-3308', 1], ['Amount Before GST and QST', 'CAD$999.00', 'CAD$600.00', 0]],
    po: ['4500990102', 'Approved', 'Signs and labels', 'CAD$3,000.00'], gr: [['12/19/2026', '5000771388', 'TP-3308', 'Dana Whitlock', 'CAD$600.00', 'This invoice', 1]], left: [2001, 3000, 'CAD$2,001.00 left after this invoice'] },
  { v: 'Halden Fiber', vid: '181204', inv: 'HF-20877', date: '11/30/2026', co: '1391', amt: '$8,412.50', f: 'GR', col: 'O', row: 213, now: 'Partial', to: 'Yes', head: 'GR Completed', at: 3, who: 'Priya Nair',
    why: 'The second GR came in on PO 4500989931. The two add up to the invoice.', next: 'Ready to record in SAP.',
    cmp: [['PO', '4500989931', '4500989931', 1], ['Reference', 'HF-20877', 'HF-20877', 1], ['Amount', '$8,412.50', '$4,000.00 + $4,412.50', 1]],
    po: ['4500989931', 'Approved', 'Fiber link, November 2026', '$8,412.50'], gr: [['12/11/2026', '5000771325', 'HF-20877', 'Priya Nair', '$4,000.00', 'This invoice', 1], ['12/20/2026', '5000771399', 'HF-20877', 'Priya Nair', '$4,412.50', 'This invoice', 1]], left: [0, 8412.5, 'Nothing left on this PO'] },
  { v: 'Corvane Legal', vid: '183015', inv: '1184-B', date: '12/01/2026', co: '1279', amt: '$5,275.00', f: 'PR/PO', col: 'N', row: 142, now: 'No', to: 'PR 2000990655', head: 'Possible PR', sug: 1, at: 1, who: 'Elena Voss',
    why: 'Claude read “Re: Ashdown Lease” on page 1, and the PR text says “Ashdown lease review”.', next: 'Convert the PR to a PO once its vendor is assigned.',
    cmp: [['Matter', 'Ashdown Lease', 'Ashdown lease review', 1], ['Room on the PR', '$5,275.00', '$6,000.00', 1], ['Vendor ID', '183015', 'Not assigned yet', 0]],
    po: ['2000990655', 'Approved, Not a PO Yet', 'Ashdown lease review', '$6,000.00'], pr: 1, gr: [], left: [725, 6000, '$725.00 would be left'], mark: 'Re: Ashdown Lease' },
  { v: 'Pinegate Supplies', vid: '178890', inv: 'PG-5521', date: '12/09/2026', co: '1280', amt: '$412.18', f: 'PR/PO', col: 'N', row: 171, now: 'No', to: '4500990301', head: 'PO Printed on Invoice', sug: 1, at: 2, who: 'Theo Lindqvist',
    why: 'Claude found this PO number printed on the invoice.', next: 'Theo Lindqvist posts the GR.',
    cmp: [['PO', '4500990301', '4500990301', 1], ['Vendor ID', '178890', '178890', 1], ['Room on the PO', '$412.18', '$1,900.00', 1]],
    po: ['4500990301', 'Approved', 'Office supplies, San Juan', '$3,000.00'], gr: [['11/18/2026', '5000770954', 'PG-5480', 'Theo Lindqvist', '$1,100.00', 'PG-5480, paid']], left: [1487.82, 3000, '$1,487.82 would be left'], mark: 'PO 4500990301' },
  { v: 'Orchard Staffing', vid: '180077', inv: '77164', date: '12/17/2026', co: '1279', amt: '$3,960.00', f: 'GR', col: 'O', row: 189, now: 'No', to: 'Yes', head: 'GR May Belong Here', sug: 1, at: 3, who: 'Marcus Hale',
    why: 'An unused GR on PO 4500989974 equals this invoice, but its reference is blank.', next: 'Confirm it is for week 49, then it is ready to record.',
    cmp: [['PO', '4500989974', '4500989974', 1], ['Reference', '77164', 'Blank', 0], ['Amount', '$3,960.00', '$3,960.00', 1]],
    po: ['4500989974', 'Approved', 'Temporary staff, weeks 46 to 51', '$23,760.00'], gr: ORCH.concat([['12/20/2026', '5000771402', '77120', 'Marcus Hale', '$3,960.00', '77120'], ['12/20/2026', '5000771405', 'Blank', 'Marcus Hale', '$3,960.00', 'This invoice?', 1]]), left: [3960, 23760, '$3,960.00 would be left'] }
];
ITEMS.forEach(function (x) { x.st = ''; });
var cur = 0;
function row(x, i) {
  return '<li role="none"><div class="s4-list-item" role="option" data-value="' + i + '" aria-selected="' + (i === cur) + '" data-split-open><span class="s4-list-content"><span class="s4-list-headline">' + x.v + '</span><span class="s4-list-supporting">' + x.head + ', ' + x.inv + '</span></span><span class="s4-list-trailing"><span class="s4-list-amount">' + x.amt + '</span>' +
    '<span>' + (x.st || x.f) + '</span>' + '</span></div></li>';
}
function queue() {
  var g = [['Update the Tracker', function (x) { return !x.st && !x.sug; }], ['Suggestions to Check', function (x) { return !x.st && x.sug; }], ['Done', function (x) { return x.st; }]];
  $('queue').innerHTML = g.map(function (s) {
    var r = ITEMS.map(function (x, i) { return s[1](x) ? row(x, i) : ''; }).join('');
    return r ? '<li class="s4-list-subheader">' + s[0] + ' <span class="s4-list-subtotal">' + ITEMS.filter(s[1]).length + '</span></li>' + r : '';
  }).join('');
  var n = ITEMS.filter(function (x) { return !x.st; }).length;
  $('left').textContent = n ? n + ' changes left' : 'All done for today';
  $('progress').setAttribute('data-value', ITEMS.length - n); $('progress').setAttribute('data-max', ITEMS.length);
}
var STEPS = ['Requested', 'PO Issued', 'GR Posted', 'Recorded', 'Paid'];
function work() {
  var x = ITEMS[cur], th = function (t, n) { return '<th scope="col"' + (n ? ' class="s4-num"' : '') + '>' + t + '</th>'; };
  $('work').innerHTML = '<div class="am-work"><div class="am-col">' +
    '<div class="am-line"><div class="am-grow"><h2 class="s4-headline-small">' + x.v + '</h2><p class="am-muted">Company ' + x.co + ', requested by ' + x.who + '</p></div><span class="s4-headline-small s4-num">' + x.amt + '</span></div>' +
    '<section class="s4-pane" aria-label="Change"><div class="am-line"><h3 class="s4-title-medium am-grow">' + x.head + '</h3>' + (x.sug ? '<span class="s4-status" data-tone="warning" data-dot>Suggestion</span>' : '<span class="s4-status" data-tone="success" data-dot>Sure</span>') + '</div>' +
      '<div class="am-swap"><div class="am-cell"><span class="s4-label-medium am-muted">Tracker Now</span><b class="s4-title-medium">' + x.now + '</b></div>' + ico('forward') + cp('Change ' + x.f + ' to', x.to) + '</div>' +
      (x.f === 'GR' ? '<div class="am-col" data-tight>' + x.gr.filter(function (g) { return g[6]; }).map(function (g) { return '<div class="am-facts">' + cp('On PO', x.po[0]) + cp('GR Document', g[1]) + cp('GR Amount', g[4]) + '</div>'; }).join('') + '</div>' : '') +
      '<p style="margin:0">' + x.why + (x.f === 'GR' ? ' ' + 'Posted by ' + x.who + ' on ' + x.gr.filter(function (g) { return g[6]; }).map(function (g) { return g[0]; }).join(' and ') + '.' : '') + ' <span class="am-muted">Next: ' + x.next + '</span></p>' +
      '<div class="am-line"><button class="s4-button" data-variant="filled" type="button" id="go">' + ico('copy') + 'Copy and Go to Cell ' + x.col + x.row + '</button><button class="s4-button" data-variant="tonal" data-color="neutral" type="button" id="done">' + ico('check') + 'Done</button><button class="s4-button" data-variant="text" data-color="neutral" type="button" data-expand="wrong">Wrong</button></div>' +
      '<div class="s4-expand" id="wrong" data-variant="inset" hidden><form class="s4-expand-body" id="wrongf"><div class="s4-text-field"><textarea id="note" rows="2"></textarea><label for="note">What Is Wrong? Claude Reads This Tomorrow</label></div><div class="s4-expand-actions"><button class="s4-button" data-variant="text" data-color="neutral" type="button" data-expand-close="cancel">Cancel</button><button class="s4-button" data-variant="tonal" type="submit">Save as Wrong</button></div></form></div>' +
    '</section>' +
    '<section class="s4-pane" aria-label="Does it match"><h3 class="s4-title-medium">Does It Match?</h3><div class="s4-table-wrap"><table class="s4-table"><thead><tr><th scope="col" data-primary>Check</th>' + th('Invoice and Tracker') + th('In SAP') + th('Result') + '</tr></thead><tbody>' +
      x.cmp.map(function (c) { return '<tr><td>' + c[0] + '</td><td>' + c[1] + '</td><td>' + c[2] + '</td><td>' + (c[3] ? '<span class="am-ok">' + ico('check') + 'OK</span>' : '<span class="s4-status" data-tone="warning">Check</span>') + '</td></tr>'; }).join('') + '</tbody></table></div></section>' +
    '<section class="s4-pane" aria-label="Purchase order"><div class="am-line"><h3 class="s4-title-medium am-grow">' + (x.pr ? 'The PR' : 'The PO') + '</h3><span class="s4-status">' + x.po[1] + '</span></div>' +
      '<div class="am-facts">' + cp(x.pr ? 'PR' : 'PO', x.po[0]) + cp('Text', x.po[2]) + cp('Total Value', x.po[3]) + '</div>' +
      '<div class="s4-meter" data-value="' + (x.left[1] - x.left[0]) + '" data-max="' + x.left[1] + '"><div class="s4-meter-head"><span class="s4-meter-label">Used, With This Invoice</span><span class="s4-meter-value">' + x.left[2] + '</span></div><div class="s4-meter-track"><i class="s4-meter-fill"></i></div></div>' +
      (x.gr.length ? '<h4 class="s4-title-small" style="margin:0">Every GR on This PO</h4><div class="s4-table-wrap"><table class="s4-table" data-copy-cells><thead><tr><th scope="col" data-primary>Counts For</th>' + th('Reference') + th('Posted') + th('Document') + th('Amount', 1) + '</tr></thead><tbody>' +
        x.gr.slice().sort(function (a, b) { return (b[6] || 0) - (a[6] || 0); }).map(function (g) { var b = g[6] ? ['<b>', '</b>'] : ['', '']; return '<tr><td>' + b[0] + g[5] + b[1] + '</td><td>' + g[2] + '</td><td>' + g[0] + '</td><td>' + g[1] + '</td><td class="s4-num">' + b[0] + g[4] + b[1] + '</td></tr>'; }).join('') + '</tbody></table></div>' : '<p class="am-muted" style="margin:0">' + (x.pr ? 'A GR can be posted once this PR is a PO.' : 'No GR on this PO yet.') + '</p>') + '</section></div>' +
    '<div class="am-col"><section class="s4-pane" aria-label="Invoice"><div class="am-line"><h3 class="s4-title-medium am-grow">Invoice</h3><button class="s4-button" data-variant="text" data-color="neutral" type="button" data-say="Opens the PDF in its own window">Open PDF</button></div>' +
      '<div class="am-facts" data-two>' + cp('Invoice Number', x.inv) + cp('Invoice Date', x.date) + cp('Amount', x.amt) + cp('Vendor ID', x.vid) + '</div>' +
      '<ol class="am-road">' + STEPS.map(function (s, i) { return '<li' + (i < x.at ? ' data-on' : i === x.at ? ' data-here aria-current="step"' : '') + '><span class="s4-label-medium' + (i < x.at ? '' : ' am-muted') + '">' + (i === x.at ? 'Next: ' + ['PR', 'PO', 'GR', 'Record', 'Pay'][i] : s) + '</span></li>'; }).join('') + '</ol>' +
      '<div class="am-paper" data-theme="light"><div class="am-line"><b class="s4-title-large am-grow">' + x.v + '</b><span class="s4-title-medium am-muted">Invoice</span></div><div class="am-line"><span class="am-grow">Bill to: Company ' + x.co + '</span><span>No. ' + x.inv + '</span></div>' + (x.mark ? '<div><mark>' + x.mark + '</mark></div>' : '') +
      '<table><thead><tr class="am-muted"><th>Description</th><th>Amount</th></tr></thead><tbody><tr><td>Services, December 2026</td><td>' + x.amt + '</td></tr><tr><td><b>Total Due</b></td><td><b>' + x.amt + '</b></td></tr></tbody></table></div></section></div></div>';
  $('go').onclick = function () { S4.util.copy(x.to, { done: 'Copied ' + x.to + '. Excel is on ' + x.col + x.row + ': paste it' }); };
  $('done').onclick = function () { mark('Done'); };
  $('wrongf').onsubmit = function (e) { e.preventDefault(); mark('Wrong'); };
}
function mark(st) {
  var i = cur, x = ITEMS[i]; x.st = st;
  var next = ITEMS.findIndex(function (y) { return !y.st; }); if (next >= 0) cur = next;
  queue(); work();
  say(st === 'Done' ? x.v + ' marked done. Refresh checks it against the tracker' : 'Saved. AP will not suggest this again', function () { x.st = ''; cur = i; queue(); work(); });
}
$('queue').addEventListener('click', function (e) { var o = e.target.closest('[role=option]'); if (o) { cur = +o.dataset.value; queue(); work(); } });
document.addEventListener('keydown', function (e) {
  if (e.target.closest('input, textarea') || e.ctrlKey || e.metaKey || $('today-split').closest('[hidden]')) return;
  if (e.key === 'd') $('done').click(); if (e.key === 'g') $('go').click();
});
queue(); work();

/* ---------- purchase orders ---------- */
function po(t, no, amt, meta, foot, m) {
  return '<li class="am-po"><div class="am-line"><b class="s4-title-medium am-grow">' + t + '</b><span class="s4-num">' + amt + '</span></div><p class="am-muted">' + no + ', ' + meta + '</p>' +
    (m ? '<div class="s4-meter" data-value="' + m[0] + '" data-max="' + m[1] + '"' + (m[3] ? ' data-state="' + m[3] + '"' : '') + '><div class="s4-meter-head"><span class="s4-meter-label">' + m[2] + '</span></div><div class="s4-meter-track"><i class="s4-meter-fill"></i></div></div>' : '') + '<div class="am-line">' + foot + '</div></li>';
}
var st = function (t, tone) { return '<span class="s4-status"' + (tone ? ' data-tone="' + tone + '"' : '') + '>' + t + '</span>'; };
var LANES = [
  ['Convert to a PO', [po('Lumora Labs', 'PR 2000990702', '$7,250.00', 'Elena Voss', st('1 Invoice Waiting', 'warning')), po('Vendor Not Assigned', 'PR 2000990655', '$6,000.00', 'Elena Voss', st('Suggested for Corvane Legal')), po('Meridian Signs', 'PR 2000990611', '$14,100.00', 'Priya Nair', st('Needs PO Approval After'))]],
  ['Waiting for Approval', [po('Greyfield Rentals', 'PO 4500990240-PA', 'CAD$39,000.00', '9 days, Theo Lindqvist', st('2 Invoices Waiting', 'warning')), po('Basalt Systems', 'PR 2000990588', 'CAD$4,300.00', '3 days, Priya Nair', st('1 Invoice Waiting'))]],
  ['Not Enough Left', [po('Nimbus Cloud', 'PO 4500990015', '$60,000.00', 'Theo Lindqvist', st('Short $1,650.40', 'error'), [60, 60, 'All used, 1 invoice waiting', 'over']), po('Corvane Legal', 'PO 4500989910', '$20,000.00', 'Elena Voss', st('Short $2,075.00', 'error'), [19.2, 20, '$800.00 left', 'over'])]],
  ['Running Low', [po('Quill & Marrow LLP', 'PO 4500990088', '$30,000.00', 'Elena Voss', st('About 1 More Invoice'), [12.3, 30, '$17,700.00 left']), po('Orchard Staffing', 'PO 4500989974', '$23,760.00', 'Marcus Hale', st('About 2 More Invoices'), [15.8, 23.76, '$7,920.00 left', 'near'])]]
];
$('lanes').innerHTML = LANES.map(function (l, i) { return '<section class="s4-lane" aria-labelledby="ln' + i + '"><header class="s4-lane-head"><h2 class="s4-lane-title" id="ln' + i + '">' + l[0] + '</h2><span class="s4-lane-count">' + l[1].length + '</span></header><ul class="s4-lane-items" aria-label="' + l[0] + '">' + l[1].join('') + '</ul></section>'; }).join('');

/* ---------- files ---------- */
var FILES = [
  ['Move', 'Basalt Systems Inv. 9921 12-4-2026 CAD$4,300.00.pdf', ['1279, Not Recorded', 'Where it is'], ['1320, Not Recorded', 'The tracker says 1320'], 'Wrong Company', 'error'],
  ['Move', 'Halden Fiber Inv. HF-20710 11-2-2026 $8,412.50.pdf', ['1391, Not Recorded', 'Where it is'], ['1391, Awaiting Payment', 'Recorded on December 18'], 'Wrong Folder', 'warning'],
  ['Rename', 'Pinegate Supplies', ['PG-5521 12-9-2026 $421.18', 'The file name says'], ['PG-5521 12-9-2026 $412.18', 'The tracker says'], 'Amount Differs', ''],
  ['Find', 'Fernhill Safety Inv. 6604 12-11-2026 $2,190.00.pdf', ['Not in any folder', 'Looked in 10 folders'], ['1391, Not Recorded', 'Where it should be'], 'Missing', 'error']
];
$('files').innerHTML = FILES.map(function (f, i) {
  var box = function (b, ic) { return '<div class="am-folder">' + ico(ic) + '<span><b>' + b[0] + '</b><small>' + b[1] + '</small></span></div>'; };
  return '<section class="s4-pane" aria-label="' + f[4] + '"><div class="am-line"><h2 class="s4-title-medium am-grow">' + f[1] + '</h2><span class="s4-status"' + (f[5] ? ' data-tone="' + f[5] + '"' : '') + ' data-dot>' + f[4] + '</span></div><div class="am-move">' + box(f[2], f[0] === 'Rename' ? 'document' : 'folder') + ico('forward') + box(f[3], f[0] === 'Rename' ? 'document' : 'folder') +
    '<div class="am-line"><button class="s4-button" data-variant="tonal" data-color="neutral" type="button" data-say="' + (f[0] === 'Rename' ? 'Copied the correct file name' : 'Opens both folders in File Explorer') + '">' + (f[0] === 'Rename' ? 'Copy Correct Name' : 'Open Folders') + '</button><button class="s4-button" data-variant="text" data-color="neutral" type="button" data-say="Marked done. Refresh checks it">Done</button></div></div></section>';
}).join('');

/* ---------- shared invoices: a list that grows, not tabs ---------- */
var usd = function (n) { return (n < 0 ? '$(' : '$') + Math.abs(n).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + (n < 0 ? ')' : ''); };
/* person: name, PO, lines [item, account, page, amount], existing GRs [date, amount], PO short note */
var N = function (a, b, c, d, e, g) { return [
    ['Theo Lindqvist', '4500990015', [['media-prod', '4410 2207 1183', 3, a], ['media-staging', '4410 2207 1190', 3, b]], g[0], g[5] || ''],
    ['Dana Whitlock', '4500990033', [['innovation-lab', '4410 2207 1204', 4, c]], g[1], ''],
    ['Priya Nair', '4500989990', [['tolling-core', '4410 2207 1117', 2, d]], g[2], ''],
    ['Marcus Hale', '4500990002', [['data-warehouse', '4410 2207 1152', 2, e]], g[3], ''],
    ['Elena Voss', '4500990041', [['shared-services', '4410 2207 1160', 3, 3769.58]], g[4], '']]; };
var one = function (n, po, item, line, amt, gr) { return [n, po, [[item, line, 1, amt]], gr ? [['GR ' + gr, -amt]] : [], '']; };
var SHARED = [
  { v: 'Nimbus Cloud', inv: '5530917', m: 'November', people: N(9200.15, 1450.25, 1310.25, 8240.75, 5310.1, [[['GR 12/09/2026', -9000]], [], [['GR 12/18/2026', -8240.75]], [['GR 12/15/2026', -5310.1]], [['GR 12/15/2026', -3769.58]], 'PO short $1,650.40']) },
  { v: 'Nimbus Cloud', inv: '5498120', m: 'October', people: N(8800, 1310.25, 925.10, 7650, 5104.2, [[['GR 11/12/2026', -8800]], [['GR 11/14/2026', -925.10]], [['GR 11/20/2026', -7650]], [['GR 11/13/2026', -5104.2]], [['GR 11/13/2026', -3769.58]]]) },
  { v: 'Brightline Consulting', inv: 'BC-118', m: 'November', people: [one('Marcus Hale', '4500990060', 'R. Castellan, 100 h', 'Line 1', 14500), one('Priya Nair', '4500990061', 'J. Okafor, 96 h', 'Line 2', 13920, '12/16/2026')] },
  { v: 'Harbor Telecom', inv: '88-20461', m: 'December', people: [one('Theo Lindqvist', '4500989950', 'San Juan site', 'Circuit 4', 1180), one('Elena Voss', '4500989951', 'Montreal site', 'Circuit 9', 940), one('Dana Whitlock', '4500989952', 'Doral site', 'Circuit 11', 1325, '12/14/2026')] },
  { v: 'Copperline Travel', inv: 'CT-7719', m: 'November', people: [one('Priya Nair', '4500990077', '3 trips', 'Page 2', 2210.4, '12/10/2026'), one('Marcus Hale', '4500990078', '1 trip', 'Page 3', 684.15, '12/11/2026')] },
  { v: 'Brightline Consulting', inv: 'BC-112', m: 'October', people: [one('Marcus Hale', '4500990060', 'R. Castellan, 104 h', 'Line 1', 15080, '11/17/2026'), one('Priya Nair', '4500990061', 'J. Okafor, 88 h', 'Line 2', 12760, '11/19/2026')] }
];
var sh = 0, who = 0;
function calc(p) { var b = p[2].reduce(function (a, l) { return a + l[3]; }, 0), g = p[3].reduce(function (a, l) { return a + l[1]; }, 0); return { b: b, o: Math.round((b + g) * 100) / 100 }; }
var owes = function (s) { return s.people.filter(function (q) { return calc(q).o > 0; }); };
var owed = function (s) { return owes(s).reduce(function (a, q) { return a + calc(q).o; }, 0); };
function sharedList() {
  var q = $('shared-find').value.trim().toLowerCase();
  var hit = function (s) { return !q || (s.v + ' ' + s.inv + ' ' + s.m + ' ' + s.people.map(function (p) { return p[0]; }).join(' ')).toLowerCase().indexOf(q) >= 0; };
  var html = [['Still to Post', function (s) { return owes(s).length; }], ['Covered', function (s) { return !owes(s).length; }]].map(function (g) {
    var r = SHARED.filter(function (s) { return g[1](s) && hit(s); });
    return r.length ? '<li class="s4-list-subheader">' + g[0] + ' <span class="s4-list-subtotal">' + r.length + '</span></li>' + r.map(function (s) { var i = SHARED.indexOf(s); return '<li role="none"><div class="s4-list-item" role="option" data-value="' + i + '" aria-selected="' + (i === sh) + '" data-split-open><span class="s4-list-content"><span class="s4-list-headline">' + s.v + '</span><span class="s4-list-supporting">' + s.m + ', ' + s.inv + '</span></span><span class="s4-list-trailing"><span class="s4-list-amount">' + (owes(s).length ? usd(owed(s)) : 'All In') + '</span><span>' + (owes(s).length ? owes(s).length + ' of ' : '') + s.people.length + ' people</span></span></div></li>'; }).join('') : '';
  }).join('');
  $('shared-list').innerHTML = html || '<li class="s4-list-subheader">Nothing Found</li>';
}
function table(p) {
  var c = calc(p);
  return '<div class="s4-table-wrap"><table class="s4-table am-gr"><thead><tr><th scope="col">Item</th><th scope="col">Account</th><th scope="col" class="s4-num">Page</th><th scope="col" class="s4-num">Amount</th></tr></thead><tbody>' +
    p[2].map(function (l) { return '<tr><td>' + l[0] + '</td><td>' + l[1] + '</td><td class="s4-num">' + l[2] + '</td><td class="s4-num">' + usd(l[3]) + '</td></tr>'; }).join('') + '<tr><td><b>Total for You</b></td><td></td><td></td><td class="s4-num"><b>' + usd(c.b) + '</b></td></tr>' +
    p[3].map(function (l) { return '<tr><td>Existing ' + l[0] + '</td><td></td><td></td><td class="s4-num">' + usd(l[1]) + '</td></tr>'; }).join('') + '</tbody><tfoot><tr><th scope="row" colspan="3">GR to Post</th><td class="s4-num">' + (c.o > 0 ? usd(c.o) : 'None') + '</td></tr></tfoot></table></div>';
}
function shared() {
  var s = SHARED[sh], p = s.people[who], tot = s.people.reduce(function (a, q) { return a + calc(q).b; }, 0), n = owes(s).length;
  var more = SHARED.map(function (t, i) { var q = t.people.findIndex(function (r) { return r[0] === p[0] && calc(r).o > 0; }); return i !== sh && q >= 0 ? { t: t, i: i, q: q } : null; }).filter(Boolean);
  $('shared').innerHTML = '<section class="s4-pane" aria-label="Whole invoice"><div class="am-line"><h2 class="s4-title-large am-grow">' + s.v + ', ' + s.m + '</h2><span class="s4-title-large s4-num">' + usd(tot) + '</span></div><div class="am-share" role="group" aria-label="Everyone’s share">' +
      s.people.map(function (q, i) { return '<button type="button" data-who="' + i + '" style="--am-part:' + calc(q).b + '"' + (calc(q).o > 0 ? ' data-owes' : '') + ' aria-label="' + q[0] + ', ' + usd(calc(q).b) + '" data-tooltip="' + q[0] + ', ' + usd(calc(q).b) + '"></button>'; }).join('') +
      '</div><p class="am-muted" style="margin:0">' + (n ? 'Highlighted: ' + (n === 1 ? '1 person still has' : n + ' people still have') + ' a GR to post, ' + usd(owed(s)) + ' in all. The rest is covered.' : 'Everyone is covered: ready to record.') + '</p></section>' +
    '<div class="am-duo"><ul class="s4-list am-pick" data-style="segmented" role="listbox" aria-label="People">' +
      s.people.map(function (q, i) { var k = calc(q); return '<li role="none"><div class="s4-list-item" role="option" data-who="' + i + '" aria-selected="' + (i === who) + '" data-split-open><span class="s4-list-content"><span class="s4-list-headline">' + q[0] + '</span><span class="s4-list-supporting">' + (k.o > 0 ? 'GR to post' : 'Covered by existing GR') + '</span></span><span class="s4-list-trailing"><span class="s4-list-amount">' + (k.o > 0 ? usd(k.o) : usd(k.b)) + '</span>' + (q[4] ? '<span>PO Short</span>' : '') + '</span></div></li>'; }).join('') + '</ul>' +
    '<section class="s4-pane" aria-label="' + p[0] + '"><div class="am-line"><h3 class="s4-title-large am-grow">' + p[0] + '</h3><button class="s4-button" data-variant="filled" type="button" id="cpy">' + ico('copy') + 'Copy Table</button><button class="s4-button" data-variant="tonal" data-color="neutral" type="button" data-say="Marked emailed today. It stays here until the GR shows up">Mark Emailed</button></div>' +
      '<div class="am-facts">' + cp('PO', p[1]) + cp('GR to Post', calc(p).o > 0 ? usd(calc(p).o) : 'None') + cp('Invoice Number', s.inv) + '</div>' + (p[4] ? '<p style="margin:0"><span class="s4-status" data-tone="error">' + p[4].replace('short', 'Short') + '</span> Needs a new PR before the GR.</p>' : '') + table(p) +
      (more.length ? '<h4 class="s4-group-title">Also Waiting on ' + p[0] + '</h4><ul class="s4-list" data-style="segmented">' + more.map(function (m) { return '<li><button class="s4-list-item" type="button" data-jump="' + m.i + ',' + m.q + '"><span class="s4-list-content"><span class="s4-list-headline">' + m.t.v + ', ' + m.t.m + '</span></span><span class="s4-list-trailing"><span class="s4-list-amount">' + usd(calc(m.t.people[m.q]).o) + '</span></span></button></li>'; }).join('') + '</ul>' : '') + '</section></div>';
  $('cpy').onclick = function () { S4.util.copy([].map.call($('shared').querySelector('.am-gr').rows, function (r) { return [].map.call(r.cells, function (d) { return d.textContent; }).join('\t'); }).join('\n'), { done: 'Table copied. Paste it into Outlook' }); };
}
$('shared').addEventListener('click', function (e) {
  var o = e.target.closest('[data-who]'), k = e.target.closest('[data-jump]');
  if (k) { sh = +k.dataset.jump.split(',')[0]; who = +k.dataset.jump.split(',')[1]; sharedList(); shared(); } else if (o) { who = +o.dataset.who; shared(); }
});
$('shared-list').addEventListener('click', function (e) { var o = e.target.closest('[role=option]'); if (o) { sh = +o.dataset.value; who = 0; sharedList(); shared(); } });
$('shared-find').addEventListener('input', sharedList);
sharedList(); shared();

/* ---------- invoices ---------- */
var INV = [['Greyfield Rentals', 'GR-1009', '1320', 'CAD$13,000.00', 71, 'Approval', 'Theo Lindqvist', 'PO waiting for approval'], ['Corvane Legal', '1171', '1279', '$2,875.00', 66, 'No PO', 'Elena Voss', 'New PR needed, the PO ran out'], ['Fernhill Safety', '6604', '1391', '$2,190.00', 48, 'No PO', 'Priya Nair', 'Ask for a PR'], ['Nimbus Cloud', '5530917', '1279', '$29,281.08', 20, 'Waiting On GR', 'Theo Lindqvist', '2 of 5 people still to post'], ['Halden Fiber', 'HF-20931', '1391', '$8,412.50', 19, 'Waiting On GR', 'Priya Nair', 'PO issued yesterday'], ['Lumora Labs', 'LL-88', '1391', '$7,250.00', 17, 'Approval', 'Elena Voss', 'PR approved, convert it'], ['Quill & Marrow LLP', '40518', '1391', '$12,300.00', 14, 'Waiting On GR', 'Elena Voss', 'PO approved yesterday'], ['Basalt Systems', '9921', '1320', 'CAD$4,300.00', 12, 'Approval', 'Priya Nair', 'PR waiting for approval'], ['Tessera Print', 'TP-3308', '1320', 'CAD$1,148.60', 11, 'Waiting On GR', 'Dana Whitlock', 'CAD$399.00 more to post'], ['Orchard Staffing', '77120', '1279', '$3,960.00', 9, 'Ready', '', 'Record in SAP'], ['Halden Fiber', 'HF-20877', '1391', '$8,412.50', 9, 'Ready', '', 'Record in SAP'], ['Staghorn Travel', 'ST-402', '1280', '$1,310.00', 26, 'To Be Paid', '', 'Recorded December 14']];
var STG = [['', 'All Open', 64], ['No PO', 'No PO', 14], ['Approval', 'In Approval', 12], ['Waiting On GR', 'Waiting On GR', 21], ['Ready', 'Ready to Record', 8], ['To Be Paid', 'To Be Paid', 9]], stage = '', by = 'none';
function invoices() {
  $('stages').innerHTML = STG.map(function (s) { return '<button class="am-stage" type="button" aria-pressed="' + (stage === s[0]) + '" value="' + s[0] + '"><span class="s4-headline-medium s4-emphasized">' + s[2] + '</span><span class="s4-label-large am-muted">' + s[1] + '</span></button>'; }).join('');
  var r = INV.filter(function (x) { return !stage || x[5] === stage; }).sort(function (a, b) { return by === 'who' ? (a[6] || '~').localeCompare(b[6] || '~') || b[4] - a[4] : b[4] - a[4]; }), last = null;
  $('inv-count').textContent = 'Sample of ' + r.length + '. An invoice stays here until it is paid; paid ones are found by search.';
  $('inv').innerHTML = '<div class="s4-table-wrap"><table class="s4-table"><thead><tr><th scope="col" data-primary>Vendor</th><th scope="col">Invoice</th><th scope="col">Company</th><th scope="col">Stage</th><th scope="col">Next Step</th><th scope="col">Waiting On</th><th scope="col" class="s4-num">Days</th><th scope="col" class="s4-num">Amount</th></tr></thead><tbody>' +
    r.map(function (x) { var show = by !== 'who' || x[6] !== last; last = x[6]; return '<tr><td><b>' + x[0] + '</b></td><td>' + x[1] + '</td><td>' + x[2] + '</td><td>' + st(x[5]) + '</td><td>' + x[7] + '</td><td>' + (show ? x[6] || 'You' : '') + '</td><td class="s4-num">' + x[4] + '</td><td class="s4-num">' + x[3] + '</td></tr>'; }).join('') + '</tbody></table></div>';
}
$('stages').addEventListener('click', function (e) { var b = e.target.closest('button'); if (b) { stage = b.value; invoices(); } });
$('inv-group').addEventListener('click', function (e) { var b = e.target.closest('button'); if (b) { by = b.value; invoices(); } });
invoices();

/* ---------- shell ---------- */
$('mode').onclick = function () { var dark = document.documentElement.dataset.theme === 'dark' || (!document.documentElement.dataset.theme && matchMedia('(prefers-color-scheme: dark)').matches); S4.theme({ mode: dark ? 'light' : 'dark' }); };
$('refresh').onclick = function () { $('read').textContent = 'Tracker Read: Just Now'; say('Read the tracker again. ' + ITEMS.filter(function (x) { return x.st === 'Done'; }).length + ' done changes verified'); };
document.addEventListener('click', function (e) { var b = e.target.closest('[data-say]'); if (b) say(b.dataset.say); });
