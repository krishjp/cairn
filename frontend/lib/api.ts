const API_URL = process.env.EXPO_PUBLIC_API_URL ?? '';

export class ApiError extends Error {
  constructor(message: string, public status: number) {
    super(message);
    this.name = 'ApiError';
  }

  /** The session itself is invalid, as opposed to this one action being forbidden. */
  get isSessionExpired() {
    return this.status === 401 || (this.status === 403 && this.message === 'Could not validate credentials');
  }
}

export interface ApiOptions {
  method?: 'GET' | 'POST' | 'PATCH' | 'DELETE';
  /** Query parameters; null and undefined are left out, arrays repeat the key. */
  query?: Record<string, string | number | number[] | null | undefined>;
  /** Sent as JSON, except FormData, which is sent as a file upload. */
  body?: unknown;
  token?: string | null;
}

/** Calls `/api/v1{path}` and returns the parsed JSON, throwing ApiError on any non-2xx response. */
export async function apiRequest<T = any>(path: string, options: ApiOptions = {}): Promise<T> {
  const { method = 'GET', query = {}, body, token } = options;

  const params = Object.entries(query)
    .flatMap(([key, value]) =>
      (Array.isArray(value) ? value : [value])
        .filter((v) => v !== null && v !== undefined)
        .map((v) => `${encodeURIComponent(key)}=${encodeURIComponent(String(v))}`)
    )
    .join('&');

  const headers: Record<string, string> = { 'ngrok-skip-browser-warning': 'true' };
  if (token) headers.Authorization = `Bearer ${token}`;
  const isForm = body instanceof FormData;
  // fetch sets the type for forms itself, since it includes a generated boundary
  if (body !== undefined && !isForm) headers['Content-Type'] = 'application/json';

  const response = await fetch(`${API_URL}/api/v1${path}${params ? `?${params}` : ''}`, {
    method,
    headers,
    body: isForm ? body : body === undefined ? undefined : JSON.stringify(body),
  });

  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = typeof data?.detail === 'string' ? data.detail : `Request failed (${response.status})`;
    throw new ApiError(detail, response.status);
  }
  return data as T;
}
