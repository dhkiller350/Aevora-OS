(() => {
  const apiBase =
    document.querySelector('meta[name="aevora-search-api"]')?.content ||
    "http://127.0.0.1:5050";
  const state = { category: "", query: "" };
  const input = document.getElementById("searchInput");
  const results = document.getElementById("results");
  const title = document.getElementById("resultsTitle");
  const connection = document.getElementById("connectionState");
  const webSearchButton = document.getElementById("webSearchButton");
  const webProvider = document.getElementById("webProvider");

  function escapeText(value) {
    return String(value).replace(/[&<>"']/g, (character) => ({
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#039;",
    })[character]);
  }

  function resultIcon(category) {
    return {
      application: "A",
      command: ">_",
      file: "F",
      setting: "S",
    }[category] || "·";
  }

  function showEmpty(message, detail) {
    results.innerHTML = `
      <div class="search-empty">
        <span class="search-empty__orb" aria-hidden="true"></span>
        <h4>${escapeText(message)}</h4>
        <p>${escapeText(detail)}</p>
      </div>
    `;
  }

  function renderRows(rows) {
    if (!rows.length) {
      showEmpty("No local matches", "The index did not find an installed application, file, setting, or command matching that query.");
      return;
    }
    results.innerHTML = rows
      .map((row) => {
        const action = row.action || { type: "none" };
        const label = {
          "launch-app": "Open",
          "launch-desktop": "Launch",
          "open-settings": "Open settings",
          "open-file": "Open in Files",
          "open-command": "View",
        }[action.type];
        return `
        <article class="result-row">
          <span class="result-row__icon" aria-hidden="true">${escapeText(resultIcon(row.type || row.category))}</span>
          <div class="result-row__body">
            <h4 class="result-row__title">${escapeText(row.title)}</h4>
            <p class="result-row__description">${escapeText(row.description || "Indexed local result")}</p>
            ${row.path ? `<p class="result-row__path">${escapeText(row.path)}</p>` : ""}
          </div>
          <span class="result-kind">${escapeText(row.type || row.category)}</span>
          ${label ? `<button class="ui-button result-action" type="button" data-action="${escapeText(action.type)}" data-result-id="${escapeText(action.resultId || row.id)}" data-path="${escapeText(action.path || row.path || "")}" data-app-id="${escapeText(action.appId || "")}">${label}</button>` : ""}
        </article>
      `;
      })
      .join("");
    results.querySelectorAll(".result-action").forEach((button) => {
      button.addEventListener("click", async () => {
        const action = button.dataset.action;
        try {
          if (action === "launch-app") {
            window.parent.postMessage({ type: "aevora-open-app", appId: button.dataset.appId }, window.location.origin);
          } else if (action === "launch-desktop") {
            const response = await fetch(`${apiBase}/action`, {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ resultId: button.dataset.resultId }),
            });
            const payload = await response.json();
            if (!response.ok) throw new Error(payload.message || payload.error);
          } else {
            window.parent.postMessage({ type: `aevora-${action}`, path: button.dataset.path }, window.location.origin);
          }
        } catch (error) {
          window.AevoraUI.notify("Action unavailable", error.message, "danger");
        }
      });
    });
  }

  async function search() {
    state.query = input.value.trim();
    if (!state.query) {
      title.textContent = "Start with a search";
      showEmpty("Your local index is ready.", "Search results will come from the installed app registry and files that actually exist on this device.");
      return;
    }
    title.textContent = `Results for “${state.query}”`;
    webSearchButton.disabled = false;
    results.innerHTML = '<p class="results-loading">Searching the local index…</p>';
    const params = new URLSearchParams({ q: state.query, limit: "40" });
    if (state.category) params.set("type", state.category);
    try {
      const response = await fetch(`${apiBase}/search?${params.toString()}`);
      if (!response.ok) throw new Error(`Search service returned ${response.status}`);
      const payload = await response.json();
      connection.classList.remove("is-offline");
      connection.innerHTML = "<i></i> Local index";
      renderRows(Array.isArray(payload.results) ? payload.results : []);
    } catch (error) {
      connection.classList.add("is-offline");
      connection.innerHTML = "<i></i> Index offline";
      showEmpty("Search service is offline", "Start services/search-indexer to search real local data. Aevora will not show placeholder results.");
    }
  }

  document.getElementById("searchForm").addEventListener("submit", (event) => {
    event.preventDefault();
    search();
  });
  document.getElementById("filterRow").addEventListener("click", (event) => {
    const button = event.target.closest("[data-category]");
    if (!button) return;
    state.category = button.dataset.category;
    document.querySelectorAll(".filter-chip").forEach((chip) => chip.classList.toggle("is-active", chip === button));
    if (state.query) search();
  });
  document.getElementById("reindexButton").addEventListener("click", async () => {
    try {
      await fetch(`${apiBase}/reindex`, { method: "POST" });
      window.AevoraUI.notify("Index refreshed", "The local search index was rebuilt from current files.");
      if (state.query) search();
    } catch (error) {
      window.AevoraUI.notify("Index unavailable", "The search service is not running.", "danger");
    }
  });
  document.getElementById("themeButton").addEventListener("click", () => {
    window.AevoraUI.toggleTheme();
  });
  webSearchButton.addEventListener("click", () => {
    const query = input.value.trim();
    if (!query) return;
    const encodedQuery = encodeURIComponent(query);
    const urls = {
      bing: `https://www.bing.com/search?q=${encodedQuery}`,
      brave: `https://search.brave.com/search?q=${encodedQuery}`,
      duckduckgo: `https://duckduckgo.com/?q=${encodedQuery}`,
      google: `https://www.google.com/search?q=${encodedQuery}`,
    };
    window.open(urls[webProvider.value], "_blank", "noopener,noreferrer");
  });
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter") search();
  });
})();