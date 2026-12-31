# Kohda on a public website

People who aren't signed in can chat with Kohda on a project's public website. It is separate from the chat panel inside
an app, which is for signed-in people.

## Add it

1. Onboard the website's repo. Kohda sees by itself that it is a public website: it has pages, no database and no
   sign-in. It reads the website and learns it. There is nothing to explain or review.
2. Under **Chat for your website**, ask it something in **Try it**. This is what visitors get.
3. Press **Add to my website**. Kohda adds the chat button.
4. Press **Open preview** to see the website with the chat working. The link needs no sign-in and lasts one hour.
5. Press **Approve and merge**. The chat is on once your website runs the new code.

**Questions each visitor can ask a day** is the one setting on the card. The rest is under **More settings**: the
website's address, notes, the contact page, the limit for the whole website, on and off, and the script tag to add it by
hand.

If the chat opens on an address Kohda doesn't know, the card asks whether it is your website.

If Kohda is wrong and people sign in there, open **More** and press **This isn't a public website**. A project with an app
and a public website shows a small link at the bottom of its page to add the chat for visitors.

## What it knows

- The text of the website's public pages: up to 40 pages and 80,000 letters, read again every day.
- A website that isn't online yet, or that is drawn only in the browser, is learned from its code and from the preview's
  pages. Only the text visitors can read is kept.
- The owner's notes, if there are any. Visitors may hear anything written there.

It answers questions about the website, and short general questions. Facts about the website come only from the text above.
When the website doesn't answer a question, it says so and offers to pass the question on. It gives no medical, legal or
money advice beyond the website's own words, and sends personal health questions to a doctor.

While it chats, it is never given the code, the project's profile, the database, accounts, other people's chats,
connections or files. It has one tool: showing the message form.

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
Nothing is sent before that. The message is kept in the **Chat for your website** card. If the install task found a public
inquiry form in your app, the message goes there too. If the app refuses it, the card shows why, with **Try again**.
Only owners and admins see the messages.

## For developers

- Finding and learning a website from its code: `src/kohda/projects/website.py`.
- Questions asked in **Try it** and in a preview don't use up the visitors' limits. They have their own: 100 a day.
- Code: `src/kohda/visitors/` (`service.py` the chat and limits, `website.py` the reader, `repository.py`),
  `cloud/routes/visitors.py`, `web/src/features/visitors/`, and `data-visitors` in `web/public/kohda-panel.js`.
- Tables: `cloud.visitor_sites`, `visitor_chats` (deleted after 30 days), `visitor_counts` and `visitor_messages`
  (migration `0027_visitors.sql`).
- The reader and the delivery only connect to `https` addresses on the internet, never to a private address.
- A visitor is a random id in their browser. Kohda stores only a hash of it.
- If the website sends a Content-Security-Policy, it must allow Kohda's address in `script-src`, `frame-src` and
  `connect-src`.
