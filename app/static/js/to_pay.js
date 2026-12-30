/*
 * Shekel -- the number of bills to pay goes to the oldest one (step#7066).
 *
 * The number stands in the menu on every page, and in the grid's corner.  It
 * is a link the server works out (`grid/_to_pay.html`): the grid, opened at
 * the paycheck of the bill due longest ago, ending in `#to-pay`, with the ids
 * of that bill's cell in the table and of its card on a phone.
 *
 * A press goes to the bill where this page draws it, and else follows the
 * link.  The grid it opens asks for the number as every page does, and goes to
 * the bill once the answer has said which it is.
 */
(function() {
  'use strict';

  var FOUND_FOR_MS = 2000;

  // The bill a link names, as this page shows it: its cell or its card,
  // whichever is not hidden.
  function billOf(link) {
    return [link.dataset.cell, link.dataset.card].map(function(id) {
      return document.getElementById(id);
    }).find(function(drawn) {
      return drawn && drawn.getClientRects().length > 0;
    });
  }

  function goTo(bill) {
    bill.scrollIntoView({ block: 'center', inline: 'center' });
    bill.classList.add('to-pay-found');
    setTimeout(function() { bill.classList.remove('to-pay-found'); }, FOUND_FOR_MS);
  }

  document.addEventListener('click', function(e) {
    var link = e.target.closest('[data-to-pay]');
    // A press with a key held asks for a new tab or window: the browser's.
    if (!link || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
    var bill = billOf(link);
    if (!bill) {
      // An address that differs from this page's by its `#` alone loads
      // nothing, so the page is asked for again.
      if (link.pathname + link.search === location.pathname + location.search) {
        e.preventDefault();
        location.hash = link.hash;
        location.reload();
      }
      return;
    }
    e.preventDefault();
    // A phone's menu covers the page, and stops it scrolling, until it has gone.
    var menu = document.querySelector('.offcanvas.show');
    if (menu) {
      menu.addEventListener('hidden.bs.offcanvas', function() { goTo(bill); }, { once: true });
      bootstrap.Offcanvas.getInstance(menu).hide();
    } else {
      goTo(bill);
    }
  });

  // Opened by such a link: go to the bill once, when the number has come.
  document.addEventListener('htmx:oobAfterSwap', function(e) {
    if (location.hash !== '#to-pay' || e.detail.target.id !== 'to-pay-menu') return;
    history.replaceState(null, '', location.pathname + location.search);
    var link = e.detail.target.querySelector('[data-to-pay]');
    var bill = link && billOf(link);
    if (bill) goTo(bill);
  });
})();
