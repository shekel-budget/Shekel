// The Reconcile page's conveniences: an edit that states its card's act, the
// sentence that says it, the per-class sweeps, the new-envelope reveal, the
// dismissable legend, the count on Apply and the keyboard moves.
//
// Plan step bank_import:X-gj-1b, rulings bank_import:R-FZ(c), R-HD and R-HR;
// step#1928, ruling#7666.
//
// **EVERY BEHAVIOUR HERE IS A CONVENIENCE OVER A CONTROL THAT WORKS WITHOUT
// IT**, and that is structural rather than a courtesy.  With scripting off:
// each card's panel still opens (it is a <details>), its four verb tabs still
// switch (they are a radio group, styled by CSS), the OK and the panel's
// buttons still state what Apply does with the card (they are labels for
// another radio group), the destination select and the income arm are still
// submitted, and Apply is still a submit button.  What is lost is that an edit
// states its act by itself, the sentence following it, the bulk click, the
// hidden new-envelope fields, the legend toggle, the running count and the
// keyboard -- and the MATCH tab's live difference, whose absence leaves the
// accept door refusing an unbalanced group and naming both sums.  Its rows are
// reached by the card's scriptless link, which opens `?open=<line_id>` (ruling
// R-KA).
//
// **NO MONEY IS COMPUTED HERE**, which is the project's coding rule.  The
// difference a group comes to is rendered by the server
// (`accounts/_statement_reconcile_match.html`, driven by plain htmx
// attributes), so the figure on screen and the figure the accept door checks
// are one derivation rather than two in two languages with two rounding
// modes.
//
// Delegated from the document rather than bound per element, because Apply
// swaps the whole body through htmx: handlers bound at load would be attached
// to nodes that no longer exist after the first press.

(function () {
  "use strict";

  const LEGEND_KEY = "shekel.reconcile.legend";

  // Everything that only works when THIS FILE RUNS carries `data-rec-scripted`
  // and is rendered `hidden` by the server, so an affordance that could not
  // succeed is never printed -- the same rule this package applies to a verb
  // whose door does not exist.  **One MARKER rather than a list of selectors**:
  // a list here is a second place the set is written down, and a control added
  // to the markup but not to the list ships visible and dead.  The set IS the
  // markup.  Today its members are the footer's keyboard hints and the panel's
  // Close (a disclosure element is closed by its own summary with nothing
  // running, so the control that works without this file is the summary).
  const SCRIPTED_ONLY = "[data-rec-scripted]";

  // ── What Apply does with a card ────────────────────────────────────────
  //
  // ONE control says it: the card's radio group, whose blank member is no act
  // (ruling#7666).  Everything on the card that shows the act is CSS over that
  // group, so nothing here keeps a second copy of it.
  const ACT = "[data-rec-act]";
  const NO_ACT = "";

  function actOf(card) {
    const checked = card.querySelector(ACT + ":checked");
    return checked ? checked.value : NO_ACT;
  }

  // A card with no such member is one that verb has no door for: its pane holds
  // no control, so nothing asks for it.
  function tell(card, verb) {
    const member = card.querySelector(ACT + '[value="' + verb + '"]');
    if (member) {
      member.checked = true;
    }
  }

  // Whether a pane holds nothing to act on: an ADD with nowhere picked, a
  // TRANSFER with no account, a MATCH with no row ticked.  An ADD that takes no
  // pick always has its act.
  function isBlank(pane) {
    if (pane.dataset.verb === "match") {
      return !pane.querySelector("input[type=checkbox][data-reprices]:checked");
    }
    const pick = pane.querySelector("[data-rec-pick]");
    return pick !== null && pick.value === "";
  }

  // **AN EDIT IS THE ACT** (ruling#1932: "It should default to add if a user
  // clicks in the row to edit it").  Putting a pane back to nothing takes the
  // act back, but only where it is that pane's: emptying MATCH leaves an ADD
  // the owner has already stated.  A TAB is not an edit, so looking at one
  // changes nothing.
  function edited(card, pane) {
    card.dataset.recEdited = "";
    if (!isBlank(pane)) {
      tell(card, pane.dataset.verb);
    } else if (actOf(card) === pane.dataset.verb) {
      tell(card, NO_ACT);
    }
    decided(card);
  }

  // The owner has said what becomes of this card, by an edit, a press or a key,
  // putting it in or taking it out.  "OK all" leaves it alone from then on.
  function decided(card) {
    card.dataset.recDecided = "";
    say(card);
    count(card.closest("[data-rec-form]"));
  }

  // ── The card's sentence ────────────────────────────────────────────────
  //
  // **IT SAYS WHAT THE CARD'S ONE CONTROL STANDS FOR** (ruling#7666): the act
  // Apply will do, or, where there is none, what the card's OK would do.  Drawn,
  // that is what the card suggests, and it stays that until the owner edits the
  // card or states another act.  Every word is the server's: the page carries
  // the sentence of each pick it offers, and a pane no pick names carries its
  // own.  A MATCH's own names its rows, so an edit that re-prices them drops it
  // and the card says "the rows you ticked" until the answer brings the next.
  function say(card) {
    const ok = card.querySelector("[data-rec-one-click]");
    const suggested = ok ? ok.control.value : NO_ACT;
    const verb = actOf(card) || suggested;
    const changed = verb !== NO_ACT
      && (verb !== suggested || "recEdited" in card.dataset);
    card.querySelector("[data-rec-suggests]").hidden = changed;
    card
      .querySelector("[data-rec-told]")
      .replaceChildren(...(changed ? sentenceOf(card, verb) : []));
  }

  function sentenceOf(card, verb) {
    const pane = card.querySelector('.rec-pane[data-verb="' + verb + '"]');
    const own = pane.querySelector("[data-rec-says]");
    if (own) {
      return own.content.cloneNode(true).childNodes;
    }
    const pick = pane.querySelector("[data-rec-pick]");
    const key = pick
      ? pick.dataset.recPick + ":" + pick.value + lacking(pane, pick)
      : verb + ":" + (verb === "match" && !isBlank(pane) ? "ticked" : "");
    const said = document
      .querySelector("[data-rec-picks-said]")
      .content.querySelector('[data-rec-pick-said="' + key + '"]')
      .cloneNode(true);
    const typed = said.querySelector(".rec-ink-typed");
    if (typed) {
      typed.textContent = pane.querySelector('[data-rec-part="name"]').value.trim();
    }
    return said.childNodes;
  }

  // Which part of a new envelope is still blank, as its sentence is named: the
  // name or the category, and the name first.
  function lacking(pane, pick) {
    if (pick.value !== "new") {
      return "";
    }
    const parts = Array.from(pane.querySelectorAll("[data-rec-part]"));
    const blank = parts.find(function (part) {
      return part.value.trim() === "";
    });
    return blank ? "-no-" + blank.dataset.recPart : "";
  }

  // ── The per-class sweep ────────────────────────────────────────────────
  //
  // PER CLASS and never one "tick all" (R-FZ(c)): filing into a budget line
  // still open is absorbed by what it reserved, raising what a CLOSED one
  // recorded changes a figure the owner had finished with, and an undo can
  // leave a minted envelope standing and never puts a purchase's own date
  // back.
  //
  // **THE REACH IS THE SERVER'S PREDICATE, not a shape read off the markup**
  // (R-HD).  A card carries `data-sweep-class` only when
  // `LineCard.sweep_class` answered -- a working verb, no withheld sentence
  // and no money at risk -- and the caption's count is derived over exactly
  // that predicate.  So the click cannot reach a card the same screen has
  // just questioned.
  //
  // **It sets what each card SUGGESTS, so it leaves a card its owner has
  // decided** (step#1928): one they edited holds another pick than the one the
  // caption describes, and one they pressed or left out has its answer.  Any
  // other card has an act only where a sweep gave it one, so unticking clears
  // those same cards and takes back nothing the owner did.
  function sweep(form, group, wanted) {
    form
      .querySelectorAll('[data-rec-card][data-sweep-class="' + group + '"]')
      .forEach(function (card) {
        if ("recDecided" in card.dataset) {
          return;
        }
        if (wanted) {
          card.querySelector("[data-rec-one-click]").control.checked = true;
        } else {
          tell(card, NO_ACT);
        }
      });
    count(form);
  }

  // ── The new-envelope reveal ────────────────────────────────────────────
  //
  // The name and category inputs are PARAMETERS OF ONE OPTION of the
  // destination select, not a destination of their own -- reading them as one
  // is the defect that made the existing-envelope arm unreachable from a
  // browser at plan step bank_import:X-f6a-3b.  Hiding them until that option
  // is chosen says so on screen; the service still refuses a new envelope
  // stated by halves, so the rule does not live here.
  function revealNewEnvelope(select) {
    const arm = select.closest("[data-rec-add]");
    if (!arm) {
      return;
    }
    const wanted = select.value === "new";
    arm.querySelectorAll("[data-new-envelope-field]").forEach(function (field) {
      field.hidden = !wanted;
    });
  }

  // ── The Apply button's count ───────────────────────────────────────────
  //
  // It counts the cards that state an act, which is exactly what the door will
  // read: the button may not promise a number the submission does not carry.
  // The words it replaces are the server's, and come back where none does.
  function count(form) {
    const slot = form.querySelector("[data-rec-count]");
    if (!slot) {
      return;
    }
    const told = form.querySelectorAll(
      ACT + ':checked:not([value=""])',
    ).length;
    slot.textContent = told
      ? String(told) + (told === 1 ? " card" : " cards")
      : slot.dataset.none;
  }

  // ── The legend ─────────────────────────────────────────────────────────
  //
  // Remembered per browser, which is what the locked direction asks for.  A
  // browser that refuses storage (a private window, blocked site data) throws
  // on access, so both halves are guarded and the legend simply starts shown.
  function legendDismissed() {
    try {
      return window.localStorage.getItem(LEGEND_KEY) === "1";
    } catch (err) {
      return false;
    }
  }

  function rememberLegend(dismissed) {
    try {
      window.localStorage.setItem(LEGEND_KEY, dismissed ? "1" : "0");
    } catch (err) {
      // Nothing to do: the legend still works for this page view.
    }
  }

  function showLegend(shown) {
    document.querySelectorAll("[data-rec-legend]").forEach(function (legend) {
      legend.hidden = !shown;
    });
  }

  // ── The keyboard ───────────────────────────────────────────────────────
  //
  // The footer's hints are rendered `hidden` by the server and revealed here,
  // so a hint for a key nothing binds is never printed -- which is the same
  // rule this package applies to a control whose door does not exist.
  function cards() {
    return Array.prototype.slice.call(
      document.querySelectorAll("[data-rec-card]"),
    );
  }

  function currentIndex(all) {
    for (let i = 0; i < all.length; i += 1) {
      if (all[i].classList.contains("rec-current")) {
        return i;
      }
    }
    return -1;
  }

  function mark(all, card) {
    all.forEach(function (one) {
      one.classList.toggle("rec-current", one === card);
    });
  }

  function moveTo(all, index) {
    const card = all[Math.max(0, Math.min(index, all.length - 1))];
    mark(all, card);
    card.scrollIntoView({ block: "nearest" });
  }

  // Whether a key belongs to what it was pressed in.  Enter presses a button and
  // follows a link.  A box, a list or an answer keeps every key, and the radios
  // of a card's act and of its tabs, which take the arrows alone, keep none.
  function isItsOwn(key, target) {
    if (key === "Enter" && target?.closest?.("button, a")) {
      return true;
    }
    return Boolean(target?.matches?.("input, select, textarea"))
      && !target.matches(ACT + ", .rec-verb");
  }

  // Enter presses the control the card is SHOWING (ruling#7666): an open
  // panel's own button, which never takes the card out, or on a shut card its
  // OK, or the pressed control that stands there once it has an act.  A shut
  // card with neither is opened instead, because what it still needs is in
  // there.
  function press(card) {
    const act = actOf(card);
    if (card.open) {
      tell(card, card.querySelector(".rec-verb:checked").value);
    } else if (act !== NO_ACT) {
      tell(card, NO_ACT);
    } else {
      const ok = card.querySelector("[data-rec-one-click]");
      if (!ok) {
        card.open = true;
        return;
      }
      ok.control.checked = true;
    }
    decided(card);
  }

  document.addEventListener("change", function (event) {
    const target = event.target;
    if (!target || !target.matches) {
      return;
    }
    if (target.matches("[data-rec-sweep]")) {
      const form = target.closest("[data-rec-form]");
      if (form) {
        sweep(form, target.getAttribute("data-rec-sweep"), target.checked);
      }
      return;
    }
    if (target.matches("select[data-destination]")) {
      revealNewEnvelope(target);
    }
  });

  // `input` and not `change`: every control raises it as it is edited, where a
  // text box holds its `change` until it is left, and its card would go on
  // showing the act it had while a name is typed.
  //
  // THE SEARCH IS NOT AN EDIT: it asks which rows to list and changes none of
  // what Apply would send.  A change to it stops the read in flight for that
  // card, whose answer was asked before it and would draw the box again without
  // it (step#7148).  The pane asks again when the typing pauses, with every
  // letter and every tick: its `hx-trigger` listens for this same event on this
  // same box, so no read is stopped that is not asked for again.  The pane's
  // `hx-sync` holds its reads on the card, so the card is what is told to stop.
  document.addEventListener("input", function (event) {
    const target = event.target;
    const pane = target.closest?.(".rec-pane");
    if (!pane) {
      return;
    }
    const card = pane.closest("[data-rec-card]");
    if (target.matches('input[type="search"]')) {
      htmx.trigger(card, "htmx:abort");
      return;
    }
    if (target.matches("[data-reprices]")) {
      pane.querySelector("[data-rec-says]")?.remove();
    }
    edited(card, pane);
  });

  document.addEventListener("click", function (event) {
    const target = event.target;
    if (!target || !target.closest) {
      return;
    }
    // A PRESS OF A CARD'S RADIO, by its label or by an arrow key: the browser
    // sends the radio this event for both, and for a press of the one already
    // on, which raises no `change` and is still its owner's answer.
    //
    // **ONE PRESSED WITH THE MOUSE GIVES UP THE FOCUS** its label gave it: the
    // next arrow key would pick another act, or flip an answer, where its owner
    // meant to scroll.  `detail` counts a mouse's clicks and is 0 for a key's,
    // so a radio reached with Tab keeps its arrows.
    if (target.matches('[data-rec-card] input[type="radio"]')) {
      if (event.detail > 0) {
        target.blur();
      }
      if (target.matches(ACT)) {
        decided(target.closest("[data-rec-card]"));
      }
      return;
    }
    if (target.closest("[data-rec-legend-toggle]")) {
      const legend = document.querySelector("[data-rec-legend]");
      const shown = legend ? legend.hidden : false;
      showLegend(shown);
      rememberLegend(!shown);
      return;
    }
    if (target.closest("[data-rec-legend-close]")) {
      showLegend(false);
      rememberLegend(true);
      return;
    }
    // Closing the PANEL is closing the card: the panel is the disclosure's
    // content, so there is nothing else to collapse.
    //
    // **FOCUS MOVES TO THE SUMMARY, and that is not a courtesy.**  The Close
    // button is `document.activeElement` when a keyboard reaches it, and it
    // lives INSIDE the element being collapsed -- so once the card closes the
    // browser drops focus to <body> and the next Tab restarts from the top of
    // a page this arc measures at 248 cards and 537 KB.  The summary is where
    // the reader was and is the control that reopens the card.
    if (target.closest("[data-rec-close]")) {
      const card = target.closest("[data-rec-card]");
      if (card) {
        const summary = card.querySelector("summary");
        card.open = false;
        if (summary) {
          summary.focus();
        }
      }
    }
  });

  // THE MARK FOLLOWS ITS OWNER into the card they work in next, by mouse or by
  // Tab, so the card a key acts on is the one in front of them.  Nothing is
  // marked until a key has asked for it.
  document.addEventListener("focusin", function (event) {
    const card = event.target.closest?.("[data-rec-card]");
    const all = cards();
    if (card && currentIndex(all) >= 0) {
      mark(all, card);
    }
  });

  document.addEventListener("keydown", function (event) {
    if (
      isItsOwn(event.key, event.target)
      || event.metaKey || event.ctrlKey || event.altKey
    ) {
      return;
    }
    const all = cards();
    if (!all.length) {
      return;
    }
    const at = currentIndex(all);
    if (event.key === "j") {
      moveTo(all, at + 1);
      event.preventDefault();
    } else if (event.key === "k") {
      moveTo(all, at < 0 ? 0 : at - 1);
      event.preventDefault();
    } else if (event.key === "o" && at >= 0) {
      all[at].open = !all[at].open;
      event.preventDefault();
    } else if (event.key === "Enter" && at >= 0) {
      press(all[at]);
      event.preventDefault();
    }
  });

  function sync() {
    document
      .querySelectorAll("select[data-destination]")
      .forEach(revealNewEnvelope);
    // A MATCH's rows arrive with the sentence they make, so the cards say theirs
    // again.
    cards().forEach(say);
    document.querySelectorAll("[data-rec-form]").forEach(count);
    document.querySelectorAll(SCRIPTED_ONLY).forEach(function (control) {
      control.hidden = false;
    });
    showLegend(!legendDismissed());
  }

  document.addEventListener("DOMContentLoaded", sync);
  document.body.addEventListener("htmx:afterSwap", sync);
})();
