"""What visitors can do besides typing: attach files, talk, and hear the answer.

All of it is open to anyone on the internet and paid by the website's owner, so everything has a limit a day, files are read
under tight sizes, and only Kohda's own answers are read aloud (never a text a visitor sends)."""

from __future__ import annotations

import asyncio
import base64
import binascii
import io
import logging
import re
import time
import zipfile
from collections import OrderedDict

from kohda.attachments import files as documents
from kohda.attachments import images
from kohda.cloud import voice
from kohda.core.errors import KohdaError

log = logging.getLogger("kohda.visitors")

MAX_FILES = 3  # with one question
MAX_BYTES = 5 * 1024**2  # the page makes pictures smaller before it sends them
MAX_UNPACKED = 40 * 1024**2  # Word and Excel files are ZIPs
MAX_PIXELS = 40_000_000
PDF_PAGES = 30
FILE_CHARS = 20_000  # kept of one document
READ_SECONDS = 20
MAX_AUDIO = 3 * 1024**2  # about 90 seconds of the page's recordings
MAX_SPOKEN = 800  # letters; a longer answer is read by the browser's own voice
PICTURE_SECONDS, PICTURE_CHATS = 3600, 100

# a day: (one visitor, the whole website, the owner's tries)
FILES = (10, 100, 50)
TALK = (60, 600, 200)  # recordings written out (Gemini)
SPOKEN = (20, 100, 50)  # answers read aloud (ElevenLabs)

MAX_HELLOS = 100  # greetings kept as sound, about 100 KB each
HELLO_AGAIN = 300  # seconds before a greeting that failed is tried again
_hellos: OrderedDict[tuple[str, str], bytes] = OrderedDict()
_hello_failed: dict[str, float] = {}
_hello_locks: dict[str, asyncio.Lock] = {}

_reading = asyncio.Semaphore(2)
# Pictures are never kept: only in memory, for the next questions about them. {chat id: (when, message number, blocks)}
_pictures: OrderedDict[str, tuple[float, int, list[dict]]] = OrderedDict()


def _name(name: str) -> str:
    return " ".join(re.sub(r"[<>\"\\/\x00-\x1f]", " ", name).split())[:100] or "file"


def _document(how: str, data: bytes) -> str:
    if how in ("docx", "xlsx"):
        with zipfile.ZipFile(io.BytesIO(data)) as z:  # reading never goes past the sizes it claims
            if sum(i.file_size for i in z.infolist()) > MAX_UNPACKED:
                raise ValueError("too big unpacked")
    if how == "pdf":
        from pypdf import PdfReader

        out, size = [], 0
        for i, page in enumerate(PdfReader(io.BytesIO(data)).pages[:PDF_PAGES], 1):
            text = (page.extract_text() or "").strip()
            out.append(f"--- Page {i} ---\n{text}" if text else "")
            size += len(text)
            if size > FILE_CHARS:
                break
        return "\n\n".join(p for p in out if p)
    return documents.extract(how, data)


def _picture(data: bytes, mime: str) -> tuple[bytes, str] | None:
    from PIL import Image

    with Image.open(io.BytesIO(data)) as im:
        if im.width * im.height > MAX_PIXELS:
            return None
    return images.fit(data, mime)


async def _run(work, *args):
    async with _reading:
        return await asyncio.wait_for(asyncio.to_thread(work, *args), READ_SECONDS)


async def read_files(given: list[dict]) -> tuple[list[dict], list[dict]]:
    """[{name, type, data}] → what the chat keeps ([{name, text}] or [{name, picture: true}]), and the pictures for the AI."""
    kept: list[dict] = []
    shown: list[dict] = []
    for f in given:
        name, mime = _name(f["name"]), f["type"].split(";")[0].strip().lower()
        try:
            data = base64.b64decode(f["data"], validate=True)
        except (binascii.Error, ValueError) as e:
            raise KohdaError(400, "bad_file", f"{name} didn't arrive. Attach it again.") from e
        if not data:
            raise KohdaError(400, "bad_file", f"{name} is empty.")
        if len(data) > MAX_BYTES:
            raise KohdaError(413, "too_big", f"{name} is too big. A file can be up to 5 MB.")
        how = documents.kind({"name": name, "mimeType": mime})
        picture = images.is_image({"mimeType": mime})
        if not picture and how in (None, "zip"):
            raise KohdaError(415, "unsupported", "I can read pictures, PDF, Word, Excel, CSV and text files.")
        try:
            if picture:
                fitted = await _run(_picture, data, mime)
                if not fitted:
                    raise ValueError("not a picture Claude reads")
                shown += [{"type": "text", "text": f"[{name}:]"},
                          {"type": "image", "source": {"type": "base64", "media_type": fitted[1], "data": base64.b64encode(fitted[0]).decode()}}]
                kept.append({"name": name, "picture": True})
                continue
            text = (await _run(_document, how, data)).replace("\x00", "").strip()
        except Exception as e:  # damaged, locked, or made to break things
            log.info("visitor chat: couldn't read a %s: %s", how or "picture", e.__class__.__name__)
            raise KohdaError(400, "bad_file", f"I couldn't open {name}. It may be damaged or locked.") from e
        kept.append({"name": name, "text": text[:FILE_CHARS] or "(No text in it: a scan or pictures only.)"})
    return kept, shown


def remember(chat_id: str, number: int, blocks: list[dict]) -> None:
    _pictures[chat_id] = (time.monotonic(), number, blocks)
    _pictures.move_to_end(chat_id)
    while len(_pictures) > PICTURE_CHATS:
        _pictures.popitem(last=False)


def pictures(chat_id: str, number: int) -> list[dict]:
    """The pictures that came with this message, while they're remembered."""
    for old in [k for k, (at, _, _) in _pictures.items() if time.monotonic() - at > PICTURE_SECONDS]:
        del _pictures[old]
    found = _pictures.get(chat_id)
    return found[2] if found and found[1] == number else []


def in_words(files: list[dict], seen: bool, room: int) -> str:
    """A message's files, for the AI. `seen`: its pictures come along. `room`: letters left for documents."""
    out = []
    for f in files:
        if f.get("picture"):
            if not seen:
                out.append(f"[The visitor attached the picture {f['name']} here. You can't see it any more: ask for it again if you need it.]")
        else:
            text = f["text"][:max(0, room)]
            room -= len(text)
            out.append(f'<file name="{f["name"]}">\n{text or "(Not shown any more.)"}\n</file>')
    return "\n".join(out)


# ---------------------------------------------------------------- voice

_MARKDOWN = [(re.compile(r"```.*?```", re.DOTALL), " "), (re.compile(r"!?\[([^\]]*)\]\([^)]*\)"), r"\1"), (re.compile(r"https?://\S+"), " "),
             (re.compile(r"^\s{0,3}(?:#{1,6}|[-*+>]|\d+[.)])\s+", re.MULTILINE), ""), (re.compile(r"[*_`~|]"), "")]


def spoken(text: str) -> str:
    for pattern, by in _MARKDOWN:
        text = pattern.sub(by, text)
    return " ".join(text.split())


def _for_visitors(e: KohdaError) -> KohdaError:
    """Which key or credit is wrong is the owner's business, not a visitor's."""
    log.warning("visitor voice: %s", e.message)
    return KohdaError(503, "voice_failed", "Voice isn't working just now. Please type instead.")


async def transcribe(audio: bytes, mime: str, language: str) -> str:
    try:
        return (await voice.transcribe(audio, mime, language))[:1000]
    except KohdaError as e:
        raise _for_visitors(e) from e


async def hello(project_id: str, text: str) -> bytes:
    """The greeting read aloud. Every visitor hears the same one, so it is paid for once and kept in memory (until a restart)."""
    key = (project_id, text)
    async with _hello_locks.setdefault(project_id, asyncio.Lock()):  # many visitors at once: one of them asks
        if key in _hellos:
            _hellos.move_to_end(key)
            return _hellos[key]
        if time.monotonic() - _hello_failed.get(project_id, -HELLO_AGAIN) < HELLO_AGAIN:
            raise KohdaError(503, "voice_failed", "Voice isn't working just now. Please type instead.")
        try:
            mp3 = await speak(text)
        except KohdaError:
            _hello_failed[project_id] = time.monotonic()
            raise
        _hellos[key] = mp3
        while len(_hellos) > MAX_HELLOS:
            _hellos.popitem(last=False)
        return mp3


async def speak(text: str) -> bytes:
    try:
        return await voice.speak(text)
    except KohdaError as e:
        raise _for_visitors(e) from e
