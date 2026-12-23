import {
  File,
  FileAudio,
  FileCode,
  FileImage,
  FileSpreadsheet,
  FileText,
  FileVideo,
  type LucideIcon,
} from "lucide-react";

import { type Kind, kindOf } from "@/features/files/fileKinds";
import { cn } from "@/lib/utils";

const ICONS: Record<Kind, LucideIcon> = {
  image: FileImage,
  audio: FileAudio,
  video: FileVideo,
  sheet: FileSpreadsheet,
  code: FileCode,
  text: FileText,
  other: File,
};

export function FileIcon({
  mimeType,
  name,
  className,
}: {
  mimeType: string;
  name: string;
  className?: string;
}) {
  const Icon = ICONS[kindOf(mimeType, name)];
  return <Icon className={cn("size-4 shrink-0", className)} aria-hidden />;
}
