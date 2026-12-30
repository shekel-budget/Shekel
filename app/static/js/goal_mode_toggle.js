/**
 * Goal mode toggle -- show/hide fields based on goal type selection.
 *
 * The fixed-mode ID is read from a data attribute on the select element
 * (set server-side from the Jinja global) so this file never hardcodes
 * database IDs.
 *
 * A goal on a DEBT (plan step credit_card:CC-5-5d) is a milestone to get
 * UNDER: when the chosen account's option carries data-is-debt="true", the
 * target is relabelled, may be $0 (ruling R-CC72), the goal is Fixed only
 * (the mode select is pinned and hidden) and carries no manual per-period
 * contribution (ruling R-CC90; the input is disabled so a hidden value is not
 * submitted).  The server's goal door refuses all of it regardless -- this
 * only keeps the form from offering what a save would refuse.
 *
 * What a goal has of its account's money (step#7072) is drawn by the server, one
 * block an account (savings/_goal_money_fields.html), and the chosen account's is
 * shown.  A new goal is asked what it starts with only where the chosen block says
 * another goal there has the rest.  An edit's box for the rest is about the account
 * the goal is on, so with another chosen it is turned off and posts nothing.
 */
(function() {
  var modeSelect = document.getElementById('goal_mode_id');
  if (!modeSelect) return;

  var fixedModeId = modeSelect.getAttribute('data-fixed-mode-id');
  var fixedFields = document.getElementById('fixed-fields');
  var incomeFields = document.getElementById('income-fields');
  var accountSelect = document.getElementById('account_id');
  var modeGroup = document.getElementById('goal-mode-group');
  var contributionGroup = document.getElementById('contribution-group');
  var contributionInput = document.getElementById('contribution_per_period');
  var targetLabel = document.getElementById('target-amount-label');
  var targetInput = document.getElementById('target_amount');
  var debtHelp = document.getElementById('debt-target-help');
  var moneyBlocks = document.querySelectorAll('[data-goal-money-of]');
  var startGroup = document.getElementById('goal-starts-with');
  var startInput = document.getElementById('starts_with');
  var restFields = document.getElementById('goal-takes-the-rest');

  function toggleMode() {
    // Toggle Bootstrap's `.d-none` (display:none !important) rather than
    // inline style.display: the template hides #income-fields with `d-none`,
    // and an inline style cannot override an !important rule, so the
    // income-relative fields were previously unreachable through the UI.
    var isFixed = modeSelect.value === fixedModeId;
    fixedFields.classList.toggle('d-none', !isFixed);
    incomeFields.classList.toggle('d-none', isFixed);
  }

  function selectedIsDebt() {
    var option = accountSelect.options[accountSelect.selectedIndex];
    return option !== undefined && option.getAttribute('data-is-debt') === 'true';
  }

  function showItsMoney() {
    var chosen = null;
    moneyBlocks.forEach(function(block) {
      var isChosen = block.dataset.goalMoneyOf === accountSelect.value;
      block.classList.toggle('d-none', !isChosen);
      if (isChosen) chosen = block;
    });
    var asksStart = chosen !== null && 'asksStart' in chosen.dataset;
    if (startGroup) {
      startGroup.classList.toggle('d-none', !asksStart);
      startInput.disabled = !asksStart;
    }
    if (restFields) {
      restFields.disabled = restFields.dataset.accountId !== accountSelect.value;
      restFields.classList.toggle('d-none', restFields.disabled);
    }
  }

  function toggleAccountKind() {
    var isDebt = selectedIsDebt();
    if (isDebt) {
      modeSelect.value = fixedModeId;
    }
    modeGroup.classList.toggle('d-none', isDebt);
    contributionGroup.classList.toggle('d-none', isDebt);
    contributionInput.disabled = isDebt;
    debtHelp.classList.toggle('d-none', !isDebt);
    targetLabel.textContent = targetLabel.getAttribute(
      isDebt ? 'data-debt-label' : 'data-savings-label'
    );
    targetInput.setAttribute('min', isDebt ? '0' : '0.01');
    showItsMoney();
    toggleMode();
  }

  modeSelect.addEventListener('change', toggleMode);
  accountSelect.addEventListener('change', toggleAccountKind);

  // Set the page from its controls, an edit's stored ones among them.  Not as the
  // script runs: the browser's Back puts the account and the mode back later.
  window.addEventListener('pageshow', toggleAccountKind);
})();
