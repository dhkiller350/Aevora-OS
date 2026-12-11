(() => {
  const state = {
    apps: [],
    category: "All",
    focusedWindowId: null,
    nextWindowNumber: 1,
    recentIds: JSON.parse(localStorage.getItem("aevora-recent-apps") || "[]"),
    windows: new Map(),
    bootRequestHandled: false,
  };

  const byId = (id) => document.getElementById(id);
  const launcher = byId("launcher");
  const serverApi = "http://127.0.0.1:5090";

  function iconFor(app) {
    return app.icon === "search" ? "⌕" : app.name.slice(0, 1).toUpperCase();
  }

  function escapeText(value) {
    return String(value).replace(/[&<>"']/g, (character) => ({
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#039;",
    })[character]);
  }

  function filteredApps() {
    const query = byId("launcherSearch").value.trim().toLowerCase();
    return state.apps.filter((app) => {
      const matchesCategory = state.category === "All" || app.category === state.category;
      const matchesQuery =
        !query ||
        app.name.toLowerCase().includes(query) ||
        app.description.toLowerCase().includes(query);
      return matchesCategory && matchesQuery;
    });
  }

  function appTile(app) {
    const button = document.createElement("button");
    button.className = "app-tile";
    button.type = "button";
    button.innerHTML = `
      <span class="app-tile__glyph" aria-hidden="true">${escapeText(iconFor(app))}</span>
      <span class="app-tile__copy">
        <span class="app-tile__name">${escapeText(app.name)}</span>
        <span class="app-tile__category">${escapeText(app.category)}</span>
      </span>
    `;
    button.addEventListener("click", () => openApp(app));
    return button;
  }

  function renderLauncher() {
    const visibleApps = filteredApps();
    const favoriteApps = visibleApps.filter((app) => app.favorite);
    const categories = ["All", ...new Set(state.apps.map((app) => app.category))];

    byId("favoriteCount").textContent = String(favoriteApps.length);
    byId("appCount").textContent = String(visibleApps.length);
    byId("favoriteApps").replaceChildren(
      ...(favoriteApps.length
        ? favoriteApps.map(appTile)
        : [Object.assign(document.createElement("p"), { className: "empty-state", textContent: "No favorites match this search." })]),
    );
    byId("appGrid").replaceChildren(
      ...(visibleApps.length
        ? visibleApps.map(appTile)
        : [Object.assign(document.createElement("p"), { className: "empty-state", textContent: "No installed applications match." })]),
    );
    byId("categoryRow").replaceChildren(
      ...categories.map((category) => {
        const chip = document.createElement("button");
        chip.className = `category-chip${category === state.category ? " is-active" : ""}`;
        chip.type = "button";
        chip.textContent = category;
        chip.addEventListener("click", () => {
          state.category = category;
          renderLauncher();
        });
        return chip;
      }),
    );
    byId("recentApps").replaceChildren(
      ...(state.recentIds.length
        ? state.recentIds.map((id) => state.apps.find((app) => app.id === id)).filter(Boolean).map((app) => {
            const item = document.createElement("button");
            item.className = "recent-item";
            item.type = "button";
            item.innerHTML = `
              <span class="recent-item__glyph" aria-hidden="true">${escapeText(iconFor(app))}</span>
              <span class="recent-item__name">${escapeText(app.name)}</span>
            `;
            item.addEventListener("click", () => openApp(app));
            return item;
          })
        : [Object.assign(document.createElement("p"), { className: "empty-state", textContent: "Your opened apps will appear here." })]),
    );
  }

  function rememberApp(app) {
    state.recentIds = [app.id, ...state.recentIds.filter((id) => id !== app.id)].slice(0, 5);
    localStorage.setItem("aevora-recent-apps", JSON.stringify(state.recentIds));
  }

  function focusWindow(windowId) {
    state.focusedWindowId = windowId;
    state.windows.forEach(({ element, chip }) => {
      const focused = element.dataset.windowId === windowId;
      element.classList.toggle("is-focused", focused);
      chip.classList.toggle("is-active", focused);
      if (focused) element.style.zIndex = String(20 + state.windows.size);
    });
  }

  function addWindowChip(app, windowId) {
    const chip = document.createElement("button");
    chip.className = "window-chip";
    chip.type = "button";
    chip.innerHTML = `<span aria-hidden="true">${escapeText(iconFor(app))}</span><span>${escapeText(app.name)}</span>`;
    chip.addEventListener("click", () => {
      const windowState = state.windows.get(windowId);
      if (!windowState) return;
      windowState.element.classList.remove("is-minimized");
      focusWindow(windowId);
    });
    byId("taskbarWindows").append(chip);
    return chip;
  }

  function makeDraggable(element, handle) {
    handle.addEventListener("pointerdown", (event) => {
      if (element.classList.contains("is-maximized") || event.target.closest("button")) return;
      const rect = element.getBoundingClientRect();
      const start = { x: event.clientX, y: event.clientY, left: rect.left, top: rect.top };
      handle.setPointerCapture(event.pointerId);
      const move = (moveEvent) => {
        const parent = element.parentElement.getBoundingClientRect();
        const left = Math.max(8, Math.min(parent.width - element.offsetWidth - 8, start.left - parent.left + moveEvent.clientX - start.x));
        const top = Math.max(8, Math.min(parent.height - element.offsetHeight - 8, start.top - parent.top + moveEvent.clientY - start.y));
        element.style.left = `${left}px`;
        element.style.top = `${top}px`;
        element.style.transform = "none";
      };
      const stop = () => {
        handle.releasePointerCapture(event.pointerId);
        handle.removeEventListener("pointermove", move);
        handle.removeEventListener("pointerup", stop);
      };
      handle.addEventListener("pointermove", move);
      handle.addEventListener("pointerup", stop);
    });
  }

  function openApp(app) {
    launcher.hidden = true;
    rememberApp(app);
    const existing = [...state.windows.entries()].find(([, value]) => value.app.id === app.id);
    if (existing) {
      existing[1].element.classList.remove("is-minimized");
      focusWindow(existing[0]);
      return;
    }

    const windowId = `${app.id}-${state.nextWindowNumber++}`;
    const element = document.createElement("section");
    element.className = "aevora-window is-focused";
    element.dataset.windowId = windowId;
    element.setAttribute("role", "dialog");
    element.setAttribute("aria-label", app.name);
    const entryPoint = app.entryPoint.replace(/^apps\//, "../");
    element.innerHTML = `
      <header class="window-titlebar">
        <span class="window-app-mark" aria-hidden="true">${escapeText(iconFor(app))}</span>
        <span class="window-title">${escapeText(app.name)}</span>
        <div class="window-controls">
          <button class="ui-button ui-button--icon window-minimize" type="button" aria-label="Minimize ${escapeText(app.name)}">−</button>
          <button class="ui-button ui-button--icon window-maximize" type="button" aria-label="Maximize ${escapeText(app.name)}">□</button>
          <button class="ui-button ui-button--icon window-close" type="button" aria-label="Close ${escapeText(app.name)}">×</button>
        </div>
      </header>
      <iframe class="window-frame" title="${escapeText(app.name)}" src="${entryPoint}"></iframe>
    `;
    byId("windowLayer").append(element);
    const chip = addWindowChip(app, windowId);
    const windowState = { app, chip, element };
    state.windows.set(windowId, windowState);
    element.addEventListener("pointerdown", () => focusWindow(windowId));
    element.querySelector(".window-minimize").addEventListener("click", () => element.classList.add("is-minimized"));
    element.querySelector(".window-maximize").addEventListener("click", () => {
      element.classList.toggle("is-maximized");
      if (!element.classList.contains("is-maximized")) {
        element.style.left = "";
        element.style.top = "";
        element.style.transform = "";
      }
      focusWindow(windowId);
    });
    element.querySelector(".window-close").addEventListener("click", () => {
      state.windows.delete(windowId);
      chip.remove();
      element.remove();
    });
    makeDraggable(element, element.querySelector(".window-titlebar"));
    focusWindow(windowId);
    window.AevoraUI.notify(app.name, "Opened in a new desktop window.");
  }

  function showDialog(title, copy) {
    const host = byId("dialogHost");
    host.hidden = false;
    host.innerHTML = `
      <div class="ui-dialog-backdrop" data-dialog-dismiss>
        <section class="ui-dialog" role="dialog" aria-modal="true" aria-labelledby="dialog-title">
          <h2 class="ui-dialog__title" id="dialog-title">${escapeText(title)}</h2>
          <p class="ui-dialog__copy">${escapeText(copy)}</p>
          <button class="ui-button ui-button--primary" type="button" data-dialog-close>Close</button>
        </section>
      </div>
    `;
    const close = () => {
      host.hidden = true;
      host.replaceChildren();
    };
    host.querySelector("[data-dialog-close]").addEventListener("click", close);
    host.querySelector("[data-dialog-dismiss]").addEventListener("click", (event) => {
      if (event.target === event.currentTarget) close();
    });
  }

  function openInstaller() {
    const app = state.apps.find((item) => item.id === "aevora-installer");
    if (app) {
      openApp(app);
    } else {
      showDialog("Installer unavailable", "The Aevora installer application is not present in the application registry.");
    }
  }

  window.addEventListener("message", (event) => {
    if (event.origin !== window.location.origin || !event.data || typeof event.data !== "object") return;
    const appId = event.data.appId
      || (event.data.type === "aevora-open-settings" ? "aevora-settings" : null)
      || (event.data.type === "aevora-open-file" ? "aevora-files" : null);
    if (!appId) return;
    const app = state.apps.find((item) => item.id === appId);
    if (app) openApp(app);
  });

  async function refreshServerStatus() {
    const statusText = byId("serverStatusText");
    try {
      const response = await fetch(`${serverApi}/status`, { cache: "no-store" });
      const status = await response.json();
      statusText.textContent = status.online ? "Pi online" : "Pi offline";
      byId("serverButton").title = status.online
        ? `Aevora server connected at ${status.baseUrl}`
        : `Aevora server offline at ${status.baseUrl}`;
      return status;
    } catch {
      statusText.textContent = "Pi offline";
      byId("serverButton").title = "Aevora server gateway unavailable";
      return { online: false };
    }
  }

  async function refreshSystemTelemetry() {
    const telemetryUrl = window.AEVORA_TELEMETRY_URL || "http://127.0.0.1:5110/telemetry";
    const networkText = byId("networkStatusText");
    const batteryText = byId("batteryStatusText");
    const networkButton = byId("networkButton");
    const batteryButton = byId("batteryButton");
    try {
      const response = await fetch(telemetryUrl, { cache: "no-store" });
      if (!response.ok) throw new Error(`Telemetry request failed with ${response.status}`);
      const telemetry = await response.json();
      if (!state.bootRequestHandled) {
        const requestedApp = telemetry.boot?.hardware_test_requested
          ? "aevora-hardware-test"
          : telemetry.boot?.install_requested
            ? "aevora-installer"
            : null;
        if (requestedApp && state.apps.length > 0 && !sessionStorage.getItem("aevora-boot-request-handled")) {
          state.bootRequestHandled = true;
          sessionStorage.setItem("aevora-boot-request-handled", "1");
          const app = state.apps.find((item) => item.id === requestedApp);
          if (app) openApp(app);
        }
      }
      const network = telemetry.network || {};
      const battery = telemetry.battery || {};
      networkText.textContent = network.available
        ? network.connected ? "Network online" : "Network offline"
        : "Network unavailable";
      networkButton.title = network.available
        ? `${networkText.textContent}${network.default_interface ? ` · ${network.default_interface}` : ""}`
        : network.reason || "Network telemetry unavailable";
      batteryText.textContent = battery.available && battery.percent != null
        ? `${battery.percent}%${battery.charging ? " charging" : ""}`
        : "Battery unavailable";
      batteryButton.title = battery.available
        ? `${battery.status || "Battery status unavailable"}${battery.health ? ` · health ${battery.health}` : ""}`
        : battery.reason || "Battery telemetry unavailable";
    } catch {
      networkText.textContent = "Telemetry unavailable";
      batteryText.textContent = "Battery unavailable";
      networkButton.title = "System telemetry service unavailable";
      batteryButton.title = "System telemetry service unavailable";
    }
  }

  function toggleLauncher(force) {
    launcher.hidden = force === undefined ? !launcher.hidden : !force;
    if (!launcher.hidden) {
      byId("launcherSearch").focus();
      renderLauncher();
    }
  }

  function updateClock() {
    byId("clock").textContent = new Intl.DateTimeFormat(undefined, {
      hour: "numeric",
      minute: "2-digit",
    }).format(new Date());
  }

  async function loadRegistry() {
    try {
      const response = await fetch("../registry.json", { cache: "no-store" });
      if (!response.ok) throw new Error(`Registry request failed with ${response.status}`);
      const registry = await response.json();
      state.apps = Array.isArray(registry.apps) ? registry.apps : [];
      byId("desktopIcons").replaceChildren(
        ...state.apps.map((app) => {
          const icon = document.createElement("button");
          icon.className = "desktop-icon";
          icon.type = "button";
          icon.innerHTML = `
            <span class="desktop-icon__glyph" aria-hidden="true">${escapeText(iconFor(app))}</span>
            <span class="desktop-icon__label">${escapeText(app.name)}</span>
          `;
          icon.addEventListener("dblclick", () => openApp(app));
          icon.addEventListener("click", () => {
            document.querySelectorAll(".desktop-icon").forEach((node) => node.classList.remove("is-selected"));
            icon.classList.add("is-selected");
          });
          return icon;
        }),
      );
      renderLauncher();
    } catch (error) {
      window.AevoraUI.notify("App registry unavailable", "The desktop could not load installed applications.", "danger");
    }
  }

  byId("launcherButton").addEventListener("click", () => toggleLauncher());
  byId("closeLauncher").addEventListener("click", () => toggleLauncher(false));
  byId("launcherSearch").addEventListener("input", renderLauncher);
  byId("themeButton").addEventListener("click", () => {
    window.AevoraUI.toggleTheme();
    window.AevoraUI.notify("Appearance updated", `Using ${window.AevoraUI.getStoredTheme()} mode.`);
  });
  byId("notificationButton").addEventListener("click", () => {
    window.AevoraUI.notify("Notifications", "You are all caught up.");
  });
  byId("serverButton").addEventListener("click", async () => {
    const status = await refreshServerStatus();
    showDialog(
      status.online ? "Aevora Server connected" : "Aevora Server offline",
      status.online
        ? `Connected to ${status.baseUrl}. Updates, app metadata, repository content, and ISO releases use the Raspberry Pi server. Normal web traffic still uses this computer's network.`
        : "The Raspberry Pi server is offline or not configured. Aevora continues locally and normal web traffic is unaffected.",
    );
  });
  byId("clock").addEventListener("click", () => {
    const today = new Intl.DateTimeFormat(undefined, { dateStyle: "full" }).format(new Date());
    showDialog(today, "Calendar integration is reserved for the system services layer.");
  });
  byId("menuButton").addEventListener("click", () => {
    const menu = byId("systemMenu");
    menu.hidden = !menu.hidden;
  });
  document.querySelectorAll("[data-menu-action]").forEach((button) => {
    button.addEventListener("click", () => {
      byId("systemMenu").hidden = true;
      if (button.dataset.menuAction === "theme") byId("themeButton").click();
      if (button.dataset.menuAction === "install") openInstaller();
      if (button.dataset.menuAction === "about") showDialog("Aevora OS", "A focused Linux desktop for people who want their computer to feel like theirs.");
      if (button.dataset.menuAction === "search") {
        const app = state.apps.find((item) => item.id === "aevora-search");
        if (app) openApp(app);
      }
    });
  });
  document.addEventListener("keydown", (event) => {
    if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
      event.preventDefault();
      toggleLauncher(true);
    }
    if (event.key === "Escape" && !launcher.hidden) toggleLauncher(false);
  });

  updateClock();
  refreshSystemTelemetry();
  refreshServerStatus();
  window.setInterval(updateClock, 1000);
  window.setInterval(refreshSystemTelemetry, 3000);
  window.setInterval(refreshServerStatus, 30000);
  loadRegistry();
})();