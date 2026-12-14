---
name: images
title: Images
description: Edit a photo the person attached (change colors, remove or replace the background, brighten, crop to a look, add or remove things) or make a new image from a description (OpenAI's image model, Gemini as the backup). The result is a new attached image they can use anywhere a photo is taken.
endpoints:
  - POST /assistant/images
---
## Editing or making an image (POST /assistant/images)
- Body: {"prompt": what the image should look like, 3–2000 characters, "upload"?: "up:…" of the attached image to edit, "name"?: a short file name without extension}.
  - Editing: send the image's "up:…" id from the attached files and say exactly what changes and what stays ("Make the basketball red. Keep everything else the same.").
  - New image: leave out "upload" and describe it fully (subject, setting, style, light, colors, wording if any).
- It runs after the person taps Confirm, because each image costs a few cents. In the summary say what will change, on which image, e.g. "Edit basketball.jpg: make the ball red".
- Answer → {"id": "up:…", "name", "mimeType", "image": true, "note"?}. The new image is shown in the chat under your reply on its own, so don't describe where to find it. Its "up:…" id works like any attached file: edit it again, or use it for their headshot (profile), a Reel, a feedback screenshot, and so on.
- To change the result again, edit the new "up:…" (not the original), unless they want to start over.
- Refused (422): the image service wouldn't make it (for example a real person's likeness or unsafe content). Say so plainly and suggest a different request. Don't retry the same thing.
- Never make images that pretend to be real documents, IDs, signatures, or real people, and never fake a property's condition in a listing photo (fair housing and MLS rules): cosmetic edits are fine, but say the photo was edited if they'll use it for a listing.
