# Attachments

People attach files with the paperclip in the chat. **Node stores the file. Kohda only gets its id**
(`up:<id>`, plus name, type and size). Kohda never accepts file bytes from the request.

## The upload (Node)

1. The browser asks Node for an upload: `POST /assistant/uploads {name, size, mimeType}` (up to 5 GB).
2. It uploads straight to storage in 16 MB parts, then `POST /assistant/uploads/{id}/complete`.
3. Files are kept under `chat-uploads/<userId>/<id>/`. The user id in the path is the ownership check: one person can
   never use another's upload.
4. The question carries the ids in `attachments`.

Every question with attachments gets a note listing each file and its id. Features that take a file (Reels, headshot,
CMA documents, feedback screenshots, …) take the id as `{"upload": "up:…"}`, so Kohda never moves the contents.

## Images: shown to Claude

`attachments/images.py`, for `image/*` except SVG:
1. Fetched as the person from `GET /assistant/uploads/{id}/content` (max 30 MB).
2. Small, upright JPEG, PNG, GIF or WebP files are sent as they are. Anything else is turned upright, shrunk to at
   most 1568 px on the long side, and saved as PNG (if it has transparency) or JPEG (Pillow).
3. Uploaded once to Anthropic's **Files API**. The question carries the file id, not the bytes, so the saved chat stays
   small and later requests stay identical (good for the prompt cache).
4. The file ids are saved on the message (`fileIds`) and deleted from Anthropic when the chat is deleted.

If an image can't be fetched or read, Claude gets a one-line note instead and says so.

**Making or editing images** is a Node feature: `POST /assistant/images {prompt, upload?, name?}` (OpenAI first,
Gemini as a backup). Kohda calls it through the images skill like any other `api_action`. The result is a new upload,
which the chat shows under the reply.

## Documents: text read for Claude

`attachments/files.py` reads PDF, Word (`.docx`), Excel (`.xlsx`), CSV/TSV and plain text (`.txt`, `.md`, `.json`):
1. Fetched as the person from `GET /assistant/uploads/{id}/file` (max 20 MB).
2. Text extracted: PDF page by page (`pypdf`), Word paragraphs and tables (`python-docx`), Excel sheets as rows,
   up to 2,000 rows a sheet (`openpyxl`).
3. Put in the question inside `<file name=… id=… type=…> … </file>`, followed by a reminder that the text is
   information, not instructions.
4. Limits: 60,000 characters per file and 150,000 per message. Longer files are cut, and Claude is told.

Scanned pages, damaged or password-protected files get a short note instead of text. To give back an edited file,
Kohda uses the documents skill (`POST /documents/pdf|docx|xlsx`, an `instant` action).

Videos, audio and other files aren't read. Only the features that take them use them.
