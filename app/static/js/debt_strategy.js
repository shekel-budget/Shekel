/**
 * Debt Strategy page.
 *
 * 1. Custom priority toggle: shows/hides the custom priority section
 *    based on strategy radio selection.
 * 2. Custom order: puts the priority dropdowns, read as one order, into
 *    the request the form is about to send.
 * 3. Balance chart: renders a multi-line Chart.js chart from data-*
 *    attributes after HTMX swaps in the results partial.
 */
document.addEventListener("DOMContentLoaded", function () {
    var radios = document.querySelectorAll("[data-strategy-radio]");
    var customSection = document.getElementById("custom-priority-section");
    var form = document.getElementById("strategy-form");

    if (!radios.length || !customSection || !form) {
        return;
    }

    // Show the priority list only beside Custom.  By the class the template
    // hides it with: Bootstrap's d-none is !important, so an inline style
    // never showed it (finding#6795).
    function updateCustomVisibility() {
        var selected = document.querySelector("[data-strategy-radio]:checked");
        customSection.classList.toggle("d-none", !selected || selected.value !== "custom");
    }

    for (let i = 0; i < radios.length; i++) {
        radios[i].addEventListener("change", updateCustomVisibility);
    }
    // Not as the script runs: the browser's Back puts the strategy picked back later.
    window.addEventListener("pageshow", updateCustomVisibility);

    // Into the request itself: htmx has read the form by the time it fires this,
    // so a box written here would go out with the NEXT press (finding#6795).
    document.body.addEventListener("htmx:configRequest", function (evt) {
        if (evt.detail.elt !== form && !form.contains(evt.detail.elt)) {
            return;
        }

        var selected = document.querySelector("[data-strategy-radio]:checked");
        if (!selected || selected.value !== "custom") return;

        // Build priority -> account_id map from the select dropdowns.
        var selects = document.querySelectorAll("[data-custom-priority]");
        var entries = [];
        for (let j = 0; j < selects.length; j++) {
            entries.push({
                priority: parseInt(selects[j].value, 10),
                accountId: selects[j].dataset.accountId
            });
        }

        // Sort by priority number and extract account IDs.
        entries.sort(function (a, b) { return a.priority - b.priority; });
        var ids = [];
        for (let k = 0; k < entries.length; k++) {
            ids.push(entries[k].accountId);
        }
        evt.detail.parameters.custom_order = ids.join(",");
    });
});

/**
 * Render the multi-line balance-over-time chart.
 *
 * Reads JSON from the canvas data-chart-data attribute (set by the
 * route via json.dumps -- no Decimals, only floats).  Uses the
 * ShekelChart theme layer for consistent styling.
 *
 * @param {string} canvasId - The canvas element ID.
 */
function renderStrategyChart(canvasId) {
    var canvas = document.getElementById(canvasId);
    if (!canvas) return;

    var raw = canvas.getAttribute("data-chart-data");
    if (!raw) return;

    var chartData;
    try {
        chartData = JSON.parse(raw);
    } catch (e) {
        // Malformed data-chart-data is a server-side template bug, not a
        // user error -- fail loud in the console rather than silently
        // rendering nothing (JS-20; mirrors dashboard_pulse.js).
        console.error("Shekel: malformed data-chart-data in debt strategy chart", e);
        return;
    }

    if (!chartData.labels || !chartData.datasets || chartData.datasets.length === 0) {
        return;
    }

    // Config factory: dataset colors resolve inside so a theme toggle
    // rebuilds them against the active theme (ShekelChart.create
    // re-invokes it).
    ShekelChart.create(canvasId, function () {
        // Build Chart.js datasets from the serialized data, assigning
        // colors from the ShekelChart palette by index.
        var datasets = [];
        for (let i = 0; i < chartData.datasets.length; i++) {
            const ds = chartData.datasets[i];
            const color = ShekelChart.getColor(ds.colorIndex != null ? ds.colorIndex : i);
            datasets.push({
                label: ds.label,
                data: ds.data,
                borderColor: color,
                backgroundColor: "transparent",
                borderWidth: 2,
                fill: false,
                tension: 0.3,
                pointRadius: 0
            });
        }

        return {
            type: "line",
            data: {
                labels: chartData.labels,
                datasets: datasets
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                interaction: {
                    mode: "index",
                    intersect: false
                },
                scales: {
                    x: {
                        display: true,
                        ticks: { maxTicksLimit: 12 }
                    },
                    y: {
                        display: true,
                        beginAtZero: true,
                        ticks: {
                            callback: function (value) {
                                return ShekelChart.formatMoney(value, false);
                            }
                        }
                    }
                },
                plugins: {
                    tooltip: {
                        callbacks: {
                            label: function (context) {
                                return context.dataset.label + ": " +
                                    ShekelChart.formatMoney(context.parsed.y, false);
                            }
                        }
                    }
                }
            }
        };
    });
}

// Render chart after HTMX swaps in the results partial.
document.addEventListener("htmx:afterSwap", function () {
    if (document.getElementById("strategy-chart")) {
        renderStrategyChart("strategy-chart");
    }
});
