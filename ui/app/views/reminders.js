/* Reminders: an empty view until P7 (AP_Design.md §4). */
AP.views.register('reminders', {
  html: function () {
    return AP.views.empty({ icon: 'mail', title: 'No Reminders Yet', text: 'People who owe an approval or a goods receipt will be listed here, with the email AP would send.', milestone: 'Comes in P7' });
  }
});
