// Agent Test Harness Client UI Logic with Categories & Labels & Farm Setups
let currentCases = [];
let allCategories = [];
let allLabels = [];
let allFarms = [];
let activeCaseId = null;
let activeCategory = "all";
let activeLabel = "all";
let searchQuery = "";
let currentTab = "tests";

// DOM Elements
const tabTests = document.getElementById("tabTests");
const tabConnectors = document.getElementById("tabConnectors");
const tabFindings = document.getElementById("tabFindings");
const tabFarms = document.getElementById("tabFarms");
const tabRag = document.getElementById("tabRag");
const viewTests = document.getElementById("viewTests");
const viewConnectors = document.getElementById("viewConnectors");
const viewFindings = document.getElementById("viewFindings");
const viewFarms = document.getElementById("viewFarms");
const viewRag = document.getElementById("viewRag");
const connectorGrid = document.getElementById("connectorGrid");
const inputConnectorSearch = document.getElementById("inputConnectorSearch");
const btnRunAllConnectors = document.getElementById("btnRunAllConnectors");
const btnConnFilterAll = document.getElementById("btnConnFilterAll");
const btnConnFilterWithTests = document.getElementById("btnConnFilterWithTests");
const btnConnFilterHappy = document.getElementById("btnConnFilterHappy");
const btnConnFilterError = document.getElementById("btnConnFilterError");
const btnConnFilterMulti = document.getElementById("btnConnFilterMulti");
let activeFindingPriorityFilter = "all";
let expandedConnectors = new Set();
const findingsList = document.getElementById("findingsList");
const btnExportFindings = document.getElementById("btnExportFindings");
const findingStatTotal = document.getElementById("findingStatTotal");
const findingStatP0 = document.getElementById("findingStatP0");
const findingStatP1 = document.getElementById("findingStatP1");
const findingStatP2 = document.getElementById("findingStatP2");
const findingStatOpen = document.getElementById("findingStatOpen");
const findingStatResolved = document.getElementById("findingStatResolved");
const findingFilterP0 = document.getElementById("findingFilterP0");
const findingFilterP1 = document.getElementById("findingFilterP1");
const findingFilterP2 = document.getElementById("findingFilterP2");
const btnFilterAll = document.getElementById("btnFilterAll");
const btnFilterPassed = document.getElementById("btnFilterPassed");
const btnFilterFailed = document.getElementById("btnFilterFailed");
const farmGrid = document.getElementById("farmGrid");
const btnRunAllFarms = document.getElementById("btnRunAllFarms");
const btnRunRagBenchmark = document.getElementById("btnRunRagBenchmark");
const btnInspectQuery = document.getElementById("btnInspectQuery");
const inputRagQuery = document.getElementById("inputRagQuery");
const metricMrr = document.getElementById("metricMrr");
const metricP1 = document.getElementById("metricP1");
const metricP3 = document.getElementById("metricP3");
const metricFp = document.getElementById("metricFp");
const telStems = document.getElementById("telStems");
const telFts = document.getElementById("telFts");
const telStopwords = document.getElementById("telStopwords");
const queryHitsList = document.getElementById("queryHitsList");
const ragSufficiencyVerdict = document.getElementById("ragSufficiencyVerdict");
const ragSufficiencySummary = document.getElementById("ragSufficiencySummary");
const ragWeaknessesList = document.getElementById("ragWeaknessesList");
const ragBatteryStatus = document.getElementById("ragBatteryStatus");
const ragBenchmarkTableBody = document.getElementById("ragBenchmarkTableBody");
const selAiMode = document.getElementById("selAiMode");
const selConnMode = document.getElementById("selConnMode");
const inputDeepseekKey = document.getElementById("inputDeepseekKey");
const groupDeepseekKey = document.getElementById("groupDeepseekKey");
const btnRunAll = document.getElementById("btnRunAll");
const btnOpenImport = document.getElementById("btnOpenImport");
const btnCloseImport = document.getElementById("btnCloseImport");
const importModal = document.getElementById("importModal");
const categoryBar = document.getElementById("categoryBar");
const labelChips = document.getElementById("labelChips");
const inputSearch = document.getElementById("inputSearch");
const caseList = document.getElementById("caseList");
const caseCount = document.getElementById("caseCount");
const statTotal = document.getElementById("statTotal");
const statPassed = document.getElementById("statPassed");
const statFailed = document.getElementById("statFailed");
const statFilter = document.getElementById("statFilter");
const btnAutoTagAll = document.getElementById("btnAutoTagAll");
const emptyState = document.getElementById("emptyState");
const caseDetail = document.getElementById("caseDetail");
const detTitle = document.getElementById("detTitle");
const detMeta = document.getElementById("detMeta");
const detDesc = document.getElementById("detDesc");
const detTask = document.getElementById("detTask");
const detDuration = document.getElementById("detDuration");
const detOutput = document.getElementById("detOutput");
const assertList = document.getElementById("assertList");
const stepTimeline = document.getElementById("stepTimeline");
const btnRunSingle = document.getElementById("btnRunSingle");
const btnAutoTagSingle = document.getElementById("btnAutoTagSingle");
const selCaseCategory = document.getElementById("selCaseCategory");
const caseTagList = document.getElementById("caseTagList");
const inputNewTag = document.getElementById("inputNewTag");
const btnAddTag = document.getElementById("btnAddTag");
const inputRunId = document.getElementById("inputRunId");
const btnDoCapture = document.getElementById("btnDoCapture");
const recentDbRuns = document.getElementById("recentDbRuns");
const btnThemeToggle = document.getElementById("btnThemeToggle");

// Theme Switcher & Persistence
function applyTheme(theme) {
  if (theme === "light") {
    document.documentElement.setAttribute("data-theme", "light");
    if (btnThemeToggle) {
      btnThemeToggle.textContent = "🌙";
      btnThemeToggle.title = "Switch to Dark Theme";
    }
  } else {
    document.documentElement.removeAttribute("data-theme");
    if (btnThemeToggle) {
      btnThemeToggle.textContent = "☀️";
      btnThemeToggle.title = "Switch to Light Theme";
    }
  }
}

const savedTheme = localStorage.getItem("harness_theme") || "dark";
applyTheme(savedTheme);

if (btnThemeToggle) {
  btnThemeToggle.addEventListener("click", () => {
    const isLight = document.documentElement.getAttribute("data-theme") === "light";
    const nextTheme = isLight ? "dark" : "light";
    localStorage.setItem("harness_theme", nextTheme);
    applyTheme(nextTheme);
  });
}

// AI Mode toggle
selAiMode.addEventListener("change", () => {
  groupDeepseekKey.style.display = selAiMode.value === "deepseek" ? "flex" : "none";
});

// Load saved key from localStorage
if (localStorage.getItem("harness_deepseek_key")) {
  inputDeepseekKey.value = localStorage.getItem("harness_deepseek_key");
}
inputDeepseekKey.addEventListener("input", () => {
  localStorage.setItem("harness_deepseek_key", inputDeepseekKey.value);
});

// Search input
inputSearch.addEventListener("input", () => {
  searchQuery = inputSearch.value.trim().toLowerCase();
  renderSidebar();
  updateRunButtonText();
});

// Fetch Categories & Labels
async function fetchMetadata() {
  try {
    const [catRes, lblRes] = await Promise.all([
      fetch("/api/categories"),
      fetch("/api/labels")
    ]);
    allCategories = await catRes.json();
    allLabels = await lblRes.json();
    renderCategoryBar();
    renderLabelChips();
  } catch (err) {
    console.error("Failed to fetch metadata:", err);
  }
}

// Category Search Modal Elements
const btnOpenCategoryModal = document.getElementById("btnOpenCategoryModal");
const modalCategorySearch = document.getElementById("modalCategorySearch");
const btnCloseCategoryModal = document.getElementById("btnCloseCategoryModal");
const inputCategoryModalSearch = document.getElementById("inputCategoryModalSearch");
const modalCategoryList = document.getElementById("modalCategoryList");
const badgeAllCategoriesCount = document.getElementById("badgeAllCategoriesCount");

if (btnOpenCategoryModal && modalCategorySearch) {
  btnOpenCategoryModal.addEventListener("click", () => {
    modalCategorySearch.classList.add("open");
    if (inputCategoryModalSearch) {
      inputCategoryModalSearch.value = "";
      setTimeout(() => inputCategoryModalSearch.focus(), 50);
    }
    renderCategoryModalList();
  });
}

if (btnCloseCategoryModal && modalCategorySearch) {
  btnCloseCategoryModal.addEventListener("click", () => {
    modalCategorySearch.classList.remove("open");
  });
}

if (modalCategorySearch) {
  modalCategorySearch.addEventListener("click", (e) => {
    if (e.target === modalCategorySearch) {
      modalCategorySearch.classList.remove("open");
    }
  });
}

if (inputCategoryModalSearch) {
  inputCategoryModalSearch.addEventListener("input", () => {
    renderCategoryModalList(inputCategoryModalSearch.value.trim().toLowerCase());
  });
}

function renderCategoryModalList(query = "") {
  if (!modalCategoryList) return;
  modalCategoryList.innerHTML = "";

  const filtered = allCategories.filter(cat => {
    if (!query) return true;
    return cat.name.toLowerCase().includes(query) || cat.id.toLowerCase().includes(query) || (cat.icon && cat.icon.includes(query));
  });

  if (filtered.length === 0) {
    modalCategoryList.innerHTML = `<div style="grid-column: 1/-1; padding: 30px; text-align: center; color: var(--text-muted);">No categories matching "${escapeHtml(query)}"</div>`;
    return;
  }

  // All Tests Option first
  if (!query || "all".includes(query) || "всі".includes(query) || "тест".includes(query)) {
    const allCard = document.createElement("div");
    allCard.className = `cat-modal-card ${activeCategory === 'all' ? 'active' : ''}`;
    allCard.innerHTML = `
      <div class="cat-modal-card-title">
        <span>⚡ All Tests</span>
      </div>
      <span class="badge-pill badge-idle">${currentCases.length}</span>
    `;
    allCard.addEventListener("click", () => {
      activeCategory = "all";
      modalCategorySearch.classList.remove("open");
      renderCategoryBar();
      renderSidebar();
      updateStats();
    });
    modalCategoryList.appendChild(allCard);
  }

  filtered.forEach(cat => {
    const catCases = currentCases.filter(c => (c.category || "general").toLowerCase() === cat.id.toLowerCase());
    const hasFail = catCases.some(c => c.last_result && c.last_result.status !== "passed");
    const hasPass = catCases.some(c => c.last_result && c.last_result.status === "passed");
    const dot = hasFail ? "🔴" : (hasPass ? "🟢" : "⚪");

    const card = document.createElement("div");
    card.className = `cat-modal-card ${activeCategory === cat.id ? 'active' : ''}`;
    card.innerHTML = `
      <div class="cat-modal-card-title">
        <span>${dot}</span>
        <span>${cat.icon || '🏷️'}</span>
        <span>${escapeHtml(cat.name)}</span>
      </div>
      <span class="badge-pill ${hasFail ? 'badge-failed' : 'badge-idle'}">${cat.count}</span>
    `;
    card.addEventListener("click", () => {
      activeCategory = cat.id;
      modalCategorySearch.classList.remove("open");
      renderCategoryBar();
      renderSidebar();
      updateStats();
    });
    modalCategoryList.appendChild(card);
  });
}

// Reports & Research Library Modal
const btnOpenReportsModal = document.getElementById("btnOpenReportsModal");
const modalReportsLibrary = document.getElementById("modalReportsLibrary");
const btnCloseReportsModal = document.getElementById("btnCloseReportsModal");
const inputReportsSearch = document.getElementById("inputReportsSearch");
const reportsLibraryList = document.getElementById("reportsLibraryList");
const badgeReportsCount = document.getElementById("badgeReportsCount");

let allReports = [];

async function fetchReports() {
  try {
    const res = await fetch("/api/reports");
    if (!res.ok) return;
    const data = await res.json();
    allReports = data.reports || [];
    if (badgeReportsCount) {
      badgeReportsCount.textContent = allReports.length;
    }
    renderReportsList();
  } catch (err) {
    console.error("Failed to fetch reports registry:", err);
  }
}

function renderReportsList(query = "") {
  if (!reportsLibraryList) return;
  reportsLibraryList.innerHTML = "";

  const filtered = allReports.filter(rep => {
    if (!query) return true;
    const q = query.toLowerCase();
    const titleMatch = (rep.title || "").toLowerCase().includes(q);
    const descMatch = (rep.summary || rep.subtitle || rep.description || "").toLowerCase().includes(q);
    const catMatch = (rep.category || rep.topic || "").toLowerCase().includes(q);
    const tagMatch = (rep.tags || []).some(t => t.toLowerCase().includes(q));
    return titleMatch || descMatch || catMatch || tagMatch;
  });

  if (filtered.length === 0) {
    reportsLibraryList.innerHTML = `
      <div style="padding: 40px 20px; text-align: center; color: var(--text-muted);">
        <div style="font-size: 28px; margin-bottom: 8px;">🔍</div>
        <div style="font-size: 14px; font-weight: 600;">No matching reports found</div>
        <div style="font-size: 12px; margin-top: 4px;">Try searching for "architecture", "deepseek", "skills", or "blueprint".</div>
      </div>
    `;
    return;
  }

  filtered.forEach(rep => {
    const card = document.createElement("div");
    card.className = "report-card";

    const tagsHtml = (rep.tags || []).map(t => `<span class="report-tag">#${escapeHtml(t)}</span>`).join("");
    const categoryName = rep.category || rep.topic || "Research";
    const badgeText = rep.badge || rep.status || "";
    const descriptionText = rep.summary || rep.subtitle || rep.description || "";
    const readTimeText = rep.read_time ? ` · ⏱️ ${escapeHtml(rep.read_time)}` : "";

    card.innerHTML = `
      <div class="report-card-top">
        <div class="report-card-identity">
          <div class="report-card-icon">${rep.icon || "📑"}</div>
          <div>
            <div class="report-card-title">
              <span>${escapeHtml(rep.title)}</span>
              ${badgeText ? `<span class="badge-pill badge-passed" style="font-size: 10px; font-weight: 700; text-transform: uppercase;">${escapeHtml(badgeText)}</span>` : ""}
            </div>
            <div class="report-card-desc">${escapeHtml(descriptionText)}</div>
          </div>
        </div>
        <div class="report-open-action">
          <span>Read Report</span> ↗
        </div>
      </div>
      <div class="report-card-meta">
        <div class="report-card-tags">
          <span style="font-size: 11px; color: var(--text-muted); font-weight: 700; margin-right: 2px;">🏷️ ${escapeHtml(categoryName)}:</span>
          ${tagsHtml}
        </div>
        <div class="report-date-badge">📅 ${escapeHtml(rep.date || "2026-11-03")}${readTimeText}</div>
      </div>
    `;

    card.addEventListener("click", () => {
      if (rep.url) {
        window.open(rep.url, "_blank");
      }
    });

    reportsLibraryList.appendChild(card);
  });
}

if (btnOpenReportsModal && modalReportsLibrary) {
  btnOpenReportsModal.addEventListener("click", () => {
    modalReportsLibrary.classList.add("open");
    if (inputReportsSearch) {
      inputReportsSearch.value = "";
      setTimeout(() => inputReportsSearch.focus(), 50);
    }
    renderReportsList();
  });
}

if (btnCloseReportsModal && modalReportsLibrary) {
  btnCloseReportsModal.addEventListener("click", () => {
    modalReportsLibrary.classList.remove("open");
  });
}

if (modalReportsLibrary) {
  modalReportsLibrary.addEventListener("click", (e) => {
    if (e.target === modalReportsLibrary) {
      modalReportsLibrary.classList.remove("open");
    }
  });
}

if (inputReportsSearch) {
  inputReportsSearch.addEventListener("input", () => {
    renderReportsList(inputReportsSearch.value.trim());
  });
}

function renderCategoryBar() {
  if (!categoryBar) return;
  categoryBar.innerHTML = "";
  if (badgeAllCategoriesCount) {
    badgeAllCategoriesCount.textContent = allCategories.length;
  }
  
  // "All" Pill
  const allCount = currentCases.length;
  const allHasFail = currentCases.some(c => c.last_result && c.last_result.status !== "passed");
  const allHasPass = currentCases.some(c => c.last_result && c.last_result.status === "passed");
  const allDot = allHasFail ? "🔴" : (allHasPass ? "🟢" : "⚪");

  const allPill = document.createElement("div");
  allPill.className = `cat-pill ${activeCategory === "all" ? "active" : ""}`;
  allPill.innerHTML = `<span>${allDot} ⚡ All Tests</span> <span class="badge-count">${allCount}</span>`;
  allPill.addEventListener("click", () => {
    activeCategory = "all";
    renderCategoryBar();
    renderSidebar();
    updateStats();
  });
  categoryBar.appendChild(allPill);

  // Show top categories (first 7 by count / failing)
  // Ensure currently activeCategory is always shown even if not in top 7!
  const sorted = [...allCategories].sort((a, b) => (b.count || 0) - (a.count || 0));
  const topCategories = sorted.slice(0, 7);

  if (activeCategory !== "all" && !topCategories.some(c => c.id === activeCategory)) {
    const actCatObj = allCategories.find(c => c.id === activeCategory);
    if (actCatObj) topCategories.unshift(actCatObj);
  }

  topCategories.forEach(cat => {
    if (cat.count === 0 && activeCategory !== cat.id) return;
    const catCases = currentCases.filter(c => (c.category || "general").toLowerCase() === cat.id.toLowerCase());
    const hasFail = catCases.some(c => c.last_result && c.last_result.status !== "passed");
    const hasPass = catCases.some(c => c.last_result && c.last_result.status === "passed");
    const dot = hasFail ? "🔴" : (hasPass ? "🟢" : "⚪");

    const pill = document.createElement("div");
    pill.className = `cat-pill ${activeCategory === cat.id ? "active" : ""}`;
    pill.innerHTML = `<span>${dot} ${cat.icon} ${escapeHtml(cat.name)}</span> <span class="badge-count">${cat.count}</span>`;
    pill.addEventListener("click", () => {
      activeCategory = (activeCategory === cat.id) ? "all" : cat.id;
      renderCategoryBar();
      renderSidebar();
      updateStats();
    });
    categoryBar.appendChild(pill);
  });
}

function renderLabelChips() {
  labelChips.innerHTML = "";
  if (!allLabels.length) {
    labelChips.innerHTML = `<span style="font-size: 11px; color: var(--text-dim);">No tags yet</span>`;
    return;
  }

  allLabels.forEach(lbl => {
    const chip = document.createElement("div");
    chip.className = `label-chip ${activeLabel === lbl.name ? "active" : ""}`;
    chip.innerHTML = `#${escapeHtml(lbl.name)} <span style="font-size: 9px; opacity: 0.7;">(${lbl.count})</span>`;
    chip.addEventListener("click", () => {
      activeLabel = (activeLabel === lbl.name) ? "all" : lbl.name;
      renderLabelChips();
      renderSidebar();
      updateStats();
    });
    labelChips.appendChild(chip);
  });
}

// Fetch Usecases
async function fetchUsecases() {
  try {
    const res = await fetch("/api/usecases");
    currentCases = await res.json();
    await fetchMetadata();
    renderSidebar();
    updateStats();
    if (activeCaseId) {
      selectCase(activeCaseId);
    } else if (currentCases.length > 0) {
      selectCase(currentCases[0].id);
    }
  } catch (err) {
    console.error("Failed to load usecases:", err);
  }
}

let activeStatusFilter = "all"; // "all" | "passed" | "failed"

if (btnFilterAll) btnFilterAll.addEventListener("click", () => { activeStatusFilter = "all"; renderSidebar(); updateStats(); });
if (btnFilterPassed) btnFilterPassed.addEventListener("click", () => { activeStatusFilter = "passed"; renderSidebar(); updateStats(); });
if (btnFilterFailed) btnFilterFailed.addEventListener("click", () => { activeStatusFilter = "failed"; renderSidebar(); updateStats(); });

function getFilteredCases() {
  return currentCases.filter(c => {
    if (activeStatusFilter === "passed") {
      if (!c.last_result || c.last_result.status !== "passed") return false;
    } else if (activeStatusFilter === "failed") {
      if (!c.last_result || c.last_result.status === "passed") return false;
    }

    if (activeCategory !== "all" && (c.category || "general").toLowerCase() !== activeCategory.toLowerCase()) {
      return false;
    }
    if (activeLabel !== "all") {
      const labels = (c.labels || []).map(l => l.toLowerCase());
      if (!labels.includes(activeLabel.toLowerCase())) return false;
    }
    if (searchQuery) {
      const combined = `${c.name} ${c.description || ''} ${c.task || ''} ${c.agent || ''} ${(c.labels || []).join(' ')}`.toLowerCase();
      if (!combined.includes(searchQuery)) return false;
    }
    return true;
  });
}

function updateStats() {
  const filtered = getFilteredCases();
  statTotal.textContent = currentCases.length;
  caseCount.textContent = `${filtered.length} of ${currentCases.length} items`;
  
  let filterText = "All";
  if (activeCategory !== "all" && activeLabel !== "all") {
    filterText = `${activeCategory} + #${activeLabel}`;
  } else if (activeCategory !== "all") {
    filterText = activeCategory;
  } else if (activeLabel !== "all") {
    filterText = `#${activeLabel}`;
  }
  statFilter.textContent = filterText;

  let passed = 0;
  let failed = 0;
  currentCases.forEach(c => {
    if (c.last_result) {
      if (c.last_result.status === "passed") passed++;
      else failed++;
    }
  });
  statPassed.textContent = passed;
  statFailed.textContent = failed;

  // Real-Time Health Meter
  const totalExecuted = passed + failed;
  const healthPctEl = document.getElementById("healthPct");
  const healthFillEl = document.getElementById("healthFill");
  if (healthPctEl && healthFillEl) {
    if (totalExecuted === 0) {
      healthPctEl.textContent = "100%";
      healthPctEl.style.color = "var(--text-muted)";
      healthFillEl.style.width = "100%";
      healthFillEl.style.background = "var(--border)";
    } else {
      const pct = Math.round((passed / totalExecuted) * 100);
      healthPctEl.textContent = `${pct}%`;
      healthPctEl.style.color = pct === 100 ? "var(--accent-green)" : (pct >= 80 ? "var(--accent-yellow)" : "var(--accent-red)");
      healthFillEl.style.width = `${pct}%`;
      healthFillEl.style.background = pct === 100 ? "var(--accent-green)" : (pct >= 80 ? "var(--accent-yellow)" : "var(--accent-red)");
    }
  }

  // Refresh category dots when stats update
  renderCategoryBar();

  updateRunButtonText();
}

function updateRunButtonText() {
  const filtered = getFilteredCases();
  if (activeCategory !== "all" || activeLabel !== "all" || searchQuery) {
    btnRunAll.textContent = `▶ Run Filtered (${filtered.length})`;
  } else {
    btnRunAll.textContent = `▶ Run All (${currentCases.length})`;
  }
}

function renderSidebar() {
  caseList.innerHTML = "";
  const filtered = getFilteredCases();

  if (filtered.length === 0) {
    caseList.innerHTML = `<div style="padding: 24px; text-align: center; color: var(--text-muted); font-size: 13px;">No test cases match filter.</div>`;
    return;
  }

  filtered.forEach(c => {
    const item = document.createElement("div");
    item.className = `case-item ${c.id === activeCaseId ? "active" : ""}`;
    
    let badgeClass = "badge-idle";
    let badgeText = "IDLE";
    if (c.last_result) {
      if (c.last_result.status === "passed") {
        badgeClass = "badge-passed";
        badgeText = "PASSED";
      } else {
        badgeClass = "badge-failed";
        badgeText = "FAILED";
      }
    }

    const tagsHtml = (c.labels || []).slice(0, 3).map(l => `<span class="tag-badge">#${escapeHtml(l)}</span>`).join("");
    const moreTags = (c.labels || []).length > 3 ? `<span class="tag-badge">+${c.labels.length - 3}</span>` : "";

    item.innerHTML = `
      <div class="case-top">
        <span class="case-title">${escapeHtml(c.name)}</span>
        <span class="badge-pill ${badgeClass}">${badgeText}</span>
      </div>
      <div class="case-meta">
        <span>🤖 ${escapeHtml(c.agent)}</span>
        <span>${c.assertions_count} asserts</span>
        ${c.last_result ? `<span>⏱ ${c.last_result.duration_ms}ms</span>` : ""}
      </div>
      <div class="card-tags">
        <span class="category-badge">${escapeHtml(c.category || 'general')}</span>
        ${tagsHtml}
        ${moreTags}
      </div>
    `;
    item.addEventListener("click", () => selectCase(c.id));
    caseList.appendChild(item);
  });
}

async function selectCase(id) {
  activeCaseId = id;
  renderSidebar();

  const found = currentCases.find(c => c.id === id);
  if (!found) return;

  emptyState.style.display = "none";
  caseDetail.style.display = "flex";

  detTitle.textContent = found.name;
  detMeta.textContent = `ID: ${found.id} · Agent: ${found.agent} · Category: ${found.category || "general"}`;
  detDesc.textContent = found.description || "No description provided.";
  detTask.textContent = found.task || found.text;

  // Set category dropdown value
  selCaseCategory.value = found.category || "general";

  // Render tag items
  renderCaseTags(found.labels || []);

  renderResultView(found.last_result);
}

function renderCaseTags(labels) {
  caseTagList.innerHTML = "";
  labels.forEach(lbl => {
    const item = document.createElement("div");
    item.className = "tag-item";
    item.innerHTML = `
      <span>#${escapeHtml(lbl)}</span>
      <span class="tag-remove-btn" title="Remove tag">✕</span>
    `;
    item.querySelector(".tag-remove-btn").addEventListener("click", async () => {
      await updateTagsOnServer(activeCaseId, { remove_labels: [lbl] });
    });
    caseTagList.appendChild(item);
  });
}

// Category dropdown change
selCaseCategory.addEventListener("change", async () => {
  if (!activeCaseId) return;
  const newCat = selCaseCategory.value;
  await updateTagsOnServer(activeCaseId, { category: newCat });
});

// Add tag button
btnAddTag.addEventListener("click", async () => {
  if (!activeCaseId) return;
  const val = inputNewTag.value.trim().toLowerCase();
  if (!val) return;
  await updateTagsOnServer(activeCaseId, { add_labels: [val] });
  inputNewTag.value = "";
});

inputNewTag.addEventListener("keydown", async (e) => {
  if (e.key === "Enter") {
    e.preventDefault();
    btnAddTag.click();
  }
});

// AI Auto-tag single usecase
btnAutoTagSingle.addEventListener("click", async () => {
  if (!activeCaseId) return;
  btnAutoTagSingle.disabled = true;
  btnAutoTagSingle.textContent = "🪄 Tagging...";
  try {
    const res = await fetch(`/api/usecases/${activeCaseId}/auto_tag`, { method: "POST" });
    const data = await res.json();
    if (data.ok) {
      await fetchUsecases();
      selectCase(activeCaseId);
    }
  } catch (err) {
    alert("Auto-tag failed: " + err);
  } finally {
    btnAutoTagSingle.disabled = false;
    btnAutoTagSingle.textContent = "🪄 AI Tag";
  }
});

// AI Auto-tag all usecases
btnAutoTagAll.addEventListener("click", async () => {
  if (!confirm("Run smart AI categorization across all test fixtures?")) return;
  btnAutoTagAll.disabled = true;
  btnAutoTagAll.textContent = "⏳ Tagging...";
  try {
    const res = await fetch("/api/auto_tag_all", { method: "POST" });
    const data = await res.json();
    alert(`Auto-tagged ${data.updated_count} of ${data.total} usecases.`);
    await fetchUsecases();
  } catch (err) {
    alert("Auto-tag all failed: " + err);
  } finally {
    btnAutoTagAll.disabled = false;
    btnAutoTagAll.textContent = "🪄 AI Auto-Tag All";
  }
});

async function updateTagsOnServer(caseId, payload) {
  try {
    const res = await fetch(`/api/usecases/${caseId}/tags`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });
    const data = await res.json();
    if (data.ok) {
      const c = currentCases.find(x => x.id === caseId);
      if (c && data.usecase) {
        c.category = data.usecase.category;
        c.labels = data.usecase.labels;
      }
      await fetchMetadata();
      renderSidebar();
      if (activeCaseId === caseId) {
        renderCaseTags(c.labels || []);
        detMeta.textContent = `ID: ${c.id} · Agent: ${c.agent} · Category: ${c.category || "general"}`;
      }
    }
  } catch (err) {
    alert("Failed to update tags: " + err);
  }
}

function renderResultView(res) {
  assertList.innerHTML = "";
  stepTimeline.innerHTML = "";
  detOutput.textContent = "";

  const cardSuggestions = document.getElementById("cardSuggestions");
  const suggestionsList = document.getElementById("suggestionsList");
  const cardContextMetrics = document.getElementById("cardContextMetrics");
  const contextMetricsBody = document.getElementById("contextMetricsBody");
  const detContextSaturation = document.getElementById("detContextSaturation");

  if (!res) {
    if (cardSuggestions) cardSuggestions.style.display = "none";
    if (cardContextMetrics) cardContextMetrics.style.display = "none";
    detDuration.textContent = "Not executed yet";
    assertList.innerHTML = `<div style="font-size: 13px; color: var(--text-muted);">Click <strong>▶ Run This Test</strong> to execute.</div>`;
    stepTimeline.innerHTML = `<div style="font-size: 13px; color: var(--text-muted);">No trace steps recorded.</div>`;
    detOutput.textContent = "(No execution output yet)";
    return;
  }

  detDuration.textContent = `Duration: ${res.duration_ms} ms · Status: ${res.status.toUpperCase()} · Turns: ${res.turns_count || 1}`;
  detOutput.textContent = res.output_text || "(No output text)";

  // Render Context Budget & Token Telemetry
  if (res.context_metrics && cardContextMetrics && contextMetricsBody) {
    const cm = res.context_metrics;
    cardContextMetrics.style.display = "block";
    const satColor = cm.saturation_pct > 70 ? "var(--accent-red)" : (cm.saturation_pct > 40 ? "var(--accent-yellow)" : "var(--accent-green)");
    if (detContextSaturation) {
      detContextSaturation.textContent = `${cm.saturation_pct}% of 80k Budget`;
      detContextSaturation.style.color = satColor;
      detContextSaturation.style.borderColor = satColor;
    }

    const wasteHtml = (cm.waste_flags && cm.waste_flags.length > 0)
      ? `<div style="display: flex; gap: 6px; flex-wrap: wrap; margin-top: 10px;">
           ${cm.waste_flags.map(f => `<span class="waste-flag-tag">⚠️ ${escapeHtml(f)}</span>`).join("")}
         </div>`
      : "";

    const recsHtml = (cm.recommendations && cm.recommendations.length > 0)
      ? `<div class="context-recs-wrap">
           ${cm.recommendations.map(r => `<div class="context-rec-item">💡 ${escapeHtml(r)}</div>`).join("")}
         </div>`
      : "";

    contextMetricsBody.innerHTML = `
      <div class="context-telemetry-grid">
        <div class="context-stat-box">
          <div class="context-stat-label">Total Tokens</div>
          <div class="context-stat-val">${(cm.total_tokens || 0).toLocaleString()}</div>
          <div class="context-stat-sub">In: <strong>${cm.total_input_tokens}</strong> · Out: <strong>${cm.total_output_tokens}</strong></div>
        </div>
        <div class="context-stat-box">
          <div class="context-stat-label">System Prompt</div>
          <div class="context-stat-val">${(cm.system_prompt_tokens || 0).toLocaleString()} <span style="font-size: 11px; opacity: 0.7;">tok</span></div>
          <div class="context-stat-sub">Tools Schema: <strong>${cm.tools_schema_tokens}</strong> tok</div>
        </div>
        <div class="context-stat-box">
          <div class="context-stat-label">Dialogue & Memory</div>
          <div class="context-stat-val">${((cm.history_tokens || 0) + (cm.memory_tokens || 0)).toLocaleString()} <span style="font-size: 11px; opacity: 0.7;">tok</span></div>
          <div class="context-stat-sub">User: <strong>${cm.user_input_tokens}</strong> · RAG: <strong>${cm.memory_tokens}</strong> tok</div>
        </div>
        <div class="context-stat-box">
          <div class="context-stat-label">Estimated Cost</div>
          <div class="context-stat-val" style="color: var(--accent-green);">$${(cm.cost_usd_deepseek || 0).toFixed(6)}</div>
          <div class="context-stat-sub">Claude est: <strong>$${(cm.cost_usd_claude || 0).toFixed(5)}</strong></div>
        </div>
      </div>
      ${wasteHtml}
      ${recsHtml}
    `;
  } else {
    if (cardContextMetrics) cardContextMetrics.style.display = "none";
  }

  // Render AI Suggestions if available
  if (cardSuggestions && suggestionsList) {
    if (res.suggestions && res.suggestions.length > 0) {
      cardSuggestions.style.display = "flex";
      suggestionsList.innerHTML = "";
      res.suggestions.forEach(s => {
        const item = document.createElement("div");
        item.className = `suggestion-item severity-${s.severity || 'warning'}`;
        const patchHtml = s.patch ? `<div class="suggestion-patch">${escapeHtml(s.patch)}</div>` : "";
        item.innerHTML = `
          <div class="suggestion-header">
            <div>
              <strong style="color: ${s.severity === 'critical' ? 'var(--accent-red)' : 'var(--accent-yellow)'}">[${escapeHtml((s.category || 'DIAGNOSTIC').toUpperCase())}]</strong>
              <span style="font-weight: 600; margin-left: 6px;">${escapeHtml(s.issue)}</span>
            </div>
            <span class="badge-pill badge-${s.severity === 'critical' ? 'failed' : 'idle'}">${escapeHtml((s.severity || 'info').toUpperCase())}</span>
          </div>
          <div style="color: var(--text-muted); font-size: 12px; margin-bottom: 4px;">Impact: ${escapeHtml(s.impact || '')}</div>
          <div style="font-size: 13px;">💡 Fix: <strong>${escapeHtml(s.suggested_fix || '')}</strong></div>
          ${patchHtml}
        `;
        suggestionsList.appendChild(item);
      });
    } else {
      cardSuggestions.style.display = "none";
    }
  }

  // If run had an error or stopped, show a prominent banner
  if (res.error) {
    const errBanner = document.createElement("div");
    errBanner.style.cssText = "background: rgba(239, 68, 68, 0.15); border: 1px solid rgba(239, 68, 68, 0.4); border-radius: 6px; padding: 12px 16px; margin-bottom: 14px; color: #fca5a5; font-size: 13px; line-height: 1.5;";
    errBanner.innerHTML = `<strong style="color: #ef4444;">❌ Execution Error:</strong> ${escapeHtml(res.error)}`;
    assertList.appendChild(errBanner);
  }

  // Render Assertions
  (res.assertions || []).forEach(a => {
    const row = document.createElement("div");
    row.className = "assert-row";
    const pass = a.passed;
    if (!pass) {
      row.style.background = "rgba(239, 68, 68, 0.08)";
      row.style.border = "1px solid rgba(239, 68, 68, 0.25)";
      row.style.borderRadius = "4px";
      row.style.padding = "6px 8px";
    }
    row.innerHTML = `
      <span class="assert-icon ${pass ? 'pass' : 'fail'}">${pass ? '✓' : '✗'}</span>
      <strong style="color: ${pass ? 'var(--accent-green)' : 'var(--accent-red)'}">[${a.type}]</strong>
      <span>${escapeHtml(a.target)}:</span>
      <span style="color: ${pass ? 'var(--text-muted)' : '#fca5a5'}; font-weight: ${pass ? 'normal' : '600'};">${escapeHtml(a.details || '')}</span>
    `;
    assertList.appendChild(row);
  });

  // Render Trace Steps with Turn Headers
  let lastTurn = null;
  (res.steps || []).forEach(s => {
    if (s.turn_num && s.turn_num !== lastTurn) {
      lastTurn = s.turn_num;
      const turnHdr = document.createElement("div");
      turnHdr.className = "timeline-turn-header";
      turnHdr.innerHTML = `👤 Turn #${lastTurn} Sequence`;
      stepTimeline.appendChild(turnHdr);
    }

    const item = document.createElement("div");
    item.className = `timeline-item kind-${s.kind}`;
    
    let dataSnippet = "";
    if (s.data) {
      dataSnippet = `<div class="tl-data">${escapeHtml(typeof s.data === 'string' ? s.data : JSON.stringify(s.data, null, 2))}</div>`;
    }

    let timingBadge = s.duration_ms ? `<span class="tl-timing-badge">(${s.duration_ms}ms)</span>` : "";
    let tokenBadge = (s.tokens_in || s.tokens_out) ? `<span class="tl-token-badge">⚡ In: ${s.tokens_in || 0} | Out: ${s.tokens_out || 0} tok</span>` : "";

    item.innerHTML = `
      <div class="tl-header">
        <span>Step #${s.step_num} · <strong>${s.kind}</strong>${timingBadge}${tokenBadge}</span>
      </div>
      <div class="tl-summary">${escapeHtml(s.summary)}</div>
      ${dataSnippet}
    `;
    stepTimeline.appendChild(item);
  });
}

function getRunConfig() {
  return {
    ai_mode: selAiMode.value,
    connector_mode: selConnMode.value,
    deepseek_api_key: inputDeepseekKey.value.trim() || null,
    auto_confirm: true,
    category: activeCategory !== "all" ? activeCategory : null,
    label: activeLabel !== "all" ? activeLabel : null
  };
}

// Run single
btnRunSingle.addEventListener("click", async () => {
  if (!activeCaseId) return;
  btnRunSingle.disabled = true;
  btnRunSingle.textContent = "⏳ Running...";
  try {
    const res = await fetch(`/api/run/${activeCaseId}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(getRunConfig())
    });
    const runResult = await res.json();
    const c = currentCases.find(x => x.id === activeCaseId);
    if (c) c.last_result = runResult;
    renderSidebar();
    updateStats();
    renderResultView(runResult);
  } catch (err) {
    alert("Run failed: " + err);
  } finally {
    btnRunSingle.disabled = false;
    btnRunSingle.textContent = "▶ Run This Test";
  }
});

// Run all / Run filtered
btnRunAll.addEventListener("click", async () => {
  btnRunAll.disabled = true;
  const origText = btnRunAll.textContent;
  btnRunAll.textContent = "⏳ Running...";
  try {
    const res = await fetch("/api/run_all", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(getRunConfig())
    });
    const data = await res.json();
    (data.results || []).forEach(r => {
      const c = currentCases.find(x => x.id === r.usecase_id);
      if (c) c.last_result = r;
    });
    renderSidebar();
    updateStats();
    if (activeCaseId) {
      const activeCase = currentCases.find(x => x.id === activeCaseId);
      if (activeCase) renderResultView(activeCase.last_result);
    }
  } catch (err) {
    alert("Run failed: " + err);
  } finally {
    btnRunAll.disabled = false;
    btnRunAll.textContent = origText;
  }
});

// Import Modal
btnOpenImport.addEventListener("click", () => {
  importModal.classList.add("open");
  loadRecentDbRuns();
});
btnCloseImport.addEventListener("click", () => {
  importModal.classList.remove("open");
});

async function loadRecentDbRuns() {
  recentDbRuns.innerHTML = `<div>Fetching database runs...</div>`;
  try {
    const res = await fetch("/api/db/recent_runs?limit=10");
    const data = await res.json();
    if (!data.runs || !data.runs.length) {
      recentDbRuns.innerHTML = `<div style="color: var(--text-dim);">${data.error || 'No runs found in cached DB.'}</div>`;
      return;
    }
    recentDbRuns.innerHTML = "";
    data.runs.forEach(r => {
      const row = document.createElement("div");
      row.className = "db-run-row";
      row.innerHTML = `
        <div>
          <strong>Run #${r.id}</strong> [${escapeHtml(r.agent)}] · <em>${escapeHtml(r.task || '')}</em>
        </div>
        <button class="secondary" style="padding: 2px 8px; font-size: 11px;">Select</button>
      `;
      row.querySelector("button").addEventListener("click", () => {
        inputRunId.value = r.id;
      });
      recentDbRuns.appendChild(row);
    });
  } catch (err) {
    recentDbRuns.innerHTML = `<div style="color: var(--accent-red);">Failed to load runs: ${escapeHtml(err)}</div>`;
  }
}

btnDoCapture.addEventListener("click", async () => {
  const runId = parseInt(inputRunId.value);
  if (!runId) {
    alert("Please enter a valid Run ID");
    return;
  }
  btnDoCapture.disabled = true;
  btnDoCapture.textContent = "⏳ Capturing...";
  try {
    const res = await fetch("/api/capture", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ run_id: runId })
    });
    const data = await res.json();
    if (data.ok) {
      alert(`✅ Captured run #${runId} as fixture '${data.fixture_id}'!`);
      importModal.classList.remove("open");
      await fetchUsecases();
      selectCase(data.fixture_id);
    } else {
      alert("Capture failed");
    }
  } catch (err) {
    alert("Capture failed: " + err);
  } finally {
    btnDoCapture.disabled = false;
    btnDoCapture.textContent = "Capture Run";
  }
});

function escapeHtml(str) {
  if (!str) return "";
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}

// -------------------------------------------------------------
// Tabs Switching: Tests vs Connectors vs Findings vs Farm Setups vs RAG Diagnostic Lab
// -------------------------------------------------------------
if (tabTests) tabTests.addEventListener("click", () => switchTab("tests"));
if (tabConnectors) tabConnectors.addEventListener("click", () => switchTab("connectors"));
if (tabFindings) tabFindings.addEventListener("click", () => switchTab("findings"));
if (tabFarms) tabFarms.addEventListener("click", () => switchTab("farms"));
if (tabRag) tabRag.addEventListener("click", () => switchTab("rag"));

function switchTab(tab) {
  currentTab = tab;
  if (tabTests) tabTests.classList.toggle("active", tab === "tests");
  if (tabConnectors) tabConnectors.classList.toggle("active", tab === "connectors");
  if (tabFindings) tabFindings.classList.toggle("active", tab === "findings");
  if (tabFarms) tabFarms.classList.toggle("active", tab === "farms");
  if (tabRag) tabRag.classList.toggle("active", tab === "rag");

  if (viewTests) viewTests.style.display = tab === "tests" ? "flex" : "none";
  if (viewConnectors) viewConnectors.style.display = tab === "connectors" ? "flex" : "none";
  if (viewFindings) viewFindings.style.display = tab === "findings" ? "flex" : "none";
  if (viewFarms) viewFarms.style.display = tab === "farms" ? "flex" : "none";
  if (viewRag) viewRag.style.display = tab === "rag" ? "flex" : "none";

  if (tab === "tests") {
    updateRunButtonText();
  } else if (tab === "connectors") {
    fetchConnectors();
  } else if (tab === "findings") {
    fetchFindings();
  } else if (tab === "farms") {
    fetchFarms();
  } else if (tab === "rag") {
    inspectLiveRagQuery();
  }
}

// -------------------------------------------------------------
// Farm Setups Management & Execution
// -------------------------------------------------------------
// Farms Tab View (Grid & Compact List Modes)
// -------------------------------------------------------------
let currentFarmViewMode = localStorage.getItem("farm_view_mode") || "grid";

async function fetchFarms() {
  const farmGrid = document.getElementById("farmGrid");
  const farmListView = document.getElementById("farmListView");
  if (!farmGrid && !farmListView) return;
  if (farmGrid) farmGrid.innerHTML = `<div style="grid-column: 1/-1; padding: 40px; text-align: center; color: var(--text-muted);">Loading farm setups...</div>`;
  if (farmListView) farmListView.innerHTML = `<div style="padding: 40px; text-align: center; color: var(--text-muted);">Loading farm setups...</div>`;
  try {
    const res = await fetch("/api/farms");
    allFarms = await res.json();
    setFarmViewMode(currentFarmViewMode);
  } catch (err) {
    if (farmGrid) farmGrid.innerHTML = `<div style="grid-column: 1/-1; color: var(--accent-red);">Failed to load farm setups: ${escapeHtml(err)}</div>`;
  }
}

// -------------------------------------------------------------
// Farm Setups (Grid & List Views with Deep Test Details)
// -------------------------------------------------------------
const btnFarmListToggleAllTests = document.getElementById("btnFarmListToggleAllTests");
let farmListAllExpanded = false;

if (btnFarmListToggleAllTests) {
  btnFarmListToggleAllTests.addEventListener("click", () => {
    farmListAllExpanded = !farmListAllExpanded;
    const drawers = document.querySelectorAll(".farm-list-tests-drawer");
    drawers.forEach(d => {
      d.style.display = farmListAllExpanded ? "flex" : "none";
    });
    btnFarmListToggleAllTests.textContent = farmListAllExpanded ? "🔼 Collapse All Tests" : "📋 Expand All Tests";
    btnFarmListToggleAllTests.classList.toggle("active", farmListAllExpanded);
  });
}

function setFarmViewMode(mode) {
  currentFarmViewMode = mode;
  localStorage.setItem("farm_view_mode", mode);
  const btnFarmViewGrid = document.getElementById("btnFarmViewGrid");
  const btnFarmViewList = document.getElementById("btnFarmViewList");
  const farmGrid = document.getElementById("farmGrid");
  const farmListView = document.getElementById("farmListView");
  if (btnFarmViewGrid) btnFarmViewGrid.classList.toggle("active", mode === "grid");
  if (btnFarmViewList) btnFarmViewList.classList.toggle("active", mode === "list");
  if (btnFarmListToggleAllTests) {
    btnFarmListToggleAllTests.style.display = mode === "list" ? "inline-flex" : "none";
  }
  if (farmGrid) farmGrid.style.display = mode === "grid" ? "grid" : "none";
  if (farmListView) farmListView.style.display = mode === "list" ? "flex" : "none";
  if (mode === "grid") {
    renderFarmGrid();
  } else {
    renderFarmList();
  }
}

function renderFarmTestCard(u, f, prefix = "") {
  const fullCase = currentCases.find(c => c.id === u.id);
  const res = (fullCase && fullCase.last_result) || u.last_result;

  let badgeClass = "badge-idle";
  let badgeText = "IDLE";
  let passIcon = "fail";
  let passMark = "○";

  if (res) {
    if (res.status === "passed") {
      badgeClass = "badge-passed";
      badgeText = `PASSED (${res.duration_ms}ms)`;
      passIcon = "pass";
      passMark = "✓";
    } else {
      badgeClass = "badge-failed";
      badgeText = "FAILED";
      passIcon = "fail";
      passMark = "✗";
    }
  }

  // Assertions verification pills
  let assertPills = "";
  if (res && res.assertions && res.assertions.length > 0) {
    assertPills = res.assertions.map(a => `
      <span class="farm-assert-pill ${a.passed ? 'passed' : 'failed'}">
        <span>${a.passed ? '✓' : '✗'}</span> [${escapeHtml(a.type)}] ${escapeHtml(a.target)}
      </span>
    `).join("");
  }

  // Steps / Tools snippet
  let stepsSnippet = "";
  if (res && res.steps) {
    const toolsCalled = res.steps.filter(s => s.kind === "ai_response" && s.data && s.data.tool).map(s => s.data.tool);
    if (toolsCalled.length > 0) {
      stepsSnippet = `<div style="color: var(--text-muted); font-size: 11px;">Tools called: <strong style="color: var(--accent-blue);">${escapeHtml(toolsCalled.join(', '))}</strong></div>`;
    }
  }

  // Agent output preview
  let outSnippet = "";
  if (res && res.output_text) {
    outSnippet = `
      <div class="farm-detail-row">
        <strong style="color: var(--text-muted);">Agent Output:</strong>
        <div style="background: rgba(0,0,0,0.3); padding: 6px 8px; border-radius: 4px; font-size: 11px; white-space: pre-wrap; max-height: 80px; overflow-y: auto;">${escapeHtml(res.output_text)}</div>
      </div>
    `;
  }

  const cardId = `${prefix}farmTestCard_${u.id}`;
  const detId = `${prefix}farmTestDet_${u.id}`;
  const arrowId = `${prefix}arrow_${u.id}`;
  const iconId = `${prefix}farmTestIcon_${u.id}`;
  const pillId = `${prefix}farmTestPill_${u.id}`;

  return `
    <div class="farm-test-card" id="${cardId}">
      <div class="farm-test-header" onclick="toggleFarmTestDetailsCustom('${detId}', '${arrowId}')">
        <div style="display: flex; align-items: center; gap: 8px;">
          <span class="assert-icon ${passIcon}" id="${iconId}" data-test-icon="${u.id}">${passMark}</span>
          <strong style="font-family: var(--font-tech);">${escapeHtml(u.name)}</strong>
          <span style="color: var(--text-muted); font-size: 11px;">[${escapeHtml(u.agent)}]</span>
        </div>
        <div style="display: flex; align-items: center; gap: 8px;">
          <span class="badge-pill ${badgeClass}" id="${pillId}" data-test-pill="${u.id}">${badgeText}</span>
          <span class="toggle-arrow" id="${arrowId}">▼</span>
        </div>
      </div>
      <div class="farm-test-details" id="${detId}" style="display: none;">
        <div class="farm-detail-row">
          <strong style="color: var(--accent-blue);">Task / Prompt:</strong>
          <div style="background: rgba(0,0,0,0.3); padding: 6px 8px; border-radius: 4px; font-size: 11.5px; line-height: 1.4;">${escapeHtml((fullCase && fullCase.task) || u.task || u.name)}</div>
        </div>
        ${assertPills ? `<div class="farm-detail-row"><strong style="color: var(--text-muted);">Assertions Verification:</strong><div style="display: flex; flex-wrap: wrap; gap: 4px;">${assertPills}</div></div>` : ""}
        ${stepsSnippet}
        ${outSnippet}
        <div style="display: flex; gap: 8px; margin-top: 6px; padding-top: 6px; border-top: 1px solid rgba(255,255,255,0.05);">
          <button class="secondary" style="padding: 3px 8px; font-size: 11px;" onclick="runSingleTestFromFarm('${u.id}', '${f.id}')">▶ Run This Test</button>
          <button class="secondary" style="padding: 3px 8px; font-size: 11px;" onclick="openTestInInspector('${u.id}')">🔍 Open in Inspector</button>
        </div>
      </div>
    </div>
  `;
}

function renderFarmList() {
  const farmListView = document.getElementById("farmListView");
  if (!farmListView) return;
  farmListView.innerHTML = "";

  if (!allFarms || allFarms.length === 0) {
    farmListView.innerHTML = `<div style="padding: 40px; text-align: center; color: var(--text-muted);">No farm setups registered.</div>`;
    return;
  }

  allFarms.forEach(f => {
    const card = document.createElement("div");
    card.className = "farm-list-card";
    card.id = `farmListCard_${f.id}`;

    const agentIcons = (f.agents || []).slice(0, 10).map(a => `<span title="${escapeHtml(a.name)}: ${escapeHtml(a.role || '')}">${a.icon || '🤖'}</span>`).join(" ");
    const moreAgents = (f.agents || []).length > 10 ? `<span style="font-size: 11px; color: var(--text-muted);">+${f.agents.length - 10} more</span>` : "";

    const testCount = (f.usecases || []).length;
    let passedCount = 0;
    (f.usecases || []).forEach(u => {
      const fullCase = currentCases.find(c => c.id === u.id);
      const res = (fullCase && fullCase.last_result) || u.last_result;
      if (res && res.status === "passed") passedCount++;
    });

    const testsStatusBadge = testCount > 0
      ? `<span class="badge-pill ${passedCount === testCount ? 'badge-passed' : (passedCount > 0 ? 'badge-idle' : 'badge-failed')}" style="font-size: 11px;">${passedCount}/${testCount} Passed</span>`
      : "";

    const testsHtml = (f.usecases || []).map(u => renderFarmTestCard(u, f, "list_")).join("");

    card.innerHTML = `
      <div class="farm-list-header" id="farmListHeader_${f.id}">
        <div class="farm-list-meta">
          <span style="font-size: 26px; line-height: 1;">${f.icon || '🏡'}</span>
          <div>
            <div style="font-weight: 700; font-size: 15px; display: flex; align-items: center; gap: 8px;">
              <span style="font-family: var(--font-tech);">${escapeHtml(f.name)}</span>
              <span class="badge-tag">${escapeHtml(f.business_type || 'general')}</span>
              <span style="font-size: 12px; color: var(--text-muted); font-weight: normal;">(${f.agents_count || (f.agents || []).length} Agents)</span>
            </div>
            <div style="font-size: 12.5px; color: var(--text-muted); margin-top: 3px; max-width: 680px;">
              ${escapeHtml(f.description || '')}
            </div>
            <div style="margin-top: 6px; font-size: 13px; display: flex; align-items: center; gap: 8px;">
              <span>${agentIcons} ${moreAgents}</span>
              <span style="color: var(--text-muted); font-size: 12px;">• ${f.knowledge_docs_count || 0} Knowledge Docs</span>
              <span style="color: var(--text-muted); font-size: 12px;">• ${testCount} Test Cases</span>
              ${testsStatusBadge}
            </div>
          </div>
        </div>
        <div style="display: flex; gap: 8px; align-items: center;" onclick="event.stopPropagation();">
          <button class="secondary" id="btnToggleListTests_${f.id}" style="padding: 5px 11px; font-size: 12px; font-family: var(--font-tech); font-weight: 600;">
            📋 Tests (${testCount}) <span id="arrowListTests_${f.id}">▾</span>
          </button>
          <button class="secondary" id="btnInspectFarm_${f.id}" style="padding: 5px 10px; font-size: 12px;">⊞ Grid</button>
          <button id="btnRunFarmList_${f.id}" style="padding: 5px 12px; font-size: 12px;">▶ Run Tests</button>
        </div>
      </div>

      <div class="farm-list-tests-drawer" id="farmListTestsDrawer_${f.id}" style="display: none;">
        <div class="farm-list-tests-header">
          <span>🧪 Test Cases & Execution Details (${testCount})</span>
          <span style="font-size: 11px; text-transform: none; color: var(--text-muted);">Click any test to inspect assertions, tool calls & output snippets</span>
        </div>
        ${testsHtml || '<div style="padding: 10px; color: var(--text-muted); font-size: 12px;">No tests defined for this farm.</div>'}
      </div>
    `;

    const headerEl = card.querySelector(`#farmListHeader_${f.id}`);
    const toggleBtn = card.querySelector(`#btnToggleListTests_${f.id}`);
    const drawerEl = card.querySelector(`#farmListTestsDrawer_${f.id}`);
    const arrowEl = card.querySelector(`#arrowListTests_${f.id}`);

    const toggleDrawer = () => {
      const isOpen = drawerEl.style.display !== "none";
      drawerEl.style.display = isOpen ? "none" : "flex";
      if (arrowEl) arrowEl.textContent = isOpen ? "▾" : "▴";
      if (toggleBtn) toggleBtn.classList.toggle("active", !isOpen);
    };

    headerEl.addEventListener("click", toggleDrawer);
    if (toggleBtn) {
      toggleBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        toggleDrawer();
      });
    }

    const inspectBtn = card.querySelector(`#btnInspectFarm_${f.id}`);
    if (inspectBtn) {
      inspectBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        setFarmViewMode("grid");
        const el = document.getElementById(`farmCard_${f.id}`);
        if (el) el.scrollIntoView({ behavior: "smooth" });
      });
    }

    const runBtn = card.querySelector(`#btnRunFarmList_${f.id}`);
    if (runBtn) {
      runBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        runFarm(f.id, runBtn);
      });
    }

    farmListView.appendChild(card);
  });
}

function renderFarmGrid() {
  if (!farmGrid) return;
  farmGrid.innerHTML = "";

  if (!allFarms || allFarms.length === 0) {
    farmGrid.innerHTML = `<div style="grid-column: 1/-1; padding: 40px; text-align: center; color: var(--text-muted);">No farm setups registered.</div>`;
    return;
  }

  allFarms.forEach(f => {
    const card = document.createElement("div");
    card.className = "farm-card";
    card.id = `farmCard_${f.id}`;

    // Agents HTML
    const agentsHtml = (f.agents || []).map(a => `
      <div class="farm-agent-chip">
        <div class="farm-agent-header">
          <span>${a.icon || '🤖'} ${escapeHtml(a.name)}</span>
          <span style="font-size: 11px; font-weight: normal; color: var(--accent-blue);">${escapeHtml(a.role || '')}</span>
        </div>
        <div class="farm-agent-prompt">"${escapeHtml(a.system_prompt || '')}"</div>
        <div class="farm-agent-tools">
          ${(a.tools || []).map(t => `<span class="tool-pill">${escapeHtml(t)}</span>`).join("")}
        </div>
      </div>
    `).join("");

    // Knowledge/RAG HTML
    const profileKeys = Object.entries(f.business_profile || {}).map(([k, v]) => `
      <span style="font-size: 11px; color: var(--text-muted);"><strong>${escapeHtml(k)}:</strong> ${escapeHtml(typeof v === 'object' ? JSON.stringify(v) : v)}</span>
    `).join(" · ");

    // Rich Expandable Tests HTML
    const testsHtml = (f.usecases || []).map(u => renderFarmTestCard(u, f, "")).join("");

    card.innerHTML = `
      <div class="farm-card-header">
        <div class="farm-title-row">
          <span class="farm-icon">${f.icon || '🏡'}</span>
          <div>
            <div class="farm-name">${escapeHtml(f.name)}</div>
            <div style="margin-top: 2px;">
              <span class="farm-type-badge">${escapeHtml(f.business_type)}</span>
            </div>
          </div>
        </div>
        <button id="btnRunFarm_${f.id}" class="farm-run-btn" style="padding: 4px 10px; font-size: 12px;">▶ Run Setup Tests</button>
      </div>

      <div class="farm-desc">${escapeHtml(f.description)}</div>

      ${profileKeys ? `<div style="background: var(--code-bg); padding: 6px 10px; border-radius: 6px; border: 1px solid var(--border);">${profileKeys}</div>` : ""}

      <div>
        <div class="farm-section-title">
          <span>🤖 Active Agents (${(f.agents || []).length})</span>
        </div>
        ${agentsHtml}
      </div>

      <div>
        <div class="farm-section-title">
          <span>🧪 Setup Integration Tests (${(f.usecases || []).length})</span>
        </div>
        <div class="farm-tests-box">
          ${testsHtml || '<div style="color: var(--text-muted); font-size: 11px;">No tests linked yet.</div>'}
        </div>
      </div>
    `;

    // Hook run button
    const runBtn = card.querySelector(`#btnRunFarm_${f.id}`);
    if (runBtn) {
      runBtn.addEventListener("click", () => runFarm(f.id, runBtn));
    }

    farmGrid.appendChild(card);
  });
}

async function runFarm(farmId, btnEl) {
  if (btnEl) {
    btnEl.disabled = true;
    btnEl.textContent = "⏳ Running...";
  }

  try {
    const res = await fetch(`/api/farms/${farmId}/run`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(getRunConfig())
    });
    const data = await res.json();
    
    // Update test pills
    (data.results || []).forEach(r => {
      const pill = document.getElementById(`farmTestPill_${r.usecase_id}`);
      if (pill) {
        if (r.status === "passed") {
          pill.className = "badge-pill badge-passed";
          pill.textContent = `PASSED (${r.duration_ms}ms)`;
        } else {
          pill.className = "badge-pill badge-failed";
          pill.textContent = "FAILED";
        }
      }
    });

    await fetchUsecases();
  } catch (err) {
    alert(`Farm run failed: ${err}`);
  } finally {
    if (btnEl) {
      btnEl.disabled = false;
      btnEl.textContent = "▶ Run Setup Tests";
    }
  }
}

// Run all farms
if (btnRunAllFarms) {
  btnRunAllFarms.addEventListener("click", async () => {
    btnRunAllFarms.disabled = true;
    btnRunAllFarms.textContent = "⏳ Running All Setup Tests...";
    for (const f of allFarms) {
      const btn = document.getElementById(`btnRunFarm_${f.id}`);
      await runFarm(f.id, btn);
    }
    btnRunAllFarms.disabled = false;
    btnRunAllFarms.textContent = "▶ Run All Setup Tests";
  });
}

// Farm View Mode toggles
const btnFarmViewGrid = document.getElementById("btnFarmViewGrid");
const btnFarmViewList = document.getElementById("btnFarmViewList");
if (btnFarmViewGrid) btnFarmViewGrid.addEventListener("click", () => setFarmViewMode("grid"));
if (btnFarmViewList) btnFarmViewList.addEventListener("click", () => setFarmViewMode("list"));

// -------------------------------------------------------------
// RAG Diagnostic & Benchmarking Lab
// -------------------------------------------------------------
if (btnInspectQuery) {
  btnInspectQuery.addEventListener("click", inspectLiveRagQuery);
}
if (inputRagQuery) {
  inputRagQuery.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      inspectLiveRagQuery();
    }
  });
}

if (btnRunRagBenchmark) {
  btnRunRagBenchmark.addEventListener("click", runFullRagBenchmark);
}

async function inspectLiveRagQuery() {
  if (!inputRagQuery) return;
  const q = inputRagQuery.value.trim();
  if (!q) return;

  btnInspectQuery.disabled = true;
  btnInspectQuery.textContent = "⏳...";

  try {
    const res = await fetch("/api/rag/inspect", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query: q, caller_uid: 111 })
    });
    const data = await res.json();

    telStems.textContent = (data.extracted_stems || []).join(", ") || "(none)";
    telFts.textContent = data.fts_match_query || "(empty)";
    telStopwords.textContent = (data.stopwords_removed || []).join(", ") || "(none)";

    queryHitsList.innerHTML = "";
    if (!data.hits || data.hits.length === 0) {
      queryHitsList.innerHTML = `<div style="color: var(--text-muted); font-size: 12px; padding: 12px; text-align: center;">Zero matching chunks found.</div>`;
      return;
    }

    data.hits.forEach((h, idx) => {
      const card = document.createElement("div");
      card.className = "rag-hit-card";
      card.innerHTML = `
        <div class="rag-hit-header">
          <div>
            <strong>#${idx + 1} ${escapeHtml(h.title || 'Untitled')}</strong>
            <span style="font-size: 11px; color: var(--text-muted); margin-left: 6px;">[${escapeHtml(h.source || 'doc')}]</span>
          </div>
          <span class="rag-verdict-${h.verdict}">${escapeHtml(h.verdict.replace(/_/g, ' '))}</span>
        </div>
        <div style="font-size: 11px; color: var(--text-muted);">
          Score: <strong>${h.score}</strong> · Stem Overlap: <strong>${h.overlap_ratio}%</strong> (${(h.matched_stems || []).join(', ') || 'none'})
        </div>
        <div style="font-size: 12px; color: var(--text-main); line-height: 1.4; background: rgba(0,0,0,0.2); padding: 6px 8px; border-radius: 4px;">
          ${escapeHtml(h.snippet)}
        </div>
      `;
      queryHitsList.appendChild(card);
    });
  } catch (err) {
    queryHitsList.innerHTML = `<div style="color: var(--accent-red); font-size: 12px;">Inspection failed: ${escapeHtml(err)}</div>`;
  } finally {
    btnInspectQuery.disabled = false;
    btnInspectQuery.textContent = "Inspect";
  }
}

async function runFullRagBenchmark() {
  if (!btnRunRagBenchmark) return;
  btnRunRagBenchmark.disabled = true;
  btnRunRagBenchmark.textContent = "⏳ Running 15-Scenario Battery...";

  try {
    const res = await fetch("/api/rag/benchmark", { method: "POST" });
    const rep = await res.json();

    // Populate Top Metrics
    metricMrr.textContent = rep.mrr != null ? rep.mrr : "-";
    metricP1.textContent = rep.precision_at_1 != null ? `${rep.precision_at_1}%` : "-";
    metricP3.textContent = rep.precision_at_3 != null ? `${rep.precision_at_3}%` : "-";
    metricFp.textContent = rep.false_positive_rejection_rate != null ? `${rep.false_positive_rejection_rate}%` : "-";

    // Battery Status
    ragBatteryStatus.textContent = `${rep.passed} / ${rep.total_tests} Passed (${rep.avg_latency_ms}ms avg)`;

    // Sufficiency Verdict
    const suf = rep.sufficiency_assessment || {};
    ragSufficiencyVerdict.textContent = `${suf.verdict || 'EVALUATED'} (Grade ${suf.grade || 'B+'})`;
    ragSufficiencyVerdict.className = `badge-pill ${suf.is_sufficient ? 'badge-passed' : 'badge-failed'}`;
    ragSufficiencySummary.textContent = suf.summary || "";

    // Weaknesses and Patches
    ragWeaknessesList.innerHTML = "";
    (suf.weaknesses || []).forEach(w => {
      const item = document.createElement("div");
      item.className = `suggestion-item severity-${w.severity || 'warning'}`;
      
      // Find matching patch if any
      const matchingPatch = (suf.patches || []).find(p => p.target_file && w.title && w.title.toLowerCase().includes(p.target_file.split('/')[0]));
      const patchHtml = matchingPatch ? `<div class="suggestion-patch">${escapeHtml(matchingPatch.patch)}</div>` : "";

      item.innerHTML = `
        <div class="suggestion-header">
          <div>
            <strong style="color: ${w.severity === 'critical' ? 'var(--accent-red)' : 'var(--accent-yellow)'}">[${escapeHtml(w.severity.toUpperCase())}]</strong>
            <span style="font-weight: 600; margin-left: 6px;">${escapeHtml(w.title)}</span>
          </div>
        </div>
        <div style="font-size: 12px; color: var(--text-muted); margin-bottom: 4px;">${escapeHtml(w.description)}</div>
        <div style="font-size: 12px;">Impact: <strong>${escapeHtml(w.impact || '')}</strong></div>
        ${patchHtml}
      `;
      ragWeaknessesList.appendChild(item);
    });

    // Populate Table Rows
    ragBenchmarkTableBody.innerHTML = "";
    (rep.results || []).forEach(r => {
      const tr = document.createElement("tr");
      const pass = r.passed;
      tr.innerHTML = `
        <td style="padding: 8px;">
          <span class="assert-icon ${pass ? 'pass' : 'fail'}">${pass ? '✓' : '✗'}</span>
        </td>
        <td style="padding: 8px; font-weight: 500;">${escapeHtml(r.name)}</td>
        <td style="padding: 8px;"><span class="category-badge">${escapeHtml(r.category)}</span></td>
        <td style="padding: 8px; color: var(--text-muted); max-width: 200px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;" title="${escapeHtml(r.query)}">
          ${escapeHtml(r.query)}
        </td>
        <td style="padding: 8px; font-weight: 600; color: ${r.rank === 1 ? 'var(--accent-green)' : (r.rank ? 'var(--accent-yellow)' : 'var(--text-muted)')};">
          ${r.rank ? '#' + r.rank : '-'}
        </td>
        <td style="padding: 8px; color: var(--text-muted);">${r.score ? r.score : '0.0'}</td>
        <td style="padding: 8px; font-size: 11px; color: var(--text-muted);">${escapeHtml(r.details)}</td>
      `;
      ragBenchmarkTableBody.appendChild(tr);
    });

  } catch (err) {
    alert(`RAG benchmark failed: ${err}`);
  } finally {
    btnRunRagBenchmark.disabled = false;
    btnRunRagBenchmark.textContent = "▶ Run Full RAG Benchmark (15 Tests)";
  }
}

// Global Interactive Helpers for Farm Test Cards
window.toggleFarmTestDetails = function(testId) {
  const det = document.getElementById(`farmTestDet_${testId}`);
  const arrow = document.getElementById(`arrow_${testId}`);
  if (!det) return;
  const isHidden = (det.style.display === "none");
  det.style.display = isHidden ? "flex" : "none";
  if (arrow) arrow.classList.toggle("open", isHidden);
};

window.toggleFarmTestDetailsCustom = function(detId, arrowId) {
  const det = document.getElementById(detId);
  const arrow = document.getElementById(arrowId);
  if (!det) return;
  const isHidden = (det.style.display === "none");
  det.style.display = isHidden ? "flex" : "none";
  if (arrow) arrow.classList.toggle("open", isHidden);
};

window.openTestInInspector = function(testId) {
  switchTab("tests");
  selectCase(testId);
};

window.runSingleTestFromFarm = async function(testId, farmId) {
  const pills = document.querySelectorAll(`[data-test-pill="${testId}"]`);
  const icons = document.querySelectorAll(`[data-test-icon="${testId}"]`);

  pills.forEach(p => {
    p.className = "badge-pill badge-idle";
    p.textContent = "RUNNING...";
  });

  try {
    const res = await fetch(`/api/run/${testId}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(getRunConfig())
    });
    const data = await res.json();
    pills.forEach(p => {
      if (data.status === "passed") {
        p.className = "badge-pill badge-passed";
        p.textContent = `PASSED (${data.duration_ms}ms)`;
      } else {
        p.className = "badge-pill badge-failed";
        p.textContent = "FAILED";
      }
    });
    icons.forEach(i => {
      if (data.status === "passed") {
        i.className = "assert-icon pass";
        i.textContent = "✓";
      } else {
        i.className = "assert-icon fail";
        i.textContent = "✗";
      }
    });
    await fetchUsecases();
    const fullCase = currentCases.find(c => c.id === testId);
    if (fullCase) fullCase.last_result = data;
  } catch (err) {
    alert(`Test run failed: ${err}`);
  }
};

// -------------------------------------------------------------
// Connectors Hub & Diagnostics
// -------------------------------------------------------------
let allConnectors = [];
let connectorSearchQuery = "";
let activeConnFilter = "all"; // "all" | "with_tests" | "happy" | "error"

if (inputConnectorSearch) {
  inputConnectorSearch.addEventListener("input", () => {
    connectorSearchQuery = inputConnectorSearch.value.trim().toLowerCase();
    renderConnectorsGrid();
  });
}

if (btnConnFilterAll) btnConnFilterAll.addEventListener("click", () => setConnFilter("all"));
if (btnConnFilterWithTests) btnConnFilterWithTests.addEventListener("click", () => setConnFilter("with_tests"));
if (btnConnFilterMulti) btnConnFilterMulti.addEventListener("click", () => setConnFilter("multi"));
if (btnConnFilterHappy) btnConnFilterHappy.addEventListener("click", () => setConnFilter("happy"));
if (btnConnFilterError) btnConnFilterError.addEventListener("click", () => setConnFilter("error"));

function setConnFilter(f) {
  activeConnFilter = f;
  [btnConnFilterAll, btnConnFilterWithTests, btnConnFilterMulti, btnConnFilterHappy, btnConnFilterError].forEach(b => {
    if (b) b.classList.remove("active");
  });
  if (f === "all" && btnConnFilterAll) btnConnFilterAll.classList.add("active");
  if (f === "with_tests" && btnConnFilterWithTests) btnConnFilterWithTests.classList.add("active");
  if (f === "multi" && btnConnFilterMulti) btnConnFilterMulti.classList.add("active");
  if (f === "happy" && btnConnFilterHappy) btnConnFilterHappy.classList.add("active");
  if (f === "error" && btnConnFilterError) btnConnFilterError.classList.add("active");
  renderConnectorsGrid();
}

async function fetchConnectors() {
  if (!connectorGrid) return;
  connectorGrid.innerHTML = `<div style="padding: 40px; text-align: center; color: var(--text-muted);">Loading 54 connectors...</div>`;
  try {
    const res = await fetch("/api/connectors");
    allConnectors = await res.json();
    renderConnectorsGrid();
  } catch (err) {
    connectorGrid.innerHTML = `<div style="color: var(--accent-red);">Failed to load connectors: ${escapeHtml(err)}</div>`;
  }
}

window.toggleConnectorSuites = function(connName) {
  if (expandedConnectors.has(connName)) {
    expandedConnectors.delete(connName);
  } else {
    expandedConnectors.add(connName);
  }
  renderConnectorsGrid();
};

function renderConnectorsGrid() {
  if (!connectorGrid) return;
  connectorGrid.innerHTML = "";

  const filtered = allConnectors.filter(c => {
    if (connectorSearchQuery) {
      const match = `${c.name} ${c.label} ${c.description} ${(c.tools || []).map(t => t.name).join(' ')} ${(c.tests || []).map(t => t.name + ' ' + t.id).join(' ')}`.toLowerCase();
      if (!match.includes(connectorSearchQuery)) return false;
    }
    if (activeConnFilter === "with_tests" && c.tests_count === 0) return false;
    if (activeConnFilter === "multi" && (c.multi_tests || 0) === 0) return false;
    if (activeConnFilter === "happy" && c.happy_tests === 0) return false;
    if (activeConnFilter === "error" && c.error_tests === 0) return false;
    return true;
  });

  if (filtered.length === 0) {
    connectorGrid.innerHTML = `<div style="padding: 40px; text-align: center; color: var(--text-muted);">No connectors found matching filter.</div>`;
    return;
  }

  filtered.forEach(c => {
    const isExpanded = expandedConnectors.has(c.name);
    const card = document.createElement("div");
    card.className = "conn-compact-card";

    // Test badges summary
    let badgesHtml = "";
    if (c.tests_count > 0) {
      badgesHtml = `
        <div style="display: flex; gap: 6px; font-size: 11px; align-items: center; flex-wrap: wrap;">
          ${c.happy_tests > 0 ? `<span class="badge-pill badge-passed">🟢 ${c.happy_tests} Happy</span>` : ''}
          ${c.error_tests > 0 ? `<span class="badge-pill badge-failed">🔴 ${c.error_tests} Error</span>` : ''}
          ${c.multi_tests > 0 ? `<span class="badge-pill badge-multi">🔀 ${c.multi_tests} Multi</span>` : ''}
          <span style="font-size: 11px; color: var(--text-muted); font-weight: 500;">(${c.tests_count} total)</span>
        </div>
      `;
    } else {
      badgesHtml = `<span class="badge-pill badge-idle">⚡ 0 Tests (Ready)</span>`;
    }

    // Top 5 tool tags
    const toolTags = (c.tools || []).slice(0, 5).map(t => {
      const riskColor = t.risk === 'send' ? 'var(--accent-purple)' : (t.risk === 'change' ? 'var(--accent-yellow)' : 'var(--accent-blue)');
      return `<code style="font-size: 11px; padding: 2px 5px; background: var(--code-bg); border: 1px solid var(--border); border-radius: 4px; color: ${riskColor};" title="Risk: ${t.risk}">${escapeHtml(t.name)}</code>`;
    }).join(" ");
    const moreTools = (c.tools || []).length > 5 ? `<span style="font-size: 10px; color: var(--text-muted);">+${(c.tools || []).length - 5}</span>` : "";

    // Test Suites Drawer Content
    let suitesDrawerHtml = "";
    if (isExpanded) {
      const tests = c.tests || [];
      const happyTests = tests.filter(t => t.suite === "happy");
      const errorTests = tests.filter(t => t.suite === "error");
      const multiTests = tests.filter(t => t.suite === "multi");

      const renderSuiteBlock = (title, icon, list, colorVar) => {
        if (!list || list.length === 0) return "";
        return `
          <div class="conn-suite-group">
            <div class="conn-suite-title" style="color: ${colorVar};">
              <span>${icon}</span>
              <span>${escapeHtml(title)} (${list.length})</span>
            </div>
            <div style="display: flex; flex-direction: column; gap: 6px;">
              ${list.map(t => {
                const collabs = (t.collaborators || []).map(cl => `<span style="font-size: 10px; padding: 1px 5px; background: rgba(163, 113, 247, 0.15); color: var(--accent-purple); border-radius: 3px;">+${escapeHtml(cl)}</span>`).join(" ");
                const toolsUsed = (t.tools || []).map(tn => `<code style="font-size: 10px; color: var(--accent-blue);">${escapeHtml(tn)}</code>`).join(" ");
                return `
                  <div class="conn-test-item">
                    <div style="display: flex; align-items: flex-start; gap: 10px; flex: 1; min-width: 0;">
                      <div id="connTestPill_${t.id}" class="badge-pill badge-idle" style="font-size: 10px; flex-shrink: 0; margin-top: 2px;">
                        READY
                      </div>
                      <div style="flex: 1; min-width: 0;">
                        <div style="display: flex; align-items: center; gap: 8px; flex-wrap: wrap;">
                          <span style="font-weight: 600; font-size: 13px; color: var(--text-main);">${escapeHtml(t.name)}</span>
                          <span style="font-size: 11px; color: var(--text-muted); font-family: monospace;">[${escapeHtml(t.id)}]</span>
                          <span style="font-size: 11px; padding: 1px 6px; background: var(--surface); border: 1px solid var(--border); border-radius: 4px;">🤖 ${escapeHtml(t.agent)}</span>
                          ${collabs}
                        </div>
                        <p style="font-size: 12px; color: var(--text-muted); margin: 3px 0 4px 0; line-height: 1.3;">
                          ${escapeHtml(t.description || '')}
                        </p>
                        ${toolsUsed ? `<div style="display: flex; gap: 4px; align-items: center; font-size: 11px;">Tools: ${toolsUsed}</div>` : ''}
                      </div>
                    </div>
                    <div style="display: flex; gap: 6px; align-items: center; flex-shrink: 0;">
                      <button class="secondary" style="font-size: 11px; padding: 3px 8px;" onclick="window.openTestInInspector('${t.id}')">
                        🔍 Inspect / Open
                      </button>
                      <button style="font-size: 11px; padding: 3px 8px;" onclick="window.runSingleTestFromConnector('${t.id}', '${c.name}')">
                        ▶ Run
                      </button>
                    </div>
                  </div>
                `;
              }).join("")}
            </div>
          </div>
        `;
      };

      suitesDrawerHtml = `
        <div class="conn-suites-drawer">
          <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 4px;">
            <span style="font-size: 12px; font-weight: 600; color: var(--text-main);">
              🧪 Test Suites & Multi-Connector Coverage for ${escapeHtml(c.label)}
            </span>
            <span style="font-size: 11px; color: var(--text-muted);">
              ${c.description ? escapeHtml(c.description) : ''}
            </span>
          </div>
          ${renderSuiteBlock("Multi-Connector Collaboration Suite", "🔀", multiTests, "var(--accent-purple)")}
          ${renderSuiteBlock("Happy Path Integration Suite", "🟢", happyTests, "var(--accent-green)")}
          ${renderSuiteBlock("Error Resilience & 503 Guardrail Suite", "🔴", errorTests, "var(--accent-red)")}
          ${tests.length === 0 ? `
            <div style="padding: 16px; text-align: center; color: var(--text-muted); font-size: 12px;">
              No automated fixtures registered yet for this connector.
            </div>
          ` : ''}
        </div>
      `;
    }

    card.innerHTML = `
      <div class="conn-compact-header" onclick="window.toggleConnectorSuites('${c.name}')">
        <div class="conn-compact-meta">
          <span style="font-size: 24px; flex-shrink: 0;">${escapeHtml(c.emoji)}</span>
          <div style="min-width: 0;">
            <div style="display: flex; align-items: center; gap: 8px; flex-wrap: wrap;">
              <span style="font-weight: 600; font-size: 14px; color: var(--text-main);">${escapeHtml(c.label)}</span>
              <code style="font-size: 11px; color: var(--text-muted);">(${escapeHtml(c.name)})</code>
              <span style="font-size: 10px; padding: 1px 5px; background: var(--surface); border: 1px solid var(--border); border-radius: 3px; color: var(--text-muted);">
                ${c.owner_only ? '🔒 Owner' : (c.per_user ? '👥 Multi-User' : '⚡ Platform')}
              </span>
              <span style="font-size: 11px; color: var(--text-muted);">${c.tools_count} tools</span>
            </div>
            <div class="conn-compact-tools">
              ${toolTags} ${moreTools}
            </div>
          </div>
        </div>

        <div style="display: flex; align-items: center; gap: 12px; flex-shrink: 0;" onclick="event.stopPropagation()">
          ${badgesHtml}
          ${c.tests_count > 0 ? `
            <button class="secondary" style="font-size: 11px; padding: 4px 10px;" onclick="window.toggleConnectorSuites('${c.name}')">
              ${isExpanded ? '▲ Hide Suites' : '▼ View Suites (' + c.tests_count + ')'}
            </button>
          ` : ''}
          <button class="secondary" style="font-size: 11px; padding: 4px 10px;" onclick="window.runConnectorSuite('${c.name}')">
            ${c.tests_count > 0 ? '▶ Run All (' + c.tests_count + ')' : '▶ Run Template'}
          </button>
        </div>
      </div>
      ${suitesDrawerHtml}
    `;

    connectorGrid.appendChild(card);
  });
}

window.runSingleTestFromConnector = async function(testId, connName) {
  const pill = document.getElementById(`connTestPill_${testId}`);
  if (pill) {
    pill.className = "badge-pill badge-idle";
    pill.textContent = "RUNNING...";
  }

  try {
    const res = await fetch(`/api/run/${testId}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(getRunConfig())
    });
    const data = await res.json();
    if (pill) {
      pill.className = `badge-pill badge-${data.status === 'passed' ? 'passed' : 'failed'}`;
      pill.textContent = data.status === 'passed' ? '✓ PASSED' : '✗ FAILED';
    }
    await fetchUsecases();
  } catch (err) {
    if (pill) {
      pill.className = "badge-pill badge-failed";
      pill.textContent = "ERROR";
    }
  }
};

window.runConnectorSuite = async function(connName) {
  try {
    const res = await fetch(`/api/connectors/${connName}/run`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(getRunConfig())
    });
    const data = await res.json();
    alert(`Connector '${connName}' suite finished: ${data.passed} passed, ${data.failed} failed out of ${data.total} tests.`);
    await fetchConnectors();
    await fetchUsecases();
  } catch (err) {
    alert(`Connector run error: ${err}`);
  }
};

if (btnRunAllConnectors) {
  btnRunAllConnectors.addEventListener("click", async () => {
    btnRunAllConnectors.disabled = true;
    btnRunAllConnectors.textContent = "Running connector suite...";
    try {
      const res = await fetch("/api/run_all", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(getRunConfig())
      });
      const data = await res.json();
      alert(`All suite completed: ${data.passed} PASSED, ${data.failed} FAILED out of ${data.total} total tests.`);
      await fetchConnectors();
      await fetchUsecases();
    } catch (err) {
      alert("Run all connectors failed: " + err);
    } finally {
      btnRunAllConnectors.disabled = false;
      btnRunAllConnectors.textContent = "▶ Run All Connector Tests";
    }
  });
}

// -------------------------------------------------------------
// Findings & Architectural Weaknesses Hub
// -------------------------------------------------------------
let allFindings = [];
let activeFindingCategoryFilter = "all";
let findingSearchQuery = "";

const inputFindingSearch = document.getElementById("inputFindingSearch");
if (inputFindingSearch) {
  inputFindingSearch.addEventListener("input", () => {
    findingSearchQuery = inputFindingSearch.value.trim().toLowerCase();
    renderFindingsList();
  });
}

// Modal: Create New Finding / Task
const btnOpenNewFindingModal = document.getElementById("btnOpenNewFindingModal");
const modalNewFinding = document.getElementById("modalNewFinding");
const btnCloseNewFindingModal = document.getElementById("btnCloseNewFindingModal");
const btnCancelNewFinding = document.getElementById("btnCancelNewFinding");
const btnSubmitNewFinding = document.getElementById("btnSubmitNewFinding");

const inputNewFindingTitle = document.getElementById("inputNewFindingTitle");
const selNewFindingPriority = document.getElementById("selNewFindingPriority");
const selNewFindingCategory = document.getElementById("selNewFindingCategory");
const inputNewFindingComponent = document.getElementById("inputNewFindingComponent");
const textNewFindingDesc = document.getElementById("textNewFindingDesc");
const textNewFindingRootCause = document.getElementById("textNewFindingRootCause");
const textNewFindingPatch = document.getElementById("textNewFindingPatch");
const inputNewFindingRepro = document.getElementById("inputNewFindingRepro");

if (btnOpenNewFindingModal && modalNewFinding) {
  btnOpenNewFindingModal.addEventListener("click", () => {
    modalNewFinding.classList.add("open");
    if (inputNewFindingTitle) {
      inputNewFindingTitle.value = "";
      setTimeout(() => inputNewFindingTitle.focus(), 50);
    }
    if (textNewFindingDesc) textNewFindingDesc.value = "";
    if (textNewFindingRootCause) textNewFindingRootCause.value = "";
    if (textNewFindingPatch) textNewFindingPatch.value = "";
    if (inputNewFindingRepro) inputNewFindingRepro.value = "";
  });
}

if (btnCloseNewFindingModal && modalNewFinding) {
  btnCloseNewFindingModal.addEventListener("click", () => modalNewFinding.classList.remove("open"));
}

if (btnCancelNewFinding && modalNewFinding) {
  btnCancelNewFinding.addEventListener("click", () => modalNewFinding.classList.remove("open"));
}

if (modalNewFinding) {
  modalNewFinding.addEventListener("click", (e) => {
    if (e.target === modalNewFinding) modalNewFinding.classList.remove("open");
  });
}

if (btnSubmitNewFinding) {
  btnSubmitNewFinding.addEventListener("click", async () => {
    const title = inputNewFindingTitle ? inputNewFindingTitle.value.trim() : "";
    const description = textNewFindingDesc ? textNewFindingDesc.value.trim() : "";
    if (!title || !description) {
      alert("Please enter at least a Task Title and Description.");
      return;
    }

    const payload = {
      title,
      description,
      priority: selNewFindingPriority ? selNewFindingPriority.value : "p1",
      category: selNewFindingCategory ? selNewFindingCategory.value : "general",
      component: inputNewFindingComponent && inputNewFindingComponent.value.trim() ? inputNewFindingComponent.value.trim() : "agent_core",
      root_cause: textNewFindingRootCause ? textNewFindingRootCause.value.trim() : "",
      ai_patch_recommendation: textNewFindingPatch ? textNewFindingPatch.value.trim() : "",
      reproduction_test: inputNewFindingRepro ? inputNewFindingRepro.value.trim() : "",
      status: "open",
      severity: selNewFindingPriority && selNewFindingPriority.value === "p0" ? "critical" : "warning"
    };

    try {
      btnSubmitNewFinding.disabled = true;
      btnSubmitNewFinding.textContent = "Creating...";
      const res = await fetch("/api/findings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      });
      const data = await res.json();
      if (data.ok) {
        modalNewFinding.classList.remove("open");
        await fetchFindings();
      } else {
        alert("Failed to create task: " + JSON.stringify(data));
      }
    } catch (err) {
      alert("Error creating task: " + err);
    } finally {
      btnSubmitNewFinding.disabled = false;
      btnSubmitNewFinding.textContent = "➕ Create Task";
    }
  });
}

if (findingFilterP0) findingFilterP0.addEventListener("click", () => filterFindingsBy("p0"));
if (findingFilterP1) findingFilterP1.addEventListener("click", () => filterFindingsBy("p1"));
if (findingFilterP2) findingFilterP2.addEventListener("click", () => filterFindingsBy("p2"));

const findingsCategoryBar = document.getElementById("findingsCategoryBar");
if (findingsCategoryBar) {
  const catBtns = findingsCategoryBar.querySelectorAll("button[data-find-cat]");
  catBtns.forEach(b => {
    b.addEventListener("click", () => {
      catBtns.forEach(btn => btn.classList.remove("active"));
      b.classList.add("active");
      activeFindingCategoryFilter = b.getAttribute("data-find-cat") || "all";
      renderFindingsList();
    });
  });
}

function filterFindingsBy(p) {
  activeFindingPriorityFilter = activeFindingPriorityFilter === p ? "all" : p;
  if (findingFilterP0) findingFilterP0.style.outline = activeFindingPriorityFilter === 'p0' ? '2px solid var(--accent-red)' : 'none';
  if (findingFilterP1) findingFilterP1.style.outline = activeFindingPriorityFilter === 'p1' ? '2px solid var(--accent-yellow)' : 'none';
  if (findingFilterP2) findingFilterP2.style.outline = activeFindingPriorityFilter === 'p2' ? '2px solid var(--accent-blue)' : 'none';
  renderFindingsList();
}

async function fetchFindings() {
  if (!findingsList) return;
  try {
    const res = await fetch("/api/findings");
    const data = await res.json();
    allFindings = data.findings || [];

    if (findingStatTotal) findingStatTotal.textContent = data.total;
    if (findingStatP0) findingStatP0.textContent = data.active_by_priority.p0;
    if (findingStatP1) findingStatP1.textContent = data.active_by_priority.p1;
    if (findingStatP2) findingStatP2.textContent = data.active_by_priority.p2;
    if (findingStatOpen) findingStatOpen.textContent = data.open;
    if (findingStatResolved) findingStatResolved.textContent = data.resolved;

    renderFindingsList();
  } catch (err) {
    findingsList.innerHTML = `<div style="color: var(--accent-red);">Failed to load findings: ${escapeHtml(err)}</div>`;
  }
}

window.copySingleFindingPrompt = function(findingId) {
  const f = allFindings.find(item => item.id === findingId);
  if (!f) return;

  const prompt = `# AGENT TASK: [${f.priority.toUpperCase()}] ${f.id} — ${f.title}
**Status**: ${f.status} | **Priority**: ${f.priority.toUpperCase()}
**Component**: ${f.component || "agent_core"} | **Category**: ${f.category || "general"}

## 🎯 Task Goal & Description
${f.description}

## 🔍 Technical Root Cause & Context
${f.root_cause || "Not specified."}

## 🛠️ Step-by-Step AI Agent Instructions
${f.ai_patch_recommendation || "Implement fix adhering to zero regression policy."}

${f.reproduction_test ? `## 🧪 Verification & Reproduction Command\n\`./farm harness run ${f.reproduction_test}\`\n` : ""}
---
*Instructed from AI Agents Farm Backlog Hub*`;

  navigator.clipboard.writeText(prompt).then(() => {
    alert(`📋 Copied Agent Prompt for ${f.id} to clipboard! Paste it into any AI agent chat to execute.`);
  }).catch(err => {
    alert("Clipboard copy failed: " + err);
  });
};

function renderFindingsList() {
  if (!findingsList) return;
  findingsList.innerHTML = "";

  const filtered = allFindings.filter(f => {
    if (activeFindingPriorityFilter !== "all" && f.priority !== activeFindingPriorityFilter) return false;
    if (activeFindingCategoryFilter !== "all" && (f.category || "general") !== activeFindingCategoryFilter) return false;
    if (findingSearchQuery) {
      const q = findingSearchQuery;
      const match = (f.title || "").toLowerCase().includes(q) ||
                    (f.id || "").toLowerCase().includes(q) ||
                    (f.component || "").toLowerCase().includes(q) ||
                    (f.description || "").toLowerCase().includes(q) ||
                    (f.root_cause || "").toLowerCase().includes(q) ||
                    (f.ai_patch_recommendation || "").toLowerCase().includes(q) ||
                    (f.category || "").toLowerCase().includes(q);
      if (!match) return false;
    }
    return true;
  });

  if (filtered.length === 0) {
    findingsList.innerHTML = `<div style="padding: 40px; text-align: center; color: var(--text-muted);">No findings match this category / priority / search filter.</div>`;
    return;
  }

  filtered.forEach(f => {
    const card = document.createElement("div");
    card.className = "farm-card";
    card.style.borderLeft = f.priority === 'p0' ? '3px solid var(--accent-red)' : (f.priority === 'p1' ? '3px solid var(--accent-yellow)' : '3px solid var(--accent-blue)');

    const pColor = f.priority === 'p0' ? 'var(--accent-red)' : (f.priority === 'p1' ? 'var(--accent-yellow)' : 'var(--accent-blue)');
    const catBadge = f.category
      ? `<span class="badge-tag" style="background: rgba(99, 102, 241, 0.15); color: #818cf8; border-color: rgba(99, 102, 241, 0.3); font-size: 11px; font-weight: 700;">🏷️ ${escapeHtml(f.category)}</span>`
      : "";

    card.innerHTML = `
      <div style="display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 8px; flex-wrap: wrap; gap: 8px;">
        <div style="display: flex; align-items: center; gap: 8px; flex-wrap: wrap;">
          <span style="font-weight: 700; font-family: var(--font-mono); font-size: 13.5px; color: ${pColor};">${escapeHtml(f.id)}</span>
          <span class="badge-pill badge-${f.status === 'resolved' ? 'passed' : (f.priority === 'p0' ? 'failed' : 'idle')}" style="text-transform: uppercase;">${escapeHtml(f.priority)}</span>
          ${catBadge}
          <span style="font-size: 12px; color: var(--text-muted); font-family: var(--font-mono);">[${escapeHtml(f.component)}]</span>
        </div>
        <div style="display: flex; gap: 8px; align-items: center;">
          <button class="secondary icon-btn" style="padding: 3px 8px; font-size: 11.5px; font-weight: 600;" onclick="window.copySingleFindingPrompt('${f.id}')" title="Copy structured prompt for any AI agent">
            📋 Copy Prompt for Agent
          </button>
          <select style="font-size: 11px; padding: 2px 6px;" onchange="window.updateFindingStatus('${f.id}', null, this.value)">
            <option value="open" ${f.status === 'open' ? 'selected' : ''}>🟡 Open</option>
            <option value="in_progress" ${f.status === 'in_progress' ? 'selected' : ''}>🔵 In Progress</option>
            <option value="resolved" ${f.status === 'resolved' ? 'selected' : ''}>🟢 Resolved</option>
          </select>
          <select style="font-size: 11px; padding: 2px 6px;" onchange="window.updateFindingStatus('${f.id}', this.value, null)">
            <option value="p0" ${f.priority === 'p0' ? 'selected' : ''}>P0 Blocker</option>
            <option value="p1" ${f.priority === 'p1' ? 'selected' : ''}>P1 High</option>
            <option value="p2" ${f.priority === 'p2' ? 'selected' : ''}>P2 Medium</option>
            <option value="p3" ${f.priority === 'p3' ? 'selected' : ''}>P3 Low</option>
          </select>
        </div>
      </div>

      <h3 style="font-family: var(--font-tech); font-size: 15px; font-weight: 700; margin-bottom: 6px;">${escapeHtml(f.title)}</h3>
      <p style="font-size: 13px; color: var(--text-main); margin-bottom: 10px; line-height: 1.55;">${escapeHtml(f.description)}</p>

      ${f.root_cause ? `
        <div style="background: var(--surface); padding: 8px 12px; border-radius: 6px; font-size: 12.5px; border: 1px solid var(--border); margin-bottom: 10px;">
          <strong style="color: var(--accent-red);">Root Cause:</strong> <span style="color: var(--text-muted);">${escapeHtml(f.root_cause)}</span>
        </div>
      ` : ''}

      ${f.ai_patch_recommendation ? `
        <div style="background: var(--code-bg); padding: 10px 12px; border-radius: 6px; font-size: 12.5px; border: 1px solid var(--border);">
          <strong style="color: var(--accent-green);">💡 AI Agent Instructions & Patch:</strong>
          <div style="margin-top: 4px; color: #7ee787; white-space: pre-wrap; font-family: var(--font-mono); font-size: 12px;">${escapeHtml(f.ai_patch_recommendation)}</div>
        </div>
      ` : ''}

      ${f.reproduction_test ? `
        <div style="margin-top: 10px; font-size: 12px;">
          <span style="color: var(--text-muted);">Reproduction Test:</span>
          <a href="#" style="color: var(--accent-blue); text-decoration: none; margin-left: 4px; font-family: var(--font-mono);" onclick="window.openTestInInspector('${f.reproduction_test}'); return false;">
            🧪 ${escapeHtml(f.reproduction_test)}
          </a>
        </div>
      ` : ''}
    `;

    findingsList.appendChild(card);
  });
}

window.updateFindingStatus = async function(id, priority, status) {
  try {
    const payload = {};
    if (priority) payload.priority = priority;
    if (status) payload.status = status;
    await fetch(`/api/findings/${id}/update`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });
    await fetchFindings();
  } catch (err) {
    alert("Failed to update finding: " + err);
  }
};

if (btnExportFindings) {
  btnExportFindings.addEventListener("click", () => {
    let md = "# AI Agents Farm · Findings & System Weaknesses Brief\\n\\n";
    allFindings.forEach(f => {
      md += `## [${f.priority.toUpperCase()}] ${f.id}: ${f.title}\\n`;
      md += `- **Status**: ${f.status} | **Component**: ${f.component}\\n`;
      md += `- **Description**: ${f.description}\\n`;
      md += `- **Root Cause**: ${f.root_cause}\\n`;
      md += `- **Suggested Patch**: ${f.ai_patch_recommendation}\\n`;
      if (f.reproduction_test) md += `- **Reproduction**: ./farm harness run ${f.reproduction_test}\\n`;
      md += "\\n---\\n\\n";
    });
    navigator.clipboard.writeText(md).then(() => {
      alert("📋 Copied full Agent Findings Brief to clipboard!");
    });
  });
}

// Initial boot
fetchUsecases();
fetchReports();
