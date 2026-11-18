# Interlock review UI

Requires the existing Node dependencies and the Interlock Python environment.

- Start the API from the repository root: `interlock ui` (port 8770).
- In `ui/`, run `npm run dev` (port 5173); Vite proxies `/api` to the API.
- `npm run build`: TypeScript checks and a production build in `dist/`.
- `npm run check`: offline data, API and server-rendered screen checks.
- `npm run lint`: ESLint for the UI.
- `npx tsc -b`: TypeScript only, using the installed compiler.

Code lives in `src/`:

- Data: `api.ts`, `types.ts`, `useResource.ts`; pure view helpers in `derive.ts`.
- Kit: `components/ui/` primitives and `components/` evidence, states and layouts.
- Screens: `Overview`, `Interfaces`, `Compliance`, `Changes`, `Bids`, `Needs`, `Runs`.
- Shell and routing: `App.tsx`, `router.ts`; connection map: `ConnectionMap.tsx`.
- Theme: `styles/tokens.css` mapped to Tailwind in `index.css`.
- Bid charts: `vendor/charts.js`.
- Offline reference run: `fixtures/demo_run/`; render checks: `scripts/render-check.mjs`.
