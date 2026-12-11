(() => {
  const apiBase = document.querySelector('meta[name="aevora-files-api"]')?.content || "http://127.0.0.1:5070";
  const state = { root: "", path: "", entries: [], selected: null, view: "list", sort: "name" };
  const rootSelect = document.getElementById("rootSelect");
  const content = document.getElementById("filesContent");
  const breadcrumbs = document.getElementById("breadcrumbs");
  const fileSearch = document.getElementById("fileSearch");

  const escapeText = (value) => String(value).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" })[c]);
  const formatSize = (size) => size == null ? "Folder" : size < 1024 ? `${size} B` : `${(size / 1024).toFixed(1)} KB`;

  async function request(url, options) {
    const response = await fetch(`${apiBase}${url}`, options);
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.message || "File service request failed");
    return payload;
  }

  function renderBreadcrumbs() {
    const segments = state.path ? state.path.split("/").filter(Boolean) : [];
    const nodes = [Object.assign(document.createElement("button"), { className: "crumb", type: "button", textContent: state.root })];
    nodes[0].addEventListener("click", () => navigate(""));
    segments.forEach((segment, index) => {
      const separator = Object.assign(document.createElement("span"), { className: "crumb-separator", textContent: "/" });
      const button = Object.assign(document.createElement("button"), { className: "crumb", type: "button", textContent: segment });
      button.addEventListener("click", () => navigate(segments.slice(0, index + 1).join("/")));
      nodes.push(separator, button);
    });
    breadcrumbs.replaceChildren(...nodes);
  }

  function setSelected(entry) {
    state.selected = entry;
    document.getElementById("propertiesButton").disabled = !entry;
    renderEntries();
  }

  function actionButton(label, action, entry) {
    const button = document.createElement("button");
    button.className = "file-action";
    button.type = "button";
    button.textContent = label;
    button.title = `${label} ${entry.name}`;
    button.addEventListener("click", async (event) => {
      event.stopPropagation();
      await runAction(action, entry);
    });
    return button;
  }

  function renderEntries() {
    content.className = `files-content files-content--${state.view}`;
    if (!state.entries.length) {
      content.innerHTML = '<div class="files-empty">This folder is empty or no files match the search.</div>';
      return;
    }
    content.replaceChildren(...state.entries.map((entry) => {
      const row = document.createElement("article");
      row.className = `file-row${state.selected?.path === entry.path ? " is-selected" : ""}`;
      row.innerHTML = `
        <span class="file-icon" aria-hidden="true">${entry.isDirectory ? "DIR" : "FILE"}</span>
        <span class="file-name">${escapeText(entry.name)}</span>
        <span class="file-meta">${entry.isDirectory ? "Folder" : escapeText(entry.extension || "File")}</span>
        <span class="file-meta">${entry.isDirectory ? "—" : formatSize(entry.size)}</span>
        <span class="file-actions"></span>
      `;
      row.addEventListener("click", () => setSelected(entry));
      row.addEventListener("dblclick", () => entry.isDirectory && navigate(entry.path));
      const actions = row.querySelector(".file-actions");
      actions.append(actionButton("Rename", "rename", entry), actionButton("Copy", "copy", entry), actionButton("Move", "move", entry), actionButton("Delete", "delete", entry));
      return row;
    }));
  }

  async function navigate(path) {
    try {
      const params = new URLSearchParams({ root: state.root, path, q: fileSearch.value, sort: state.sort });
      const payload = await request(`/list?${params}`);
      state.path = payload.path;
      state.entries = payload.entries;
      state.selected = null;
      renderBreadcrumbs();
      renderEntries();
    } catch (error) {
      window.AevoraUI.notify("Files unavailable", error.message, "danger");
    }
  }

  async function runAction(action, entry) {
    const name = action === "rename" ? window.prompt("New name", entry.name) : null;
    const destination = action === "copy" || action === "move" ? window.prompt("Destination folder path", state.path) : null;
    if ((action === "rename" && !name) || ((action === "copy" || action === "move") && destination == null)) return;
    if (action === "delete" && !window.confirm(`Delete ${entry.name}?`)) return;
    try {
      await request("/action", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action, root: state.root, path: entry.path, name, destination }),
      });
      window.AevoraUI.notify("File operation complete", `${action} finished for ${entry.name}.`);
      navigate(state.path);
    } catch (error) {
      window.AevoraUI.notify("File operation blocked", error.message, "danger");
    }
  }

  rootSelect.addEventListener("change", () => { state.root = rootSelect.value; state.path = ""; navigate(""); });
  fileSearch.addEventListener("input", () => navigate(state.path));
  document.getElementById("sortSelect").addEventListener("change", (event) => { state.sort = event.target.value; navigate(state.path); });
  document.getElementById("listViewButton").addEventListener("click", () => { state.view = "list"; renderEntries(); });
  document.getElementById("gridViewButton").addEventListener("click", () => { state.view = "grid"; renderEntries(); });
  document.getElementById("themeButton").addEventListener("click", () => window.AevoraUI.toggleTheme());
  document.getElementById("newFolderButton").addEventListener("click", async () => {
    const name = window.prompt("Folder name");
    if (!name) return;
    try {
      await request("/action", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action: "create-folder", root: state.root, path: state.path, name }) });
      window.AevoraUI.notify("Folder created", name);
      navigate(state.path);
    } catch (error) { window.AevoraUI.notify("Could not create folder", error.message, "danger"); }
  });
  document.getElementById("propertiesButton").addEventListener("click", async () => {
    if (!state.selected) return;
    try {
      const params = new URLSearchParams({ root: state.root, path: state.selected.path });
      const data = await request(`/properties?${params}`);
      window.alert(`${data.name}\n\nPath: ${data.path}\nSize: ${formatSize(data.size)}\nType: ${data.isDirectory ? "Folder" : data.extension || "File"}`);
    } catch (error) { window.AevoraUI.notify("Properties unavailable", error.message, "danger"); }
  });

  (async () => {
    try {
      const payload = await request("/roots");
      rootSelect.replaceChildren(...payload.roots.map((root) => Object.assign(document.createElement("option"), { value: root.name, textContent: root.name })));
      state.root = payload.roots[0]?.name || "";
      if (state.root) navigate("");
    } catch (error) { content.innerHTML = `<div class="files-empty">Start services/file-manager/file_manager.py to browse configured development folders.</div>`; }
  })();
})();