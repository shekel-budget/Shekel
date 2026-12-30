// The chart under the answer to "Can I afford it?" (step#7085): what checking holds as each
// paycheck ends, with the purchase and without it, and the $0 line the answer is judged by.
// Its numbers arrive ready to draw in the canvas's data-chart; none is worked out here.
(function() {
  "use strict";

  const canvas = document.getElementById("afford-chart");
  if (!canvas) return;
  const data = JSON.parse(canvas.dataset.chart);

  ShekelChart.create("afford-chart", function() {
    const style = getComputedStyle(document.documentElement);
    const ink = function(token) {
      return style.getPropertyValue(token).trim();
    };
    const accent = ink("--shekel-accent");
    const danger = ink("--shekel-danger");
    const isShort = function(point) {
      return point.parsed && point.parsed.y < 0;
    };
    return {
      type: "line",
      data: {
        labels: data.labels,
        datasets: [
          {
            label: "With it",
            data: data.withIt,
            borderColor: accent,
            borderWidth: 2,
            tension: 0,
            pointRadius: function(point) { return isShort(point) ? 4 : 2.5; },
            pointBackgroundColor: function(point) { return isShort(point) ? danger : accent; },
            fill: {
              target: "origin",
              above: ShekelChart.hexToRgba(accent, 0.1),
              below: ShekelChart.hexToRgba(danger, 0.25)
            }
          },
          {
            label: "Without it",
            data: data.withoutIt,
            borderColor: ink("--shekel-text-muted"),
            borderDash: [5, 4],
            borderWidth: 1.5,
            tension: 0,
            pointRadius: 0
          },
          {
            data: data.labels.map(function() { return 0; }),
            borderColor: danger,
            borderDash: [3, 4],
            borderWidth: 1,
            pointRadius: 0,
            pointHoverRadius: 0
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        interaction: { mode: "index", intersect: false },
        plugins: {
          legend: { display: false },
          tooltip: {
            // The $0 line has no name, and nothing to say.
            filter: function(item) { return item.dataset.label !== undefined; },
            callbacks: {
              label: function(item) {
                return item.dataset.label + " " + ShekelChart.formatMoney(item.parsed.y, true);
              }
            }
          }
        },
        scales: {
          y: {
            ticks: {
              callback: function(value) { return ShekelChart.formatMoney(value, false); }
            }
          },
          x: { grid: { display: false } }
        }
      }
    };
  });
})();
