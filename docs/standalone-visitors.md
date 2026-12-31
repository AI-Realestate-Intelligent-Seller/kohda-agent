# Kohda on a public website

People who aren't signed in can chat with Kohda on a project's public website. It works for every onboarded project. It
is separate from the chat panel inside an app, which is for signed-in people.

## Add it

1. Open the project in Kohda, then **Public website**.
2. Press **Add to the public website**. A coding task puts the chat button on the public pages and looks for your app's
   own public inquiry form. The website's repo must be the project's main repo or one of its linked repos.
3. Check the change and approve it. The chat switches on when it is merged. Deploy the website as usual.
4. If the chat says it isn't allowed on an address yet, press **Yes, allow it** in the same card.

By hand, add the script tag shown at the bottom of the card just before `</body>`, then fill in the website's address and
switch it on.

## What it knows

- The text of the website's public pages: up to 40 pages and 80,000 letters, read again every day. **Read the website
  again** does it at once. Pages drawn only in the browser have no text to read. Use the notes for those.
- The owner's notes. Visitors may hear anything written there.

It is never given the code, the project's profile, the database, accounts, other people's chats, connections or files. It
has one tool: showing the message form. When the website doesn't answer a question, it says so and offers to pass the
question on. It gives no medical, legal or money advice beyond the website's own words, and sends personal health
questions to a doctor.

## Limits a day

| What | Limit | Can the owner change it? |
|---|---|---|
| Questions from one visitor | 15 | Yes |
| Questions on the whole website | 300 | Yes |
| Questions from one internet address | 4 times one visitor's | Follows the first |
| Messages to the team | 3 from one visitor, 100 in all | No |

At a limit the chat says so and links the contact page. The limit per internet address needs Cloudflare's
`cf-connecting-ip` header, which Render sends. The day changes at midnight in the database's time zone.

## Messages to the team

Kohda fills in a form with a name, an email address and a message. The visitor checks it and presses **Send message**.
Nothing is sent before that. The message is kept in the **Public website** card. If the install task found a public
inquiry form in your app, the message goes there too. If the app refuses it, the card shows why, with **Try again**.
Only owners and admins see the messages.

## For developers

- Code: `src/kohda/visitors/` (`service.py` the chat and limits, `website.py` the reader, `repository.py`),
  `cloud/routes/visitors.py`, `web/src/features/visitors/`, and `data-visitors` in `web/public/kohda-panel.js`.
- Tables: `cloud.visitor_sites`, `visitor_chats` (deleted after 30 days), `visitor_counts` and `visitor_messages`
  (migration `0027_visitors.sql`).
- The reader and the delivery only connect to `https` addresses on the internet, never to a private address.
- A visitor is a random id in their browser. Kohda stores only a hash of it.
- If the website sends a Content-Security-Policy, it must allow Kohda's address in `script-src`, `frame-src` and
  `connect-src`.
