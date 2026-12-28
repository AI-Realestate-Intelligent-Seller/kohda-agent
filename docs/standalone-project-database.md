# Standalone Kohda — an app's own database

An owner or admin connects an onboarded app's Postgres database to its project. They can then ask about its live data, and change it, in the project's chat or in the app's own chat.

## How it works

1. **Connect.** Open the project › **Database**, paste the connection string and press **Connect**. Kohda tries it first and only saves it when it works. On Supabase use the **Session pooler** string: the direct one only works over IPv6.
2. **Ask.** "How many orders are still open?" Kohda reads the tables it needs and answers at once.
3. **Change.** "Mark Mia's orders as paid." Kohda tries the change and undoes it, to see how many rows it touches. Then a Confirm card shows the summary, the SQL and the number of rows. After Confirm it runs. If it would now touch another number of rows, it is undone and nothing changes.
4. **Changes Kohda made** on the same card lists the last 20, with who confirmed each one.

Switch off **Kohda may change data** to make it read-only. **Disconnect** deletes the saved password.

New or changed tables are a change to the app's code, so they are a coding task, never SQL in the chat.

## Who can use it

- The workspace's owner and admins, in Kohda's chat.
- The same people in the app's own chat, when it recognises them by a verified email.
- Nobody else: not members, not the app's other users, and not in Slack yet.

## Limits

- One statement at a time. Reads run in a read-only transaction. Changes are INSERT, UPDATE or DELETE only.
- 200 rows per read, 15 seconds per statement, and 2,000 characters of SQL per change, so all of it fits on the card.
- Functions that reach past the tables are refused (the server's files, other servers, other sessions).
- Columns that look like passwords, keys or tokens come back as `[hidden]`. This is a help, not a wall. For a hard limit, make a login just for Kohda: the card has the SQL to copy.
- Hosted Kohda connects over TLS, and only to public addresses. In development (`KOHDA_ENV=development`) a local database works too.
- What Kohda reads is sent to Claude to write the answer, like everything else in a chat.

## Storage

Migration `0015_project_database.sql`:
- **`cloud.project_databases`:** the connection, encrypted with pgcrypto under `KOHDA_TOKEN_KEY`. The host, database and user name are also kept readable, to show them.
- **`cloud.project_database_changes`:** every confirmed change. It stays after disconnecting and goes with the project.

## Setup steps

Apply the migration: `uv run kohda-cloud migrate`. There are no new keys: `KOHDA_TOKEN_KEY` is already set for connections. If the database only allows some IP addresses, allow Kohda's.

## Code map

- **Backend:** `src/kohda/database/`: `sql.py` (what may run, hidden columns), `connect.py` (where Kohda may connect, the transactions), `repository.py`, `chat.py` (the tools and the prompt). Routes in `cloud/routes/database.py`. Wired into `graph/builder.py` and `chat/service.py`.
- **Web:** `web/src/features/database/`.
- **Tests:** `tests/projects/test_database.py`. Most need a throwaway Postgres (`KOHDA_CLOUD_TEST_DATABASE_URL`).
