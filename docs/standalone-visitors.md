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

## It says hello first

When someone opens the website for the first time, the chat opens by itself after a moment. Kohda greets them, says what
the website is for, and shows a few buttons: things visitors often ask, and **Show me around**.

- It opens by itself once in each browser. After that, visitors open it with the button.
- If the chat can't open, nothing shows, and it tries again on a later page.
- On a phone it takes the lower part of the screen, and all of it once the visitor uses it.
- It says the greeting aloud, once. Most browsers allow no sound before a click. Then Kohda says it at the visitor's first
  click in the chat, unless that click asks something. **Stop** ends it, and so does asking something or closing the
  chat. **Hear it** plays it again. No sound if voice is turned off in the workspace.
- The sound is made once with the ElevenLabs key and used for every visitor, until Kohda restarts or the greeting changes.
  Without a key, the browser's own voice says it.
- Kohda writes the greeting from the website's pages, in the website's language. It writes a new one when pages are added,
  removed or renamed. Until it is ready, visitors see a plain English one.
- Links to the website's own pages open in the same tab. On a computer the chat stays open on the new page. Kohda knows
  which page the visitor asks from, so "what is this?" works.
- To stop it opening by itself, add `data-welcome="off"` to the script tag.

The chat panel inside an app does the same for each signed-in person who is new in that browser. It greets them by name,
offers the app's main features, and says hello aloud where the browser allows it. Approve what Kohda learned about the app
first: the greeting comes from it.

## Files and voice

The buttons under the question box:

- **Attach files**: up to 3 files with a question, 5 MB each. Pictures, PDF, Word, Excel, CSV and text. No ZIP files.
- **Dictate**: the visitor speaks, presses stop, and the words appear in the box to check and send. Up to 1,000 letters.
- **Voice chat**: Kohda sends the question when the visitor pauses, reads its answer aloud, and listens again. It stops
  listening after three quiet turns. When Kohda shows the message form, voice chat closes so the visitor can check it.

The microphone buttons are hidden in a browser that can't use them.

Pictures are never saved. Kohda keeps them in memory for an hour so the visitor can ask more about them. The text of
documents is kept with the chat, which is deleted after 30 days.

Recordings are written out with the owner's Gemini key and answers are read aloud with the ElevenLabs key. Without a key,
at a limit, or for a long answer (over 800 letters), the browser's own voice is used where it has one. Visitors never see
what is wrong with a key.

## Limits a day

| What | Limit | Can the owner change it? |
|---|---|---|
| Questions from one visitor | 15 | Yes |
| Questions on the whole website | 300 | Yes |
| Questions from one internet address | 4 times one visitor's | Follows the first |
| Messages to the team | 3 from one visitor, 100 in all | No |
| Files | 10 from one visitor, 100 in all | No |
| Recordings written out | 60 from one visitor, 600 in all | No |
| Answers read in Kohda's voice | 20 to one visitor, 100 in all | No |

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
- Code: `src/kohda/visitors/` (`service.py` the chat and limits, `greeting.py` the hello, `website.py` the reader, `repository.py`),
  `cloud/routes/visitors.py`, `web/src/features/visitors/`, and `data-visitors` in `web/public/kohda-panel.js`.
- Tables: `cloud.visitor_sites`, `visitor_chats` (deleted after 30 days), `visitor_counts` and `visitor_messages`
  (migration `0027_visitors.sql`).
- The reader and the delivery only connect to `https` addresses on the internet, never to a private address.
- A visitor is a random id in their browser. Kohda stores only a hash of it.
- If the website sends a Content-Security-Policy, it must allow Kohda's address in `script-src`, `frame-src` and
  `connect-src`.
- If the website sends a Permissions-Policy, `microphone` must allow Kohda's address, or voice won't work there.
- Files and voice: `src/kohda/visitors/extras.py` and `web/src/features/visitors/VisitorVoice.tsx`.
