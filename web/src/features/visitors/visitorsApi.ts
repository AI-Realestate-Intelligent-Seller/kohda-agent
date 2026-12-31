import { baseApi } from "@/api/baseApi";

export type VisitorMessage = {
  id: string;
  name: string;
  email: string;
  message: string;
  delivered: boolean;
  error: string;
  createdAt: string | null;
};

export type VisitorSite = {
  enabled: boolean;
  publicId: string;
  origins: string[];
  waitingOrigins: string[];
  notes: string;
  contactUrl: string;
  perVisitor: number;
  perDay: number;
  /** The app's own public inquiry form, found by the install task. Empty: messages stay in Kohda. */
  inquiryUrl: string;
  usedToday: number;
  pages: { url: string; title: string }[];
  pagesAt: string | null;
  pagesError: string;
  /** Learned from the code: it isn't online yet, or its pages are drawn only in the browser. */
  fromCode: boolean;
  /** What the website calls itself. */
  name: string;
  /** Opens the chat on Kohda's own pages before it is on the website. */
  tryPass: string;
  scriptTag: string;
  install: { taskId: string; number: number; status: string; prUrl: string | null } | null;
  /** Kohda added the chat button, but the branch the project is on now doesn't have it. */
  missing?: boolean;
  messages: VisitorMessage[];
};

export type VisitorSave = Pick<
  VisitorSite,
  "enabled" | "origins" | "notes" | "contactUrl" | "perVisitor" | "perDay"
> & { dismiss?: string[] };

type InProject = { workspaceId: string; projectId: string };
const url = ({ workspaceId, projectId }: InProject) =>
  `/workspaces/${encodeURIComponent(workspaceId)}/projects/${encodeURIComponent(projectId)}/visitors`;
const tag = (a: InProject) => [{ type: "Visitors" as const, id: a.projectId }];

/** Kohda on the project's public website, for people who aren't signed in. */
export const visitorsApi = baseApi.injectEndpoints({
  endpoints: (build) => ({
    visitors: build.query<VisitorSite, InProject>({
      query: (a) => url(a),
      providesTags: (_r, _e, a) => tag(a),
    }),
    saveVisitors: build.mutation<VisitorSite, InProject & { body: VisitorSave }>({
      query: ({ body, ...a }) => ({ url: url(a), method: "PUT", body }),
      invalidatesTags: (_r, _e, a) => tag(a),
    }),
    readWebsite: build.mutation<VisitorSite, InProject>({
      query: (a) => ({ url: `${url(a)}/read`, method: "POST" }),
      invalidatesTags: (_r, _e, a) => tag(a),
    }),
    installVisitors: build.mutation<VisitorSite, InProject>({
      query: (a) => ({ url: `${url(a)}/install`, method: "POST" }),
      invalidatesTags: (_r, _e, a) => [...tag(a), { type: "CodingTasks", id: a.projectId }],
    }),
    retryVisitorMessage: build.mutation<VisitorSite, InProject & { id: string }>({
      query: ({ id, ...a }) => ({
        url: `${url(a)}/messages/${encodeURIComponent(id)}/retry`,
        method: "POST",
      }),
      invalidatesTags: (_r, _e, a) => tag(a),
    }),
    deleteVisitorMessage: build.mutation<VisitorSite, InProject & { id: string }>({
      query: ({ id, ...a }) => ({ url: `${url(a)}/messages/${encodeURIComponent(id)}`, method: "DELETE" }),
      invalidatesTags: (_r, _e, a) => tag(a),
    }),
  }),
});

export const {
  useVisitorsQuery,
  useSaveVisitorsMutation,
  useReadWebsiteMutation,
  useInstallVisitorsMutation,
  useRetryVisitorMessageMutation,
  useDeleteVisitorMessageMutation,
} = visitorsApi;
