/**
 * The dates a recurrence form shows, and the dots in them.
 *
 * recurrence_form.js reads the form and says what to ask for; this owns the place the
 * answer goes, #recurrence-preview, and which dot its owner pressed.  Two answers land
 * there: the next dates of a form being filled in (data-preview-url), and an edit form's
 * list of what is due next once it is saved (data-coming-dates-url, _coming_dates.html),
 * whose dots are the form's own control.
 *
 * Split out of recurrence_form.js at step#5216's task#6414.
 */
// biome-ignore lint/correctness/noUnusedVariables: recurrence_form.js calls it; biome parses each file as a module and cannot see the cross-<script> usage.
function recurrenceDates(preview) {
  var DOTS = 'input[name="next_due_taken_by"]';

  // The dot its owner pressed and the line it was on, or null while the app's own choice
  // is marked.  Remembered because a half-filled form lists nothing for a moment.  It is
  // sent with each question and so kept; the app's own choice is worked out again each time.
  var pressed = null;

  // The fetch in flight.  A rapid field change aborts it; otherwise the LAST response to
  // ARRIVE wins and a slow earlier one can clobber the answer with stale dates.
  var inFlight = null;

  // Whatever is in flight answers the form as it was, so it never lands on what follows.
  function stop() {
    if (inFlight) inFlight.abort();
  }

  // Show one muted line, and nothing else.
  function say(words) {
    var line = document.createElement('small');
    line.className = 'text-muted';
    line.textContent = words;
    preview.replaceChildren(line);
  }

  // Say the dates did not load.  **A pick outlives them** (step#5216's Decision for its
  // task#6414): the pressed dot itself stays, still what the save posts, beside the day its
  // bill is due now.  Nothing typed on the page changes that day, so the line is never stale;
  // the rest of the line is what the save would do, which is what did not load.
  function sayItDidNotLoad(wasFocused) {
    if (pressed === null) {
      say('Could not load preview');
      return;
    }
    say(preview.getAttribute('data-pick-kept-text'));
    pressed.line.querySelectorAll(
      '.coming-dates__after, .coming-dates__arrow, .coming-dates__moves, .coming-dates__paycheck'
    ).forEach(function(part) { part.remove(); });
    pressed.dot.checked = true;
    preview.append(pressed.line);
    if (wasFocused) pressed.dot.focus();
  }

  // Fetch one answer into place, then call ``shown`` with whether the keyboard was in what
  // it replaced.
  function show(url, params, shown) {
    stop();
    inFlight = new AbortController();
    // Reject a non-2xx and a redirect: fetch follows one, so a session that
    // expired answers 200 with the sign-in page, which is never injected as if
    // it were the dates.
    fetch(url + '?' + params.toString(), { signal: inFlight.signal })
      .then(function(r) {
        if (!r.ok || r.redirected) throw new Error('recurrence preview fetch failed: ' + r.status);
        return r.text();
      })
      .then(function(html) {
        var wasFocused = preview.contains(document.activeElement);
        preview.innerHTML = html;
        if (shown) shown(wasFocused);
      })
      .catch(function(err) {
        // A newer field change aborted this one -- intentional, not an error.
        if (err.name === 'AbortError') return;
        sayItDidNotLoad(preview.contains(document.activeElement));
      });
  }

  // Ask for an edit form's list, with what its rows would post.
  function list(url, params) {
    // A dot nobody pressed belongs to the answer being replaced, so it is neither
    // sent nor posted by a save pressed before the new answer lands.
    preview.querySelectorAll(DOTS).forEach(function(dot) { dot.disabled = pressed === null; });
    params.delete('next_due_taken_by');
    if (pressed !== null) params.set('next_due_taken_by', pressed.dot.value);

    show(url, params, function(wasFocused) {
      var marked = preview.querySelector(DOTS + ':checked');
      if (!marked) return;
      // The one pressed could no longer take the date, so the app's choice is marked.
      if (pressed !== null && marked.value !== pressed.dot.value) pressed = null;
      // The answer replaced the dot that had the keyboard, so its successor takes it.
      if (wasFocused) marked.focus();
    });
  }

  // Call ``asked`` whenever a dot is pressed.  Heard on the place the list is fetched into,
  // which outlives each answer.
  function whenPressed(asked) {
    preview.addEventListener('change', function(event) {
      pressed = { dot: event.target, line: event.target.closest('.coming-dates__row') };
      asked();
    });
  }

  return {
    stop: stop,
    say: say,
    show: show,
    list: list,
    whenPressed: whenPressed,
    // A dot is pressed for the date it was pressed on, so a new date forgets it.
    forgetThePick: function() { pressed = null; }
  };
}
