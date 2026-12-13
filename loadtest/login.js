// k6 load test for the login path (k6 is free: https://k6.io/docs/get-started/installation/).
//
//   k6 run -e BASE=http://localhost:8000 loadtest/login.js
//   k6 run -e BASE=https://finsight-core.onrender.com -e VUS=50 loadtest/login.js
//
// Logs in as seeded users (scripts/seed_users.py, password "seed-user-password"), then refreshes and calls /me,
// like a real session. Each login is a separate seeded email, so the per-email lockout doesn't trip; the per-IP
// limit (20 logins/min) WILL trip from one machine: that 429 rate is part of what this measures. Run against a
// Neon branch, never production data. Set LOGIN_IP_LIMIT higher on a test deploy to measure raw throughput.
import http from "k6/http";
import { check } from "k6";
import { Counter, Trend } from "k6/metrics";

const BASE = __ENV.BASE || "http://localhost:8000";
const USERS = Number(__ENV.USERS || 500000);
const H = { "Content-Type": "application/json", "X-Requested-With": "fetch" };

const limited = new Counter("rate_limited");
const loginMs = new Trend("login_ms", true);

export const options = {
  scenarios: {
    ramp: {
      executor: "ramping-vus",
      stages: [
        { duration: "30s", target: Number(__ENV.VUS || 20) },
        { duration: "1m", target: Number(__ENV.VUS || 20) },
        { duration: "15s", target: 0 },
      ],
    },
  },
  thresholds: {
    "http_req_failed{expected_response:true}": ["rate<0.01"],
    "login_ms": ["p(95)<1500"],
  },
};

export default function () {
  const email = `user${Math.floor(Math.random() * USERS)}@seed.finsight.test`;
  const r = http.post(`${BASE}/api/v1/auth/login`, JSON.stringify({ email, password: "seed-user-password" }), {
    headers: H,
    responseCallback: http.expectedStatuses(200, 429),
  });
  if (r.status === 429) return limited.add(1);
  loginMs.add(r.timings.duration);
  check(r, { "login 200": (x) => x.status === 200 });
  const token = r.json("access_token");

  const me = http.get(`${BASE}/api/v1/auth/me`, { headers: { ...H, Authorization: `Bearer ${token}` } });
  check(me, { "me 200": (x) => x.status === 200 });
  const ref = http.post(`${BASE}/api/v1/auth/refresh`, null, { headers: H }); // k6 keeps the rt cookie per VU
  check(ref, { "refresh 200": (x) => x.status === 200 || x.status === 429 });
}
