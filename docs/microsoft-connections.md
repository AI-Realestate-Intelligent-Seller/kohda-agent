# Microsoft connections: Outlook Mail, Outlook Calendar, OneDrive

Each person connects their own Microsoft apps, per workspace, **each on its own**, the same way as Gmail, Google Calendar and Google Drive (see [standalone-phase-2.md](standalone-phase-2.md)). Personal Microsoft accounts (Outlook.com, Hotmail, Live) and work or school accounts (Microsoft 365) both work.

## What it can do

| App | Microsoft Graph permissions it asks for | Reads (no Confirm) | Changes (needs Confirm) |
|---|---|---|---|
| Outlook Mail | `Mail.ReadWrite`, `Mail.Send` | Search and read email | Write a **draft**; **send** an email (or a reply) |
| Outlook Calendar | `Calendars.ReadWrite` | Events | Add, change or delete an event |
| OneDrive | `Files.ReadWrite` | Search, list folders, read files (Word, Excel, PDF, CSV, text) | Create a text file (.txt, .md, .csv, .html, .json); rename a file, or replace a text file's content |

Every app also asks for `openid email offline_access User.Read`: `offline_access` gives a refresh token, and `User.Read` gives the account's email address, which is shown in Settings. `Mail.ReadWrite` is needed to save drafts; Kohda never deletes or moves mail.

## How it works

- **Settings › Connections › Microsoft** lists the three apps, each with a switch.
  - **On:** opens Microsoft's sign-in for that app only. On the way back, the row says "Connected as <email>".
  - **Off:** asks first, then deletes Kohda's copy of the access (all of the app's accounts). With several accounts, each one also has its own Disconnect.
  - **Add account:** each app can hold several Microsoft accounts. One is the default, like Google's.
  - **Needs reconnecting:** when a token can't be refreshed (the person removed Kohda's access, changed their password, or an admin revoked it), the row turns red and shows **Reconnect**.
  - **Not set up on this Kohda:** shown when the Microsoft settings are missing. Nothing fails.
- In chat, Kohda offers a **Connect** button (`connect_account` with `outlook_mail`, `outlook_calendar` or `onedrive`). The tools are `outlook_search`, `outlook_read`, `outlook_draft`, `outlook_send`, `outlook_events`, `outlook_add_event`, `outlook_change_event`, `outlook_delete_event`, `onedrive_search`, `onedrive_list`, `onedrive_read`, `onedrive_create` and `onedrive_change`. Every change waits for Confirm.
- Agents can be given each app as a tool (Agents › tools, or `save_agent`).
- **Sign-in:** OAuth 2.0 authorization code flow on the Microsoft identity platform, `common` tenant, with **PKCE** (S256) and the client secret. The PKCE verifier is a keyed hash of the one-time nonce in the signed state, so nothing extra is stored.
- **Tokens** are stored like Google's: encrypted with pgcrypto using `KOHDA_TOKEN_KEY`. They refresh by themselves, asking only for what the person allowed, so an older connection keeps working when an app asks for more. Microsoft hands out a new refresh token each time, and Kohda saves it. A 401 from Graph triggers one refresh and a retry.
- **Disconnecting** deletes Kohda's copy. Microsoft has no way to revoke one app's access on its own, so to remove Kohda completely, people use https://account.live.com/consent/Manage (personal accounts) or https://myapps.microsoft.com (work or school).

## Settings

| Setting | Also read as | What |
|---|---|---|
| `KOHDA_MICROSOFT_CLIENT_ID` | `MICROSOFT_CLIENT_ID` | The app registration's Application (client) ID |
| `KOHDA_MICROSOFT_CLIENT_SECRET` | `MICROSOFT_CLIENT_SECRET` | A client secret's **Value** (not its ID) |
| `KOHDA_MICROSOFT_REDIRECT_URI` | `MICROSOFT_REDIRECT_URI` | Optional. Default: `{KOHDA_PUBLIC_URL}/auth/microsoft/callback`. It must reach Kohda's `/auth/microsoft/callback` on the same address as `KOHDA_PUBLIC_URL` (the one-time sign-in cookie is checked there). |
| `KOHDA_MICROSOFT_TENANT` | `MICROSOFT_TENANT` | Optional. Default `common` (personal and work accounts). A tenant ID, or `organizations`, allows fewer accounts. |

`KOHDA_TOKEN_KEY` must be set too, as for every connected app. Never put the secret in the code or in git: use `.env.cloud` locally and the host's environment (Render) in production.

## Azure app registration

1. Go to https://entra.microsoft.com (or the Azure portal) › **App registrations** › **New registration**.
   - Name: Kohda.
   - Supported account types: **Accounts in any organizational directory and personal Microsoft accounts**. This matches the `common` tenant.
   - Redirect URI: platform **Web**, `https://<your-web-app>/api/auth/microsoft/callback` (that is `{KOHDA_PUBLIC_URL}/auth/microsoft/callback`). For local runs, also add `http://localhost:8010/auth/microsoft/callback` under **Authentication**.
2. Copy the **Application (client) ID** into `KOHDA_MICROSOFT_CLIENT_ID`.
3. **Certificates & secrets** › **New client secret**. Copy its **Value** into `KOHDA_MICROSOFT_CLIENT_SECRET`. Note when it expires and make a new one before then.
4. **API permissions** › **Add a permission** › **Microsoft Graph** › **Delegated permissions**. Add `openid`, `email`, `offline_access`, `User.Read`, `Mail.ReadWrite`, `Mail.Send`, `Calendars.ReadWrite` and `Files.ReadWrite`. No application permissions are needed. Admin consent is optional: each person consents for themselves, unless their organization requires an admin to approve apps.
5. Optional: under **Branding & properties**, set the publisher domain and logo, so people see who is asking.
6. Set the settings in `.env.cloud` and on Render, then restart Kohda. Apply the migrations first: `uv run kohda-cloud migrate` (adds `0021_microsoft.sql`).

## Adding another Microsoft app later (To Do, Teams…)

1. `cloud/connections.py`: add an entry to `APPS` with `oauth="microsoft"` and only its own Graph scopes.
2. `cloud/models.py`: add it to `ConnectorProvider` and, for several accounts, `MULTI`.
3. A new migration that adds it to `connections_provider_check` (and to the `connections_single_key` exception, if it can hold several accounts). Never edit an old migration.
4. `connectors/microsoft.py`: its tools in `TOOLS`, `READS` or `CHANGES`, and `APP_OF`. Add it to `connect_account` in `connectors/__init__.py`.
5. Web: add it to `ConnectionApp`, `APP_ICONS`, `APP_LABELS` and `useIdeas.ts`. It shows up in the Microsoft section by itself.
6. Add its permission to the Azure app registration.

## Code map

- `cloud/connections.py`: the apps and their scopes, the sign-in address with PKCE, token exchange and refresh, "needs reconnecting".
- `cloud/routes/auth.py`: `/auth/microsoft/callback` (only for connecting, never for signing in to Kohda).
- `connectors/microsoft.py`: the Graph tools.
- `cloud/migrations/0021_microsoft.sql`: the new apps, several accounts each, and `needs_reconnect`.
- Web: `features/connections/ConnectionsCard.tsx` (the Microsoft section and its switches).
- Tests: `tests/cloud/test_microsoft.py`, `tests/cloud/test_cloud_postgres.py`, `web/src/features/connections/ConnectionsCard.test.tsx`.
