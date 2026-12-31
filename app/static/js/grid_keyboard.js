/**
 * grid_keyboard.js -- the budget grid's keyboard cursor.
 *
 * Its place among base.html's scripts is load-bearing, because the keydown
 * listeners on document run in the order they were added:
 *   - after app.js, whose data-keyboard-activate handler takes an Enter or
 *     Space on an anchor cell and stops it from reaching this one, which
 *     would also move the cursor or act on the cell it is on;
 *   - before grid_edit.js, whose Enter handler skips a press this one has
 *     already taken (defaultPrevented), so a card is not fetched twice, and
 *     whose Escape closes the open card: this one must still see it open, or
 *     the same press would also drop the cursor.
 * tests/test_routes/test_base_navbar.py holds that order.
 */

// Credit from the 'c' key (below) or the command palette's Credit action
// (command_palette.js), on a cell's .txn-open carrying data-can-credit, so
// what the two do is defined in one place (JS-19).  Defined at module scope
// so command_palette.js -- loaded after this file -- can call it.
//
// The press posts no card, no day and no bank line.  Where it needs what
// only the popover asks -- a card added (none yet), which card (two or
// more), or the bank line it would unmatch named first -- the server stamps
// data-credit-opens-popover and the popover opens instead; on every other
// row the press is made at once (task#3114, ruling#3112).
// The decision is the route's
// (transaction_service.credit_opens_the_popover_by_key); this only reads it.
function creditFromShortcut(openEl) {
  if (openEl.dataset.creditOpensPopover) {
    openEl.click();
    return;
  }
  // The element around the cell is the request's source too, so that htmx sends
  // the paycheck it says (says_its_paycheck, grid/_grid_row_macros.html).
  const cell = openEl.closest('[data-shown-in]');
  htmx.ajax('POST', '/transactions/' + openEl.dataset.txnId + '/mark-credit', {
    source: cell,
    target: cell,
    swap: 'innerHTML',
  });
}

// --- Keyboard Navigation ---
// Tracks the focused cell by [row, col] in the grid table.
// Supports arrow keys, Tab, Enter, Escape, Space, Ctrl+Left/Right, Home, End.
(function() {
  var focusedRow = -1;
  var focusedCol = -1;
  // Whether a key put the cursor where it is, or a press of the pointer.
  // Only a key's cursor shows its cell's Mark paid check (grid.css): a press
  // on the blank part of a cell would draw it under the pointer, and a second
  // press there would pay the bill.
  var cursorByKey = false;
  var gridTable = null;

  function getGridTable() {
    if (!gridTable) gridTable = document.querySelector('.grid-table');
    return gridTable;
  }

  /** Return all data rows (tbody tr that are not banners/spacers/headers). */
  function getDataRows() {
    var table = getGridTable();
    if (!table) return [];
    return Array.from(table.querySelectorAll('tbody tr')).filter(function(tr) {
      return !tr.classList.contains('section-banner-income') &&
             !tr.classList.contains('section-banner-expense') &&
             !tr.classList.contains('spacer-row') &&
             !tr.classList.contains('group-header-row') &&
             !tr.classList.contains('item-header-row') &&
             !tr.classList.contains('subtotal-row') &&
             !tr.classList.contains('net-cash-flow-row');
    });
  }

  /** Return the number of data columns (excluding the sticky label column).
      The period header is the LAST thead row -- the C3 month band sits
      above it with one th per month, so counting the first row would
      undercount the columns. */
  function getColCount() {
    var table = getGridTable();
    if (!table) return 0;
    var headerRow = table.querySelector('thead tr:last-child');
    if (!headerRow) return 0;
    // Subtract 1 for the sticky label column
    return headerRow.children.length - 1;
  }

  /** Column index of the current pay period (0 = first data column),
      so keyboard navigation starts where the daily loop happens. */
  function currentPeriodCol() {
    var table = getGridTable();
    if (!table) return 0;
    var headerRow = table.querySelector('thead tr:last-child');
    if (!headerRow) return 0;
    var cur = headerRow.querySelector('th.current-period');
    if (!cur) return 0;
    var idx = Array.prototype.indexOf.call(headerRow.children, cur) - 1;
    return Math.max(idx, 0);
  }

  function clearFocus() {
    var prev = document.querySelector('.grid-table td.cell-focused');
    if (prev) prev.classList.remove('cell-focused', 'by-key');
  }

  /** Let the cursor go: no cell is the keyboard's until one is picked again. */
  function dropCursor() {
    clearFocus();
    focusedRow = -1;
    focusedCol = -1;
  }

  function highlight(td) {
    td.classList.add('cell-focused');
    td.classList.toggle('by-key', cursorByKey);
  }

  /** Declare the opaque sticky chrome as scroll padding right before a
      scrollIntoView.  The grid scrolls inside .grid-wrapper, whose
      scrollport edges are painted over by the two-row sticky thead, the
      sticky tfoot balance row, and the sticky label column; without
      scroll-padding, `block:'nearest'` treats a cell hidden UNDER that
      chrome as already visible (no scroll at all) and aligns edge cells
      flush beneath it.  Measured per call because the chrome is not a
      constant: the thead grows when Carry Fwd buttons render.  The
      window gets the
      sticky navbar's height for the rare page-scroll leg.  CSSOM
      property setters are the CSP-sanctioned dynamic-styling pattern
      (style-src 'self' allows them; inline style attributes are
      blocked). */
  function syncScrollPadding() {
    var table = getGridTable();
    if (!table) return;
    var wrapper = table.closest('.grid-scroll-wrapper');
    if (wrapper) {
      const thead = table.querySelector('thead');
      const tfoot = table.querySelector('tfoot');
      // Measure the label column via its thead header: the first
      // `tbody .sticky-col` is the INCOME section banner, whose
      // colspan covers the whole table, and measuring it would set a
      // table-wide scroll-padding-left (verified in a live-browser
      // harness: 796px vs the header's 112px on the same table).
      const label = table.querySelector('thead .row-label-col');
      wrapper.style.scrollPaddingTop = (thead ? thead.offsetHeight : 0) + 'px';
      wrapper.style.scrollPaddingBottom = (tfoot ? tfoot.offsetHeight : 0) + 'px';
      wrapper.style.scrollPaddingLeft = (label ? label.offsetWidth : 0) + 'px';
    }
    var navbar = document.querySelector('.navbar.sticky-top');
    document.documentElement.style.scrollPaddingTop =
      (navbar ? navbar.offsetHeight : 0) + 'px';
  }

  /** Move the cell cursor for a key. */
  function setFocus(row, col) {
    cursorByKey = true;
    placeCursor(row, col);
  }

  /** Put the cell cursor on a cell.  skipReveal=true re-applies the
      highlight without scrolling -- used by the afterSwap focus-restore
      while the action card is open, where a wrapper scroll would close the
      card (grid_edit.js arms a wrapper 'scroll' -> closeFullEdit listener
      whenever the card is shown). */
  function placeCursor(row, col, skipReveal) {
    var rows = getDataRows();
    var colCount = getColCount();
    if (rows.length === 0 || colCount === 0) return;

    // Clamp
    row = Math.max(0, Math.min(row, rows.length - 1));
    col = Math.max(0, Math.min(col, colCount - 1));

    clearFocus();
    focusedRow = row;
    focusedCol = col;

    // col+1 because first td is the sticky label
    var td = rows[row].children[col + 1];
    if (td) {
      highlight(td);
      if (!skipReveal) {
        syncScrollPadding();
        td.scrollIntoView({ block: 'nearest', inline: 'nearest' });
      }
    }
  }

  function getFocusedCell() {
    var rows = getDataRows();
    if (focusedRow < 0 || focusedRow >= rows.length) return null;
    return rows[focusedRow].children[focusedCol + 1] || null;
  }

  document.addEventListener('keydown', function(e) {
    var table = getGridTable();
    if (!table) return;

    // Don't intercept when typing in form fields.
    // Quick edit and full edit keyboard handling is in grid_edit.js.
    var tag = e.target.tagName;
    if (tag === 'INPUT' || tag === 'SELECT' || tag === 'TEXTAREA') {
      return;
    }
    // A list open on the page (how much to show, Add) moves by the same keys.
    if (e.target.closest('.dropdown')) return;
    // A button in a column's heading, its date or Carry Fwd, answers its own press.
    if ((e.key === 'Enter' || e.key === ' ') && e.target.closest('thead button')) return;

    // Don't interfere with modal or popover interactions
    if (document.querySelector('.modal.show')) return;
    if (typeof activePopover !== 'undefined' && activePopover) return;

    var rows = getDataRows();
    var colCount = getColCount();
    if (rows.length === 0 || colCount === 0) return;

    // Initialize focus if not set -- start in the current period's
    // column, where the daily loop happens.
    if (focusedRow < 0) {
      if (['ArrowDown', 'ArrowUp', 'ArrowLeft', 'ArrowRight', 'Tab', 'Enter', 'Home', 'End'].indexOf(e.key) !== -1) {
        e.preventDefault();
        setFocus(0, currentPeriodCol());
        return;
      }
      return;
    }

    switch (e.key) {
      case 'ArrowDown':
        e.preventDefault();
        setFocus(focusedRow + 1, focusedCol);
        break;
      case 'ArrowUp':
        e.preventDefault();
        setFocus(focusedRow - 1, focusedCol);
        break;
      case 'ArrowRight':
        if (e.ctrlKey || e.metaKey) {
          // Ctrl+Right: shift period window forward
          e.preventDefault();
          const rightArrow = document.querySelector('a[title="Later"]');
          if (rightArrow) rightArrow.click();
        } else {
          e.preventDefault();
          setFocus(focusedRow, focusedCol + 1);
        }
        break;
      case 'ArrowLeft':
        if (e.ctrlKey || e.metaKey) {
          // Ctrl+Left: shift period window backward
          e.preventDefault();
          const leftArrow = document.querySelector('a[title="Earlier"]');
          if (leftArrow) leftArrow.click();
        } else {
          e.preventDefault();
          setFocus(focusedRow, focusedCol - 1);
        }
        break;
      case 'Tab':
        e.preventDefault();
        if (e.shiftKey) {
          // Move backward
          if (focusedCol > 0) {
            setFocus(focusedRow, focusedCol - 1);
          } else if (focusedRow > 0) {
            setFocus(focusedRow - 1, colCount - 1);
          }
        } else {
          // Move forward
          if (focusedCol < colCount - 1) {
            setFocus(focusedRow, focusedCol + 1);
          } else if (focusedRow < rows.length - 1) {
            setFocus(focusedRow + 1, 0);
          }
        }
        break;
      case 'Enter': {
        // Enter opens the cell's edit surface: the anchored action
        // card for a transaction (.txn-open), or quick-create on an
        // empty cell (rebuild decision 3, docs/design/grid_audit.md).
        e.preventDefault();
        const cell = getFocusedCell();
        if (cell) {
          const clickable = cell.querySelector(
            '.txn-open, .txn-empty-cell');
          if (clickable) clickable.click();
        }
        break;
      }
      case 'Escape':
        e.preventDefault();
        dropCursor();
        break;
      case ' ': {
        // Space marks the focused cell paid via its one-click check
        // button -- the button only renders on projected cells, the
        // exact precondition of the projected -> done transition, so
        // Space on any other cell is a deliberate no-op.
        e.preventDefault();
        const spaceCell = getFocusedCell();
        if (spaceCell) {
          const payBtn = spaceCell.querySelector('.paybtn');
          if (payBtn) {
            // Re-run setFocus on the cursor cell before mutating: the
            // user may have scrolled the cursor out of view since
            // selecting it, and a mark-paid must never happen with
            // zero visible feedback.
            setFocus(focusedRow, focusedCol);
            payBtn.click();
          }
        }
        break;
      }
      case 'c':
      case 'C': {
        // C is Credit on the focused cell.  The route stamps
        // data-can-credit with the popover's own Credit predicate
        // (expense, projected, a row rather than a transfer leg, not an
        // envelope), so this cannot fire where the button would not
        // render; creditFromShortcut presses or opens the popover, as
        // the route stamped.
        //
        // Ctrl+C / Cmd+C is the OS copy shortcut: bail before any
        // preventDefault so the browser still copies and no
        // mark-credit POST fires (mirrors the ctrlKey/metaKey branch
        // on the Arrow cases above).
        if (e.ctrlKey || e.metaKey) break;
        const creditCell = getFocusedCell();
        const creditable = creditCell
          && creditCell.querySelector('.txn-open[data-can-credit]');
        if (creditable) {
          e.preventDefault();
          // Same reveal-before-mutate rule as Space above.
          setFocus(focusedRow, focusedCol);
          creditFromShortcut(creditable);
        }
        break;
      }
      case 'Home':
        e.preventDefault();
        setFocus(focusedRow, 0);
        break;
      case 'End':
        e.preventDefault();
        setFocus(focusedRow, colCount - 1);
        break;
    }
  });

  // Restore focus after HTMX swaps
  document.body.addEventListener('htmx:afterSwap', function(e) {
    // The whole table drawn again (items_read.js) can hold rows the page did
    // not, and the cursor is a row's number: kept, it could stand on another
    // bill, and Space would pay that one.
    if (e.target === getGridTable()) dropCursor();
    if (focusedRow >= 0 && focusedCol >= 0) {
      // Re-apply focus after a short delay to allow DOM to settle.
      // Highlight-only while the action card is open: swaps fire
      // INSIDE the open card (lazy entries load, entry CRUD), and a
      // reveal scroll here would trip grid_edit.js's wrapper-scroll
      // listener and close the card mid-interaction.  Mirrors the
      // activePopover guard on the keydown handler above.
      setTimeout(function() {
        // Let go since that swap.
        if (focusedRow < 0) return;
        var popoverOpen = typeof activePopover !== 'undefined'
          && Boolean(activePopover);
        placeCursor(focusedRow, focusedCol, popoverOpen);
      }, 50);
    }
  });

  // Allow clicking a cell to set focus
  document.addEventListener('click', function(e) {
    var table = getGridTable();
    if (!table) return;
    var td = e.target.closest('td.cell');
    if (td) {
      const tr = td.parentElement;
      const rows = getDataRows();
      const rowIdx = rows.indexOf(tr);
      if (rowIdx >= 0) {
        // Find column index (subtract 1 for sticky col)
        const colIdx = Array.from(tr.children).indexOf(td) - 1;
        if (colIdx >= 0) {
          focusedRow = rowIdx;
          focusedCol = colIdx;
          // `detail` counts a pointer's clicks: a key's or a script's has none.
          cursorByKey = e.detail === 0;
          clearFocus();
          highlight(td);
        }
      }
    }
  });
})();
