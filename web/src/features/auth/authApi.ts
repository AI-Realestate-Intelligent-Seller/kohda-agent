import { baseApi } from "@/api/baseApi";
import type { About, Me, Providers } from "@/api/types";
import { config } from "@/lib/config";

export type SignUpBody = {
  firstName: string;
  lastName: string;
  email: string;
  password: string;
  acceptTerms: boolean;
};

export type OnboardingBody = {
  about: About;
  workspaceName: string;
  teamSize: string;
  acceptTerms: boolean;
};

export const authApi = baseApi.injectEndpoints({
  endpoints: (build) => ({
    me: build.query<Me, void>({ query: () => "/auth/me", providesTags: ["Me"] }),
    providers: build.query<Providers, void>({ query: () => "/auth/providers" }),
    /** Emails a code; the account is made by `verify`. */
    signUp: build.mutation<{ id: string }, SignUpBody>({
      query: (body) => ({ url: "/auth/sign-up", method: "POST", body }),
    }),
    verify: build.mutation<void, { id: string; code: string }>({
      query: (body) => ({ url: "/auth/verify", method: "POST", body }),
      invalidatesTags: (_r, error) => (error ? [] : ["Me"]),
    }),
    signIn: build.mutation<void, { email: string; password: string }>({
      query: (body) => ({ url: "/auth/sign-in", method: "POST", body }),
      invalidatesTags: (_r, error) => (error ? [] : ["Me"]),
    }),
    forgotPassword: build.mutation<{ id: string }, { email: string }>({
      query: (body) => ({ url: "/auth/forgot", method: "POST", body }),
    }),
    resetPassword: build.mutation<void, { id: string; code: string; password: string }>({
      query: (body) => ({ url: "/auth/reset", method: "POST", body }),
      invalidatesTags: (_r, error) => (error ? [] : ["Me"]),
    }),
    finishOnboarding: build.mutation<{ workspaceId: string }, OnboardingBody>({
      query: (body) => ({ url: "/onboarding", method: "POST", body }),
      invalidatesTags: (_r, error) => (error ? [] : ["Me", { type: "Workspace", id: "LIST" }]),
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

export const {
  useMeQuery,
  useProvidersQuery,
  useSignUpMutation,
  useVerifyMutation,
  useSignInMutation,
  useForgotPasswordMutation,
  useResetPasswordMutation,
  useFinishOnboardingMutation,
  useSignOutMutation,
} = authApi;

/** Signing in is a full-page trip to Google or GitHub and back (Kohda's /auth/{provider}/start). */
export function signInUrl(provider: "google" | "github", next = "/"): string {
  return `${config.apiUrl}/auth/${provider}/start?${new URLSearchParams({ next })}`;
}
