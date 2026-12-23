"""Making and editing images in standalone Kohda (the make_image tool, after the person taps Confirm), the way the Hub
does it in backend/src/modules/assistant/assistant.images.ts: OpenAI's Images API first, Gemini as the backup. The
backup is used only when a provider can't (no key, no quota, model missing, down), never to get around a refusal. The
result is saved as a file of theirs in the workspace, so it shows in the chat and the Files panel."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import re
from dataclasses import dataclass

import httpx

from kohda.core.caller import Caller
from kohda.core.config import settings
from kohda.storage.uploads import uploads

log = logging.getLogger("kohda.images")

ACTION = "kohda:images"  # the Proposal path for a confirmed make_image (graph/builder.py runs it here)
OPENAI = "https://api.openai.com/v1/images"
GEMINI = "https://generativelanguage.googleapis.com/v1beta/models"
OPENAI_EDITABLE = re.compile(r"^image/(png|jpeg|webp)$")
GEMINI_EDITABLE = re.compile(r"^image/(jpeg|png|webp|heic|heif)$")
MAX_EDIT_BYTES = 15 * 1024 * 1024
EXT = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}

_http: httpx.AsyncClient | None = None


def http() -> httpx.AsyncClient:
    global _http
    if _http is None:
        _http = httpx.AsyncClient(timeout=httpx.Timeout(150.0, connect=10.0))  # detailed images take a minute or two
    return _http


def use_http(client: httpx.AsyncClient | None) -> None:
    """Tests swap in a client with a mock transport."""
    global _http
    _http = client


class ImageError(Exception):
    """refused: the provider won't make this (the person's to know). Otherwise this provider can't now: try the backup."""

    def __init__(self, message: str, refused: bool = False, status: int | None = None):
        super().__init__(message)
        self.refused = refused
        self.status = status


@dataclass(frozen=True)
class Made:
    mime_type: str
    data: bytes
    text: str
    model: str


def _models(names: str) -> list[str]:
    return [m.strip() for m in names.split(",") if m.strip()]


def _ready(name: str) -> bool:
    s = settings()
    if name == "openai":
        return bool(s.openai_api_key and _models(s.openai_image_models))
    if name == "gemini":
        return bool(s.gemini_api_key and _models(s.gemini_image_models))
    return False


def providers() -> list[str]:
    return [p for p in _models(settings().image_providers) if _ready(p)]


def ready() -> bool:
    return bool(providers())


async def _retrying(models: list[str], once) -> Made:
    """Each model in turn: a missing one is skipped, a busy one gets one more try; refusals and quota stop at once."""
    last: Exception = ImageError("No image model is set.")
    for model in models:
        for attempt in (1, 2):
            try:
                return await once(model)
            except ImageError as e:
                last = e
                if e.refused:
                    raise
                if e.status == 404:
                    break
                if not (e.status == 429 or (e.status or 0) >= 500) or re.search(r"quota|billing", str(e), re.I):
                    raise
                if attempt == 1:
                    await asyncio.sleep(1.5)
    raise last


async def _openai(prompt: str, image: tuple[bytes, str] | None) -> Made:
    s = settings()

    async def once(model: str) -> Made:
        headers = {"Authorization": f"Bearer {s.openai_api_key}"}
        try:
            if image:
                data, mime = image
                res = await http().post(f"{OPENAI}/edits", headers=headers,
                                        data={"model": model, "prompt": prompt, "quality": s.openai_image_quality},
                                        files={"image": (f"image.{EXT.get(mime, 'png')}", data, mime)})
            else:
                res = await http().post(f"{OPENAI}/generations", headers=headers,
                                        json={"model": model, "prompt": prompt, "quality": s.openai_image_quality})
        except httpx.TimeoutException as e:
            raise ImageError(f"OpenAI ({model}) didn't finish the image in time.", status=504) from e
        except httpx.HTTPError as e:
            raise ImageError(f"Couldn't reach OpenAI: {e}", status=503) from e
        body = _json(res)
        if res.status_code >= 400:
            err = body.get("error") or {}
            message, code = str(err.get("message") or "")[:300], str(err.get("code") or "")
            if res.status_code == 400 and re.search(r"moderation|safety|content_policy", f"{code} {message}", re.I):
                raise ImageError(f"OpenAI won't make this image: {message}", refused=True, status=400)
            status = 404 if code == "model_not_found" else res.status_code
            raise ImageError(f"OpenAI image request failed ({model}, HTTP {res.status_code}{', ' + code if code else ''}): {message}",
                             status=status)
        b64 = ((body.get("data") or [{}])[0] or {}).get("b64_json")
        if not b64:
            raise ImageError(f"OpenAI ({model}) returned no image.", status=502)
        fmt = str(body.get("output_format") or "png")
        return Made(f"image/{'jpeg' if fmt == 'jpg' else fmt}", base64.b64decode(b64), "", model)

    if image and not OPENAI_EDITABLE.match(image[1]):
        raise ImageError(f"OpenAI can't edit {image[1]} images.")
    return await _retrying(_models(s.openai_image_models), once)


async def _gemini(prompt: str, image: tuple[bytes, str] | None) -> Made:
    s = settings()

    async def once(model: str) -> Made:
        parts = ([{"inline_data": {"mime_type": image[1], "data": base64.b64encode(image[0]).decode()}}] if image else [])
        parts.append({"text": prompt})
        try:
            res = await http().post(f"{GEMINI}/{model}:generateContent", headers={"x-goog-api-key": s.gemini_api_key},
                                    json={"contents": [{"role": "user", "parts": parts}],
                                          "generationConfig": {"responseModalities": ["TEXT", "IMAGE"]}}, timeout=90.0)
        except httpx.TimeoutException as e:
            raise ImageError(f"Gemini ({model}) didn't finish the image in 90 seconds.", status=504) from e
        except httpx.HTTPError as e:
            raise ImageError(f"Couldn't reach Gemini: {e}", status=503) from e
        body = _json(res)
        message = str((body.get("error") or {}).get("message") or "")[:300]
        if res.status_code == 429 and re.search("quota", message, re.I):
            raise ImageError(f"Gemini has no image quota left on this key ({model}): {message[:200]}", status=402)
        if res.status_code >= 400:
            raise ImageError(f"Gemini request failed (HTTP {res.status_code}): {message}", refused=res.status_code in (400, 422),
                             status=res.status_code)
        if (body.get("promptFeedback") or {}).get("blockReason"):
            raise ImageError(f"Gemini refused this image ({body['promptFeedback']['blockReason']}).", refused=True, status=400)
        c = (body.get("candidates") or [{}])[0] or {}
        got = (c.get("content") or {}).get("parts") or []
        picture = next((p.get("inlineData") or p.get("inline_data") for p in got if (p.get("inlineData") or p.get("inline_data") or {}).get("data")), None)
        text = "".join(str(p.get("text") or "") for p in got).strip()
        if not picture:
            raise ImageError(f"Gemini didn't make an image: {text[:300]}" if text else f"Gemini returned no image ({c.get('finishReason') or 'empty'}).",
                             refused=True, status=422)
        return Made(picture.get("mimeType") or picture.get("mime_type") or "image/png", base64.b64decode(picture["data"]), text, model)

    return await _retrying(_models(s.gemini_image_models), once)


def _json(res: httpx.Response) -> dict:
    try:
        body = res.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


MAKERS = {"openai": (_openai, OPENAI_EDITABLE), "gemini": (_gemini, GEMINI_EDITABLE)}


async def produce(prompt: str, image: tuple[bytes, str] | None = None) -> Made:
    """The image from the first provider that can make it; the next only when one can't (never after a refusal)."""
    able = [p for p in providers() if not image or MAKERS[p][1].match(image[1])]
    if not able:
        raise ImageError("That kind of image can't be edited here. Attach a JPEG, PNG or WebP.", refused=True)
    failures: list[str] = []
    for name in able:
        try:
            return await MAKERS[name][0](prompt, image)
        except ImageError as e:
            if e.refused:
                raise
            failures.append(f"{name}: {e}")
            log.warning("image making: %s failed, trying the backup: %s", name, str(e)[:300])
    names = {"openai": "OpenAI", "gemini": "Google (Gemini)"}
    tried = " and ".join(names.get(n, n) for n in able)
    skipped = [names.get(n, n) for n in MAKERS if n not in able]
    unset = f" ({', '.join(skipped)} isn't set up on this Kohda, so it wasn't tried.)" if skipped else ""
    if all(re.search(r"quota|billing", f, re.I) for f in failures):
        raise ImageError(f"Image making isn't available right now: {tried} reported no credit or quota left on its key. "
                         f"Check that account's billing.{unset} Details: {' '.join(failures)[:400]}")
    raise ImageError(f"Image making didn't work just now ({tried}).{unset} {' '.join(failures)[:600]}")


def _base(name: str) -> str:
    return re.sub(r"[^\w .-]+", "", re.sub(r"\.[^.]+$", "", name)).strip()[:90] or "image"


async def run(caller: Caller, body: dict) -> tuple[bool, str]:
    """A confirmed make_image: (ok, text for Kohda). On success the text is the saved file as JSON."""
    prompt = " ".join(str(body.get("prompt") or "").split())
    source_id = str(body.get("image") or "").strip() or None
    source = None
    if source_id:
        source = await uploads().read(caller, source_id, "image", MAX_EDIT_BYTES)
        if not source:
            return False, "That image wasn't found among this person's files (or it's over 15 MB). Use an attached image's id."
    if not ready():
        return False, "Image making isn't set up on this Kohda (KOHDA_OPENAI_API_KEY or KOHDA_GEMINI_API_KEY)."
    try:
        made = await produce(prompt, source)
    except ImageError as e:
        return False, str(e)
    base = _base(str(body.get("name") or "")) if body.get("name") else ("edited-image" if source else "image")
    name = f"{base}.{EXT.get(made.mime_type, 'png')}"
    saved = await uploads().save(caller, name, made.mime_type, made.data)
    if not saved:
        return False, "The image was made but couldn't be saved (the workspace may be out of file space)."
    log.info("image making: made with %s (%s)", made.model, "edit" if source else "new")
    out = {"image": True, "id": saved["id"], "name": saved["name"], "mimeType": saved["mimeType"]}
    if made.text:
        out["note"] = made.text[:500]
    return True, json.dumps(out)
