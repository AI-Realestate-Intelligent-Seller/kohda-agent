# Kohda web

The standalone Kohda app: sign-in, workspaces, chat. It talks to Kohda's API (`../src/kohda`, `KOHDA_MODE=cloud`).

## Stack

Vite + React 19 + TypeScript (strict) · Redux Toolkit + RTK Query · React Router · Tailwind v4 + shadcn/ui (Radix) ·
react-hook-form + zod · Vitest + Testing Library + MSW · ESLint + Prettier.

## Structure

```
src/
  app/          store, typed hooks, router, providers (theme, tooltips, toasts)
  api/          baseApi (RTK Query, one cache), sse (streamed answers), errors, types (Kohda's answer shapes)
  features/     one folder per feature: its API endpoints (injectEndpoints), slice, components, pages
    auth/         sign-in page, session guard, user menu
    workspaces/   switcher, create/rename, last-used workspace, /w/:workspaceId guard
    chat/         chat page, messages, Confirm card, composer, streaming (chatSlice)
    home/         greeting, composer, prompt ideas
    settings/     workspace settings, members, theme (uiSlice)
  components/   ui/ (shadcn/ui, add more with `npx shadcn@latest add <name>`), layout/, common/
  lib/          config, utils (cn), storage, format
  test/         setup, MSW server, render helper
```

Server data lives in RTK Query; Redux slices hold only client state (the answer being streamed, theme, last
workspace). The workspace in the URL is the source of truth; chat calls send it as `X-Kohda-Workspace`.

## Run locally

```bash
# 1. Standalone Kohda (from kohda/). Its settings are in kohda/.env.cloud (copy .env.cloud.example), never .env
uv run kohda-cloud migrate            # once, and after new migrations
uv run kohda-cloud serve --reload     # http://localhost:8010
# 2. This app (from kohda/web/): /api is proxied to Kohda
npm run dev      # http://localhost:5174
```

`npm run typecheck` · `npm run lint` · `npm test` · `npm run build`
