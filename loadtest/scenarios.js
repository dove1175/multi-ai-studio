import http from 'k6/http';
import { check, sleep } from 'k6';
import exec from 'k6/execution';
import { Rate } from 'k6/metrics';

const vus = Number(__ENV.VUS || 10);
const duration = __ENV.DURATION || '30s';
const serverErrors = new Rate('server_errors');
const invalidResponses = new Rate('invalid_responses');
const headers = { 'Content-Type': 'application/json', Host: 'localhost' };
const base = 'http://frontend:8080/api';
const abort = (threshold, delay = '5s') => ({ threshold, abortOnFail: true, delayAbortEval: delay });
export const options = {
  // Never export UUID-bearing URLs as Prometheus labels.
  systemTags: ['status', 'method', 'name', 'scenario', 'expected_response', 'error_code'],
  scenarios: { workload: { executor: 'constant-vus', vus, duration, gracefulStop: '5s' } },
  summaryTrendStats: ['avg', 'min', 'med', 'max', 'p(95)', 'p(99)'],
  thresholds: {
    http_req_failed: [abort('rate<0.05')],
    server_errors: [abort('rate<0.01')],
    invalid_responses: [abort('rate==0')],
    http_req_duration: [abort('p(99)<5000', '10s')],
    'http_req_duration{operation:create}': ['p(99)<5000'],
    'http_req_duration{operation:history}': ['p(99)<5000'],
    'http_req_duration{operation:collaboration}': ['p(99)<5000'],
    'http_req_duration{operation:list}': ['p(99)<5000'],
  },
};

function request(method, path, body, operation, status) {
  const response = http.request(method, base + path, body ? JSON.stringify(body) : null,
    { headers, timeout: '5s', redirects: 0, tags: { name: operation, operation } });
  serverErrors.add(response.status >= 500);
  const valid = check(response, { [`${operation}: HTTP ${status}`]: r => r.status === status });
  if (!valid) return null;
  try { return response.json(); } catch (_) { invalidResponses.add(true); return null; }
}

export function setup() {
  const health = http.get(base + '/health', { headers, timeout: '5s', tags: { name: 'health' } });
  if (health.status !== 200 || health.json('storage') !== 'postgres') exec.test.abort('Test DB not ready');
}

export default function () {
  // Each iteration has a fresh room, fixed history size and identical payload.
  // No shared-room write conflicts and no ever-growing per-VU message history.
  const room = request('POST', '/conversations', {}, 'create', 201);
  if (!room || !room.conversation_id) { invalidResponses.add(true); return; }
  const path = '/conversations/' + room.conversation_id;
  const turn = request('POST', path + '/messages', {
    prompt: '부하 테스트: 실행 계획을 제안하고 검토하세요.',
    provider: 'mock', planner_provider: 'mock', reviewer_provider: 'mock', mode: 'collaboration',
  }, 'collaboration', 200);
  const validTurn = !!turn && Array.isArray(turn.messages) && turn.messages.length === 2 &&
    turn.messages.filter(m => m.provider_id === 'mock').length === 2;
  invalidResponses.add(!check(validTurn, { 'two Mock agents completed': v => v }));
  const history = request('GET', path, null, 'history', 200);
  invalidResponses.add(!check(history, { 'history persisted': h => !!h && h.messages.length === 3 }));
  const list = request('GET', '/conversations?limit=20&offset=0', null, 'list', 200);
  invalidResponses.add(!check(list, { 'list readable': p => !!p && Array.isArray(p.items) }));
  sleep(0.2); // Fixed think time; this is a closed-model concurrency test, not max-RPS.
}

export function handleSummary(data) {
  return { [__ENV.SUMMARY_PATH || '/results/summary.json']: JSON.stringify(data, null, 2) };
}
