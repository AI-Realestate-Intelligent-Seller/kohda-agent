import { baseApi } from "@/api/baseApi";
import type {
  ConnectApp,
  GithubRepo,
  Project,
  RepoSuggestion,
  ProfileEdits,
  Removal,
  ProfileReview,
  Run,
  StoredProfile,
} from "@/features/projects/types";

const ws = (id: string) => `/workspaces/${encodeURIComponent(id)}`;
const proj = (workspaceId: string, projectId: string) =>
  `${ws(workspaceId)}/projects/${encodeURIComponent(projectId)}`;

type InProject = { workspaceId: string; projectId: string };

/** Projects (Phase 3): the GitHub pickers, onboarding runs, and reviewing what onboarding learned. */
export const projectsApi = baseApi.injectEndpoints({
  endpoints: (build) => ({
    githubRepos: build.query<GithubRepo[], { workspaceId: string; q?: string }>({
      query: ({ workspaceId, q = "" }) => ({
        url: `${ws(workspaceId)}/github/repos`,
        params: q ? { q } : undefined,
      }),
      providesTags: (_r, _e, { workspaceId }) => [{ type: "GithubRepos", id: workspaceId }],
    }),
    githubBranches: build.query<
      { defaultBranch: string; branches: string[] },
      { workspaceId: string; repo: string }
    >({
      query: ({ workspaceId, repo }) => {
        const [owner = "", name = ""] = repo.split("/");
        return `${ws(workspaceId)}/github/repos/${encodeURIComponent(owner)}/${encodeURIComponent(name)}/branches`;
      },
    }),
    /** Approve an app that describes itself. The answer is where to go back to, with a one-time code. */
    connectApp: build.mutation<{ redirect: string }, { workspaceId: string; body: ConnectApp }>({
      query: ({ workspaceId, body }) => ({ url: `${ws(workspaceId)}/apps/connect`, method: "POST", body }),
    }),
    projects: build.query<Project[], string>({
      query: (workspaceId) => `${ws(workspaceId)}/projects`,
      providesTags: (_r, _e, id) => [{ type: "Projects", id }],
    }),
    project: build.query<Project, InProject>({
      query: ({ workspaceId, projectId }) => proj(workspaceId, projectId),
      providesTags: (_r, _e, { projectId }) => [{ type: "Project", id: projectId }],
    }),
    profile: build.query<ProfileReview, InProject>({
      query: ({ workspaceId, projectId }) => `${proj(workspaceId, projectId)}/profile`,
      providesTags: (_r, _e, { projectId }) => [{ type: "ProjectProfile", id: projectId }],
    }),
    createProject: build.mutation<
      Project,
      {
        workspaceId: string;
        repo: string;
        branch?: string;
        others?: { repo: string; branch?: string }[];
        openToUsers?: boolean;
      }
    >({
      query: ({ workspaceId, repo, branch, others, openToUsers = false }) => ({
        url: `${ws(workspaceId)}/projects`,
        method: "POST",
        body: { repo, openToUsers, ...(branch ? { branch } : {}), ...(others?.length ? { others } : {}) },
      }),
      invalidatesTags: (_r, _e, { workspaceId }) => [{ type: "Projects", id: workspaceId }],
    }),
    /** Reads the code again. With another branch: the repo (the main one by default) changes to it. */
    rerun: build.mutation<Run, InProject & { repo?: string; branch?: string }>({
      query: ({ workspaceId, projectId, repo, branch }) => ({
        url: `${proj(workspaceId, projectId)}/runs`,
        method: "POST",
        body: branch ? { repo, branch } : {},
      }),
      invalidatesTags: (_r, _e, { workspaceId, projectId }) => [
        { type: "Project", id: projectId },
        { type: "Projects", id: workspaceId },
      ],
    }),
    cancelRun: build.mutation<Run, InProject & { runId: string }>({
      query: ({ workspaceId, projectId, runId }) => ({
        url: `${proj(workspaceId, projectId)}/runs/${encodeURIComponent(runId)}/cancel`,
        method: "POST",
      }),
      invalidatesTags: (_r, _e, { workspaceId, projectId }) => [
        { type: "Project", id: projectId },
        { type: "Projects", id: workspaceId },
      ],
    }),
    linkedSuggestions: build.query<{ apiHosts: string[]; suggestions: RepoSuggestion[] }, InProject>({
      query: ({ workspaceId, projectId }) => `${proj(workspaceId, projectId)}/linked/suggestions`,
      providesTags: (_r, _e, { projectId }) => [{ type: "Project", id: projectId }],
    }),
    linkRepo: build.mutation<Project & { run: Run | null }, InProject & { repo: string; branch?: string }>({
      query: ({ workspaceId, projectId, repo, branch }) => ({
        url: `${proj(workspaceId, projectId)}/linked`,
        method: "POST",
        body: { repo, ...(branch ? { branch } : {}) },
      }),
      invalidatesTags: (_r, _e, { workspaceId, projectId }) => [
        { type: "Project", id: projectId },
        { type: "Projects", id: workspaceId },
      ],
    }),
    unlinkRepo: build.mutation<Project & { run: Run | null }, InProject & { repo: string }>({
      query: ({ workspaceId, projectId, repo }) => {
        const [owner = "", name = ""] = repo.split("/");
        return {
          url: `${proj(workspaceId, projectId)}/linked/${encodeURIComponent(owner)}/${encodeURIComponent(name)}`,
          method: "DELETE",
        };
      },
      invalidatesTags: (_r, _e, { workspaceId, projectId }) => [
        { type: "Project", id: projectId },
        { type: "Projects", id: workspaceId },
      ],
    }),
    /** Another of the project's repos becomes the main one. Nothing is read again. */
    setMainRepo: build.mutation<Project, InProject & { repo: string }>({
      query: ({ workspaceId, projectId, repo }) => ({
        url: `${proj(workspaceId, projectId)}/main`,
        method: "POST",
        body: { repo },
      }),
      invalidatesTags: (_r, _e, { workspaceId, projectId }) => [
        { type: "Project", id: projectId },
        { type: "Projects", id: workspaceId },
      ],
    }),
    removal: build.query<Removal, InProject>({
      query: ({ workspaceId, projectId }) => `${proj(workspaceId, projectId)}/removal`,
      providesTags: (_r, _e, { projectId }) => [{ type: "Removal", id: projectId }],
    }),
    startRemoval: build.mutation<Removal, InProject>({
      query: ({ workspaceId, projectId }) => ({
        url: `${proj(workspaceId, projectId)}/removal`,
        method: "POST",
      }),
      invalidatesTags: (_r, _e, { projectId }) => [
        { type: "Removal", id: projectId },
        { type: "CodingTasks", id: projectId },
      ],
    }),
    deleteProject: build.mutation<void, InProject>({
      query: ({ workspaceId, projectId }) => ({ url: proj(workspaceId, projectId), method: "DELETE" }),
      invalidatesTags: (_r, _e, { workspaceId }) => [{ type: "Projects", id: workspaceId }],
    }),
    editProfile: build.mutation<StoredProfile, InProject & { profileId: string; edits: ProfileEdits }>({
      query: ({ workspaceId, projectId, profileId, edits }) => ({
        url: `${proj(workspaceId, projectId)}/profiles/${encodeURIComponent(profileId)}`,
        method: "PATCH",
        body: edits,
      }),
      invalidatesTags: (_r, _e, { workspaceId, projectId }) => [
        { type: "ProjectProfile", id: projectId },
        { type: "Project", id: projectId },
        { type: "Projects", id: workspaceId },
      ],
    }),
    approveProfile: build.mutation<Project, InProject & { profileId: string }>({
      query: ({ workspaceId, projectId, profileId }) => ({
        url: `${proj(workspaceId, projectId)}/profiles/${encodeURIComponent(profileId)}/approve`,
        method: "POST",
      }),
      invalidatesTags: (_r, _e, { workspaceId, projectId }) => [
        { type: "ProjectProfile", id: projectId },
        { type: "Project", id: projectId },
        { type: "Projects", id: workspaceId },
        { type: "Panel", id: projectId }, // "Add the chatbot" opens once the profile is approved
      ],
    }),
  }),
});

export const {
  useGithubReposQuery,
  useGithubBranchesQuery,
  useConnectAppMutation,
  useProjectsQuery,
  useProjectQuery,
  useProfileQuery,
  useCreateProjectMutation,
  useRerunMutation,
  useCancelRunMutation,
  useDeleteProjectMutation,
  useRemovalQuery,
  useStartRemovalMutation,
  useLinkedSuggestionsQuery,
  useLinkRepoMutation,
  useUnlinkRepoMutation,
  useSetMainRepoMutation,
  useEditProfileMutation,
  useApproveProfileMutation,
} = projectsApi;
