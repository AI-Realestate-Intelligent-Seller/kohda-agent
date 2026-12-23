import type { FileRef, Message, StoredFile } from "@/api/types";

/** A file the panel can list and preview: from a chat's messages, or from the workspace's files. */
export type PanelFile = {
  id: string;
  name: string;
  mimeType: string;
  size?: number;
  source: StoredFile["source"];
  createdAt?: string;
};

const withId = (f: FileRef): f is FileRef & { id: string } => !!f.id;

/** The files in one chat, newest first: what Kohda made, then what the person attached. Each file once. */
export function chatFiles(messages: Message[]): { made: PanelFile[]; attached: PanelFile[] } {
  const seen = new Set<string>();
  const made: PanelFile[] = [];
  const attached: PanelFile[] = [];
  for (const m of [...messages].reverse()) {
    const refs = m.role === "assistant" ? [...(m.images ?? []), ...(m.files ?? [])] : (m.files ?? []);
    for (const f of refs.filter(withId)) {
      if (seen.has(f.id)) continue;
      seen.add(f.id);
      const file = { id: f.id, name: f.name, mimeType: f.mimeType, createdAt: m.at };
      if (m.role === "assistant") made.push({ ...file, source: "kohda" });
      else attached.push({ ...file, source: "upload" });
    }
  }
  return { made, attached };
}
