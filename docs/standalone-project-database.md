# Standalone Kohda — an app's own database

Kohda connects to an onboarded app's database by itself, through the app's own server. Nobody pastes a connection string. Owners and admins can then ask about its live data, and change it, in the project's chat or in the app's own chat.

## Which databases

| The app's data is in | How Kohda connects |
|---|---|
| PostgreSQL, MySQL, MariaDB, SQLite, Turso (libSQL), SQL Server, MongoDB, Firestore | **Connect automatically**: through the app's own server |
| Supabase, in an app with no server of its own | **Connect Supabase**: the owner signs in to Supabase |
| Firestore, in an app with no server of its own | **Connect Firebase**: the owner signs in with Google |
| PostgreSQL, when the owner prefers it | **Advanced**: a connection string |

Not covered: Cloudflare D1 (it has no transactions Kohda can undo), Firebase Realtime Database, DynamoDB, Oracle, and others not in the table. MySQL tables without transactions (MyISAM) can be read, not changed.

## How it works

1. **Connect.** **Add the chatbot** also connects the data (there is a switch to leave it out). For an app that already has the chatbot: project › **Database** › **Connect automatically**. A coding task adds one small locked route to the app, and the owner approves it. Once the change is live, Kohda finds the route and connects.
   - **Advanced:** a PostgreSQL connection string still works. Kohda tries it first and only saves it when it works. On Supabase use the **Session pooler** string.
2. **Ask.** "How many orders are still open?" Kohda reads the tables it needs and answers at once.
3. **Change.** "Mark Mia's orders as paid." Kohda tries the change and undoes it, to see how many rows it touches. Then a Confirm card shows the summary, the SQL and the number of rows. After Confirm it runs. If it would now touch another number of rows, it is undone and nothing changes.
4. **Changes Kohda made** on the same card lists the last 20, with who confirmed each one.

Switch off **Kohda may change data** to make it read-only. **Disconnect** deletes the saved password.

New or changed tables are a change to the app's code, so they are a coding task, never SQL in the chat.

## Through the app: how it is locked

- **The route** (`/api/kohda-panel/data`) runs one of Kohda's own files, `kohda-data.js` or `kohda_data.py`, with the app's own database connection. The database password never leaves the app.
- **Signed requests.** Kohda signs each request (Ed25519, one key per app, made from `KOHDA_TOKEN_KEY`). The app holds only the public half, so there is no secret to set up. A request works for 60 seconds. A server also refuses a request it has already seen, but an app on several servers doesn't share that list.
- **The app checks the rules too:** one statement, reads that can't change anything, 200 rows, hidden secret columns, and a change is kept only when it touches the confirmed number of rows.
- **Kohda tests the lock before connecting.** It sends a wrong signature and an old request, and both must be refused. It also checks that the route really undoes what it tries. If not, it doesn't connect.
- **Finding the app:** the address the coding task found, the chatbot's allowed addresses, and GitHub's production deploys. It looks when someone opens the Database card or asks a question. If it can't find the app, the card asks for the app's web address.
- **Disconnect** stops Kohda from using the route. To take the code out as well, ask for a coding task.
- Changing `KOHDA_TOKEN_KEY` changes every key: each app then needs **Connect automatically** again.

## MongoDB and Firestore

They have no SQL. Kohda sends a small JSON request instead: a collection, a filter, and a read or one change. The Confirm card shows that request and the number of documents. A MongoDB server that isn't a replica set has no transactions: there, Kohda changes only the documents it counted, by id. If such a change breaks off halfway, the documents already changed stay changed.

## Supabase and Firebase, with no server

- The buttons are on the Database card. After signing in, Kohda picks the project that the app's own sign-in uses, or the only one. Otherwise it asks which one.
- Kohda uses that sign-in only for the connected project's data. If the person disconnects the app in Kohda, the database stops working until an owner or admin connects again.
- **Supabase** goes through its Management API, which Supabase still marks as experimental. Reads run read-only. A change is undone unless it touches the confirmed number of rows. A preview shows the count, not the rows.
- **Firebase** covers Firestore's default database. One change can touch at most 400 documents.

## Who can use it

- The workspace's owner and admins, in Kohda's chat.
- The same people in the app's own chat, when it recognises them by a verified email.
- The same people in a Slack direct message with Kohda. Never in a channel, because others read it.
- Nobody else: not members and not the app's other users.

## Limits

- One statement or request at a time. Reads run in a read-only transaction. Changes are INSERT, UPDATE or DELETE only.
- 200 rows per read, 15 seconds per statement, and 2,000 characters of SQL per change, so all of it fits on the card.
- Functions that reach past the tables are refused (the server's files, other servers, other sessions).
- Columns that look like passwords, keys or tokens come back as `[hidden]`. This is a help, not a wall. For a hard limit, make a login just for Kohda: the card has the SQL to copy.
- Hosted Kohda connects over TLS, and only to public addresses. In development (`KOHDA_ENV=development`) a local database works too.
- What Kohda reads is sent to Claude to write the answer, like everything else in a chat.

## Storage

Migrations `0015_project_database.sql`, `0017_database_through_app.sql` and `0018_every_database.sql` (Supabase and Firebase as connected apps):
- **`cloud.project_databases`:** the connection, encrypted with pgcrypto under `KOHDA_TOKEN_KEY`. The host, database and user name are also kept readable, to show them.
- **`cloud.project_data_links`:** how far connecting through the app is.
- **`cloud.project_database_changes`:** every confirmed change. It stays after disconnecting and goes with the project.

## Setup steps

Apply the migrations: `uv run kohda-cloud migrate`. **Connect automatically** needs no new keys: `KOHDA_TOKEN_KEY` is already set for connections. If the database only allows some IP addresses, allow Kohda's.

**Connect Supabase** (free): in your Supabase organization › OAuth Apps, add an app. Redirect address: `{KOHDA_PUBLIC_URL}/auth/supabase/callback`. Permissions: Database read and write, Projects read, Organizations read. Put its keys in `.env.cloud` as `KOHDA_SUPABASE_CLIENT_ID` and `KOHDA_SUPABASE_CLIENT_SECRET`.

**Connect Firebase:** uses the Google keys Kohda already has. In that Google Cloud project, turn on the **Cloud Firestore API** and the **Firebase Management API** and add the scopes `.../auth/datastore` and `.../auth/firebase.readonly` to the consent screen. The redirect address is the Google one you already have. Until Google has reviewed the app, only its test users can connect.

## Code map

- **Backend:** `src/kohda/database/`: `sql.py` (what may run, hidden columns), `connect.py` (where Kohda may connect, the transactions), `repository.py`, `chat.py` (the tools and the prompt), `bridge.py` (signing, asking the app), `auto.py` (the coding task, finding the app), `app_files/` (what goes into the app: a shared part, then SQL or documents), `engines.py` (the databases and their rules), `supabase.py`, `firebase.py`. Routes in `cloud/routes/database.py`. Wired into `graph/builder.py` and `chat/service.py`.
- **Web:** `web/src/features/database/`.
- **Tests:** `tests/projects/test_database.py`, `test_database_app.py` and `test_database_engines.py`. Most need a throwaway Postgres (`KOHDA_CLOUD_TEST_DATABASE_URL`).
