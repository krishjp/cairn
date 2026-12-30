import { answered, getIsOffline, gotNoAnswer } from './connection';

const API_URL = process.env.EXPO_PUBLIC_API_URL ?? '';

const WRITE_TIMEOUT_MS = 30_000;
/** Files can take a while on a weak signal. */
const UPLOAD_TIMEOUT_MS = 120_000;

/** How long things are waited for. Tests shorten these rather than wait for real. */
export const timing = {
  readMs: 20_000,
  /** A server that can be reached usually says so well within this. After it, the app says it is offline. */
  checkMs: 2000,
  /** With still no answer after this, the connection is taken to be gone and pages stop waiting. */
  giveUpMs: 8000,
  /** Pages that load together share one failed check. */
  failedCheckLastsMs: 2000,
};

/** What stands in front of a server that is down answers with these. */
const GATEWAY_STATUSES = [502, 503, 504, 520, 521, 522, 523, 524, 530];

const UNREACHABLE = "Can't reach Ometto. Check your connection.";
const TIMED_OUT = 'Ometto is taking too long to answer. Check your connection and try again.';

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
  /** Only the server's own answer will do, never one kept on the phone. See keptAnswers.ts. */
  fresh?: boolean;
  /** For an answer that isn't JSON, such as a GPX file. */
  asText?: boolean;
}

interface Check {
  /** What is known after `checkMs` at the latest. */
  soon: Promise<'up' | 'slow' | 'gone'>;
  /** A late answer still counts. `gone` is a refusal, or silence for `giveUpMs`. */
  inTheEnd: Promise<'up' | 'gone'>;
}

let check: Check | null = null;
let checkFailedAt = 0;

/** Asks Ometto for a sign of life, so nobody waits long for a page that can't come. */
function checkCairn(): Check {
  if (check) return check;
  if (getIsOffline() && Date.now() - checkFailedAt < timing.failedCheckLastsMs) {
    return { soon: Promise.resolve('gone'), inTheEnd: Promise.resolve('gone') };
  }
  const startedAt = Date.now();
  const controller = new AbortController();
  const giveUp = setTimeout(() => controller.abort(), timing.giveUpMs);
  let slow: ReturnType<typeof setTimeout>;
  const isSlow = new Promise<'slow'>((resolve) => {
    slow = setTimeout(() => {
      gotNoAnswer(startedAt);
      resolve('slow');
    }, timing.checkMs);
  });
  const inTheEnd = fetch(`${API_URL}/health`, { headers: { 'ngrok-skip-browser-warning': 'true' }, cache: 'no-store', signal: controller.signal })
    // What stands in front of a server that is down answers with an error
    .then((response) => response.ok, () => false)
    .then((isThere) => {
      clearTimeout(slow);
      clearTimeout(giveUp);
      check = null;
      if (isThere) {
        answered();
        return 'up' as const;
      }
      checkFailedAt = Date.now();
      gotNoAnswer(startedAt);
      return 'gone' as const;
    });
  check = { soon: Promise.race([inTheEnd, isSlow]), inTheEnd };
  return check;
}

/** The whole address of `/api/v1{path}`, for what fetches by itself, as a map does. In browsers only. */
export const apiAddress = (path: string) => `${API_URL || window.location.origin}/api/v1${path}`;

/** Whether Ometto says it is there within `checkMs`. */
export const canReachCairn = (): Promise<boolean> => checkCairn().soon.then((answer) => answer === 'up');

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
  // A check that is only slow lets the read go ahead: on a weak signal everything is
  if (isRead && getIsOffline() && (await checkCairn().soon) === 'gone') throw new ApiError(UNREACHABLE, 0);

  // Nothing is retried here: a write that timed out may still have reached the server.
  const controller = new AbortController();
  const timeoutMs = options.timeoutMs ?? (isForm ? UPLOAD_TIMEOUT_MS : isRead ? timing.readMs : WRITE_TIMEOUT_MS);
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  // No answer yet: is it a slow page, or is the connection gone? Only a check that fails ends it early.
  let isGone = false;
  const doubt = setTimeout(async () => {
    // Still offline: nothing else has been answered meanwhile either
    if (!isRead || (await checkCairn().inTheEnd) === 'up' || !getIsOffline()) return;
    isGone = true;
    controller.abort();
  }, timing.checkMs);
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
    data = await (options.asText && response.ok ? response.text() : response.json().catch(() => null));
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
  // Ometto uses these too, so only its health check can say whether it is there
  if (GATEWAY_STATUSES.includes(response.status)) canReachCairn();
  else answered();

  if (!response.ok) {
    const detail = typeof data?.detail === 'string' ? data.detail : `Request failed (${response.status})`;
    throw new ApiError(detail, response.status);
  }
  return data as T;
}
