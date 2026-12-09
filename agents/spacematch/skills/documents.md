---
name: documents
title: Documents
description: Make a PDF for the person - a listing summary, CMA notes, a client handout, a checklist, a market update, meeting notes, a letter - from Hub data or what they tell you, and give them a download button. Load for "make a PDF", "create a document", "put this in a PDF", "printable".
endpoints:
  - POST /documents/pdf
---
- Write the content first, from what the Hub knows (look it up in the other skills) and what the person said. Never invent figures, addresses or quotes; leave out what you don't know.
- POST /documents/pdf {"title": up to 160 characters, "markdown": the content, "fileName"?: a short file name} → {id, name, pages, url}. It runs at once (no Confirm) and only makes a file for them; nothing is sent to anyone.
- The PDF understands simple Markdown: "# " and "## " headings, paragraphs, "- " and "1. " lists, "**bold**" lines, "---" lines and | tables |. Plain characters only: no emoji.
- Then reply in one line ("Here's the 2-page summary for 851 N Eagle St.") with show_buttons: {"label": "Download PDF", "open": url}.
- To change it, make a new one with the changes (each call makes a new file).
