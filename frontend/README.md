# Saransh frontend

Run `npm ci`, copy `.env.example` to `.env.local`, and set `VITE_API_BASE_URL` to the existing FastAPI auth service. Start Vite with `npm run dev`.

The signed-in dashboard keeps workspaces and original files in IndexedDB, scoped to the signed-in user in the current browser. Files are local to that browser profile. The workspace service in `src/services/workspaces.js` implements the JSDoc view contract in `src/services/workspaceTypes.js`. Future integration can replace that adapter with backend workspace storage, document uploads, and processing/analysis data. The existing auth client continues to use FastAPI.

Open **My Workspaces → Open Demo** to exercise the fictional Northstar sources, summary, contradictions, tables, and question presets. Switch between sample processing snapshots in the **Processing** tab. Files added to regular workspaces can be previewed locally. Analysis and Q&A await backend integration.

Run `npm run lint` and `npm run build` for frontend checks.
