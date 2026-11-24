/* The views (one per destination, AP_Design.md §4). Each view file registers how to draw itself; ap.js draws them
   into their .s4-view sections at start and calls S4.init on each, as Parley does. */
(function () {
  var AP = window.AP = window.AP || {};
  var list = {};
  function esc(t) { return String(t).replace(/[&<>"]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; }); }
  AP.esc = esc;
  /* A screen's own commands (see commands.js): queued until AP.setupCommands has added the stubs, then added at once.
     A command whose id is a stub's replaces it. Callable from a view file at load. */
  AP._commandsByArea = AP._commandsByArea || {};
  AP.commandsFor = function (area, list) {
    AP._commandsByArea[area] = (AP._commandsByArea[area] || []).concat(list);
    if (AP._commandsReady) S4.commands.add(list);
  };
  AP.views = {
    register: function (name, view) { list[name] = view; },
    get: function (name) { return list[name]; },
    names: function () { return Object.keys(list); },
    render: function (section) {
      var view = list[section.dataset.view]; if (!view) return;
      section.innerHTML = view.html();
      S4.init(section);
      if (view.wire) view.wire(section);
    },
    /* an honest empty state: what will be here, and which milestone brings it */
    /* options: icon, title, text, milestone, action (html); when (a data-when part of an .s4-states), cls (on the
       .s4-empty), titleAttrs / textAttrs (extra attributes, e.g. data-empty-title) */
    empty: function (o) {
      return '<div class="ap-empty-wrap"' + (o.when ? ' data-when="' + esc(o.when) + '"' : '') + '><div class="s4-empty' + (o.cls ? ' ' + esc(o.cls) : '') + '">' +
        '<span class="s4-empty-icon"><span class="s4-icon" data-icon="' + esc(o.icon) + '"></span></span>' +
        '<h2 class="s4-empty-title"' + (o.titleAttrs ? ' ' + o.titleAttrs : '') + '>' + esc(o.title) + '</h2>' +
        '<p class="s4-empty-text"' + (o.textAttrs ? ' ' + o.textAttrs : '') + '>' + esc(o.text) + '</p>' +
        (o.milestone ? '<span class="ap-milestone">' + esc(o.milestone) + '</span>' : '') +
        (o.action || '') +
        '</div></div>';
    }
  };
})();
