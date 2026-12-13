# PharmaCortex design system (MASTER)

Provenance: UI/UX Pro Max `--design-system "pharmacy inventory operations analytics dashboard" --density 8 --variance 3 --motion 2` (2026-12-13) selected **Minimalism & Swiss Style** (enterprise dashboards; low accessibility risk). Its generated palette (navy/amber) and landing-page pattern ("Enterprise Gateway") did not fit an authenticated operations app and the maintainer's violet/indigo/slate brief, so colors come from the `--domain color` match "Night indigo + dream violet on dark" (#4338CA / #6366F1 / #7C3AED on slate), adapted for a light theme and checked for contrast. Google Fonts were rejected (external requests, CSP `self`); a system font stack is used.

## Principles
Operations first: dense, scannable tables; numbers right-aligned with tabular figures and units; deterministic data is primary, AI text is secondary and always labelled; no decorative gradients, no hero cards, no animated counters, no emoji icons; motion <= 200 ms and disabled under `prefers-reduced-motion`.

## Tokens (CSS custom properties, `frontend/src/styles/tokens.css`)
| token | light | dark |
|---|---|---|
| --bg | #F8FAFC (slate-50) | #0F172A (slate-900) |
| --surface | #FFFFFF | #1E293B (slate-800) |
| --surface-2 | #F1F5F9 | #172033 |
| --text | #0F172A | #E2E8F0 |
| --text-muted | #475569 (7.6:1 on white) | #94A3B8 (6.9:1 on slate-900) |
| --border | #E2E8F0 | #334155 |
| --primary (indigo) | #4338CA (7.9:1 on white) | #A5B4FC |
| --primary-contrast | #FFFFFF | #0F172A |
| --accent (violet, AI) | #6D28D9 | #C4B5FD |
| --focus | #6366F1 3px outline | #A5B4FC |
| status critical / warning / ok / info | #B91C1C / #B45309 / #15803D / #1D4ED8 | #FCA5A5 / #FCD34D / #86EFAC / #93C5FD |
Spacing (density 8): 4, 8, 12, 16, 24, 32 px. Radius 6 px. Base font 16 px (tables 14 px, never below 12 px), line-height 1.5.

## Components
App shell (left nav, role-filtered; top bar with data as-of date, theme toggle, user/role, sign out), DataTable (sortable headers with aria-sort, sticky header, horizontal scroll wrapper, empty/loading/error rows), StatTile (value + unit + source), Badge (status always icon+text, never color alone), Chart (SVG; legend, direct labels <= 4 series, hover/focus tooltip, table view toggle), AIAnswer panel (violet left border, "AI explanation" label, verification state, cited sources list; fallback panel labelled "Deterministic summary (AI unavailable)"), ErrorBanner with retry, Skeletons that reserve space.

## Accessibility checklist
Contrast >= 4.5:1 text / 3:1 UI; visible focus; skip link; landmarks; every chart has a data table alternative; keyboard-only navigation of nav, tables, dialogs; 44 px targets on touch; responsive at 375 / 768 / 1024 / 1440 px.

## Chart palette (validated with the dataviz `validate_palette.js`, 2026-12-13)
Indigo vs violet failed colour-vision-deficiency separation (protan dE 4.5 light, 0.9 dark), so charts pair indigo with orange:
- light (surface #FFFFFF): observed #4338CA, forecast #C2410C, all checks pass (protan dE 29.2).
- dark (surface #1E293B): observed #818CF8, forecast #EA580C, all checks pass (#FB923C/#F97316 failed the lightness band).
Interval band = forecast hue at 18% opacity plus dashed boundary lines; single-series bars use the observed hue; every chart has a table view and text labels, so colour is never the only cue.
