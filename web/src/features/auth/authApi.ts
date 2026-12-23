import { baseApi } from "@/api/baseApi";
import type { Me, Providers } from "@/api/types";
import { config } from "@/lib/config";

export const authApi = baseApi.injectEndpoints({
  endpoints: (build) => ({
    me: build.query<Me, void>({ query: () => "/auth/me", providesTags: ["Me"] }),
    providers: build.query<Providers, void>({ query: () => "/auth/providers" }),
    devSignIn: build.mutation<void, { email: string; name?: string }>({
      query: (body) => ({ url: "/auth/dev/sign-in", method: "POST", body }),
      invalidatesTags: ["Me"],
    }),
    signOut: build.mutation<void, void>({
      query: () => ({ url: "/auth/sign-out", method: "POST" }),
      // Everything cached belonged to the person who signed out.
      onQueryStarted: async (_arg, { dispatch, queryFulfilled }) => {
        await queryFulfilled.catch(() => undefined);
        dispatch(baseApi.util.resetApiState());
      },
    }),
  }),
});

export const { useMeQuery, useProvidersQuery, useDevSignInMutation, useSignOutMutation } = authApi;

/** Signing in is a full-page trip to Google or GitHub and back (Kohda's /auth/{provider}/start). */
export function signInUrl(provider: "google" | "github", next = "/"): string {
  return `${config.apiUrl}/auth/${provider}/start?${new URLSearchParams({ next })}`;
}
