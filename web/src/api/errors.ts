/** Kohda answers errors as {"error": {code, message, details}}. ApiError carries them through the app. */
export class ApiError extends Error {
  readonly status: number;
  readonly code: string;

  constructor(message: string, status: number, code = "error") {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }
}

type ErrorBody = { error?: { code?: string; message?: string } } | null;

export function apiErrorFrom(status: number, body: unknown): ApiError {
  const e = (body as ErrorBody)?.error;
  return new ApiError(e?.message ?? "Something went wrong. Please try again.", status, e?.code ?? "error");
}

/** A readable sentence for any error RTK Query or a stream gives back. */
export function errorMessage(error: unknown): string {
  if (error instanceof Error) return error.message;
  if (error && typeof error === "object" && "data" in error) {
    const data = (error as { data: ErrorBody }).data;
    if (data?.error?.message) return data.error.message;
  }
  if (
    error &&
    typeof error === "object" &&
    "status" in error &&
    (error as { status: unknown }).status === "FETCH_ERROR"
  ) {
    return "Can't reach Kohda. Check your connection and try again.";
  }
  return "Something went wrong. Please try again.";
}
