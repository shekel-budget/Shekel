/**
 * Shekel Budget App -- Analytics' How close tab
 *
 * Draws the tab's two charts and carries its slider (step#7101).
 *
 * The LINE is what each forecast written down showed for one paycheck, over
 * a level line of what it came to.  The slider under it has one stop for
 * each of its points.  While its handle moves, the point under it is marked
 * and what that forecast showed is said beside it; htmx loads the tab for it
 * once the handle rests (the ``hx-*`` attributes on the slider).  Pressing a
 * point puts the slider there.
 *
 * The BARS are how far off each finished paycheck came: solid for what is
 * left with timing set aside, outlined for the timing.  Pressing one loads
 * the tab for that paycheck.
 *
 * Both series arrive as JSON in each canvas's ``data-chart``
 * (``routes/_how_close_view.py``), with every word and amount said already
 * worked out:
 *   line: {days: [str], shown: [float], came_to: float, came_to_said: str,
 *          said: [str]}
 *   bars: {days: [str], apart: [float], timing: [float], off: [str],
 *          is_close: [bool], titles: [str], said: [[str]],
 *          period_ids: [int], chosen: int}
 * Their floats place a mark on a canvas and nothing else: this script works
 * no amount out.
 *
 * Runs again after each ``htmx:afterSwap`` that brings the tab in, and
 * ShekelChart redraws both on a theme change by calling each config factory
 * again, so neither factory keeps anything between calls.
 */

(function () {
  "use strict";

  var LINE_ID = "how-close-line";
  var BESIDE_ID = "how-close-beside";
  var SLIDER_ID = "how-close-when";
  var SAID_ID = "how-close-said";

  var MONO = "'JetBrains Mono', monospace";
  var NARROW = "(max-width: 767.98px)";
  var TICK = "\u2713";

  // The width a bar's own words take, in px: a day or an amount like
  // "+$10,000" at the size a phone or a computer writes it.
  var WORDS_WIDE = 62;
  var WORDS_WIDE_NARROW = 50;

  /**
   * Parse a canvas's ``data-chart`` JSON.
   * @param {string} canvasId - The canvas's id.
   * @returns {object} The series.
   */
  function seriesOf(canvasId) {
    return JSON.parse(document.getElementById(canvasId).dataset.chart);
  }

  /**
   * Read one colour token as the theme has it now.
   * @param {string} name - The custom property's name.
   * @returns {string} Its value.
   */
  function token(name) {
    return getComputedStyle(document.documentElement)
      .getPropertyValue(name).trim();
  }

  /**
   * How far the line's first or last point is in from its canvas's edge, in
   * px: the stylesheet's own number, which puts the slider under the line
   * (how_close.css).
   * @param {string} side - "left" or "right".
   * @returns {number} The px.
   */
  function lineInset(side) {
    return parseFloat(getComputedStyle(document.getElementById(LINE_ID))
      .getPropertyValue("--hc-line-" + side));
  }

  /**
   * Set a canvas's cursor to a hand over something that can be pressed.
   * @param {object} event - The Chart.js event.
   * @param {boolean} canPress - Whether a press would do something.
   */
  function showCanPress(event, canPress) {
    event.native.target.style.cursor = canPress ? "pointer" : "default";
  }

  // ── The line and its slider ──────────────────────────────────────

  /**
   * Which point of the line the slider is on, counted from its left end.
   * @returns {number} The point's index.
   */
  function pointChosen() {
    var slider = document.getElementById(SLIDER_ID);
    return Number(slider.value) - Number(slider.min);
  }

  /**
   * Mark the point the slider is on, and say what it showed.
   */
  function sayPoint() {
    var slider = document.getElementById(SLIDER_ID);
    var said = seriesOf(LINE_ID).said[pointChosen()];
    document.getElementById(SAID_ID).textContent = said;
    slider.setAttribute("aria-valuetext", said);
    Chart.getChart(LINE_ID).update("none");
  }

  /**
   * Put the slider on a point, as moving its handle there would.
   * @param {number} index - The point's index.
   */
  function choosePoint(index) {
    var slider = document.getElementById(SLIDER_ID);
    if (index === pointChosen()) return;
    slider.value = Number(slider.min) + index;
    slider.dispatchEvent(new Event("input", { bubbles: true }));
    slider.dispatchEvent(new Event("change", { bubbles: true }));
  }

  /**
   * Build the plugin that says what the level line is, over it: the axis's
   * grace and the chart's own top padding leave the words their room there.
   * They are written over the grid, whose lines they blank, and under the
   * two series, of which they hide nothing.
   * @param {object} data - The line's series.
   * @param {string} ink - The words' colour.
   * @param {string} ground - The colour behind them.
   * @returns {object} A Chart.js plugin.
   */
  function cameToLabel(data, ink, ground) {
    return {
      id: "howCloseCameTo",
      beforeDatasetsDraw: function (chart) {
        var ctx = chart.ctx;
        var x = chart.chartArea.left + 6;
        var y = chart.scales.y.getPixelForValue(data.came_to) - 3;
        ctx.save();
        ctx.font = "11px 'Inter', system-ui, sans-serif";
        ctx.fillStyle = ground;
        ctx.fillRect(x - 3, y - 13, ctx.measureText(data.came_to_said).width + 6, 13);
        ctx.fillStyle = ink;
        ctx.textAlign = "left";
        ctx.textBaseline = "bottom";
        ctx.fillText(data.came_to_said, x, y);
        ctx.restore();
      }
    };
  }

  /**
   * Build the line's Chart.js config.
   * @returns {object} A Chart.js config.
   */
  function lineConfig() {
    var data = seriesOf(LINE_ID);
    var accent = token("--shekel-accent");
    var muted = token("--shekel-text-muted");
    var surface = token("--shekel-surface");

    /**
     * Pick between what a point is drawn with where the slider is on it and
     * where it is not.
     * @param {*} chosen - What it is on the slider's point.
     * @param {*} other - What it is on any other.
     * @returns {function} A Chart.js scriptable option.
     */
    function onChosen(chosen, other) {
      return function (ctx) {
        return ctx.dataIndex === pointChosen() ? chosen : other;
      };
    }

    return {
      type: "line",
      data: {
        labels: data.days,
        datasets: [{
          data: data.shown,
          borderColor: accent,
          borderWidth: 2,
          pointBackgroundColor: onChosen(accent, surface),
          pointBorderColor: accent,
          pointBorderWidth: 2,
          pointRadius: onChosen(7, 4),
          pointHoverRadius: onChosen(7, 6),
          clip: false
        }, {
          data: data.days.map(function () { return data.came_to; }),
          borderColor: muted,
          borderDash: [5, 4],
          borderWidth: 1.5,
          pointRadius: 0,
          pointHoverRadius: 0
        }]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        interaction: { mode: "index", intersect: false },
        layout: { padding: { top: 10, right: lineInset("right") } },
        onClick: function (_event, elements) {
          if (elements.length) choosePoint(elements[0].index);
        },
        onHover: function (event, elements) {
          showCanPress(event, elements.length > 0);
        },
        plugins: {
          legend: { display: false },
          tooltip: {
            displayColors: false,
            filter: function (item) { return item.datasetIndex === 0; },
            callbacks: {
              title: function () { return ""; },
              label: function (item) { return data.said[item.dataIndex]; }
            }
          }
        },
        scales: {
          x: { offset: false, grid: { display: false }, ticks: { maxRotation: 0 } },
          y: {
            grace: "15%",
            afterFit: function (scale) { scale.width = lineInset("left"); },
            ticks: {
              maxTicksLimit: 4,
              callback: function (value) {
                return value.toLocaleString("en-US");
              }
            }
          }
        }
      },
      plugins: [cameToLabel(data, muted, surface)]
    };
  }

  // ── The bars ─────────────────────────────────────────────────────

  /**
   * Load the tab for the paycheck of a bar.
   * @param {object} data - The bars' series.
   * @param {number} index - The bar's index.
   */
  function openPaycheck(data, index) {
    var canvas = document.getElementById(BESIDE_ID);
    var url = new URL(canvas.dataset.navUrl, window.location.href);
    if (index === data.chosen) return;
    url.searchParams.set("period_id", data.period_ids[index]);
    htmx.ajax("GET", url.pathname + url.search, {
      source: canvas, target: "#tab-content", swap: "innerHTML"
    });
  }

  /**
   * Whether a bar has its words written: every one where they fit side by
   * side, else the chosen one and each so many from it.
   * @param {object} chart - The chart.
   * @param {object} data - The bars' series.
   * @param {number} index - The bar's index.
   * @param {number} wide - The width its words take, in px.
   * @returns {boolean} Whether they are written.
   */
  function hasWords(chart, data, index, wide) {
    var every = Math.ceil(wide * data.days.length / chart.width);
    return (index - data.chosen) % every === 0;
  }

  /**
   * Build the plugin that writes how far off each paycheck came over its bar.
   * @param {object} data - The bars' series.
   * @param {object} look - {ink, dim: colours; size, wide: px}.
   * @returns {object} A Chart.js plugin.
   */
  function offLabels(data, look) {
    return {
      id: "howCloseOff",
      afterDatasetsDraw: function (chart) {
        var ctx = chart.ctx;
        var tops = [0, 1].map(function (set) { return chart.getDatasetMeta(set).data; });
        ctx.save();
        ctx.textAlign = "center";
        ctx.textBaseline = "bottom";
        data.off.forEach(function (off, index) {
          if (!hasWords(chart, data, index, look.wide)) return;
          var isChosen = index === data.chosen;
          var y = Math.min(
            chart.scales.y.getPixelForValue(0), tops[0][index].y, tops[1][index].y
          );
          ctx.fillStyle = isChosen ? look.ink : look.dim;
          ctx.font = (isChosen ? "500 " : "400 ") + look.size + "px " + MONO;
          ctx.fillText(off, tops[0][index].x, y - 4);
        });
        ctx.restore();
      }
    };
  }

  /**
   * Build the bars' Chart.js config.
   * @returns {object} A Chart.js config.
   */
  function besideConfig() {
    var data = seriesOf(BESIDE_ID);
    var isNarrow = window.matchMedia(NARROW).matches;
    var wide = isNarrow ? WORDS_WIDE_NARROW : WORDS_WIDE;
    var accent = token("--shekel-accent");
    var muted = token("--shekel-text-muted");
    var ink = token("--shekel-number-ink");
    var strong = token("--shekel-border-strong");
    var colors = ShekelChart.getThemeColors();

    /**
     * Colour the chosen paycheck's bar in the accent and the rest quietly.
     * @param {number} chosen - The accent's strength, 0 to 1.
     * @param {number} other - The quiet colour's strength.
     * @returns {function} A Chart.js scriptable option.
     */
    function tint(chosen, other) {
      return function (ctx) {
        return ctx.dataIndex === data.chosen
          ? ShekelChart.hexToRgba(accent, chosen)
          : ShekelChart.hexToRgba(muted, other);
      };
    }

    return {
      type: "bar",
      data: {
        labels: data.days,
        datasets: [{
          data: data.apart,
          backgroundColor: tint(1, 0.55)
        }, {
          data: data.timing,
          backgroundColor: tint(0.16, 0.1),
          borderColor: tint(1, 0.55),
          borderWidth: 1.5,
          borderSkipped: false
        }]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        interaction: { mode: "index", intersect: false },
        layout: { padding: { top: 18 } },
        datasets: {
          bar: {
            borderRadius: 4,
            maxBarThickness: 40,
            categoryPercentage: 0.8,
            barPercentage: 0.85
          }
        },
        onClick: function (_event, elements) {
          if (elements.length) openPaycheck(data, elements[0].index);
        },
        onHover: function (event, elements) {
          showCanPress(
            event, elements.length > 0 && elements[0].index !== data.chosen
          );
        },
        plugins: {
          legend: { display: false },
          tooltip: {
            displayColors: false,
            filter: function (item) { return item.datasetIndex === 0; },
            callbacks: {
              title: function (items) {
                return items.length ? data.titles[items[0].dataIndex] : "";
              },
              label: function (item) { return data.said[item.dataIndex]; }
            }
          }
        },
        scales: {
          x: {
            stacked: true,
            grid: { display: false },
            ticks: {
              autoSkip: false,
              maxRotation: 0,
              // A close one keeps its tick where its day is not written.
              callback: function (_value, index) {
                var mark = data.is_close[index] ? TICK : "";
                return hasWords(this.chart, data, index, wide)
                  ? [data.days[index], mark && mark + " close"]
                  : ["", mark];
              },
              color: function (ctx) {
                return ctx.index === data.chosen ? ink : muted;
              },
              font: function (ctx) {
                return {
                  size: isNarrow ? 10 : 12,
                  weight: ctx.index === data.chosen ? 600 : 400
                };
              }
            }
          },
          y: {
            stacked: true,
            ticks: {
              maxTicksLimit: 5,
              callback: function (value) {
                return value.toLocaleString("en-US");
              }
            },
            grid: {
              // The line nothing was off by stands out from the rest.
              color: function (ctx) {
                return ctx.tick && ctx.tick.value === 0
                  ? strong
                  : colors.gridColor;
              }
            }
          }
        }
      },
      plugins: [offLabels(data, {
        ink: ink, dim: colors.textSecondary, size: isNarrow ? 9.5 : 12, wide: wide
      })]
    };
  }

  // ── Setting the tab up ───────────────────────────────────────────

  /**
   * Draw the charts a swap brought in, and bring the tab's own pill into
   * view: on a phone it is past the edge when Budget's link opens it.
   * @param {Element} root - What was swapped in.
   */
  function setUp(root) {
    if (!root.querySelector("#" + BESIDE_ID)) return;
    ShekelChart.create(BESIDE_ID, besideConfig);
    if (root.querySelector("#" + SLIDER_ID)) {
      ShekelChart.create(LINE_ID, lineConfig);
      document.getElementById(SLIDER_ID).addEventListener("input", sayPoint);
    }
    document.querySelector(".shekel-scroll-pills .nav-link.active")
      .scrollIntoView({ block: "nearest", inline: "center" });
  }

  document.body.addEventListener("htmx:afterSwap", function (event) {
    setUp(event.target);
  });
})();
