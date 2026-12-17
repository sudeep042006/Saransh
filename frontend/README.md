# Saransh frontend

Run `npm ci`, copy `.env.example` to `.env.local`, and set `VITE_API_BASE_URL` to the integrated FastAPI server or the path to a same-origin API proxy. Start Vite with `npm run dev`. When running the services on separate origins, the frontend origin must be allowed by FastAPI's CORS configuration.

The signed-in workspace uses FastAPI for workspace and document persistence, processing, evidence, search, summaries, and Q&A. Document previews use signed storage URLs. Processing polls the authenticated workspace progress endpoint and resumes on refresh.

The workspace contract exposes create, list, and read operations. Rename, star, delete, extracted-table retrieval, and saving a contradiction review are unavailable. The app processes PDF, XLSX, and CSV files through the same API. Spreadsheet citations open the original sheet and highlight the cited rows. Summaries are generated on demand because the backend has no summary-read endpoint.

Open **My Workspaces → Open Demo** to explore fictional results in memory. The demo never writes to the backend. Settings are saved as browser preferences.

Run `npm run lint` and `npm run build` for frontend checks.
