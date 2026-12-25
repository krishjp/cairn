import { answered, getIsOffline, gotNoAnswer } from './connection';

const API_URL = process.env.EXPO_PUBLIC_API_URL ?? '';

const READ_TIMEOUT_MS = 20_000;
const WRITE_TIMEOUT_MS = 30_000;
/** Files can take a while on a weak signal. */
const UPLOAD_TIMEOUT_MS = 120_000;

/** A server that can be reached says so well within this. */
const CHECK_TIMEOUT_MS = 2000;
/** Pages that load together share one failed check. */
const FAILED_CHECK_LASTS_MS = 2000;

/** What stands in front of a server that is down answers with these. */
const GATEWAY_STATUSES = [502, 503, 504];

const UNREACHABLE = "Can't reach Cairn. Check your connection.";
const TIMED_OUT = 'Cairn is taking too long to answer. Check your connection and try again.';

export class ApiError extends Error {
  status: number;

  /** `status` is 0 when the server couldn't be reached or didn't answer in time. */
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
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

let check: Promise<boolean> | null = null;
let checkFailedAt = 0;

/** Asks Cairn for a sign of life, so nobody waits long for a page that can't come. */
export function canReachCairn(): Promise<boolean> {
  if (check) return check;
  if (getIsOffline() && Date.now() - checkFailedAt < FAILED_CHECK_LASTS_MS) return Promise.resolve(false);
  const failed = (startedAt: number) => {
    checkFailedAt = Date.now();
    gotNoAnswer(startedAt);
    return false;
  };
  const run = async () => {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), CHECK_TIMEOUT_MS);
    const startedAt = Date.now();
    try {
      const response = await fetch(`${API_URL}/health`, { headers: { 'ngrok-skip-browser-warning': 'true' }, cache: 'no-store', signal: controller.signal });
      // What stands in front of a server that is down answers with an error
      if (!response.ok) return failed(startedAt);
      answered();
      return true;
    } catch {
      return failed(startedAt);
    } finally {
      clearTimeout(timer);
      check = null;
    }
  };
  check = run();
  return check;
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

  // Only for reads: a slow signal may still get a hike sent
  const isRead = method === 'GET';
  if (isRead && getIsOffline() && !(await canReachCairn())) throw new ApiError(UNREACHABLE, 0);

  // Nothing is retried here: a write that timed out may still have reached the server.
  const controller = new AbortController();
  const timeoutMs = options.timeoutMs ?? (isForm ? UPLOAD_TIMEOUT_MS : method === 'GET' ? READ_TIMEOUT_MS : WRITE_TIMEOUT_MS);
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  // No answer yet: is it a slow page, or is the connection gone?
  let isGone = false;
  const doubt = setTimeout(async () => {
    if (!isRead || (await canReachCairn())) return;
    isGone = true;
    controller.abort();
  }, CHECK_TIMEOUT_MS);
  const startedAt = Date.now();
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
    gotNoAnswer(startedAt);
    throw new ApiError(controller.signal.aborted && !isGone ? TIMED_OUT : UNREACHABLE, 0);
  } finally {
    clearTimeout(timer);
    clearTimeout(doubt);
  }
  // The answer can also be cut off after its status line has arrived
  if (controller.signal.aborted) {
    gotNoAnswer(startedAt);
    throw new ApiError(isGone ? UNREACHABLE : TIMED_OUT, 0);
  }
  // Cairn uses these too, so only its health check can say whether it is there
  if (GATEWAY_STATUSES.includes(response.status)) canReachCairn();
  else answered();

  if (!response.ok) {
    const detail = typeof data?.detail === 'string' ? data.detail : `Request failed (${response.status})`;
    throw new ApiError(detail, response.status);
  }
  return data as T;
}
