# Interlock review UI

Requires the existing Node dependencies and the Interlock Python environment.

- Start the API from the repository root: `interlock ui` (port 8770).
- In `ui/`, run `npm run dev` (port 5173); Vite proxies `/api` to the API.
- `npm run build`: TypeScript checks and a production build in `dist/`.
- `npm run check`: offline data, API and server-rendered screen checks.
- `npm run lint`: ESLint for the UI.
- `npx tsc -b`: TypeScript only, using the installed compiler.

Code lives in `src/`:

- `app/`: application shell, navigation, theme, shared runs/config and routed error recovery.
- `screens/`: overview, interfaces, compliance, changes, bids, schedule, needs, runs and new project.
- `api/`: HTTP transport, typed client and response validation; client tests live beside them.
- `domain/`: types and pure run/project helpers, with their unit tests.
- `state/`: async resources, hash routing and reviewer identity.
- `hooks/`: job polling, review submission, list/detail focus and copying.
- `components/`: evidence, trace, connection map, bar list, states, layouts and `ui/` primitives.
- `lib/`: shared styling, statuses and keyboard row helpers.
- `styles/`: Tailwind mappings in `index.css` and theme tokens in `tokens.css`.
- Offline reference run: `fixtures/demo_run/`; render checks: `scripts/render-check.mjs`.
