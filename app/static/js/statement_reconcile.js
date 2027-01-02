// The Reconcile page's script (step#7759, ruling#7756).  A press is an answer saved.  Its line
// goes to the top of Done as it is pressed, saying it is saving; presses are sent one after
// another, in the order made; each is answered with exactly the lines it pressed.  Once he
// pauses, the page is read again as a reload would draw it, and every line he is not in the
// middle of is drawn from that.
//
// Every press is a form that works without this file: the server then answers with the page.
// No money is worked out here, and none is guessed: the sentence on top is dimmed from a press
// until the page has been read again.  All this counts is lines.

(function () {
  "use strict";

  // How long after the last answer he is taken to have paused.
  const PAUSE_MS = 500;
  // A press this soon after the lines moved was meant for the one that stood there: the second
  // half of a double click, on the line that came up in its place.
  const MOVED_MS = 400;
  // How long a press or a read may go unanswered.
  const LONGEST_WAIT_MS = 60000;

  const WAITING = ".bank-list:not(.bank-list-done) > .bank-line";
  const IS_ONE_OF_SEVERAL = '[type="checkbox"], [type="radio"]';

  const page = document.querySelector(".bank-page");
  const sums = document.getElementById("bank-sums");
  const done = page.querySelector(".bank-list-done");

  // The presses not sent yet, each with where it goes, what its form held as it was pressed,
  // and its lines with the list each came from.
  const unsent = [];
  let isSending = false;
  let pause = 0;
  // What stops the read under way, or null.
  let reading = null;
  let movedAt = -Infinity;

  // --- The lines and their lists ---

  function waitingLines() {
    return Array.from(page.querySelectorAll(WAITING));
  }

  function listNamed(name) {
    return page.querySelector('.bank-list[data-list="' + name + '"]');
  }

  function words(id) {
    return document.getElementById(id).content.firstElementChild.cloneNode(true);
  }

  /** Put a waiting line where a page drawn afresh has it, by the order the server gave it. */
  function putIn(list, line) {
    const next = Array.from(list.children).find(function (one) {
      return one.dataset.order < line.dataset.order;
    });
    list.insertBefore(line, next || null);
  }

  /** Say of each list what is true of the lines in it now: whether it is there, and how many. */
  function tidy() {
    page.querySelectorAll(".bank-section").forEach(function (section) {
      const count = section.querySelectorAll(".bank-line").length;
      section.hidden = count === 0;
      const heading = section.querySelector("h2[data-many]");
      if (heading) heading.textContent = count > 1 ? heading.dataset.many : heading.dataset.one;
    });
    if (!sums) return;
    // How many an import matched by itself is drawn beside this, and no press changes that.
    const saved = done.querySelectorAll(".bank-line:not(.bank-saving)").length;
    const themselves = done.querySelectorAll("[data-matched-itself]").length;
    page.querySelector(".bank-saved").textContent = saved === themselves ? ""
      : saved + (themselves ? ", " : "");

    const shared = sharedTicks();
    const others = shared.filter(function (tick) { return tick.checked; }).length;
    const yes = page.querySelector(".bank-yes-all");
    yes.hidden = shared.length === 0;
    yes.querySelector(".bank-all").hidden = shared.length === 1;
    yes.querySelector(".bank-count").textContent = shared.length;
    yes.querySelector(".bank-the-others").textContent = ", the other "
      + (others === 1 ? "one" : others);
  }

  /** The ticks the one Yes sends, one for each line it covers. */
  function sharedTicks() {
    return Array.from(page.querySelectorAll(WAITING + ' .bank-tick[form="bank-yes"]'));
  }

  /** Where each waiting line stands, to tell whether any moved. */
  function places() {
    return waitingLines().map(function (line) { return line.id + "@" + line.offsetTop; }).join();
  }

  /** Make one change to the lines, with what must be right of them after it. */
  function rearrange(change) {
    const before = places();
    const at = document.activeElement;
    change();
    tidy();
    if (places() !== before) movedAt = performance.now();
    if (at.matches(".bank-line") && !at.isConnected) stand(document.getElementById(at.id));
  }

  // --- A press ---

  page.addEventListener("submit", function (event) {
    const form = event.target;
    if (!("press" in form.dataset)) return;
    event.preventDefault();
    press(form, new FormData(form, event.submitter));
  });

  function press(form, held) {
    const own = form.closest(".bank-line");
    const lines = own ? [own] : sharedTicks()
      .filter(function (tick) { return tick.checked; })
      .map(function (tick) { return tick.closest(".bank-line"); });
    const next = lineAfter(lines);
    stopReading();
    if (sums) sums.classList.add("bank-stale");
    unsent.push({
      address: form.action,
      held: new URLSearchParams(held),
      lines: lines.map(function (line) { return { line: line, list: line.parentElement }; }),
    });
    rearrange(function () { lines.toReversed().forEach(showSaving); });
    stand(next);
    sendInTurn();
  }

  /** The line a key goes on from once *lines* have left: the next one still waiting. */
  function lineAfter(lines) {
    const all = waitingLines();
    const at = all.indexOf(lines[0]);
    // The question under a line that is answered already moves nothing.
    if (at < 0) return lines[0];
    const rest = all.filter(function (line) { return !lines.includes(line); });
    return all.slice(at).find(function (line) { return rest.includes(line); }) || rest.at(-1);
  }

  function showSaving(line) {
    hold(line, true);
    line.querySelector(".bank-answer").append(words("bank-is-saving"));
    if (line.parentElement !== done) done.prepend(line);
  }

  /** Mark a line as saving, or as saving no longer.  The one Yes sends nothing of one that is. */
  function hold(line, isSaving) {
    line.classList.toggle("bank-saving", isSaving);
    line.querySelectorAll('[form="bank-yes"]').forEach(function (control) {
      control.disabled = isSaving;
    });
  }

  async function sendInTurn() {
    if (isSending) return;
    isSending = true;
    while (unsent.length) {
      const sent = unsent.shift();
      const answer = await ask(sent.address, new AbortController(), {
        method: "POST", headers: { "HX-Request": "true" }, body: sent.held,
      });
      rearrange(function () {
        sent.lines.forEach(function (one) { settle(one.line, one.list, answer); });
      });
    }
    isSending = false;
    pause = setTimeout(read, PAUSE_MS);
  }

  /** Ask the server, and return what it answered as a page, or null where no answer came. */
  function ask(address, stop, options) {
    const longest = setTimeout(function () { stop.abort(); }, LONGEST_WAIT_MS);
    return fetch(address, { ...options, signal: stop.signal })
      .then(function (answer) { return answer.text(); })
      .then(function (html) { return new DOMParser().parseFromString(html, "text/html"); })
      .catch(function () { return null; })
      .finally(function () { clearTimeout(longest); });
  }

  /** Draw a pressed line as it was answered: saved, or back in a list with the reason. */
  function settle(line, list, answer) {
    const now = answer && answer.getElementById(line.id);
    if (!now) {
      giveBack(line, list);
      return;
    }
    const home = listNamed(now.dataset.list) || list;
    if (home === done) {
      now.classList.add("bank-line-new");
      line.replaceWith(now);
    } else {
      // The old one first: of two open panels with one name a browser shuts the newcomer.
      line.remove();
      now.dataset.order = line.dataset.order;
      putIn(home, now);
    }
    htmx.process(now);
  }

  /** Put a line back whose press got no answer: the connection, the server or his sign-in. */
  function giveBack(line, list) {
    hold(line, false);
    line.querySelector(".bank-state").remove();
    sayWhyNot(line, "bank-no-answer");
    if (list === done) return;
    line.dataset.unsure = "";
    putIn(list, line);
  }

  function sayWhyNot(line, id) {
    line.querySelectorAll(":scope > .bank-refusal").forEach(function (old) { old.remove(); });
    line.querySelector(".bank-row").after(words(id));
  }

  // A press still unsent goes nowhere once he leaves, so the browser asks him first.
  window.addEventListener("beforeunload", function (event) {
    if (unsent.length) event.preventDefault();
  });

  // --- The page catches up ---

  function stopReading() {
    clearTimeout(pause);
    if (reading) reading.abort();
    reading = null;
  }

  async function read() {
    const stop = new AbortController();
    reading = stop;
    const fresh = await ask(page.dataset.again, stop);
    if (reading !== stop) return;
    reading = null;
    if (fresh && fresh.getElementById("bank-sums")) {
      rearrange(function () { catchUp(fresh); });
    } else if (!sums.querySelector(".bank-old")) {
      sums.append(words("bank-out-of-date"));
    }
  }

  function catchUp(fresh) {
    sums.classList.remove("bank-stale");
    sums.replaceChildren(...fresh.getElementById("bank-sums").childNodes);
    // A form is good for an hour from when it was drawn, and the lines he is in stay as drawn.
    const token = fresh.querySelector('[name="csrf_token"]').value;
    page.querySelectorAll('[name="csrf_token"]').forEach(function (held) { held.value = token; });

    page.querySelectorAll("[data-unsure]").forEach(function (line) {
      const now = fresh.getElementById(line.id);
      if (now && now.dataset.list === "done") {
        line.remove();
        done.prepend(now);
        htmx.process(now);
      } else {
        delete line.dataset.unsure;
        sayWhyNot(line, "bank-not-saved");
      }
    });
    waitingLines().forEach(function (line) { if (!isHis(line)) line.remove(); });
    fresh.querySelectorAll(WAITING).forEach(function (line) {
      if (document.getElementById(line.id)) return;
      putIn(listNamed(line.dataset.list), line);
      htmx.process(line);
    });
  }

  /**
   * Whether he is in the middle of a line, so that nothing draws over it: he has its choices
   * open, has typed or ticked something in it, or has a key in it, or it says why its last
   * press was not saved.
   */
  function isHis(line) {
    const tick = line.querySelector(".bank-tick");
    const isOpen = tick ? !tick.checked
      : line.querySelector("details[open], .bank-item-lists") !== null;
    const at = document.activeElement;
    return isOpen || "typed" in line.dataset || line.dataset.list === "gone"
      || line.querySelector(".bank-refusal") !== null || (at !== line && line.contains(at));
  }

  // A page the browser kept while he was elsewhere is of before.
  window.addEventListener("pageshow", function (event) {
    tidy();
    if (event.persisted && sums) read();
  });

  // --- What he opens, types in and presses ---

  page.addEventListener("click", function (event) {
    if (event.detail === 0 || !event.target.closest(".bank-section")) return;
    if (performance.now() - movedAt >= MOVED_MS) return;
    event.preventDefault();
    event.stopPropagation();
  }, true);

  page.addEventListener("click", function (event) {
    const summary = event.target.closest("summary");
    if (!summary) return;
    // The panel opens once every listener has heard the press.
    requestAnimationFrame(function () {
      if (summary.parentElement.open) show(summary.nextElementSibling, summary);
    });
  });

  page.addEventListener("change", function (event) {
    const box = event.target;
    const opens = box.matches(".bank-tick") ? ".bank-choices"
      : box.matches(".bank-held-is") ? ".bank-held-match"
        : box.matches(".bank-held-none") ? ".bank-adds" : null;
    if (!opens) return;
    tidy();
    // A tick opens its line's choices as it is taken off.
    if (box.checked && box.matches(".bank-tick")) return;
    show(box.closest(".bank-line").querySelector(opens), box.nextElementSibling);
  });

  page.addEventListener("input", function (event) {
    const box = event.target;
    if (!box.matches(".bank-tick")) box.closest(".bank-line").dataset.typed = "";
    // A list asked for before this letter would draw the search again without it (step#7148).
    // What was typed asks for its own once the typing pauses.
    if (box.matches('[type="search"]')) htmx.trigger(box.form, "htmx:abort");
  });

  // A list of his items is fetched when it is first looked at, and is longer than what stood in
  // its place.  One that no press opened, or whose press he has scrolled away from, stays put.
  document.body.addEventListener("htmx:afterSettle", function (event) {
    if (!event.detail.requestConfig.elt.matches(".bank-items-waiting")) return;
    const opener = event.target.closest(".bank-line")
      .querySelector("details[open] > summary, .bank-held-is:checked + .bank-choice");
    if (!opener) return;
    const at = opener.getBoundingClientRect();
    if (at.bottom > 0 && at.top < window.innerHeight) show(event.target, opener);
  });

  /** Bring what a press opened into view, and what was pressed where there is no room for both. */
  function show(part, pressed) {
    bring(part);
    bring(pressed);
  }

  // At once: the pages' smooth scrolling would have the second begin where the first did.
  function bring(part) {
    part.scrollIntoView({ block: "nearest", behavior: "instant" });
  }

  // --- The keys ---

  /**
   * Put the key on a line.  A letter that moves it says so with *byLetter*, since Firefox marks
   * where the key is only once Tab has been used.
   */
  function stand(line, byLetter) {
    if (!line) return;
    line.tabIndex = -1;
    line.focus({ preventScroll: true, focusVisible: byLetter });
  }

  /** Open a line's choices, or shut them again, and put the key on the first of them. */
  function open(line) {
    const tick = line.querySelector(".bank-tick");
    if (tick) tick.click();
    if (tick && tick.checked) return;
    const choices = line.querySelector(".bank-choices") || line;
    const first = Array.from(choices.querySelectorAll("button, summary, input, select"))
      .find(function (one) { return one.checkVisibility(); });
    if (first) first.focus({ focusVisible: true });
  }

  // Enter on a tick would press the first button of its form, and a No is a tick of the form
  // that says Yes to them all: it does what a click there does.  In a search it does nothing,
  // since the search is made as he types.
  page.addEventListener("keydown", function (event) {
    if (event.key !== "Enter") return;
    const isTick = event.target.matches(IS_ONE_OF_SEVERAL);
    if (!isTick && !event.target.matches('[type="search"]')) return;
    event.preventDefault();
    if (isTick && !event.repeat) event.target.click();
  });

  document.addEventListener("keydown", function (event) {
    const at = event.target;
    if (event.metaKey || event.ctrlKey || event.altKey) return;
    if (at !== document.body && !page.contains(at)) return;
    if (at.matches("input, select, textarea") && !at.matches(IS_ONE_OF_SEVERAL)) return;
    const lines = Array.from(page.querySelectorAll(".bank-line"));
    const on = lines.indexOf(at.closest(".bank-line"));
    if (event.key === "j" || event.key === "k") {
      const to = event.key === "j" ? Math.min(on + 1, lines.length - 1) : Math.max(on - 1, 0);
      stand(lines[to], true);
      if (lines[to]) bring(lines[to]);
    } else if (event.key === "o" && on >= 0) {
      open(lines[on]);
    } else {
      return;
    }
    event.preventDefault();
  });

  page.querySelector(".bank-keys").hidden = false;
})();
