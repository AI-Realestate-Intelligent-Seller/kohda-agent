"""Voice (X-Kohda-Workspace): GET /voice (what's set up) · POST /voice/transcribe (multipart "audio", optional
"language": a code from voice.LANGUAGES or "auto") → {text}
· POST /voice/speak {text} → audio/mpeg. The web app falls back to the browser's own speech for what isn't set up."""

from __future__ import annotations

from fastapi import APIRouter, Form, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from kohda.api.tracing import TracedRoute
from kohda.cloud import voice
from kohda.cloud.security import InWorkspace, Repo
from kohda.cloud.settings import settings_for
from kohda.core.errors import KohdaError

router = APIRouter(prefix="/voice", tags=["Voice"], route_class=TracedRoute)

# What browsers record (the web app sends 16 kHz WAV) and Gemini reads.
AUDIO = {"audio/wav", "audio/x-wav", "audio/wave", "audio/webm", "audio/ogg", "audio/mpeg", "audio/mp4", "audio/aac",
         "audio/flac"}


class SpeakBody(BaseModel):
    text: str = Field(min_length=1, max_length=20_000)


@router.get("", summary="Which voice services are set up")
async def voice_status(member: InWorkspace, r: Repo) -> dict[str, bool]:
    if not await _voice_on(member, r):
        return {"transcribe": False, "speak": False, "off": True}  # the web app uses the browser's own speech instead
    return voice.status()


async def _voice_on(member: tuple, r) -> bool:
    me, ws = member
    return settings_for(await r.workspace_settings(ws.id), me.panel_project or "").voice


async def _require_voice(member: tuple, r) -> None:
    if not await _voice_on(member, r):
        raise KohdaError(403, "voice_off", "Voice is turned off for this workspace.")


@router.post("/transcribe", summary="What was said in a recording (Gemini)")
async def transcribe(audio: UploadFile, member: InWorkspace, r: Repo,
                     language: str = Form(default="auto", max_length=8)) -> dict[str, str]:
    me, ws = member
    await _require_voice(member, r)
    mime = (audio.content_type or "").split(";")[0].strip().lower()
    if mime not in AUDIO:
        raise KohdaError(415, "unsupported", "That recording format isn't supported.")
    data = await audio.read(voice.MAX_AUDIO_BYTES + 1)
    if len(data) > voice.MAX_AUDIO_BYTES:
        raise KohdaError(413, "too_big", "That recording is too long. Say it in shorter pieces.")
    if len(data) < 1000:
        return {"text": ""}  # a click, not speech
    voice.check_limit(me.id)
    mime = "audio/wav" if mime in {"audio/x-wav", "audio/wave"} else mime
    return {"text": await voice.transcribe(data, mime, language)}


@router.post("/speak", summary="An answer read aloud (ElevenLabs), as MP3")
async def speak(body: SpeakBody, member: InWorkspace, r: Repo) -> Response:
    me, ws = member
    await _require_voice(member, r)
    voice.check_limit(me.id)
    return Response(await voice.speak(body.text), media_type="audio/mpeg", headers={"Cache-Control": "no-store"})
