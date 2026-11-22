/* Inbox: an empty view until P3 (AP_Design.md §5.2). Until then it offers the PDF viewer on a made-up invoice. */
AP.views.register('inbox', {
  html: function () {
    return AP.views.empty({ icon: 'inbox', title: 'No Files Waiting',
      text: 'PDFs put in the inbox folder will open here beside the invoice form. Until then, you can try the PDF viewer on a made-up invoice.',
      milestone: 'Comes in P3',
      action: '<button class="s4-button" data-variant="tonal" type="button" data-cmd="help.samplePdf"><span class="s4-icon" data-icon="document"></span>Show Sample PDF</button>' });
  }
});
