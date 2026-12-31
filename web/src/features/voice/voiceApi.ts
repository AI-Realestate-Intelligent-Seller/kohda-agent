import { baseApi, WORKSPACE_HEADER, workspaceHeaders } from "@/api/baseApi";
import { apiErrorFrom, ApiError } from "@/api/errors";
import { config } from "@/lib/config";
import { panelAuth } from "@/lib/panel";

export type VoiceStatus = { transcribe: boolean; speak: boolean; off?: boolean }; // off: an admin turned voice off

/** Kohda's voice somewhere without a workspace: the chat for a website's visitors. */
export type VoiceService = {
  status: VoiceStatus;
  transcribe: (wav: Blob, language: string, signal: AbortSignal) => Promise<string>;
  /** Reads the chat's last answer: the server knows it. */
  speak: (signal: AbortSignal) => Promise<Blob>;
};

export const voiceApi = baseApi.injectEndpoints({
  endpoints: (build) => ({
    voiceStatus: build.query<VoiceStatus, { workspaceId: string }>({
      query: ({ workspaceId }) => ({ url: "/voice", headers: workspaceHeaders(workspaceId) }),
      providesTags: (_r, _e, { workspaceId }) => [{ type: "Voice", id: workspaceId }],
    }),
  }),
});

export const { useVoiceStatusQuery } = voiceApi;

async function call(path: string, workspaceId: string, init: RequestInit): Promise<Response> {
  let res: Response;
  try {
    res = await fetch(`${config.apiUrl}${path}`, {
      ...init,
      credentials: "include",
      headers: { [WORKSPACE_HEADER]: workspaceId, ...panelAuth(), ...init.headers },
    });
  } catch (e) {
    if (init.signal?.aborted) throw e;
    throw new ApiError("Couldn't reach Kohda. Check your connection.", 0, "network");
  }
  if (!res.ok) throw apiErrorFrom(res.status, await res.json().catch(() => null));
  return res;
}

/** What was said in a recording (Gemini, on the server). language: a code from lib/languages.ts, or "auto". */
export async function transcribeAudio(
  workspaceId: string,
  wav: Blob,
  language = "auto",
  signal?: AbortSignal,
): Promise<string> {
  const form = new FormData();
  form.append("audio", wav, "speech.wav");
  form.append("language", language);
  const res = await call("/voice/transcribe", workspaceId, { method: "POST", body: form, signal });
  return ((await res.json()) as { text: string }).text;
}

/** An answer read aloud (ElevenLabs, on the server), as MP3. */
export async function speakAudio(workspaceId: string, text: string, signal?: AbortSignal): Promise<Blob> {
  const res = await call("/voice/speak", workspaceId, {
    method: "POST",
    body: JSON.stringify({ text }),
    headers: { "Content-Type": "application/json" },
    signal,
  });
  return res.blob();
}
