import { http, HttpResponse } from "msw";

import { transcribeAudio } from "@/features/voice/voiceApi";
import { api, server } from "@/test/server";

describe("transcribeAudio", () => {
  it("sends the recording with the language the person speaks", async () => {
    let got: {
      language: FormDataEntryValue | null;
      audio: FormDataEntryValue | null;
      ws: string | null;
    } | null = null;
    server.use(
      http.post(api("/voice/transcribe"), async ({ request }) => {
        const form = await request.formData();
        got = {
          language: form.get("language"),
          audio: form.get("audio"),
          ws: request.headers.get("X-Kohda-Workspace"),
        };
        return HttpResponse.json({ text: "آج کے شوئنگز دکھاؤ" });
      }),
    );
    const text = await transcribeAudio("ws:1", new Blob(["RIFF"], { type: "audio/wav" }), "ur");
    expect(text).toBe("آج کے شوئنگز دکھاؤ");
    expect(got!.language).toBe("ur");
    expect(got!.ws).toBe("ws:1");
    expect(got!.audio).toMatchObject({ type: "audio/wav" });
  });

  it("passes on Kohda's message when it can't", async () => {
    server.use(
      http.post(api("/voice/transcribe"), () =>
        HttpResponse.json(
          { error: { code: "voice_limit", message: "You've used voice a lot this hour." } },
          { status: 429 },
        ),
      ),
    );
    await expect(transcribeAudio("ws:1", new Blob(["RIFF"]))).rejects.toThrow(
      "You've used voice a lot this hour.",
    );
  });
});
