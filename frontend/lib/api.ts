const API_URL = process.env.EXPO_PUBLIC_API_URL ?? '';

const READ_TIMEOUT_MS = 20_000;
const WRITE_TIMEOUT_MS = 30_000;
/** Files can take a while on a weak signal. */
const UPLOAD_TIMEOUT_MS = 120_000;

const UNREACHABLE = "Can't reach Cairn. Check your connection.";
const TIMED_OUT = 'Cairn is taking too long to answer. Check your connection and try again.';

export class ApiError extends Error {
  /** `status` is 0 when the server couldn't be reached or didn't answer in time. */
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
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';
  /** Query parameters; null and undefined are left out, arrays repeat the key. */
  query?: Record<string, string | number | boolean | number[] | null | undefined>;
  /** Sent as JSON, except FormData, which is sent as a file upload. */
  body?: unknown;
  token?: string | null;
  /** How long to wait for the whole answer. Uploads get longer by default. */
  timeoutMs?: number;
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

  // Nothing is retried here: a write that timed out may still have reached the server.
  const controller = new AbortController();
  const timeoutMs = options.timeoutMs ?? (isForm ? UPLOAD_TIMEOUT_MS : method === 'GET' ? READ_TIMEOUT_MS : WRITE_TIMEOUT_MS);
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  let response: Response;
  let data: any;
  try {
    response = await fetch(`${API_URL}/api/v1${path}${params ? `?${params}` : ''}`, {
      method,
      headers,
      body: isForm ? body : body === undefined ? undefined : JSON.stringify(body),
      signal: controller.signal,
    });
    data = await response.json().catch(() => null);
  } catch {
    throw new ApiError(controller.signal.aborted ? TIMED_OUT : UNREACHABLE, 0);
  } finally {
    clearTimeout(timer);
  }
  // The answer can also be cut off after its status line has arrived
  if (controller.signal.aborted) throw new ApiError(TIMED_OUT, 0);

  if (!response.ok) {
    const detail = typeof data?.detail === 'string' ? data.detail : `Request failed (${response.status})`;
    throw new ApiError(detail, response.status);
  }
  return data as T;
}
