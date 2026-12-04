# Hyrule Interactive Map

English · [简体中文](README.md)

**A ready-to-use interactive map of The Legend of Zelda: Breath of the Wild, presented entirely in Chinese.**

Find shrines, look up materials, and track your collection progress — all in the browser. No installation, no backend.

**Live demo**: https://deng4sc.github.io/hyrule-map-web/

[What You Can Do](#what-you-can-do) · [Features](#features-at-a-glance) · [Deployment](#deployment) · [Shortcuts](#shortcuts)

![Click a marker to see its name, description, coordinates, surrounding terrain preview, and collection status](docs/preview.png)

> Click any marker to see its Chinese and English names, description, coordinates, a live terrain preview, and a one-click option to record its collection status.

---

## What You Can Do

**Find anything** — search for "神庙" or "Shrine"; both Chinese and English work, with results listed in real time. Press Enter to jump straight to a point and open its details.

**See only what you want** — check any item in the category tree to show only that group; click a parent to toggle all its children. When markers get too dense they automatically merge into numbered clusters — click one to zoom in.

**Confirm it's the right spot** — every marker carries a Chinese name, the original English name, a description, coordinates, and a terrain preview cropped live from the map, so you never have to leave the page to check a guide.

**Remember your progress** — click "Collected" to tick a marker; the state survives refreshes and browser restarts. Progress is counted within your current filter, and enemy points automatically read "Defeated" instead.

**Refresh in one click** — the "Blood Moon" button clears every enemy defeat record at once, while leaving your equipment, item, and shrine collection records intact.

**Share the moment** — encode the current marker, viewport, or search term into the URL. What you send is exactly what the recipient sees.

---

## Features at a Glance

### Browse and Filter

- Markers are organized into five groups — **Points of Interest / Equipment / Items / Locations / Enemies** — each expandable level by level.
- The category tree supports checking child items only, toggling a parent on or off, the half-selected state, live counts, select all, and clear all.
- When a viewport holds too many markers, the map switches to a screen-grid cluster; click a cluster to drill into its range.
- Icons are vector shapes colored by category, staying sharp at any zoom level.

### Search and Details

- Both Chinese and English names are searchable, ranked by exact match / prefix / substring; Enter locates the point and automatically expands its category.
- The detail card shows: Chinese name, original English name, Chinese description, coordinates, and ID.
- The **location preview** is cropped directly from map tiles around the point — no extra image assets required.
- Attribute tags translate raw fields into player-friendly terms: aerial / must be carried / invisible.
- Enemy points show "Mark as defeated", all others "Mark as collected", with the prompt text switching accordingly.

### Collection Progress

- Collection state is stored locally in the browser and survives refreshes and restarts.
- A "Collected" switch temporarily hides collected points, so you can focus on unexplored areas.
- "Blood Moon" and "Reset collection records" are two separate actions: the former clears enemies only, the latter clears everything; both ask for confirmation first.

### Sharing and Deep Links

URL parameters reproduce a specific point, viewport, or search term:

| Parameter | Example | Effect |
|---|---|---|
| `id` | `?id=30345` | Open a marker and show its details (auto-expands its category) |
| `z` `x` `y` | `?z=7&x=112&y=-159` | Set zoom and center; `x` is longitude, `y` is latitude |
| `q` | `?q=神庙` | Pre-fill a search term and expand the results |
| `borders` | `?borders=fine` | Switch the border scheme (default `game`) |

### Mobile

On narrow screens the category panel becomes a drawer and the detail card a bottom sheet, with the map yielding the visible area; a "Back to full map" control remains at the bottom.

![Browse the full map and filter by category](docs/overview.png)

---

## Deployment

A purely static site — no build step, no backend — hosted on GitHub Pages.

**Live URL**: https://deng4sc.github.io/hyrule-map-web/

Pages configuration: in the repository, go to **Settings → Pages → Build and deployment**, set Source to **Deploy from a branch**, branch `main`, directory `/ (root)`. After each push to `main`, wait for GitHub to finish deployment. For a self-hosted copy, the URL follows `https://<username>.github.io/<repository>/`.

> The `.nojekyll` file at the repository root makes Pages publish all static assets as-is; every asset reference is relative, so the site works under a project subpath.

---

## Shortcuts

| Action | Effect |
|---|---|
| `/` | Focus the search box |
| `↑` / `↓` | Move through search results |
| `Enter` | Locate the selected result |
| `Esc` | Dismiss results and blur the search box |
| Click a category row | Toggle that category (parent: not all selected → all, all selected → none) |
| Click a category triangle | Collapse / expand its children |
| Click a cluster | Zoom to the cluster's range |
| Scroll / double-click | Zoom (step 0.25 / 0.5) |
| Folded-corner icon, bottom right | Toggle borders and region names |
| `A` icon, bottom right | Toggle the tiered place-name layer |

---

All data in this project is collected from publicly available information. Please contact us for removal if any content infringes on your rights.
