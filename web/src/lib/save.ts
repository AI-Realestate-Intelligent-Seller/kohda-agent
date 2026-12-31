/** Hands the browser a file to save. In an app's chat panel this never leaves the chat. */
export function saveBlob(blob: Blob, name: string) {
  const src = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = src;
  link.download = name;
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(src), 60_000);
}
