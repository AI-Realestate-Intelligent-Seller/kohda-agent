import type { ConnectionApp, SoonApp } from "@/api/types";
import { GitHubIcon } from "@/features/auth/ProviderIcons";

type IconProps = { className?: string };
type App = ConnectionApp | SoonApp;

const picture = (file: string) =>
  function AppPicture({ className }: IconProps) {
    return (
      <img
        src={`/apps/${file.includes(".") ? file : `${file}.png`}`}
        alt=""
        className={`${className ?? ""} object-contain`}
        aria-hidden
      />
    );
  };

/** Each app's official logo (public/apps, from the company's own site). A new app needs its real logo too, not a drawn icon. */
export const APP_ICONS: Record<App, (props: IconProps) => React.ReactNode> = {
  gmail: picture("gmail"),
  google_calendar: picture("google_calendar"),
  google_drive: picture("google_drive"),
  github: GitHubIcon,
  followupboss: picture("fub"),
  lofty: picture("lofty"),
  lob: picture("lob"),
  dotloop: picture("dotloop"),
  slack: picture("slack"),
  supabase: picture("supabase.svg"),
  firebase: picture("firebase"),
  outlook_mail: picture("outlook.svg"),
  outlook_calendar: picture("outlook.svg"),
  onedrive: picture("onedrive.svg"),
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
