import { Button } from "@/components/ui/button";
import { signInUrl, useProvidersQuery } from "@/features/auth/authApi";
import { GitHubIcon, GoogleIcon } from "@/features/auth/ProviderIcons";

/** Continue with Google or GitHub: only the ones this Kohda has set up. */
export function ProviderButtons({ next }: { next: string }) {
  const { data } = useProvidersQuery();
  if (!data?.google && !data?.github) return null;
  return (
    <div className="space-y-3">
      {data.google && (
        <Button asChild variant="outline" size="lg" className="w-full">
          <a href={signInUrl("google", next)}>
            <GoogleIcon className="size-4" />
            Continue with Google
          </a>
        </Button>
      )}
      {data.github && (
        <Button asChild variant="outline" size="lg" className="w-full">
          <a href={signInUrl("github", next)}>
            <GitHubIcon className="size-4" />
            Continue with GitHub
          </a>
        </Button>
      )}
      {data.email && (
        <div className="flex items-center gap-3 text-xs text-muted-foreground">
          <span className="h-px flex-1 bg-border" />
          or
          <span className="h-px flex-1 bg-border" />
        </div>
      )}
    </div>
  );
}
