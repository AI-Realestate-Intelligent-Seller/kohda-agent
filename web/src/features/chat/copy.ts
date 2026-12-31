import { toast } from "sonner";

export async function copyText(text: string, done = "Copied") {
  try {
    await navigator.clipboard.writeText(text);
    toast.success(done);
  } catch {
    toast.error("Your browser didn't allow copying. Select the text and copy it instead.");
  }
}
