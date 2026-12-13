export type Theme = "light" | "dark";

/** Initial theme follows the OS preference; an explicit choice is kept for the tab session only (no persistent storage of preferences). */
export function initialTheme(): Theme {
  const set = document.documentElement.getAttribute("data-theme");
  if (set === "light" || set === "dark") return set;
  return typeof window.matchMedia === "function" && window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

export function applyTheme(t: Theme) {
  document.documentElement.setAttribute("data-theme", t);
}
