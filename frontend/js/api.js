// The only module that talks to the server. Same origin, the six endpoints of API_CONTRACT.md.
const TIMEOUT_MS = 20000;

export class ApiError extends Error {
  constructor(code, message, status = 0) {
    super(message);
    this.name = 'ApiError';
    this.code = code;
    this.status = status;
  }
}

async function call(method, path, body) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);
  const options = { method, cache: 'no-store', signal: controller.signal };
  if (body !== undefined) {
    options.headers = { 'Content-Type': 'application/json' };
    options.body = JSON.stringify(body);
  }
  let response;
  let payload = null;
  try {
    response = await fetch(path, options);
    payload = await response.json().catch(() => null);
  } catch (error) {
    if (error.name === 'AbortError') throw new ApiError('timeout', 'The server took too long to answer.');
    throw new ApiError('disconnected', 'Cannot reach the REDLINE server.');
  } finally {
    clearTimeout(timer);
  }
  if (response.ok && payload && payload.ok === true) return payload;
  const detail = payload && payload.error;
  if (detail) throw new ApiError(detail.code, detail.message, response.status);
  throw new ApiError('bad_response', `Unexpected response (HTTP ${response.status}).`, response.status);
}

const id = (value) => encodeURIComponent(value);

export const api = Object.freeze({
  health: () => call('GET', '/api/health'),
  metrics: () => call('GET', '/api/metrics'),
  start: () => call('POST', '/api/start', {}),
  turn: (sessionId, message) => call('POST', '/api/turn', { session_id: sessionId, message }),
  trace: (sessionId) => call('GET', `/api/trace/${id(sessionId)}`),
  replay: (sessionId) => call('GET', `/api/replay/${id(sessionId)}`),
});
