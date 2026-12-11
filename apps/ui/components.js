window.AevoraUI = (() => {
  const themeKey = "aevora-theme";

  function getStoredTheme() {
    return localStorage.getItem(themeKey) || "dark";
  }

  function applyTheme(theme) {
    const nextTheme = theme === "light" ? "light" : "dark";
    document.documentElement.dataset.theme = nextTheme;
    localStorage.setItem(themeKey, nextTheme);
    window.dispatchEvent(new CustomEvent("aevora:theme-change", { detail: nextTheme }));
    return nextTheme;
  }

  function toggleTheme() {
    return applyTheme(getStoredTheme() === "dark" ? "light" : "dark");
  }

  function notify(title, copy, tone = "accent") {
    const stack = document.querySelector("[data-notification-stack]");
    if (!stack) return;

    const item = document.createElement("article");
    item.className = "ui-notification";
    item.dataset.tone = tone;
    item.innerHTML = `
      <span class="status-dot status-dot--${tone}" aria-hidden="true"></span>
      <div class="ui-notification__body">
        <p class="ui-notification__title"></p>
        <p class="ui-notification__copy"></p>
      </div>
      <button class="ui-button ui-button--icon" type="button" aria-label="Dismiss notification">×</button>
    `;
    item.querySelector(".ui-notification__title").textContent = title;
    item.querySelector(".ui-notification__copy").textContent = copy;
    item.querySelector("button").addEventListener("click", () => item.remove());
    stack.append(item);
    window.setTimeout(() => item.remove(), 4800);
  }

  applyTheme(getStoredTheme());

  return { applyTheme, getStoredTheme, notify, toggleTheme };
})();