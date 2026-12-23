/**
 * Shekel Budget App -- a card page's day path.
 *
 * Draws what the card owes at the end of each day, from its latest
 * statement to a due date (card/_band.html, step#1035, ruling#5543), through
 * the ShekelChart factory so a theme toggle re-resolves colors.  The series
 * arrives as the canvas's ``data-chart`` JSON (routes/card/dashboard.py,
 * ``_day_path_chart``):
 *
 *   labels      the day of each point ("Dec 20")
 *   owed        what the card owes at each day's end, plotted
 *   figures     each day's figure as the page states it, never negative
 *   words       each day's word, "owed" or "credit"
 *   today_index the pass's day: solid through it, dashed after
 *   closes      [{at, on}] each close, on its own day, the last its statement covers
 *   due_dates   [{at, on}] each due date
 *
 * Floats exist only at that serialization boundary, and the words are the
 * server's (liability_sign.worded_owed), so this script computes no money and
 * states no sign rule: it draws the points and formats labels.
 *
 * The line is stepped: a day's figure is a balance held through that day,
 * so it is drawn flat to the next day's tick.  The landmarks are each
 * statement (a muted dashed line labelled with its close), each due date,
 * and Today in the accent.  A statement's landmark states no figure
 * (task#5728): its balance is the band's statement chip's, which counts money
 * into the card by its date, and the point under the landmark is what the
 * card held, which counts it from the day it lands, so the two part while a
 * payment dated before the close has not reached the card.  Every figure this
 * chart states is its own line's.
 */

(function () {
  "use strict";

  var CANVAS_ID = "card-day-path-canvas";
  var NARROW_PX = 600;

  /**
   * Parse the canvas's ``data-chart`` JSON.
   * @param {Element} canvas - The day-path canvas.
   * @returns {object|null} The series, or null when missing or malformed.
   */
  function parseData(canvas) {
    var data;
    try {
      data = JSON.parse(canvas.getAttribute("data-chart") || "{}");
    } catch (err) {
      // A malformed series is a server-side serialization bug: report it and
      // leave the rest of the page's scripts running.
      console.error("Shekel: malformed card day-path data-chart JSON", err);
      return null;
    }
    if (!data.owed || !data.owed.length) return null;
    return data;
  }

  /**
   * One day's figure in the page's words: "$640.00 owed", "$50.00 credit".
   * @param {object} data - The series.
   * @param {number} index - The day's position.
   * @returns {string} The worded figure.
   */
  function worded(data, index) {
    return ShekelChart.formatMoney(data.figures[index], true) + " " + data.words[index];
  }

  /**
   * The landmarks to draw: each statement, each due date, and Today.
   * @param {object} data - The series.
   * @param {object} tones - {muted, accent} line and label colors.
   * @returns {Array<object>} {at, label, color, align, row} per landmark.
   */
  function landmarks(data, tones) {
    var narrow = window.innerWidth < NARROW_PX;
    var last = data.owed.length - 1;
    var list = [];
    data.closes.forEach(function (close) {
      list.push({
        at: close.at,
        label: narrow ? close.on : close.on + " statement",
        color: tones.muted,
        align: close.at === last ? "right" : "left",
        row: 0
      });
    });
    data.due_dates.forEach(function (due) {
      list.push({
        at: due.at,
        label: "Due " + due.on,
        color: tones.muted,
        align: due.at === 0 ? "left" : "right",
        row: 0
      });
    });
    list.push({
      at: data.today_index,
      label: "Today",
      color: tones.accent,
      align: data.today_index === last ? "right" : "left",
      row: 1
    });
    return list;
  }

  /**
   * Inline plugin: a dashed vertical line and a label at each landmark.
   * @param {Array<object>} list - The landmarks.
   * @returns {object} A Chart.js plugin.
   */
  function landmarkPlugin(list) {
    return {
      id: "shekelCardLandmarks",
      afterDatasetsDraw: function (chart) {
        var xScale = chart.scales.x;
        var yScale = chart.scales.y;
        var ctx = chart.ctx;
        list.forEach(function (mark) {
          var x = xScale.getPixelForValue(mark.at);
          var labelY = yScale.top - 18 + mark.row * 14;
          ctx.save();
          ctx.beginPath();
          ctx.setLineDash([4, 4]);
          ctx.lineWidth = 1;
          ctx.strokeStyle = mark.color;
          ctx.moveTo(x, labelY + 14);
          ctx.lineTo(x, yScale.bottom);
          ctx.stroke();
          ctx.setLineDash([]);
          ctx.fillStyle = mark.color;
          ctx.font = "600 11px 'Inter', system-ui, sans-serif";
          ctx.textAlign = mark.align;
          ctx.textBaseline = "top";
          ctx.fillText(mark.label, x + (mark.align === "right" ? -4 : 4), labelY);
          ctx.restore();
        });
      }
    };
  }

  /**
   * Build the Chart.js config, reading the canvas fresh so a theme toggle
   * rebuilds from current data and colors.
   * @returns {object|null} The config, or null with no canvas or data.
   */
  function buildConfig() {
    var canvas = document.getElementById(CANVAS_ID);
    if (!canvas) return null;
    var data = parseData(canvas);
    if (!data) return null;

    var style = getComputedStyle(document.documentElement);
    var colors = ShekelChart.getThemeColors();
    var accent = style.getPropertyValue("--shekel-accent").trim();
    var tones = { muted: colors.textSecondary, accent: accent };
    var today = data.today_index;

    return {
      type: "line",
      data: {
        labels: data.labels,
        datasets: [{
          label: "Owed",
          data: data.owed,
          stepped: "before",
          borderColor: accent,
          borderWidth: 2,
          pointRadius: 0,
          pointHoverRadius: 4,
          // Solid through today, dashed and lighter after it.
          segment: {
            borderDash: function (ctx) {
              return ctx.p1DataIndex > today ? [6, 5] : undefined;
            },
            borderColor: function (ctx) {
              return ctx.p1DataIndex > today ? ShekelChart.hexToRgba(accent, 0.6) : accent;
            }
          },
          fill: { target: "origin", above: ShekelChart.hexToRgba(accent, 0.10) }
        }]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: false,
        interaction: { mode: "index", intersect: false },
        layout: { padding: { top: 22 } },
        plugins: {
          legend: { display: false },
          tooltip: {
            callbacks: {
              label: function (ctx) { return worded(data, ctx.dataIndex); }
            }
          }
        },
        scales: {
          y: {
            beginAtZero: true,
            grid: {
              // The zero line is the one that means something: nothing owed.
              color: function (ctx) {
                return ctx.tick && ctx.tick.value === 0 ? colors.textSecondary : colors.gridColor;
              }
            },
            ticks: {
              callback: function (value) { return ShekelChart.formatMoney(value, false); }
            }
          },
          x: {
            grid: { display: false },
            ticks: { maxTicksLimit: window.innerWidth < NARROW_PX ? 5 : 10, maxRotation: 0 }
          }
        }
      },
      plugins: [landmarkPlugin(landmarks(data, tones))]
    };
  }

  /**
   * Create the chart when its canvas is present.  ShekelChart.create
   * destroys an earlier chart on the same canvas id, so a redraw is safe.
   */
  function init() {
    if (typeof ShekelChart === "undefined" || typeof Chart === "undefined") return;
    if (!document.getElementById(CANVAS_ID)) return;
    ShekelChart.create(CANVAS_ID, buildConfig);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }

  // The band is redrawn on balanceChanged, canvas and all; draw again once
  // the new canvas is in place (afterSettle, the account_detail.js precedent).
  document.addEventListener("htmx:afterSettle", init);
})();
