/**
 * mobile_grid.js -- What a phone's pages do beside opening a window: the grid's tabs and its
 * read after a change, the pick of a paycheck, and the rows of a companion's page.
 *
 * A tap on a row of the owner's grid opens its window (grid_edit.js, item_window.js).  A
 * companion's page has none, whatever its width: a tap on a row opens it in place, onto its
 * purchases and what they may do with it.
 */
(function() {
    'use strict';

    // Activate the mobile-grid tab matching the current URL hash.
    // The "This Period" partial's prev/next arrow links carry
    // `#this-period` so a full GET returns to the same tab; the symmetric
    // `#plan` entry lets future links target the Plan tab. Anything else
    // (no hash, an unrelated fragment) leaves the default-active tab
    // alone.
    function activateTabFromHash() {
        var tabIdByHash = {
            '#this-period': 'mobile-tab-this-period',
            '#plan': 'mobile-tab-plan'
        };
        var tabId = tabIdByHash[window.location.hash];
        if (!tabId) return;
        var btn = document.getElementById(tabId);
        if (!btn) return;
        if (typeof bootstrap === 'undefined' || !bootstrap.Tab) return;
        bootstrap.Tab.getOrCreateInstance(btn).show();
    }

    function init() {
        // The Plan tab no longer hosts the panel-swap navigation that
        // used to live here -- it is now a read-only multi-period
        // accordion (Bootstrap `data-bs-parent` handles mutual
        // exclusion declaratively, so no per-card JS is required).
        // Period navigation lives on the This Period tab via URL-
        // driven prev/next arrows + a jump-to <select>, neither of
        // which needs setup here.  This function is reserved for any
        // page-load JS that does need an init hook; today the only
        // such hook is the hash-driven tab activation.
        activateTabFromHash();
    }

    // A tap on a companion's row opens it or shuts it, one open at a time, and so does one
    // on a line of a row of several, which opens inside its row.  Asked of the
    // document, so a row an answer draws again is heard too.  A press on anything else
    // inside what is open is its own, and so is one on a heading: neither is in an element
    // that carries `data-mobile-txn-id`.
    document.addEventListener('click', function(e) {
        var card = e.target.closest('[data-mobile-txn-id]');
        if (!card) return;
        var expansion = document.getElementById(card.getAttribute('aria-controls'));

        document.querySelectorAll('.mobile-card-expansion.show').forEach(function(other) {
            if (other !== expansion && !other.contains(card)) {
                bootstrap.Collapse.getOrCreateInstance(other).hide();
            }
        });

        bootstrap.Collapse.getOrCreateInstance(expansion).toggle();
    });

    // Sync the card's `aria-expanded` with its expansion's
    // open/closed state.  The card emits
    // `aria-controls="<expansion id>"` (set in `grid/_grid_row_macros.html`);
    // we resolve it back via that attribute rather than DOM
    // proximity so any future trigger pointing at the same expansion
    // would also get its aria-expanded maintained.  Bootstrap fires
    // `shown.bs.collapse` / `hidden.bs.collapse` on the collapsed
    // element after its CSS transition completes, which is the right
    // moment to flip the attribute (matches screen-reader
    // expectations for "the disclosure has finished opening").
    function _syncAriaExpanded(expansionEl, value) {
        if (!expansionEl || !expansionEl.id) return;
        var trigger = document.querySelector('[aria-controls="' + expansionEl.id + '"]');
        if (trigger) trigger.setAttribute('aria-expanded', value);
    }
    document.addEventListener('shown.bs.collapse', function(e) {
        if (!e.target.classList.contains('mobile-card-expansion')) return;
        _syncAriaExpanded(e.target, 'true');
    });
    document.addEventListener('hidden.bs.collapse', function(e) {
        if (!e.target.classList.contains('mobile-card-expansion')) return;
        _syncAriaExpanded(e.target, 'false');
    });

    // A change draws a phone's figures again (step#4866): the Plan tab,
    // This Period's totals and each row, in one answer
    // (grid/_phone_figures.html), asked for by `#phone-read`.
    // Below 768px only: the cards also exist (CSS-hidden) on a wide
    // screen, where every change would run the read for figures nobody
    // can see.  A JS gate (not an hx-trigger event filter) because htmx
    // filters compile via Function(), which the CSP blocks (script-src
    // 'self', no unsafe-eval).  768 matches the app's mobile breakpoint
    // (Bootstrap's `d-md-none`, item_window.js's sheet).  The
    // companion page has no `#phone-read`: each press there is answered
    // with its whole card.
    var narrow = window.matchMedia('(max-width: 767.98px)');
    var changed = false;
    document.body.addEventListener('balanceChanged', function() {
        var read = document.getElementById('phone-read');
        if (!read) return;
        changed = true;
        if (!narrow.matches || typeof htmx === 'undefined') return;
        htmx.trigger(read, 'refresh');
    });

    // A phone on its side is wide enough for the table, and a change
    // leaves the layout that is hidden partly as it was loaded: the
    // cards are not read again on a wide screen, nor the table's cells
    // on a narrow one.  So once something has changed, crossing the
    // breakpoint loads the page again (step#4866), a computer's window
    // made narrow as a phone turned.  With nothing changed, it does
    // nothing.
    narrow.addEventListener('change', function() {
        if (changed) window.location.reload();
    });

    // The answer draws every Plan paycheck closed, so the open one is put
    // back.  It is known by its button's `aria-expanded`, which Bootstrap
    // turns as the opening begins, so one tapped a moment before the
    // answer lands stays open too.  Put back at `afterSettle` and not at
    // the swap: htmx's settle writes the answer's own classes last.
    var openPaycheck = null;
    document.body.addEventListener('htmx:beforeSwap', function(e) {
        if (e.detail.target.id !== 'mobile-plan') return;
        // A row this paycheck no longer holds, moved or deleted on another
        // screen, is in no answer and would stay as it was: paid just
        // now, it would say unpaid.  A read that failed says nothing of
        // any row, and leaves the page as it is.
        var rows = document.querySelectorAll('#mobile-this-period .mobile-txn-card');
        var gone = Array.from(rows).some(function(row) {
            return !e.detail.serverResponse.includes('id="' + row.id + '"');
        });
        if (gone && e.detail.shouldSwap) htmx.trigger(document.body, 'gridRefresh');
        var toggle = document.querySelector(
            '#plan-accordion .plan-period-toggle[aria-expanded="true"]');
        openPaycheck = toggle && toggle.getAttribute('aria-controls');
    });
    document.body.addEventListener('htmx:afterSettle', function(e) {
        if (e.target.id !== 'mobile-plan') return;
        var body = openPaycheck && document.getElementById(openPaycheck);
        if (!body) return;
        body.classList.add('show');
        _syncAriaExpanded(body, 'true');
        document.querySelector('[aria-controls="' + openPaycheck + '"]')
            .classList.remove('collapsed');
    });

    // A purchase opened near the foot of a phone's screen has its form,
    // and the Save and Delete under it, below the edge: it is brought to
    // the middle (ruling#7416).  Only the press that opens one does it, a
    // read that names it: a refused save draws the form again where it was.
    document.body.addEventListener('htmx:afterSettle', function(e) {
        if (!narrow.matches || e.detail.requestConfig.verb !== 'get') return;
        var opened = e.target.querySelector('.purchase-edit');
        if (opened) opened.scrollIntoView({ block: 'center' });
    });

    // What a Save of *form* would send now.
    function _asSent(form) {
        return new URLSearchParams(new FormData(form)).toString();
    }

    // Whether *form* holds a change: what it would send is not what it would
    // have sent as it was drawn.
    function _isChanged(form) {
        var asDrawn = form.cloneNode(true);
        asDrawn.reset();
        return _asSent(form) !== _asSent(asDrawn);
    }

    // A tap on another purchase opens it in the open one's place, so while
    // that one holds a change it stays, and says why (ruling#7433).  On a
    // phone alone: a computer has this list on the companion's page only, whose
    // pencil opens the other.  The owner's window holds one on both sizes
    // (popup_form.js).
    document.body.addEventListener('htmx:beforeRequest', function(e) {
        if (!narrow.matches || !e.target.matches('.purchase-opens')) return;
        var open = e.detail.target.querySelector('.purchase-edit form');
        if (!open || !_isChanged(open)) return;
        e.preventDefault();
        var why = open.querySelector('[data-changed-says]');
        why.hidden = false;
        why.scrollIntoView({ block: 'center' });
    });

    // Jump-to-period <select> submit (Commit 10 of the mobile-first
    // v3 implementation).  The select sits inside the "This Period"
    // tab-pane (`#mobile-this-period`) and lists every visible
    // pay period; picking a non-current option fires `change`, which
    // submits the parent form as a full GET to
    // `/grid?periods=1&offset=N`.  An inline `onchange="this.form.submit()"`
    // handler is BLOCKED by the CSP (script-src 'self', no 'unsafe-inline'
    // / 'unsafe-hashes'; see app/__init__.py), so the delegated listener
    // below is both required and the documented project convention per
    // CLAUDE.md "No inline scripts" -- one handler hosted in this module
    // file, registered once at module scope so it survives HTMX swaps that
    // re-render the partial.
    //
    // The `#mobile-this-period` scope is the load-bearing guard:
    // without it any future `select[name="offset"]` elsewhere on the
    // page (e.g. a desktop-only jump-to selector) would trigger the
    // same submit path and double-submit.
    document.addEventListener('change', function(e) {
        if (e.target.matches('select[name="offset"]') &&
                e.target.closest('#mobile-this-period')) {
            e.target.form.submit();
        }
    });

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', init);
    } else {
        init();
    }
})();
