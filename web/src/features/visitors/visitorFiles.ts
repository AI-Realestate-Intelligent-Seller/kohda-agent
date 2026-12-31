import { useState } from "react";

import type { PendingFile } from "@/features/files/useAttachments";

export const MAX_FILES = 3;
const MAX_BYTES = 5 * 1024 * 1024;
const MAX_SIDE = 1568; // what the AI sees at full detail
export const ACCEPT = "image/*,.pdf,.docx,.xlsx,.csv,.tsv,.txt,.md";

export type SentFile = { name: string; type: string; data: string };

function base64(blob: Blob): Promise<string> {
  return new Promise((done, failed) => {
    const reader = new FileReader();
    reader.onload = () => done(String(reader.result).split(",")[1] ?? "");
    reader.onerror = () => failed(reader.error);
    reader.readAsDataURL(blob);
  });
}

/** A phone's photo, small enough to send. Pictures the browser can't open go as they are. */
async function shrink(file: File): Promise<Blob> {
  if (!file.type.startsWith("image/") || file.type === "image/gif") return file;
  try {
    const picture = await createImageBitmap(file);
    const by = Math.min(1, MAX_SIDE / Math.max(picture.width, picture.height));
    if (by === 1 && file.size < 1_000_000 && /jpeg|png|webp/.test(file.type)) return file;
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(picture.width * by));
    canvas.height = Math.max(1, Math.round(picture.height * by));
    const draw = canvas.getContext("2d");
    if (!draw) return file;
    draw.fillStyle = "#fff";
    draw.fillRect(0, 0, canvas.width, canvas.height);
    draw.drawImage(picture, 0, 0, canvas.width, canvas.height);
    return await new Promise((done) => canvas.toBlob((b) => done(b ?? file), "image/jpeg", 0.85));
  } catch {
    return file;
  }
}

/** The files a visitor picked for the next question. They go with the question itself: nothing is stored before. */
export function useVisitorFiles(say: (problem: string) => void) {
  const [files, setFiles] = useState<(PendingFile & { sent: SentFile })[]>([]);
  const [reading, setReading] = useState(false);

  const add = async (picked: Iterable<File>) => {
    const all = Array.from(picked);
    const room = MAX_FILES - files.length;
    if (all.length > room) say(`You can attach up to ${MAX_FILES} files to a question.`);
    setReading(true);
    try {
      for (const file of all.slice(0, Math.max(0, room))) {
        const small = await shrink(file);
        if (small.size > MAX_BYTES) {
          say(`${file.name} is too big. A file can be up to 5 MB.`);
          continue;
        }
        const type = small.type || file.type;
        const sent = { name: file.name, type, data: await base64(small) };
        setFiles((list) => [
          ...list,
          {
            key: crypto.randomUUID(),
            name: file.name,
            size: small.size,
            mimeType: type,
            progress: 1,
            status: "ready",
            preview: type.startsWith("image/") ? `data:${type};base64,${sent.data}` : undefined,
            sent,
          },
        ]);
      }
    } catch {
      say("That file couldn't be opened.");
    } finally {
      setReading(false);
    }
  };
  return {
    files,
    reading,
    add,
    remove: (key: string) => setFiles((list) => list.filter((f) => f.key !== key)),
    clear: () => setFiles([]),
  };
}
