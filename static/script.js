// Global state
let fullDashboard = null;
let filteredDashboard = null;
const chartInstances = {};

const SECTION_TITLES = {
    overview: "Overview",
    calculator: "Energy Calculator",
    records: "Manufacturing Records",
    analytics: "Energy Analytics",
    maintenance: "Maintenance Logs",
    alerts: "Alerts & Anomalies",
    reports: "Reports",
};

// Chart color palette (Blue & Teal industrial theme)
const COLOR_BLUE = "#2563eb";
const COLOR_BLUE_LIGHT = "rgba(37, 99, 235, 0.14)";
const COLOR_TEAL = "#0d9488";
const COLOR_BLUE_SOFT = "#60a5fa";
const COLOR_TEAL_SOFT = "#5eead4";

// Utility helpers
function escapeHtml(text) {
    if (text === null || text === undefined) return "";
    return String(text)
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;");
}

function addDaysToDateString(dateStr, days) {
    const parts = dateStr.split("-").map(Number);
    const dt = new Date(parts[0], parts[1] - 1, parts[2] + days);
    const yyyy = dt.getFullYear();
    const mm = String(dt.getMonth() + 1).padStart(2, "0");
    const dd = String(dt.getDate()).padStart(2, "0");
    return `${yyyy}-${mm}-${dd}`;
}

function toDatetimeLocal(str) {
    if (!str) return "";
    return str.includes(" ") ? str.replace(" ", "T") : str;
}

function computeShiftIntervals(dateVal, shiftVal) {
    if (!dateVal) return { start: "", end: "" };
    if (shiftVal === "Morning") {
        return { start: `${dateVal}T08:00`, end: `${dateVal}T16:00` };
    }
    const nextDate = addDaysToDateString(dateVal, 1);
    return { start: `${dateVal}T16:00`, end: `${nextDate}T00:00` };
}

function showToast(message, isError = false) {
    const container = document.getElementById("toast-container");
    const toast = document.createElement("div");
    toast.className = `toast ${isError ? "toast-error" : "toast-success"}`;
    toast.textContent = message;
    container.appendChild(toast);
    setTimeout(() => {
        toast.remove();
    }, 3600);
}

function getBadgeClass(status) {
    if (status === "Normal" || status === "Recently Serviced") return "badge-normal";
    if (status === "High Energy Intensity" || status === "Low Energy Intensity" || status === "Maintenance Required") {
        return "badge-anomaly";
    }
    if (status === "Insufficient Comparison Data") return "badge-neutral";
    return "badge-warning";
}

function renderStatusBadges(statuses) {
    const list = statuses && statuses.length ? statuses : ["Normal"];
    return list
        .map((s) => `<span class="badge ${getBadgeClass(s)}">${escapeHtml(s)}</span>`)
        .join("");
}

// Navigation switching without page reload
function switchSection(sectionKey) {
    document.querySelectorAll(".nav-item").forEach((btn) => {
        btn.classList.toggle("active", btn.dataset.section === sectionKey);
    });
    document.querySelectorAll(".view-section").forEach((sec) => {
        sec.classList.toggle("active", sec.id === `sec-${sectionKey}`);
    });
    document.getElementById("topbar-title").textContent = SECTION_TITLES[sectionKey] || "Dashboard";

    // Close mobile sidebar drawer if open
    document.getElementById("sidebar").classList.remove("open");
    document.getElementById("sidebar-backdrop").classList.add("hidden");

    // Re-render charts when switching to overview/analytics so Chart.js measures visible canvases
    if (sectionKey === "overview" && filteredDashboard) {
        renderOverviewCharts(filteredDashboard);
    } else if (sectionKey === "analytics" && filteredDashboard) {
        renderAnalyticsCharts(filteredDashboard);
    }
}

// Shared Filter State (Overview & Analytics)
function getFilterParams() {
    return {
        product: document.getElementById("filter-product").value,
        machine: document.getElementById("filter-machine").value,
        shift: document.getElementById("filter-shift").value,
        date_from: document.getElementById("filter-date-from").value,
        date_to: document.getElementById("filter-date-to").value,
    };
}

function syncFilterControls(filters) {
    document.getElementById("filter-product").value = filters.product;
    document.getElementById("filter-machine").value = filters.machine;
    document.getElementById("filter-shift").value = filters.shift;
    document.getElementById("filter-date-from").value = filters.date_from;
    document.getElementById("filter-date-to").value = filters.date_to;

    document.getElementById("an-filter-product").value = filters.product;
    document.getElementById("an-filter-machine").value = filters.machine;
    document.getElementById("an-filter-shift").value = filters.shift;
    document.getElementById("an-filter-from").value = filters.date_from;
    document.getElementById("an-filter-to").value = filters.date_to;
}

function buildFilterQuery(f) {
    const qs = new URLSearchParams({
        product: f.product,
        machine: f.machine,
        shift: f.shift,
        date_from: f.date_from,
        date_to: f.date_to,
    });
    return qs.toString();
}

async function refreshAllData() {
    const f = getFilterParams();
    const isDefault =
        f.product === "All" && f.machine === "All" && f.shift === "All" && !f.date_from && !f.date_to;

    try {
        const fullRes = await fetch("/api/dashboard");
        if (!fullRes.ok) throw new Error("Failed to fetch dashboard data");
        fullDashboard = await fullRes.json();

        if (isDefault) {
            filteredDashboard = fullDashboard;
        } else {
            const filtRes = await fetch(`/api/dashboard?${buildFilterQuery(f)}`);
            if (!filtRes.ok) throw new Error("Failed to fetch filtered data");
            filteredDashboard = await filtRes.json();
        }

        renderEverything();
    } catch (err) {
        showToast(err.message || "Error communicating with backend.", true);
    }
}

function renderEverything() {
    if (!fullDashboard || !filteredDashboard) return;

    document.getElementById("topbar-dataset-pill").textContent = `${fullDashboard.records.length} Records`;
    document.getElementById("nav-alert-badge").textContent = fullDashboard.alerts.length;

    renderOverview(filteredDashboard);
    renderRecordsSection();
    renderAnalyticsCharts(filteredDashboard);
    renderMaintenanceLogs();
    renderAlertsSection();
    renderReportsSection(fullDashboard);
}

// Generic Chart Helper
function drawChart(canvasId, emptyId, hasData, config) {
    const emptyEl = document.getElementById(emptyId);
    if (typeof Chart === "undefined") {
        if (emptyEl) {
            emptyEl.textContent = "Charts require internet access (Chart.js CDN). Core calculations still work offline.";
            emptyEl.classList.remove("hidden");
        }
        return;
    }

    if (chartInstances[canvasId]) {
        chartInstances[canvasId].destroy();
        delete chartInstances[canvasId];
    }

    if (emptyEl) {
        emptyEl.classList.toggle("hidden", hasData);
    }
    if (!hasData) return;

    const canvas = document.getElementById(canvasId);
    if (!canvas) return;
    chartInstances[canvasId] = new Chart(canvas, config);
}

// 1. OVERVIEW RENDERING
function renderOverview(data) {
    const k = data.kpis;
    document.getElementById("kpi-energy").textContent = k.total_valid_energy !== null ? k.total_valid_energy : "0";
    document.getElementById("kpi-units").textContent = k.total_valid_units !== null ? k.total_valid_units : "0";
    document.getElementById("kpi-intensity").textContent = k.overall_intensity !== null ? k.overall_intensity : "N/A";
    document.getElementById("kpi-flagged").textContent = k.total_flagged;

    renderOverviewCharts(data);

    // Recent Alerts (up to 4)
    const recentAlertsEl = document.getElementById("ov-recent-alerts");
    const alerts = data.alerts.slice(-4).reverse();
    if (!alerts.length) {
        recentAlertsEl.innerHTML = `<p class="card-sub">No active alerts for the selected filters.</p>`;
    } else {
        recentAlertsEl.innerHTML = alerts
            .map((a) => {
                const isAnomaly = a.status === "High Energy Intensity" || a.status === "Low Energy Intensity";
                return `
                    <div class="mini-alert-item ${isAnomaly ? "is-anomaly" : ""}">
                        <div class="mini-alert-top">
                            <strong>${escapeHtml(a.record_id)} · ${escapeHtml(a.machine_id)} · ${escapeHtml(a.product)} (${escapeHtml(a.shift)})</strong>
                            ${renderStatusBadges(a.statuses)}
                        </div>
                        <div>${escapeHtml(a.reasons[0] || "")}</div>
                    </div>
                `;
            })
            .join("");
    }

    // Recent Records (latest 6)
    const recentRecBody = document.getElementById("ov-recent-records");
    const recentRecs = data.records.slice(-6).reverse();
    if (!recentRecs.length) {
        recentRecBody.innerHTML = `<tr><td colspan="6">No records match the current filters.</td></tr>`;
    } else {
        recentRecBody.innerHTML = recentRecs
            .map((r) => `
                <tr>
                    <td><strong>${escapeHtml(r.record_id)}</strong></td>
                    <td>${escapeHtml(r.date)}</td>
                    <td><span class="machine-pill">${escapeHtml(r.machine_id)}</span></td>
                    <td>${escapeHtml(r.product)}</td>
                    <td><strong>${r.energy_per_unit !== null ? escapeHtml(r.energy_per_unit) + " kWh/u" : "N/A"}</strong></td>
                    <td>${renderStatusBadges(r.statuses)}</td>
                </tr>
            `)
            .join("");
    }
}

function renderOverviewCharts(data) {
    const f = data.filters;
    const contextParts = [
        f.product === "All" ? "All Products" : f.product,
        f.machine === "All" ? "All Machines" : f.machine,
        f.shift === "All" ? "All Shifts" : f.shift + " Shift",
    ];
    document.getElementById("ov-trend-context").textContent = `Daily kWh/unit (${contextParts.join(" · ")})`;

    const timeVals = data.charts.over_time.values;
    drawChart("ov-time-chart", "ov-time-empty", timeVals.some((v) => v !== null), {
        type: "line",
        data: {
            labels: data.charts.over_time.labels,
            datasets: [
                {
                    label: "Energy Intensity (kWh/unit)",
                    data: timeVals,
                    borderColor: COLOR_BLUE,
                    backgroundColor: COLOR_BLUE_LIGHT,
                    fill: true,
                    tension: 0.25,
                    pointRadius: 4,
                    pointBackgroundColor: COLOR_TEAL,
                    spanGaps: true,
                },
            ],
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            scales: { y: { beginAtZero: true, title: { display: true, text: "kWh / Unit" } } },
        },
    });

    const machineVals = data.charts.machine_wise.values;
    drawChart("ov-machine-chart", "ov-machine-empty", machineVals.some((v) => v !== null), {
        type: "bar",
        data: {
            labels: data.charts.machine_wise.labels,
            datasets: [
                {
                    label: "Energy Intensity (kWh/unit)",
                    data: machineVals,
                    backgroundColor: [COLOR_BLUE, COLOR_TEAL, "#f59e0b", "#6366f1"],
                    borderRadius: 6,
                },
            ],
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            scales: { y: { beginAtZero: true, title: { display: true, text: "kWh / Unit" } } },
        },
    });

    const shiftM = data.charts.shift_wise.morning;
    const shiftE = data.charts.shift_wise.evening;
    drawChart("ov-shift-chart", "ov-shift-empty", shiftM.some((v) => v !== null) || shiftE.some((v) => v !== null), {
        type: "bar",
        data: {
            labels: data.charts.shift_wise.labels,
            datasets: [
                { label: "Morning Shift", data: shiftM, backgroundColor: COLOR_BLUE, borderRadius: 6 },
                { label: "Evening Shift", data: shiftE, backgroundColor: COLOR_TEAL, borderRadius: 6 },
            ],
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            scales: { y: { beginAtZero: true, title: { display: true, text: "kWh / Unit" } } },
        },
    });
}

// 2. ENERGY CALCULATOR
function autofillCalcIntervals() {
    const { start, end } = computeShiftIntervals(
        document.getElementById("calc-date").value,
        document.getElementById("calc-shift").value
    );
    document.getElementById("calc-e-start").value = start;
    document.getElementById("calc-e-end").value = end;
    document.getElementById("calc-p-start").value = start;
    document.getElementById("calc-p-end").value = end;
}

function getCalcFormPayload() {
    const f = getFilterParams();
    return {
        date: document.getElementById("calc-date").value,
        machine_id: document.getElementById("calc-machine").value,
        product: document.getElementById("calc-product").value,
        shift: document.getElementById("calc-shift").value,
        energy_interval_start: document.getElementById("calc-e-start").value,
        energy_interval_end: document.getElementById("calc-e-end").value,
        production_interval_start: document.getElementById("calc-p-start").value,
        production_interval_end: document.getElementById("calc-p-end").value,
        energy_consumed: document.getElementById("calc-energy").value.trim(),
        units_produced: document.getElementById("calc-units").value.trim(),
        maintenance_status: document.getElementById("calc-maint-status").value,
        maintenance_date: document.getElementById("calc-maint-date").value,
        maintenance_description: document.getElementById("calc-maint-desc").value.trim(),
        filter_product: f.product,
        filter_machine: f.machine,
        filter_shift: f.shift,
        filter_date_from: f.date_from,
        filter_date_to: f.date_to,
    };
}

function renderCalculatorResult(rec, isPreview) {
    const box = document.getElementById("calc-output");
    document.getElementById("calc-result-title").textContent = isPreview
        ? "Preview Result (Not Saved Yet)"
        : `Saved Record (${rec.record_id})`;
    document.getElementById("calc-result-badges").innerHTML = renderStatusBadges(rec.statuses);

    const energyText = rec.energy_consumed !== null ? `${rec.energy_consumed} kWh` : "Missing";
    const unitsText = rec.units_produced !== null ? `${rec.units_produced} units` : "Missing";

    let formulaLine = "Energy per unit = Cannot calculate";
    let resultLine = "Result = N/A";
    if (rec.energy_per_unit !== null) {
        formulaLine = `Energy per unit = ${rec.energy_consumed} / ${rec.units_produced} = ${rec.energy_per_unit} kWh/unit`;
        resultLine = `Result = ${rec.energy_per_unit} kWh/unit`;
    }

    document.getElementById("calc-formula-box").innerHTML =
        `<div>Energy consumed = <strong>${escapeHtml(energyText)}</strong></div>` +
        `<div>Production = <strong>${escapeHtml(unitsText)}</strong></div>` +
        `<div>${escapeHtml(formulaLine)}</div>` +
        `<div><strong>${escapeHtml(resultLine)}</strong></div>`;

    const gaugeEl = document.getElementById("calc-gauge-box");
    if (rec.baseline !== null && rec.energy_per_unit !== null) {
        const minScale = rec.baseline * 0.4;
        const maxScale = rec.baseline * 1.6;
        const pct = Math.max(4, Math.min(96, ((rec.energy_per_unit - minScale) / (maxScale - minScale)) * 100));
        const isAnomaly = rec.status === "High Energy Intensity" || rec.status === "Low Energy Intensity";
        gaugeEl.innerHTML = `
            <div class="gauge-title">Position vs. ${escapeHtml(rec.product)} (${escapeHtml(rec.shift)}) Band</div>
            <div class="gauge-track">
                <div class="gauge-mid-tick"></div>
                <div class="gauge-dot ${isAnomaly ? "gauge-dot-anomaly" : "gauge-dot-normal"}" style="left:${pct}%;"></div>
            </div>
            <div class="gauge-labels">
                <span>Lower: ${rec.lower_threshold}</span>
                <span>Median: ${rec.baseline}</span>
                <span>Upper: ${rec.upper_threshold}</span>
            </div>
        `;
        gaugeEl.classList.remove("hidden");
    } else {
        gaugeEl.classList.add("hidden");
        gaugeEl.innerHTML = "";
    }

    const notes = [];
    if (rec.baseline !== null) {
        notes.push(`Group baseline (${rec.product}, ${rec.shift}): ${rec.baseline} kWh/unit (Normal range: ${rec.lower_threshold}–${rec.upper_threshold}).`);
    }
    if (rec.issues && rec.issues.length) {
        rec.issues.forEach((m) => notes.push(m));
    } else {
        notes.push("Intervals match and energy per unit is within the normal range.");
    }
    document.getElementById("calc-notes-box").innerHTML = notes.map((n) => `<div>• ${escapeHtml(n)}</div>`).join("");
    box.classList.remove("hidden");
}

function validateNumericInputsClient(energyStr, unitsStr) {
    if (energyStr !== "") {
        const val = Number(energyStr);
        if (Number.isNaN(val) || val < 0) {
            return "Energy consumed must be a valid non-negative number (or left blank).";
        }
    }
    if (unitsStr !== "") {
        const val = Number(unitsStr);
        if (Number.isNaN(val) || val < 0 || !Number.isInteger(val)) {
            return "Units produced must be a valid non-negative whole number (or left blank).";
        }
    }
    return null;
}

async function handleCalculatePreview() {
    const payload = getCalcFormPayload();
    const clientErr = validateNumericInputsClient(payload.energy_consumed, payload.units_produced);
    if (clientErr) {
        showToast(clientErr, true);
        return;
    }
    try {
        const res = await fetch("/api/calculate", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload),
        });
        const data = await res.json();
        if (!res.ok) {
            showToast(data.error || "Calculation failed.", true);
            return;
        }
        renderCalculatorResult(data.preview, true);
        showToast("Calculation preview updated (not saved to CSV yet).");
    } catch {
        showToast("Network error during calculation preview.", true);
    }
}

async function handleCalculateSave() {
    const payload = getCalcFormPayload();
    const clientErr = validateNumericInputsClient(payload.energy_consumed, payload.units_produced);
    if (clientErr) {
        showToast(clientErr, true);
        return;
    }
    try {
        const res = await fetch("/api/records", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload),
        });
        const data = await res.json();
        if (!res.ok) {
            showToast(data.error || "Failed to save record.", true);
            return;
        }
        renderCalculatorResult(data.record, false);
        await refreshAllData();
        showToast(`Record ${data.record.record_id} saved to manufacturing.csv.`);
    } catch {
        showToast("Network error while saving record.", true);
    }
}

function clearCalculatorForm() {
    document.getElementById("calc-date").value = "2026-11-26";
    document.getElementById("calc-machine").value = "M1";
    document.getElementById("calc-product").value = "Product A";
    document.getElementById("calc-shift").value = "Morning";
    autofillCalcIntervals();
    document.getElementById("calc-energy").value = "";
    document.getElementById("calc-units").value = "";
    document.getElementById("calc-maint-status").value = "Normal";
    document.getElementById("calc-maint-date").value = "";
    document.getElementById("calc-maint-desc").value = "";
    document.getElementById("calc-output").classList.add("hidden");
}

function applyCalcPreset(name) {
    clearCalculatorForm();
    if (name === "normal") {
        document.getElementById("calc-energy").value = "100";
        document.getElementById("calc-units").value = "25";
    } else if (name === "missing-energy") {
        document.getElementById("calc-units").value = "25";
    } else if (name === "zero-prod") {
        document.getElementById("calc-energy").value = "100";
        document.getElementById("calc-units").value = "0";
        document.getElementById("calc-maint-status").value = "Maintenance Required";
        document.getElementById("calc-maint-date").value = "2026-11-26";
        document.getElementById("calc-maint-desc").value = "Conveyor stop check";
    } else if (name === "mismatch") {
        document.getElementById("calc-energy").value = "100";
        document.getElementById("calc-units").value = "25";
        document.getElementById("calc-p-end").value = "2026-11-26T15:00";
    } else if (name === "high") {
        document.getElementById("calc-machine").value = "M2";
        document.getElementById("calc-energy").value = "80";
        document.getElementById("calc-units").value = "10";
        document.getElementById("calc-maint-status").value = "Maintenance Required";
        document.getElementById("calc-maint-date").value = "2026-11-26";
        document.getElementById("calc-maint-desc").value = "Motor inspection";
    } else if (name === "low") {
        document.getElementById("calc-energy").value = "20";
        document.getElementById("calc-units").value = "10";
        document.getElementById("calc-maint-status").value = "Recently Serviced";
        document.getElementById("calc-maint-date").value = "2026-11-26";
        document.getElementById("calc-maint-desc").value = "Filter replacement";
    } else if (name === "evening") {
        document.getElementById("calc-shift").value = "Evening";
        autofillCalcIntervals();
        document.getElementById("calc-energy").value = "125";
        document.getElementById("calc-units").value = "25";
    }
}

// 3. MANUFACTURING RECORDS TABLE + MODALS
function renderRecordsSection() {
    if (!fullDashboard) return;
    const query = document.getElementById("rec-search").value.trim().toLowerCase();
    const prod = document.getElementById("rec-filter-product").value;
    const mach = document.getElementById("rec-filter-machine").value;
    const shift = document.getElementById("rec-filter-shift").value;
    const status = document.getElementById("rec-filter-status").value;
    const sortMode = document.getElementById("rec-sort").value;

    let rows = fullDashboard.records.filter((r) => {
        if (prod !== "All" && r.product !== prod) return false;
        if (mach !== "All" && r.machine_id !== mach) return false;
        if (shift !== "All" && r.shift !== shift) return false;
        if (status !== "All" && !r.statuses.includes(status) && r.status !== status) return false;
        if (query) {
            const haystack = [
                r.record_id,
                r.date,
                r.machine_id,
                r.product,
                r.shift,
                r.maintenance_status,
                r.maintenance_description,
                r.status,
                r.statuses.join(" "),
            ]
                .join(" ")
                .toLowerCase();
            if (!haystack.includes(query)) return false;
        }
        return true;
    });

    rows = [...rows].sort((a, b) => {
        if (sortMode === "date-desc") return b.date.localeCompare(a.date) || b.record_id.localeCompare(a.record_id);
        if (sortMode === "date-asc") return a.date.localeCompare(b.date) || a.record_id.localeCompare(b.record_id);
        if (sortMode === "intensity-desc") return (b.energy_per_unit ?? -1) - (a.energy_per_unit ?? -1);
        if (sortMode === "intensity-asc") return (a.energy_per_unit ?? 999999) - (b.energy_per_unit ?? 999999);
        return a.record_id.localeCompare(b.record_id, undefined, { numeric: true });
    });

    const tbody = document.getElementById("rec-table-body");
    if (!rows.length) {
        tbody.innerHTML = `<tr><td colspan="11">No matching manufacturing records found.</td></tr>`;
        return;
    }

    tbody.innerHTML = rows
        .map((r) => `
            <tr>
                <td><strong>${escapeHtml(r.record_id)}</strong></td>
                <td>${escapeHtml(r.date)}</td>
                <td><span class="machine-pill">${escapeHtml(r.machine_id)}</span></td>
                <td>${escapeHtml(r.product)}</td>
                <td>${escapeHtml(r.shift)}</td>
                <td>${r.energy_consumed !== null ? escapeHtml(r.energy_consumed) : "Missing"}</td>
                <td>${r.units_produced !== null ? escapeHtml(r.units_produced) : "Missing"}</td>
                <td><strong>${r.energy_per_unit !== null ? escapeHtml(r.energy_per_unit) + " kWh/u" : "N/A"}</strong></td>
                <td>
                    <div>${renderStatusBadges([r.maintenance_status])}</div>
                    <div class="card-sub">${escapeHtml(r.maintenance_description || "")}</div>
                </td>
                <td><div class="badge-group">${renderStatusBadges(r.statuses)}</div></td>
                <td>
                    <div class="action-btns">
                        <button type="button" class="btn btn-ghost btn-xs" onclick="openViewModal('${escapeHtml(r.record_id)}')">View</button>
                        <button type="button" class="btn btn-secondary btn-xs" onclick="openEditModal('${escapeHtml(r.record_id)}')">Edit</button>
                        <button type="button" class="btn btn-danger-outline btn-xs" onclick="deleteRecord('${escapeHtml(r.record_id)}')">Delete</button>
                    </div>
                </td>
            </tr>
        `)
        .join("");
}

function findRecordById(recordId) {
    if (!fullDashboard) return null;
    return fullDashboard.records.find((r) => r.record_id === recordId) || null;
}

window.openViewModal = function (recordId) {
    const r = findRecordById(recordId);
    if (!r) return;

    document.getElementById("view-modal-title").textContent = `Record ${r.record_id} Details`;
    const intensityText = r.energy_per_unit !== null ? `${r.energy_per_unit} kWh/unit` : "N/A";
    const baselineText = r.baseline !== null ? `${r.baseline} kWh/unit (${r.lower_threshold} – ${r.upper_threshold})` : "N/A";

    document.getElementById("view-modal-body").innerHTML = `
        <div class="detail-grid">
            <div class="detail-item"><span>Record ID</span><strong>${escapeHtml(r.record_id)}</strong></div>
            <div class="detail-item"><span>Date &amp; Shift</span><strong>${escapeHtml(r.date)} · ${escapeHtml(r.shift)}</strong></div>
            <div class="detail-item"><span>Machine &amp; Product</span><strong>${escapeHtml(r.machine_id)} · ${escapeHtml(r.product)}</strong></div>
            <div class="detail-item"><span>Record Status</span><div>${renderStatusBadges(r.statuses)}</div></div>
            <div class="detail-item"><span>Energy Interval</span><strong>${escapeHtml(r.energy_interval_start)} → ${escapeHtml(r.energy_interval_end)}</strong></div>
            <div class="detail-item"><span>Production Interval</span><strong>${escapeHtml(r.production_interval_start)} → ${escapeHtml(r.production_interval_end)}</strong></div>
            <div class="detail-item"><span>Energy Consumed</span><strong>${r.energy_consumed !== null ? r.energy_consumed + " kWh" : "Missing"}</strong></div>
            <div class="detail-item"><span>Units Produced</span><strong>${r.units_produced !== null ? r.units_produced + " units" : "Missing"}</strong></div>
            <div class="detail-item"><span>Calculated Energy / Unit</span><strong>${escapeHtml(intensityText)}</strong></div>
            <div class="detail-item"><span>Comparable Baseline (±30%)</span><strong>${escapeHtml(baselineText)}</strong></div>
            <div class="detail-item"><span>Maintenance Status</span><strong>${escapeHtml(r.maintenance_status)}${r.maintenance_date ? " (" + escapeHtml(r.maintenance_date) + ")" : ""}</strong></div>
            <div class="detail-item"><span>Maintenance Description</span><strong>${escapeHtml(r.maintenance_description || "None")}</strong></div>
        </div>
        ${
            r.issues && r.issues.length
                ? `<div class="calc-notes" style="margin-top:12px;"><strong>Review Notes:</strong>${r.issues
                      .map((i) => `<div>• ${escapeHtml(i)}</div>`)
                      .join("")}</div>`
                : ""
        }
    `;
    document.getElementById("view-modal").classList.remove("hidden");
};

window.openEditModal = function (recordId = null) {
    const isAdd = !recordId;
    document.getElementById("edit-modal-title").textContent = isAdd
        ? "Add Manufacturing Record"
        : `Edit Record ${recordId}`;
    document.getElementById("edit-record-id").value = recordId || "";

    if (isAdd) {
        document.getElementById("edit-date").value = "2026-11-26";
        document.getElementById("edit-machine").value = "M1";
        document.getElementById("edit-product").value = "Product A";
        document.getElementById("edit-shift").value = "Morning";
        const iv = computeShiftIntervals("2026-11-26", "Morning");
        document.getElementById("edit-e-start").value = iv.start;
        document.getElementById("edit-e-end").value = iv.end;
        document.getElementById("edit-p-start").value = iv.start;
        document.getElementById("edit-p-end").value = iv.end;
        document.getElementById("edit-energy").value = "";
        document.getElementById("edit-units").value = "";
        document.getElementById("edit-maint-status").value = "Normal";
        document.getElementById("edit-maint-date").value = "";
        document.getElementById("edit-maint-desc").value = "";
    } else {
        const r = findRecordById(recordId);
        if (!r) return;
        document.getElementById("edit-date").value = r.date;
        document.getElementById("edit-machine").value = r.machine_id;
        document.getElementById("edit-product").value = r.product;
        document.getElementById("edit-shift").value = r.shift;
        document.getElementById("edit-e-start").value = toDatetimeLocal(r.energy_interval_start);
        document.getElementById("edit-e-end").value = toDatetimeLocal(r.energy_interval_end);
        document.getElementById("edit-p-start").value = toDatetimeLocal(r.production_interval_start);
        document.getElementById("edit-p-end").value = toDatetimeLocal(r.production_interval_end);
        document.getElementById("edit-energy").value = r.energy_consumed !== null ? r.energy_consumed : "";
        document.getElementById("edit-units").value = r.units_produced !== null ? r.units_produced : "";
        document.getElementById("edit-maint-status").value = r.maintenance_status;
        document.getElementById("edit-maint-date").value = r.maintenance_date;
        document.getElementById("edit-maint-desc").value = r.maintenance_description;
    }

    document.getElementById("edit-modal").classList.remove("hidden");
};

window.deleteRecord = async function (recordId) {
    const confirmed = window.confirm(`Delete manufacturing record ${recordId} from manufacturing.csv?`);
    if (!confirmed) return;

    try {
        const res = await fetch(`/api/records/${encodeURIComponent(recordId)}`, { method: "DELETE" });
        const data = await res.json();
        if (!res.ok) {
            showToast(data.error || "Could not delete record.", true);
            return;
        }
        await refreshAllData();
        showToast(`Record ${recordId} deleted and dashboard updated.`);
    } catch {
        showToast("Network error while deleting record.", true);
    }
};

// 4. ENERGY ANALYTICS (5 CHARTS)
function renderAnalyticsCharts(data) {
    const f = data.filters;
    const context = [
        f.product === "All" ? "All Products" : f.product,
        f.machine === "All" ? "All Machines" : f.machine,
        f.shift === "All" ? "All Shifts" : f.shift + " Shift",
    ].join(" · ");
    document.getElementById("an-time-context").textContent = context;

    // 1. Over time
    const timeVals = data.charts.over_time.values;
    drawChart("an-time-chart", "an-time-empty", timeVals.some((v) => v !== null), {
        type: "line",
        data: {
            labels: data.charts.over_time.labels,
            datasets: [
                {
                    label: "Energy Intensity (kWh/unit)",
                    data: timeVals,
                    borderColor: COLOR_BLUE,
                    backgroundColor: COLOR_BLUE_LIGHT,
                    fill: true,
                    tension: 0.25,
                    pointRadius: 4,
                    pointBackgroundColor: COLOR_TEAL,
                    spanGaps: true,
                },
            ],
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            scales: { y: { beginAtZero: true, title: { display: true, text: "kWh / Unit" } } },
        },
    });

    // 2. Machine-wise
    const machVals = data.charts.machine_wise.values;
    drawChart("an-machine-chart", "an-machine-empty", machVals.some((v) => v !== null), {
        type: "bar",
        data: {
            labels: data.charts.machine_wise.labels,
            datasets: [
                {
                    label: "Energy Intensity (kWh/unit)",
                    data: machVals,
                    backgroundColor: [COLOR_BLUE, COLOR_TEAL, "#f59e0b", "#6366f1"],
                    borderRadius: 6,
                },
            ],
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            scales: { y: { beginAtZero: true, title: { display: true, text: "kWh / Unit" } } },
        },
    });

    // 3. Product-wise
    const prodVals = data.charts.product_wise.values;
    drawChart("an-product-chart", "an-product-empty", prodVals.some((v) => v !== null), {
        type: "bar",
        data: {
            labels: data.charts.product_wise.labels,
            datasets: [
                {
                    label: "Energy Intensity (kWh/unit)",
                    data: prodVals,
                    backgroundColor: [COLOR_TEAL_SOFT, COLOR_BLUE_SOFT],
                    borderColor: [COLOR_TEAL, COLOR_BLUE],
                    borderWidth: 1.5,
                    borderRadius: 6,
                },
            ],
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            scales: { y: { beginAtZero: true, title: { display: true, text: "kWh / Unit" } } },
        },
    });

    // 4. Shift-wise grouped by product
    const mVals = data.charts.shift_wise.morning;
    const eVals = data.charts.shift_wise.evening;
    drawChart("an-shift-chart", "an-shift-empty", mVals.some((v) => v !== null) || eVals.some((v) => v !== null), {
        type: "bar",
        data: {
            labels: data.charts.shift_wise.labels,
            datasets: [
                { label: "Morning Shift", data: mVals, backgroundColor: COLOR_BLUE, borderRadius: 6 },
                { label: "Evening Shift", data: eVals, backgroundColor: COLOR_TEAL, borderRadius: 6 },
            ],
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            scales: { y: { beginAtZero: true, title: { display: true, text: "kWh / Unit" } } },
        },
    });

    // 5. Energy Consumption vs Production Scatter
    const ptsA = data.charts.energy_vs_production.product_a;
    const ptsB = data.charts.energy_vs_production.product_b;
    drawChart("an-scatter-chart", "an-scatter-empty", ptsA.length > 0 || ptsB.length > 0, {
        type: "scatter",
        data: {
            datasets: [
                {
                    label: "Product A",
                    data: ptsA,
                    backgroundColor: COLOR_TEAL,
                    pointRadius: 6,
                },
                {
                    label: "Product B",
                    data: ptsB,
                    backgroundColor: COLOR_BLUE,
                    pointRadius: 6,
                },
            ],
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: {
                tooltip: {
                    callbacks: {
                        label(ctx) {
                            const p = ctx.raw;
                            return `${p.record_id} (${p.machine}, ${p.shift}): ${p.y} kWh / ${p.x} units = ${p.intensity} kWh/unit`;
                        },
                    },
                },
            },
            scales: {
                x: { title: { display: true, text: "Units Produced" }, beginAtZero: true },
                y: { title: { display: true, text: "Energy Consumed (kWh)" }, beginAtZero: true },
            },
        },
    });
}

// 5. MAINTENANCE LOGS
function renderMaintenanceLogs() {
    if (!fullDashboard) return;
    const recs = fullDashboard.records;

    const normalCount = recs.filter((r) => r.maintenance_status === "Normal").length;
    const servicedCount = recs.filter((r) => r.maintenance_status === "Recently Serviced").length;
    const reqCount = recs.filter((r) => r.maintenance_status === "Maintenance Required").length;

    document.getElementById("maint-summary-pills").innerHTML = `
        <span class="badge badge-normal">Normal: ${normalCount}</span>
        <span class="badge badge-neutral">Recently Serviced: ${servicedCount}</span>
        <span class="badge badge-anomaly">Maintenance Required: ${reqCount}</span>
    `;

    const tbody = document.getElementById("maint-table-body");
    tbody.innerHTML = recs
        .map((r) => `
            <tr>
                <td><strong>${escapeHtml(r.record_id)}</strong></td>
                <td>${escapeHtml(r.date)}</td>
                <td><span class="machine-pill">${escapeHtml(r.machine_id)}</span></td>
                <td>${escapeHtml(r.product)} · ${escapeHtml(r.shift)}</td>
                <td>${renderStatusBadges([r.maintenance_status])}</td>
                <td>${escapeHtml(r.maintenance_date || "—")}</td>
                <td>${escapeHtml(r.maintenance_description || "—")}</td>
                <td>
                    <strong>${r.energy_per_unit !== null ? r.energy_per_unit + " kWh/u" : "N/A"}</strong>
                    <div>${renderStatusBadges(r.statuses)}</div>
                </td>
                <td>
                    <button type="button" class="btn btn-secondary btn-xs" onclick="openMaintModal('${escapeHtml(r.record_id)}')">
                        Update
                    </button>
                </td>
            </tr>
        `)
        .join("");
}

window.openMaintModal = function (recordId) {
    const r = findRecordById(recordId);
    if (!r) return;
    document.getElementById("maint-record-id").value = r.record_id;
    document.getElementById("maint-modal-meta").textContent =
        `${r.record_id} · Machine ${r.machine_id} · ${r.product} (${r.shift}, ${r.date})`;
    document.getElementById("maint-edit-status").value = r.maintenance_status;
    document.getElementById("maint-edit-date").value = r.maintenance_date;
    document.getElementById("maint-edit-desc").value = r.maintenance_description;
    document.getElementById("maint-modal").classList.remove("hidden");
};

// 6. ALERTS & ANOMALIES
function renderAlertsSection() {
    if (!fullDashboard) return;
    const selectedType = document.getElementById("alert-type-filter").value;
    const alerts = fullDashboard.alerts.filter(
        (a) => selectedType === "All" || a.statuses.includes(selectedType) || a.status === selectedType
    );

    const container = document.getElementById("alerts-full-list");
    if (!alerts.length) {
        container.innerHTML = `<p class="card-sub">No alerts match the selected alert type.</p>`;
        return;
    }

    container.innerHTML = alerts
        .map((a) => {
            const isAnomaly = a.status === "High Energy Intensity" || a.status === "Low Energy Intensity";
            const isInfo = a.status === "Insufficient Comparison Data";
            const cardClass = isAnomaly ? "alert-anomaly" : isInfo ? "alert-info" : "";

            const actualText = a.actual_intensity !== null ? `${a.actual_intensity} kWh/unit` : "N/A";
            const baselineText = a.baseline !== null ? `${a.baseline} kWh/unit` : "N/A";
            const threshText =
                a.lower_threshold !== null ? `${a.lower_threshold} – ${a.upper_threshold} kWh/unit` : "N/A";
            const maintText =
                a.maintenance_status !== "Normal" || a.maintenance_description || a.maintenance_date
                    ? `${a.maintenance_status}${a.maintenance_date ? " (" + a.maintenance_date + ")" : ""}${
                          a.maintenance_description ? " — " + a.maintenance_description : ""
                      }`
                    : "Normal (none logged)";

            return `
                <div class="alert-card ${cardClass}">
                    <div class="alert-card-head">
                        <strong>${escapeHtml(a.record_id)} · Machine ${escapeHtml(a.machine_id)} · ${escapeHtml(a.product)} (${escapeHtml(a.shift)})</strong>
                        <div class="badge-group">${renderStatusBadges(a.statuses)}</div>
                    </div>
                    <div class="alert-meta">
                        <strong>Date:</strong> ${escapeHtml(a.date)} |
                        <strong>Energy:</strong> ${escapeHtml(a.energy_interval)} |
                        <strong>Production:</strong> ${escapeHtml(a.production_interval)}
                    </div>
                    <div class="alert-reason">
                        ${a.reasons.map((msg) => `<div>• ${escapeHtml(msg)}</div>`).join("")}
                    </div>
                    <div class="alert-metrics">
                        <strong>Actual:</strong> ${escapeHtml(actualText)} &nbsp;|&nbsp;
                        <strong>Baseline:</strong> ${escapeHtml(baselineText)} &nbsp;|&nbsp;
                        <strong>Normal Thresholds:</strong> ${escapeHtml(threshText)}
                    </div>
                    <div class="alert-meta">
                        <strong>Maintenance Info:</strong> ${escapeHtml(maintText)}
                    </div>
                </div>
            `;
        })
        .join("");
}

// 7. REPORTS
function renderReportsSection(data) {
    const k = data.kpis;
    document.getElementById("rep-energy").textContent = k.total_valid_energy !== null ? `${k.total_valid_energy} kWh` : "0 kWh";
    document.getElementById("rep-units").textContent = k.total_valid_units !== null ? `${k.total_valid_units} units` : "0 units";
    document.getElementById("rep-intensity").textContent = k.overall_intensity !== null ? `${k.overall_intensity} kWh/unit` : "N/A";
    document.getElementById("rep-flagged").textContent = k.total_flagged;
    document.getElementById("report-generated-at").textContent =
        `Calculated from manufacturing.csv · Updated ${data.reports.generated_at}`;

    const tbody = document.getElementById("rep-summary-body");
    tbody.innerHTML = data.reports.summary_groups
        .map((g) => `
            <tr>
                <td><strong>${escapeHtml(g.product)}</strong></td>
                <td>${escapeHtml(g.shift)}</td>
                <td>${g.total_records}</td>
                <td>${g.valid_records}</td>
                <td>${g.total_energy}</td>
                <td>${g.total_units}</td>
                <td><strong>${g.energy_intensity !== null ? g.energy_intensity + " kWh/unit" : "N/A"}</strong></td>
            </tr>
        `)
        .join("");
}

// Reset Demo Data
async function handleResetDemo() {
    const confirmed = window.confirm(
        "Restore manufacturing.csv to the original 24 synthetic demonstration records?"
    );
    if (!confirmed) return;

    const f = getFilterParams();
    try {
        const res = await fetch("/api/reset", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(f),
        });
        const data = await res.json();
        if (!res.ok) {
            showToast(data.error || "Reset failed.", true);
            return;
        }
        document.getElementById("calc-output").classList.add("hidden");
        await refreshAllData();
        showToast(data.message || "Demo dataset restored.");
    } catch {
        showToast("Network error while resetting demo data.", true);
    }
}

// Event Listeners Setup
function bindEvents() {
    // Sidebar navigation
    document.querySelectorAll(".nav-item").forEach((btn) => {
        btn.addEventListener("click", () => switchSection(btn.dataset.section));
    });
    document.querySelectorAll("[data-goto]").forEach((btn) => {
        btn.addEventListener("click", () => switchSection(btn.dataset.goto));
    });
    document.getElementById("quick-calc-nav").addEventListener("click", () => switchSection("calculator"));

    // Mobile sidebar drawer
    document.getElementById("mobile-menu-btn").addEventListener("click", () => {
        document.getElementById("sidebar").classList.toggle("open");
        document.getElementById("sidebar-backdrop").classList.toggle("hidden");
    });
    document.getElementById("sidebar-backdrop").addEventListener("click", () => {
        document.getElementById("sidebar").classList.remove("open");
        document.getElementById("sidebar-backdrop").classList.add("hidden");
    });

    // Overview & Analytics filter sync
    const ovIds = ["filter-product", "filter-machine", "filter-shift", "filter-date-from", "filter-date-to"];
    const anIds = ["an-filter-product", "an-filter-machine", "an-filter-shift", "an-filter-from", "an-filter-to"];

    ovIds.forEach((id) => {
        document.getElementById(id).addEventListener("change", () => {
            syncFilterControls(getFilterParams());
            refreshAllData();
        });
    });

    anIds.forEach((id) => {
        document.getElementById(id).addEventListener("change", () => {
            syncFilterControls({
                product: document.getElementById("an-filter-product").value,
                machine: document.getElementById("an-filter-machine").value,
                shift: document.getElementById("an-filter-shift").value,
                date_from: document.getElementById("an-filter-from").value,
                date_to: document.getElementById("an-filter-to").value,
            });
            refreshAllData();
        });
    });

    const resetFilterAction = () => {
        syncFilterControls({ product: "All", machine: "All", shift: "All", date_from: "", date_to: "" });
        refreshAllData();
        showToast("Dashboard filters cleared.");
    };
    document.getElementById("ov-clear-filters").addEventListener("click", resetFilterAction);
    document.getElementById("an-clear-filters").addEventListener("click", resetFilterAction);

    // Calculator
    document.getElementById("calc-date").addEventListener("change", autofillCalcIntervals);
    document.getElementById("calc-shift").addEventListener("change", autofillCalcIntervals);
    document.getElementById("btn-calc-preview").addEventListener("click", handleCalculatePreview);
    document.getElementById("btn-calc-save").addEventListener("click", handleCalculateSave);
    document.getElementById("btn-calc-clear").addEventListener("click", clearCalculatorForm);
    document.querySelectorAll(".preset-chip").forEach((chip) => {
        chip.addEventListener("click", () => applyCalcPreset(chip.dataset.preset));
    });

    // Records toolbar & Add modal
    ["rec-search", "rec-filter-product", "rec-filter-machine", "rec-filter-shift", "rec-filter-status", "rec-sort"].forEach(
        (id) => {
            const ev = id === "rec-search" ? "input" : "change";
            document.getElementById(id).addEventListener(ev, renderRecordsSection);
        }
    );
    document.getElementById("btn-open-add-modal").addEventListener("click", () => openEditModal(null));

    // Edit Modal Date/Shift auto-fill only when adding a new record
    const syncEditModalIntervalsIfNew = () => {
        if (!document.getElementById("edit-record-id").value) {
            const iv = computeShiftIntervals(
                document.getElementById("edit-date").value,
                document.getElementById("edit-shift").value
            );
            document.getElementById("edit-e-start").value = iv.start;
            document.getElementById("edit-e-end").value = iv.end;
            document.getElementById("edit-p-start").value = iv.start;
            document.getElementById("edit-p-end").value = iv.end;
        }
    };
    document.getElementById("edit-date").addEventListener("change", syncEditModalIntervalsIfNew);
    document.getElementById("edit-shift").addEventListener("change", syncEditModalIntervalsIfNew);

    // Save Edit / Add Modal
    document.getElementById("edit-record-form").addEventListener("submit", async (e) => {
        e.preventDefault();
        const recId = document.getElementById("edit-record-id").value;
        const energyStr = document.getElementById("edit-energy").value.trim();
        const unitsStr = document.getElementById("edit-units").value.trim();

        const clientErr = validateNumericInputsClient(energyStr, unitsStr);
        if (clientErr) {
            showToast(clientErr, true);
            return;
        }

        const f = getFilterParams();
        const payload = {
            date: document.getElementById("edit-date").value,
            machine_id: document.getElementById("edit-machine").value,
            product: document.getElementById("edit-product").value,
            shift: document.getElementById("edit-shift").value,
            energy_interval_start: document.getElementById("edit-e-start").value,
            energy_interval_end: document.getElementById("edit-e-end").value,
            production_interval_start: document.getElementById("edit-p-start").value,
            production_interval_end: document.getElementById("edit-p-end").value,
            energy_consumed: energyStr,
            units_produced: unitsStr,
            maintenance_status: document.getElementById("edit-maint-status").value,
            maintenance_date: document.getElementById("edit-maint-date").value,
            maintenance_description: document.getElementById("edit-maint-desc").value.trim(),
            filter_product: f.product,
            filter_machine: f.machine,
            filter_shift: f.shift,
            filter_date_from: f.date_from,
            filter_date_to: f.date_to,
        };

        const url = recId ? `/api/records/${encodeURIComponent(recId)}` : "/api/records";
        const method = recId ? "PUT" : "POST";

        try {
            const res = await fetch(url, {
                method,
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(payload),
            });
            const data = await res.json();
            if (!res.ok) {
                showToast(data.error || "Failed to save changes.", true);
                return;
            }
            document.getElementById("edit-modal").classList.add("hidden");
            await refreshAllData();
            showToast(recId ? `Record ${recId} updated.` : `Record ${data.record.record_id} added.`);
        } catch {
            showToast("Network error while saving record.", true);
        }
    });

    // Save Maintenance Update Modal
    document.getElementById("maint-update-form").addEventListener("submit", async (e) => {
        e.preventDefault();
        const recId = document.getElementById("maint-record-id").value;
        const f = getFilterParams();
        const payload = {
            maintenance_status: document.getElementById("maint-edit-status").value,
            maintenance_date: document.getElementById("maint-edit-date").value,
            maintenance_description: document.getElementById("maint-edit-desc").value.trim(),
            filter_product: f.product,
            filter_machine: f.machine,
            filter_shift: f.shift,
            filter_date_from: f.date_from,
            filter_date_to: f.date_to,
        };

        try {
            const res = await fetch(`/api/records/${encodeURIComponent(recId)}`, {
                method: "PUT",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(payload),
            });
            const data = await res.json();
            if (!res.ok) {
                showToast(data.error || "Failed to update maintenance.", true);
                return;
            }
            document.getElementById("maint-modal").classList.add("hidden");
            await refreshAllData();
            showToast(`Maintenance log updated for ${recId}.`);
        } catch {
            showToast("Network error while updating maintenance.", true);
        }
    });

    // Close modals
    document.querySelectorAll("[data-close-modal]").forEach((btn) => {
        btn.addEventListener("click", () => {
            document.getElementById(btn.dataset.closeModal).classList.add("hidden");
        });
    });

    // Alerts filter
    document.getElementById("alert-type-filter").addEventListener("change", renderAlertsSection);

    // Reports export & print
    document.getElementById("btn-export-records").addEventListener("click", () => {
        window.location.href = "/api/export/records";
        showToast("Downloading manufacturing_records.csv...");
    });
    document.getElementById("btn-export-analysis").addEventListener("click", () => {
        window.location.href = "/api/export/analysis";
        showToast("Downloading energy_analysis_report.csv...");
    });
    document.getElementById("btn-print-report").addEventListener("click", () => {
        window.print();
    });

    // Reset Demo Data
    document.getElementById("sidebar-reset-btn").addEventListener("click", handleResetDemo);
}

window.addEventListener("DOMContentLoaded", () => {
    document.getElementById("calc-date").value = "2026-11-26";
    autofillCalcIntervals();
    bindEvents();
    refreshAllData();
});
