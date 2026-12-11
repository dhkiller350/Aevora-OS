(() => {
  const apiBase = document.querySelector('meta[name="aevora-config-api"]')?.content || "http://127.0.0.1:5060";
  const state = { categories: [], settings: [], values: {}, activeCategory: "System" };
  const nav = document.getElementById("settingsNav");
  const panel = document.getElementById("settingsPanel");
  const connection = document.getElementById("connectionState");
  const nativeApis = {
    Network: document.querySelector('meta[name="aevora-network-api"]')?.content,
    Bluetooth: document.querySelector('meta[name="aevora-bluetooth-api"]')?.content,
    Sound: document.querySelector('meta[name="aevora-audio-api"]')?.content,
  };

  const escapeText = (value) => String(value).replace(/[&<>"']/g, (character) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;",
  })[character]);

  function renderNav() {
    nav.replaceChildren(...state.categories.map((category) => {
      const button = document.createElement("button");
      button.className = `settings-nav__item${category === state.activeCategory ? " is-active" : ""}`;
      button.type = "button";
      button.textContent = category;
      button.addEventListener("click", () => {
        state.activeCategory = category;
        renderNav();
        renderPanel();
      });
      return button;
    }));
  }

  function controlFor(definition) {
    if (definition.type === "boolean") {
      const toggle = document.createElement("button");
      toggle.className = "ui-toggle";
      toggle.type = "button";
      toggle.setAttribute("role", "switch");
      toggle.setAttribute("aria-checked", String(Boolean(state.values[definition.key])));
      toggle.addEventListener("click", () => save(definition, !Boolean(state.values[definition.key])));
      return toggle;
    }
    if (definition.type === "select") {
      const select = document.createElement("select");
      select.className = "setting-control";
      select.innerHTML = definition.options.map((option) => `<option value="${escapeText(option)}">${escapeText(option)}</option>`).join("");
      select.value = state.values[definition.key];
      select.addEventListener("change", () => save(definition, select.value));
      return select;
    }
    if (definition.type === "number") {
      const input = document.createElement("input");
      input.className = "setting-control";
      input.type = "range";
      input.min = definition.min;
      input.max = definition.max;
      input.value = state.values[definition.key];
      input.title = `${input.value}%`;
      input.addEventListener("change", () => save(definition, Number(input.value)));
      return input;
    }
    const input = document.createElement("input");
    input.className = "setting-control";
    input.type = "text";
    input.value = state.values[definition.key];
    input.disabled = definition.type === "readonly";
    input.addEventListener("change", () => save(definition, input.value));
    return input;
  }

  function renderPanel() {
    const definitions = state.settings.filter((definition) => definition.category === state.activeCategory);
    panel.innerHTML = `
      <p class="eyebrow">System configuration</p>
      <h2>${escapeText(state.activeCategory)}</h2>
      <p class="settings-panel__description">Values are validated and stored by the centralized Aevora configuration service.</p>
      <div class="settings-list"></div>
    `;
    const list = panel.querySelector(".settings-list");
    definitions.forEach((definition) => {
      const row = document.createElement("div");
      row.className = "setting-row";
      row.innerHTML = `
        <div class="setting-copy">
          <span class="setting-label">${escapeText(definition.label)}</span>
          <span class="setting-key">${escapeText(definition.key)}</span>
        </div>
      `;
      row.append(controlFor(definition));
      list.append(row);
    });
    renderNativeStatus(state.activeCategory);
  }

  function renderNativeStatus(category) {
    const api = nativeApis[category];
    if (!api) return;
    const section = document.createElement("section");
    section.className = "native-status";
    section.innerHTML = `
      <div class="native-status__header">
        <h3>Native Linux status</h3>
        <span class="connection-state"><i></i> Reading hardware</span>
      </div>
      <div class="native-status__body">Loading real ${escapeText(category.toLowerCase())} state…</div>
      <div class="native-status__actions"></div>
    `;
    panel.append(section);
    const body = section.querySelector(".native-status__body");
    const actions = section.querySelector(".native-status__actions");
    const button = (label, callback) => {
      const action = document.createElement("button");
      action.className = "ui-button";
      action.type = "button";
      action.textContent = label;
      action.addEventListener("click", callback);
      actions.append(action);
    };
    const load = async (path = "/status") => {
      const response = await fetch(`${api}${path}`, { cache: "no-store" });
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.message || payload.error || "Native service unavailable");
      return payload;
    };
    const post = async (path, payload) => {
      const response = await fetch(`${api}${path}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.message || result.error || "Native operation failed");
      return result;
    };
    const message = (text, danger = false) => {
      body.textContent = text;
      body.classList.toggle("is-danger", danger);
    };
    const display = (payload) => {
      body.textContent = JSON.stringify(payload, null, 2);
      body.classList.remove("is-danger");
    };
    if (category === "Network") {
      const renderNetwork = (payload) => {
        actions.replaceChildren();
        const wifiEnabled = payload.wifi?.radio === "enabled";
        button(wifiEnabled ? "Turn Wi-Fi off" : "Turn Wi-Fi on", async () => {
          try { await post("/radio", { enabled: !wifiEnabled }); renderNetwork(await load()); }
          catch (error) { message(`Wi-Fi change failed: ${error.message}`, true); }
        });
        button(payload.airplane_mode ? "Turn Airplane Mode off" : "Turn Airplane Mode on", async () => {
          try { await post("/airplane", { enabled: !payload.airplane_mode }); renderNetwork(await load()); }
          catch (error) { message(`Airplane Mode failed: ${error.message}`, true); }
        });
        button("Scan Wi-Fi", async () => {
          try {
            await post("/wifi/rescan", {});
            const scan = await load("/wifi/scan");
            message(`${(scan.networks || []).length} Wi-Fi network(s) found. Select a network to connect.`);
            section.querySelector(".wifi-connect-form")?.remove();
            const form = document.createElement("form");
            form.className = "wifi-connect-form";
            const ssid = document.createElement("input");
            ssid.className = "setting-control";
            ssid.placeholder = "Network name (SSID)";
            ssid.required = true;
            const password = document.createElement("input");
            password.className = "setting-control";
            password.type = "password";
            password.placeholder = "Password";
            const hidden = document.createElement("input");
            hidden.type = "checkbox";
            const hiddenLabel = document.createElement("label");
            hiddenLabel.textContent = "Hidden network";
            hiddenLabel.prepend(hidden);
            const connect = document.createElement("button");
            connect.className = "ui-button ui-button--primary";
            connect.type = "submit";
            connect.textContent = "Connect";
            form.append(ssid, password, hiddenLabel, connect);
            form.addEventListener("submit", async (event) => {
              event.preventDefault();
              connect.disabled = true;
              try {
                await post("/wifi/connect", { ssid: ssid.value, password: password.value, hidden: hidden.checked });
                password.value = "";
                message(`Connected to ${ssid.value}.`);
              } catch (error) { message(`Connection failed: ${error.message}`, true); }
              finally { connect.disabled = false; }
            });
            section.append(form);
            const results = document.createElement("div");
            results.className = "native-status__body";
            (scan.networks || []).forEach((network) => {
              const row = document.createElement("button");
              row.className = "ui-button";
              row.type = "button";
              row.textContent = `${network.ssid || "(hidden)"} · ${network.signal ?? "?"}% · ${network.security || "open"} · ${network.frequency || "?"} MHz / ch ${network.channel || "?"}`;
              row.addEventListener("click", () => {
                ssid.value = network.ssid || "";
                hidden.checked = Boolean(network.hidden);
                password.focus();
              });
              results.append(row);
            });
            section.append(results);
          } catch (error) { message(`Wi-Fi scan failed: ${error.message}`, true); }
        });
        button("Run diagnostics", async () => {
          try { display(await load("/diagnostics")); } catch (error) { message(`Diagnostics failed: ${error.message}`, true); }
        });
        body.textContent = (payload.devices || [])
          .map((device) => `${device.device} · ${device.type} · ${device.state} · ${device.connection || "unconfigured"}`)
          .join("\n") || "No network adapters reported.";
      };
      load().then(renderNetwork).catch((error) => message(`Unavailable: ${error.message}`, true));
      return;
    }
    if (category === "Bluetooth") {
      const renderBluetooth = (payload) => {
        actions.replaceChildren();
        body.textContent = `Adapter: ${payload.adapter || "unavailable"}\nPower: ${payload.powered ? "on" : "off"}\nDevices: ${(payload.devices || []).length}`;
        button(payload.powered ? "Turn Bluetooth off" : "Turn Bluetooth on", async () => {
          try { await post("/radio", { enabled: !payload.powered }); renderBluetooth(await load()); }
          catch (error) { message(`Bluetooth power change failed: ${error.message}`, true); }
        });
        button("Scan devices", async () => {
          try { renderBluetooth(await load("/scan")); } catch (error) { message(`Bluetooth scan failed: ${error.message}`, true); }
        });
        (payload.devices || []).forEach((device) => {
          button(`Pair/connect ${device.name || device.id}`, async () => {
            try { await post("/pair", { device_id: device.id }); await post("/connect", { device_id: device.id }); message(`${device.name || device.id} connected.`); }
            catch (error) { message(`Bluetooth operation failed: ${error.message}`, true); }
          });
        });
      };
      load().then(renderBluetooth).catch((error) => message(`Unavailable: ${error.message}`, true));
      return;
    }
    if (category === "Sound") {
      const renderSound = (payload) => {
        display(payload);
        button("Mute/unmute default output", async () => {
          try { await post("/volume", { muted: !payload.muted }); renderSound(await load()); }
          catch (error) { message(`Audio change failed: ${error.message}`, true); }
        });
      };
      load().then(renderSound).catch((error) => message(`Unavailable: ${error.message}`, true));
      return;
    }
    load().then(display).catch((error) => message(`Unavailable: ${error.message}`, true));
  }

  async function save(definition, value) {
    try {
      const response = await fetch(`${apiBase}/settings`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ key: definition.key, category: definition.category, value }),
      });
      if (!response.ok) throw new Error("Configuration service rejected the setting");
      state.values[definition.key] = value;
      renderPanel();
      window.AevoraUI.notify("Setting saved", `${definition.label} is now ${String(value)}.`);
    } catch (error) {
      window.AevoraUI.notify("Could not save setting", "The centralized configuration service is unavailable.", "danger");
    }
  }

  async function load() {
    try {
      const [schemaResponse, valuesResponse] = await Promise.all([
        fetch(`${apiBase}/schema`),
        fetch(`${apiBase}/settings`),
      ]);
      if (!schemaResponse.ok || !valuesResponse.ok) throw new Error("Configuration service unavailable");
      const schema = await schemaResponse.json();
      const values = await valuesResponse.json();
      state.categories = schema.categories;
      state.settings = schema.settings;
      state.values = values.settings;
      connection.classList.remove("is-offline");
      renderNav();
      renderPanel();
    } catch (error) {
      connection.classList.add("is-offline");
      connection.innerHTML = "<i></i> Config offline";
      panel.innerHTML = '<div class="settings-empty">Start services/config/configuration.py to manage centralized settings.</div>';
    }
  }

  load();
})();