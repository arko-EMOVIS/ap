/* AP.mockPdf(invoice): a small two-page made-up invoice as a PDF (base64), so the real viewer has something to draw. */
(function () {
  function t(x, y, size, text, bold) { return 'BT /' + (bold ? 'F2' : 'F1') + ' ' + size + ' Tf ' + x + ' ' + y + ' Td (' + text.replace(/[\\()]/g, '\\$&') + ') Tj ET\n'; }
  function latin(s) { return s.replace(/[^\x00-\xff]/g, '-'); }
  AP.mockPdf = function (i) {
    var ch = AP.mockSnapshot.changes.filter(function (c) { return c.invoice_id === i.id && c.printed; })[0];
    var money = AP.money(i.amount, i.currency), tax = i.amount - i.net, y = 470;
    var a = '0.12 0.16 0.22 rg 0 712 612 80 re f 1 1 1 rg ' + t(48, 744, i.vendor.length > 40 ? 13 : 22, latin(i.vendor), true) + (i.vendor.length > 40 ? '' : t(500, 746, 14, 'INVOICE')) + '0.1 0.1 0.1 rg ' +
      t(48, 672, 9, 'BILL TO', true) + t(48, 656, 11, 'Company ' + i.company + ', Accounts Payable') + t(48, 641, 11, '100 Sample Street') +
      t(380, 672, 9, 'INVOICE NUMBER', true) + t(380, 656, 11, latin(i.number)) + t(380, 632, 9, 'DATE', true) + t(380, 616, 11, AP.date(i.invoice_date) || 'Not dated');
    if (ch) a += t(48, 590, 11, latin(ch.printed), true); else if (i.po_numbers.length) a += t(48, 590, 11, 'Your PO ' + i.po_numbers.join(', '));
    a += '0.93 0.94 0.95 rg 48 536 516 24 re f 0.1 0.1 0.1 rg ' + t(58, 544, 9, 'DESCRIPTION', true) + t(490, 544, 9, 'AMOUNT', true);
    a += t(58, 510, 11, latin(i.description)) + t(490, 510, 11, AP.money(i.net, i.currency));
    if (tax > 0.01) a += t(58, 490, 11, 'GST and QST') + t(490, 490, 11, AP.money(tax, i.currency));
    a += '0.8 0.8 0.8 RG 48 ' + y + ' m 564 ' + y + ' l S ' + t(390, y - 26, 13, 'Total due', true) + t(484, y - 26, 13, money, true) + t(48, 90, 9, 'Payment within 30 days. Thank you for your business.');
    var b = t(48, 730, 16, 'Terms', true);
    ['Services were delivered as described on page 1.', 'Questions about this invoice: billing desk, weekdays 9 to 5.', 'This document is made up and belongs to nobody.'].forEach(function (s, n) { b += t(48, 700 - n * 18, 11, s); });
    var objs = ['<< /Type /Catalog /Pages 2 0 R >>', '<< /Type /Pages /Kids [3 0 R 4 0 R] /Count 2 >>',
      '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 5 0 R /Resources << /Font << /F1 7 0 R /F2 8 0 R >> >> >>',
      '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 6 0 R /Resources << /Font << /F1 7 0 R /F2 8 0 R >> >> >>',
      '<< /Length ' + a.length + ' >>\nstream\n' + a + 'endstream', '<< /Length ' + b.length + ' >>\nstream\n' + b + 'endstream',
      '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>', '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>'];
    var out = '%PDF-1.4\n', at = [];
    objs.forEach(function (o, n) { at.push(out.length); out += (n + 1) + ' 0 obj\n' + o + '\nendobj\n'; });
    var x = out.length; out += 'xref\n0 ' + (objs.length + 1) + '\n0000000000 65535 f \n' + at.map(function (n) { return ('000000000' + n).slice(-10) + ' 00000 n \n'; }).join('') + 'trailer << /Size ' + (objs.length + 1) + ' /Root 1 0 R >>\nstartxref\n' + x + '\n%%EOF';
    return btoa(out);
  };
})();
