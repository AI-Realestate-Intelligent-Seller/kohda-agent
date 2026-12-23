/** Where Kohda's API is. Development: /api (proxied by Vite). Production: VITE_KOHDA_API_URL. */
export const config = {
  apiUrl: (import.meta.env.VITE_KOHDA_API_URL ?? "/api").replace(/\/$/, ""),
} as const;
