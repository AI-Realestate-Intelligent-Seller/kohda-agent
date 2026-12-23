export type Kind = "image" | "audio" | "video" | "sheet" | "code" | "text" | "other";

/** The broad kind of a file, for its icon. */
export function kindOf(mime: string, name: string): Kind {
  if (mime.startsWith("image/")) return "image";
  if (mime.startsWith("audio/")) return "audio";
  if (mime.startsWith("video/")) return "video";
  if (/sheet|excel|csv|tab-separated/.test(mime) || /\.(xlsx|csv|tsv)$/i.test(name)) return "sheet";
  if (/json|javascript|typescript|python|html|xml/.test(mime) || /\.(json|py|ts|js|html)$/i.test(name))
    return "code";
  if (mime === "application/pdf" || mime.startsWith("text/") || /word/.test(mime)) return "text";
  return "other";
}

/** "PDF", "PNG", "XLSX": the short type label shown under a file's name. */
export function fileKind(mimeType: string, name: string): string {
  const ext = /\.([a-z0-9]{1,5})$/i.exec(name)?.[1];
  if (ext) return ext.toUpperCase();
  return (mimeType.split("/")[1] ?? "file").toUpperCase();
}
