# Contribution — Hala Alhibi

I worked on the web part of GradAtlas (the `web/` folder). All of this is merged into `main`.

## Backend

| PR | What it does |
|----|--------------|
| #3 | `web/dependencies.py`: the service container and the functions that read and check query parameters (filters, years, weights, pay mode). |
| #5 | `web/routes_pages.py`: the five page routes (Ranker, Compare, Trends, Analytics Lab, Data Trust) and the setup page that shows when the cleaned data is not ready yet. |
| #6 | `web/routes_api.py`: the `/api/v1/*` endpoint logic that connects the web to the services. |

## Frontend (PR #7)

- 7 HTML templates: `base`, `ranker`, `compare`, `trends`, `analytics`, `audit`, `bootstrap`.
- `app.css`: the styles, with a light theme (default) and a dark theme.
- 8 JavaScript files: `state.js` (shared filters, share links, errors), `charts.js`, `dossier.js` (country profile), and one file for each page.
- The charts from `ARCHITECTURE.md`, built with ECharts. ECharts and the world map are stored in `web/static/vendor`, so the demo works without internet.
- Draggable priorities with presets and sliders, a live ranking, a world map, sortable tables, and a CSV download.
- Compare takes 2 to 4 countries and Trends takes up to 5.
- Share links keep the filters in the URL. Bad link values show an error page and do not crash.
