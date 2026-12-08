// The page's theme: dark, light, or automatic — the browser's own (`prefers-color-scheme`), followed as it changes.
// The choice is the person's on this browser, for every workspace of the app: localStorage `<app>:theme`, the app
// named by the script tag (`<script src="portail/theme.js" data-app="demo">`). Loaded in the head, before the
// page is drawn, so the page never flashes the other theme. The theme in force is `<html data-theme="dark|light">`,
// which the app's style sheet reads; the switch is any `.portail-theme` element holding `[data-theme]` buttons
// (auto, light, dark), wired once the page is there, the chosen one `lit`.
//
// A page shown in a frame of another page of the same origin that has a theme — an app hosting this one — follows
// THAT page's theme, as it changes, and its own switch is hidden (`<html data-theme-host>`): the host's switch is the
// one that decides. A page framed by another origin, or by a page without a theme, keeps its own choice.
(() => {
  "use strict";
  const script = document.currentScript;
  const KEY = `${(script && script.dataset.app) || "portail"}:theme`;
  const CHOICES = ["auto", "light", "dark"];
  const light = window.matchMedia("(prefers-color-scheme: light)");
  const root = document.documentElement;

  // The choice, also held here: a browser that keeps nothing still shows it until the page is loaded again.
  let picked = null;
  const chosen = () => {
    if (picked) return picked;
    try {
      const kept = localStorage.getItem(KEY);
      return CHOICES.includes(kept) ? kept : "auto";
    } catch (error) {
      return "auto";
    }
  };

  // The host page's root, when this page is framed by a page of the same origin; null otherwise.
  const hostRoot = (() => {
    try {
      return window.frameElement ? window.parent.document.documentElement : null;
    } catch (error) {
      return null;  // another origin's frame: its page cannot be read
    }
  })();
  const hostTheme = () => {
    const theme = hostRoot && hostRoot.dataset.theme;
    return theme === "light" || theme === "dark" ? theme : null;
  };

  const apply = () => {
    const host = hostTheme();
    const choice = chosen();
    root.dataset.theme = host || (choice === "auto" ? (light.matches ? "light" : "dark") : choice);
    if (host) root.dataset.themeHost = "";
    else delete root.dataset.themeHost;
    document.querySelectorAll(".portail-theme [data-theme]").forEach((button) => {
      button.classList.toggle("lit", button.dataset.theme === choice);
    });
  };

  const choose = (choice) => {
    if (!CHOICES.includes(choice)) return;
    picked = choice;
    try { localStorage.setItem(KEY, choice); } catch (error) { /* a full or blocked storage: held until a reload */ }
    apply();
  };

  light.addEventListener("change", apply);
  // Another tab of the same app chose: this one follows.
  window.addEventListener("storage", (event) => {
    if (event.key !== KEY) return;
    picked = null;
    apply();
  });
  if (hostRoot) new MutationObserver(apply).observe(hostRoot, { attributes: true, attributeFilter: ["data-theme"] });
  apply();
  document.addEventListener("DOMContentLoaded", () => {
    document.querySelectorAll(".portail-theme [data-theme]").forEach((button) => {
      button.addEventListener("click", () => choose(button.dataset.theme));
    });
    apply();
  });

})();
