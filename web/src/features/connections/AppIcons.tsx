import { CalendarDays, Cloud, Database, Flame, HardDrive, Hash, Mail, Mailbox } from "lucide-react";

import type { ConnectionApp, SoonApp } from "@/api/types";
import { GitHubIcon } from "@/features/auth/ProviderIcons";

type IconProps = { className?: string };
type App = ConnectionApp | SoonApp;

const picture = (file: string) =>
  function AppPicture({ className }: IconProps) {
    return (
      <img src={`/apps/${file}.png`} alt="" className={`${className ?? ""} object-contain`} aria-hidden />
    );
  };

/** Each app's icon (the Hub's, for the apps it links to). */
export const APP_ICONS: Record<App, (props: IconProps) => React.ReactNode> = {
  gmail: ({ className }) => <Mail className={className} color="#EA4335" aria-hidden />,
  google_calendar: ({ className }) => <CalendarDays className={className} color="#4285F4" aria-hidden />,
  google_drive: ({ className }) => <HardDrive className={className} color="#0F9D58" aria-hidden />,
  github: GitHubIcon,
  followupboss: picture("fub"),
  lofty: picture("lofty"),
  lob: ({ className }) => <Mailbox className={className} color="#0699D6" aria-hidden />,
  dotloop: picture("dotloop"),
  slack: ({ className }) => <Hash className={className} color="#4A154B" aria-hidden />,
  supabase: ({ className }) => <Database className={className} color="#3ECF8E" aria-hidden />,
  firebase: ({ className }) => <Flame className={className} color="#DD2C00" aria-hidden />,
  outlook_mail: ({ className }) => <Mail className={className} color="#0078D4" aria-hidden />,
  outlook_calendar: ({ className }) => <CalendarDays className={className} color="#0078D4" aria-hidden />,
  onedrive: ({ className }) => <Cloud className={className} color="#0078D4" aria-hidden />,
  connectmls: picture("connectmls"),
  showingtime: picture("showingtime"),
  rezen: picture("real"),
  zenlist: picture("zenlist"),
  giraffe360: picture("giraffe360"),
  canva: picture("canva"),
  crexi: picture("crexi"),
  costar: picture("costar"),
};

export const APP_LABELS: Record<ConnectionApp, string> = {
  gmail: "Gmail",
  google_calendar: "Google Calendar",
  google_drive: "Google Drive",
  github: "GitHub",
  followupboss: "Follow Up Boss",
  lofty: "Lofty",
  lob: "Lob",
  dotloop: "dotloop",
  slack: "Slack",
  supabase: "Supabase",
  firebase: "Firebase",
  outlook_mail: "Outlook Mail",
  outlook_calendar: "Outlook Calendar",
  onedrive: "OneDrive",
};
