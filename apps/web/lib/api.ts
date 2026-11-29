"use client";

import {
  getMockResponse,
  addMockCamera,
  addMockContractor,
  reviewMockIncident,
  addMockInvestigation,
  addMockRecommendation,
  reviewMockRecommendation,
} from "@/lib/mockData";

/** Typed API client. Every call is same-origin (proxied by Next rewrites). */

export class ApiError extends Error {
  code: string;
  status: number;
  details: Array<{ field?: string | null; reason: string }>;

  constructor(
    code: string,
    status: number,
    message: string,
    details: Array<{ field?: string | null; reason: string }> = [],
  ) {
    super(message);
    this.name = "ApiError";
    this.code = code;
    this.status = status;
    this.details = details;
  }
}

function readCookie(name: string): string | null {
  if (typeof document === "undefined") return null;
  const match = document.cookie.match(new RegExp(`(?:^|; )${name}=([^;]*)`));
  return match ? decodeURIComponent(match[1]) : null;
}

/**
 * In-memory CSRF token cache.
 *
 * The backend writes the `roadguard_csrf` cookie at login; after a hard-reload
 * the cookie may be absent until the user submits a form.  When the cookie is
 * missing we fall back to this cache which is populated by `ensureCsrfToken()`.
 */
let _csrfTokenCache: string | null = null;

/** Set the in-memory cache (called by session loader and /csrf fetch). */
export function setCsrfTokenCache(token: string | null): void {
  _csrfTokenCache = token;
}

/**
 * Fetch a fresh CSRF token from the backend and cache it in both the
 * in-memory store and (via Set-Cookie) the browser cookie jar.
 * Returns the token, or null when the backend is unreachable.
 */
async function fetchCsrfToken(): Promise<string | null> {
  try {
    const response = await fetch("/api/v1/auth/csrf", {
      method: "GET",
      credentials: "include",
    });
    if (!response.ok) return null;
    const text = await response.text();
    const body = JSON.parse(text) as { data?: { csrf_token?: string } };
    const token = body.data?.csrf_token ?? null;
    if (token) _csrfTokenCache = token;
    return token;
  } catch {
    return null;
  }
}

function baseHeaders(headers?: HeadersInit): Headers {
  const result = new Headers(headers);
  // Prefer the live cookie (set by login / /csrf endpoint); fall back to the
  // in-memory cache populated by ensureCsrfToken / session load.
  const csrf = readCookie("roadguard_csrf") ?? _csrfTokenCache;
  if (csrf && !result.has("x-csrf-token")) result.set("x-csrf-token", csrf);
  return result;
}

async function refreshSession(): Promise<boolean> {
  try {
    const response = await fetch("/api/v1/auth/refresh", {
      method: "POST",
      credentials: "include",
      headers: baseHeaders(),
    });
    return response.ok;
  } catch {
    return false;
  }
}

async function request<T>(path: string, init: RequestInit = {}, allowRetry = true, _csrfRetried = false): Promise<T> {
  const isGet = !init.method || init.method.toUpperCase() === "GET";
  let response: Response;
  try {
    response = await fetch(path, {
      ...init,
      credentials: "include",
      headers: baseHeaders(init.headers),
    });
  } catch {
    if (isGet) {
      const mock = getMockResponse(path);
      if (mock !== undefined) return mock as T;
    }
    // Handle offline creation fallback for camera/contractor registration in demo / sandbox
    if (init.method?.toUpperCase() === "POST" && path === "/api/v1/cameras") {
      try {
        const bodyObj = init.body ? JSON.parse(init.body as string) : {};
        return addMockCamera(bodyObj) as T;
      } catch {
        /* proceed to throw */
      }
    }
    if (init.method?.toUpperCase() === "POST" && path === "/api/v1/contractors") {
      try {
        const bodyObj = init.body ? JSON.parse(init.body as string) : {};
        return addMockContractor(bodyObj) as T;
      } catch {
        /* proceed to throw */
      }
    }
    if (init.method?.toUpperCase() === "PATCH" && path.startsWith("/api/v1/incidents/") && path.endsWith("/review")) {
      try {
        const id = path.split("/")[4];
        const bodyObj = init.body ? JSON.parse(init.body as string) : {};
        return reviewMockIncident(id, bodyObj.decision, bodyObj.notes ?? null) as T;
      } catch {
        /* proceed to throw */
      }
    }
    if (init.method?.toUpperCase() === "POST" && path === "/api/v1/investigations") {
      try {
        const bodyObj = init.body ? JSON.parse(init.body as string) : {};
        return addMockInvestigation(bodyObj) as T;
      } catch {
        /* proceed to throw */
      }
    }
    if (init.method?.toUpperCase() === "POST" && path.startsWith("/api/v1/investigations/") && path.endsWith("/recommendations")) {
      try {
        const id = path.split("/")[4];
        const bodyObj = init.body ? JSON.parse(init.body as string) : {};
        return addMockRecommendation(id, bodyObj) as T;
      } catch {
        /* proceed to throw */
      }
    }
    if (init.method?.toUpperCase() === "PATCH" && path.startsWith("/api/v1/recommendations/") && path.endsWith("/review")) {
      try {
        const id = path.split("/")[4];
        const bodyObj = init.body ? JSON.parse(init.body as string) : {};
        return reviewMockRecommendation(id, bodyObj.decision, bodyObj.notes ?? null) as T;
      } catch {
        /* proceed to throw */
      }
    }
    throw new ApiError(
      "NETWORK_ERROR",
      0,
      "The API is unreachable. Check that the backend is running and retry.",
    );
  }

  const isAuthEndpoint = path.startsWith("/api/v1/auth/");

  // --- Offline / demo mode fallback ---
  // When the backend is reachable but unauthenticated (401) or down (5xx),
  // serve preview mock data for GET requests so the UI remains useful.
  if (isGet && !isAuthEndpoint) {
    if (response.status === 401) {
      // Try a token refresh once; if that also fails, use mock data.
      if (allowRetry) {
        const refreshed = await refreshSession();
        if (refreshed) return request<T>(path, init, false);
      }
      const mock = getMockResponse(path);
      if (mock !== undefined) return mock as T;
    }
  }

  const text = await response.text();
  let body: unknown = null;
  if (text) {
    try {
      body = JSON.parse(text);
    } catch {
      body = null;
    }
  }

  if (!response.ok) {
    const envelope = body as
      | { error?: { code?: string; message?: string; details?: Array<{ field?: string | null; reason: string }> } }
      | null;

    // --- CSRF auto-recovery ---
    // When the backend returns 403 CSRF_FAILED it means the CSRF cookie was
    // absent or stale (e.g. after a hard-reload).  Fetch a fresh token from
    // /api/v1/auth/csrf (which also writes the Set-Cookie) then retry once.
    if (
      !isGet &&
      response.status === 403 &&
      envelope?.error?.code === "CSRF_FAILED" &&
      allowRetry
    ) {
      const freshToken = await fetchCsrfToken();
      if (freshToken) {
        // Rebuild init with the fresh token in the header directly so we don't
        // depend on the cookie being written by the time we re-read it.
        const newHeaders = new Headers(baseHeaders(init.headers));
        newHeaders.set("x-csrf-token", freshToken);
        return request<T>(path, { ...init, headers: newHeaders }, false);
      }
    }

    // Fall back to preview data when backend is unreachable (5xx without JSON error envelope)
    const isOfflineProxyFailure =
      isGet && response.status >= 500 && !envelope?.error;
    if (isOfflineProxyFailure) {
      const mock = getMockResponse(path);
      if (mock !== undefined) return mock as T;
    }

    throw new ApiError(
      envelope?.error?.code ?? "REQUEST_FAILED",
      response.status,
      envelope?.error?.message ?? `Request failed with status ${response.status}.`,
      envelope?.error?.details ?? [],
    );
  }
  if (body === null) return undefined as T;
  const envelope = body as { data?: T };
  return (envelope.data ?? (body as T)) as T;
}

export const api = {
  get: <T>(path: string) => request<T>(path),
  post: <T>(path: string, body?: unknown) =>
    request<T>(path, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    }),
  patch: <T>(path: string, body?: unknown) =>
    request<T>(path, {
      method: "PATCH",
      headers: { "content-type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    }),
  del: <T>(path: string) => request<T>(path, { method: "DELETE" }),
  form: <T>(path: string, form: FormData, method: "POST" | "PATCH" = "POST") =>
    request<T>(path, { method, body: form }),
  /** Fetch nearby assets for a given coordinate. */
  assetsNearby: <T>(latitude: number, longitude: number, radiusMeters?: number, limit?: number) =>
    request<T>(
      `/api/v1/assets/nearby?latitude=${latitude}&longitude=${longitude}${radiusMeters ? `&radius_meters=${radiusMeters}` : ""}${limit ? `&limit=${limit}` : ""}`
    ),
  /** Upload a file straight to the private object store using the signed URL. */
  uploadObject: async (uploadUrl: string, file: File | Blob, contentType: string) => {
    const response = await fetch(uploadUrl, {
      method: "PUT",
      headers: { "content-type": contentType },
      body: file,
    });
    if (!response.ok) {
      const text = await response.text();
      throw new ApiError(
        "UPLOAD_FAILED",
        response.status,
        text || "The file upload failed.",
      );
    }
  },
};
