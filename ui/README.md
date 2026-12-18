# Mini T2P UI

A local web UI for the Mini T2P API, built with React, Vite, Tailwind and shadcn/ui.

It covers everything the API offers so far:

- **Sign up a firm** and see its API key and webhook secret (shown once, with copy and download).
- **Connect with an API key**, for example a seeded sample firm from `.secrets/firms.json`.
- **Switch between firms** kept in this browser, to see that each one only ever sees its own data.
- **Overview** of the firm: id, sign-up date, fee table version.
- **Fee table**: view it, edit it as a table or as JSON, import a JSON file
  (`data/firms/northbeam.json` works as-is), and browse earlier versions.
  Problems the API reports (for example `rows[3].free_units`) are shown on the exact cell.

Proposals, imports and reports appear in the menu as "soon" and will be added as the API grows.

## Run it

You need Node.js 20.19+ or 22.12+, and the API running on port 8000.

```bash
# from the repository root: start Postgres and the API
docker compose up --build -d

# then the UI
cd ui
npm install
npm run dev
```

Open http://localhost:5173.

The UI calls `/api/...`, and Vite forwards those calls to the API, so the API needs no CORS
settings. To point at an API somewhere else, create `ui/.env.local`:

```bash
T2P_API_URL=http://localhost:8000
```

## Other commands

```bash
npm run build     # type-check and build into dist/
npm run preview   # serve the built app on http://localhost:4173 (same /api forwarding)
npm run lint      # oxlint
```

## Adding shadcn components

`components.json` is set up, so the shadcn CLI works as usual:

```bash
npx shadcn@latest add checkbox
```

## Notes

- API keys of the firms you add are kept in this browser's localStorage so you can switch
  between them. That is fine for a local development tool; a real product would never keep
  keys in the browser.
- Prices are integer cents in the API. The editor takes dollars ("900" or "900.50") and
  converts them exactly, without floating point.
- This folder is kept out of the assessment repository (see `.git/info/exclude`).
