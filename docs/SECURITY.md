# Security Policy

## Supported versions

Security fixes are made on the `main` branch. Deployments should track the latest commit on
`main`.

## Reporting a vulnerability

Please **do not open a public issue** for security problems. Report them privately through
GitHub's [private vulnerability reporting](https://github.com/vishwa-10147/ExamSentiinel/security/advisories/new)
(*Security → Report a vulnerability*) or by contacting the maintainer directly. Include the
affected component, steps to reproduce and the impact you observed. Please allow time for a fix
before any public disclosure.

## Security model

This section lists the controls that are **implemented and verified by an automated test**,
together with the test that verifies each one, and the known gaps. If a control is not listed
here, do not assume it exists.

### Contents

- [Code execution sandbox](#code-execution-sandbox)
- [Sessions and authentication](#sessions-and-authentication)
- [API controls](#api-controls)
- [Access to exams, questions and sessions](#access-to-exams-questions-and-sessions)
- [Desktop app](#desktop-app)
- [Web app](#web-app)
- [Secrets](#secrets)
- [Known gaps](#known-gaps)

### Code execution sandbox

User code runs only inside the self-hosted Piston engine, which isolates every run with its
own sandbox (Piston uses `isolate`: Linux namespaces and cgroups). The API process sends
code over HTTP and never executes it.

Verified on the real engine by `backend/tests/test_sandbox_engine.py` (skipped when Piston is
not running; last run 2026-10-14, all passing):

| Control | Observed behaviour | Test |
|---|---|---|
| No network | `connect()` to 1.1.1.1 / 8.8.8.8 → "Network is unreachable"; DNS lookups fail | `test_no_network_access` |
| Time limit | `while True: pass` → `timeout` | `test_infinite_loop_is_killed_by_the_time_limit` |
| Memory limit | 1 GB allocation with a 128 MB limit → killed (`memory_limit`) | `test_memory_hog_is_killed` |
| Process limit | a fork loop stops at about 62 processes (`BlockingIOError`) | `test_fork_bomb_hits_the_process_limit` |
| Output limit | unbounded printing → `output_limit` | `test_output_flood_is_cut_off` |
| File-size limit | writing 2 GB → `EFBIG` ("File too large") | `test_large_files_are_refused` |
| Non-root | runs as an unprivileged UID (60 000+ range), not 0 | `test_runs_as_unprivileged_user_without_docker_socket_or_secrets` |
| No Docker socket | `/var/run/docker.sock` is absent inside the sandbox | Same test |
| No secrets | the environment holds only `HOME`, `PATH`, `PWD`, `LC_CTYPE`, `PISTON_LANGUAGE` and similar — no application secrets | Same test |
| Filesystem isolation | cannot write `/etc`, `/piston/packages`; cannot read `/etc/shadow` or the Piston API source | `test_filesystem_is_isolated_and_not_persistent` |
| No persistence | a file written in one run does not exist in the next | Same test |

Engine-side limits are configured in `docker-compose.piston.yml` (run timeout ≤ 10 s, 256 MB
run memory, 64 processes, 8 MB output); per-request limits are set by
`sandbox_service.execute_async` (playground: 5 s, 256 MB; judge: the problem's limits).

#### Deployment requirements and residual risk

- **The Piston container itself is `privileged`** so it can create per-run sandboxes. Treat it
  as a high-trust component: run it on its own host/instance, bind its port to localhost or a
  private subnet (`127.0.0.1:2000` in compose; backend security group only on AWS), and do
  not put secrets or other services in that container. A kernel or `isolate` escape would
  give access to that container, not to the API.
- **No container mounts the Docker socket.** The old `sandbox-worker` service, which did,
  has been removed from `docker-compose.yml`.
- Piston's network isolation comes from per-run network namespaces. The test above proves
  outbound IP and DNS are unreachable from user code in our deployment; re-run it after
  changing the engine image or host.

### Sessions and authentication

| Control | Where | Verified by |
|---|---|---|
| Browser sessions use **httpOnly cookies** (`es_access`, `es_refresh`): page scripts cannot read the tokens, and in cookie mode the JSON body carries none | `app/core/auth_cookies.py`, `session_response` in `app/api/auth.py` | `test_cookie_login_keeps_tokens_out_of_javascript`, `test_cookie_refresh_rotates_without_exposing_tokens`; checked in a browser (`document.cookie` is empty, `localStorage` holds no token) |
| Cookies are `SameSite=Lax`, `Secure` in production, and the refresh cookie is scoped to `/api/auth` | `set_auth_cookies` | `test_cookie_login_keeps_tokens_out_of_javascript` |
| CSRF: a state-changing request authenticated by cookie must carry `X-Requested-With` (403 otherwise) | `get_current_user` in `app/api/deps.py` | `test_cookie_requests_that_change_state_need_the_csrf_header` |
| WebSockets accept the session cookie only from an allowed page `Origin` (cross-site WebSocket hijacking) | `_authenticate_ws` in `app/api/monitoring.py` | `test_websocket_cookie_auth_requires_an_allowed_origin` |
| Logout revokes refresh tokens and clears the cookies | `logout` in `app/api/auth.py` | `test_cookie_requests_that_change_state_need_the_csrf_header`, `test_bearer_clients_are_unchanged` |
| Failed sign-ins: 5 per minute per (IP, account), then 429 — successful sign-ins are not counted; plus `LOGIN_RATE_LIMIT_PER_IP` sign-ins per minute per IP (default 300, sized for a lab behind one NAT address). Enforced by Redis **with an in-process fallback** | `FailedLoginThrottle`, `RateLimiter(..., local_fallback=True)` | `test_failed_logins_are_throttled_per_account_without_redis`, `test_successful_logins_are_not_throttled` |
| Failed sign-ins per account **from any IP**: 30 per 15 minutes, then 429 — bounds guessing by an attacker who rotates addresses; a password reset lifts it at once | `FailedLoginThrottle` (`account_max_failures`), `clear_account` in `reset_password` | `test_guessing_from_many_ips_hits_the_per_account_limit` |
| The client IP used by every limit cannot be chosen by the client: request headers (`X-Forwarded-For`, `X-Real-IP`, `CF-Connecting-IP`, `True-Client-IP`) are ignored; only proxies listed in `FORWARDED_ALLOW_IPS` may identify the client, and production refuses `*` | `extract_client_ip`, `docker-entrypoint.sh`, `production_problems` | `test_client_supplied_ip_headers_are_ignored`, `test_uvicorn_resolves_the_client_behind_a_trusted_load_balancer`; in the production rehearsal, 7 guesses with a different forged address each were throttled after 5 |
| Production start-up refuses unsafe settings (debug mode, default or short secret key, non-https or local CORS origins, SQLite, insecure cookies, `FORWARDED_ALLOW_IPS="*"`, the public engine) | `production_problems` in `app/core/config.py` | `test_production_config.py` |
| Registration (3/hour per IP) and password-reset limits hold without Redis | `RateLimiter(..., local_fallback=True)` in `app/api/auth.py` | `test_concurrency_duplicate_registration` |
| Bearer tokens remain available for API clients and scripts (no cookies set for them) | `session_response` | `test_bearer_clients_are_unchanged` |

### API controls

| Control | Where | Verified by |
|---|---|---|
| Source size ≤ 50 000 chars; custom stdin ≤ 64 000 (playground) / 20 000 (judge custom input) | Pydantic schemas (`app/api/sandbox.py`, `app/schemas/practice.py`) | `test_playground_runs_programs_with_limits` |
| Rate limits on code execution: run/exam-run/playground 30/min, submit 10/min **per student** (not per IP — a lab shares one address) and one pending submission at a time. Enforced by Redis, **with an in-process fallback when Redis is down** | `RateLimiter(..., local_fallback=True, per_user=True)` in `app/api/deps.py` | `test_code_execution_is_rate_limited_without_redis`, `test_code_execution_limits_are_per_student_not_per_ip`, `test_slow_judging_returns_202_and_the_result_can_be_polled` |
| One code run per student at a time, across every API process (429 otherwise) | `UserSlot` in `app/core/user_slots.py` (Redis owner-token key, in-process fallback) | `test_one_run_per_user_across_processes`; `scripts/multi_process_check.py` against two real processes |
| Hidden tests never sent to students: list/detail return samples only; a failing hidden case reports only its number | `_case_out(reveal_hidden=False)` | `test_admin_creates_problem_and_students_never_see_hidden_tests`, `test_submit_records_submission_and_hides_hidden_failure`, `test_detail_exposes_formats_but_never_checker_or_unearned_editorial` |
| Reference solutions and checkers never returned to students; checkers never returned at all | Response schemas omit them | Same tests |
| Editorials hidden until the student has an accepted submission | `get_problem` | `test_detail_exposes_formats_but_never_checker_or_unearned_editorial` |
| Checkers (Python run in the API process) only from the repository bank; admin API ignores/refuses them | `ProblemUpsert`, `_apply_upsert` | `test_admin_api_cannot_set_or_enable_a_checker` |
| Engine errors are not leaked to students (generic message, logged server-side) | `app/api/sandbox.py` | `test_playground_hides_engine_internals_on_outage` |
| Unpublished problems hidden from students | `_get_problem(published_only=…)` | `test_unpublished_problems_are_hidden_from_students` |
| Admin-only authoring (403 for other roles) | `require_roles` | `test_admin_creates_problem_and_students_never_see_hidden_tests` |
| Submissions and history are private to their owner | queries filter by `user_id` | `test_submit_records_submission_and_hides_hidden_failure`, `test_submission_history_and_topic_progress` |

Other platform controls (JWT auth, RBAC, password reset OTPs, SSO with PKCE/nonce/JWKS,
DOMPurify for exam HTML, audit logging) are covered by `test_auth.py`, `test_rbac.py`,
`test_password_reset.py`, `test_sso.py`, `test_security.py` and `test_adversarial*.py`.

### Secrets

- Secrets live in environment variables (`backend/.env` locally — git-ignored; a secret
  manager in production). `.env.example` and `.env.production.example` contain placeholders only.
- Only `NEXT_PUBLIC_*` variables reach the browser; none of them is a secret.
- The sandbox environment contains no application variables (verified above).
- Webcam evidence stored on the server's disk (`EVIDENCE_DIR`, campus servers) is served only
  through links signed with `SECRET_KEY` (HMAC) that expire after `EVIDENCE_URL_TTL_SECONDS`;
  forged, expired and path-traversal links get 404 (`test_evidence_storage.py`).
- Credentials in URLs never reach the logs: uvicorn's request and WebSocket lines have
  `token`, `access_token`, `refresh_token`, `ticket` and `code` query values replaced with
  `[REDACTED]` (`RedactSecretsFilter` in `app/core/logging.py`; `test_log_redaction.py`, and
  checked in real server logs). Browsers never put a token in a URL; scripts may.

### Web app

| Control | Where | Verified by |
|---|---|---|
| Content-Security-Policy: scripts, styles, fonts, workers and connections only from the app and its API; no framing; `object-src 'none'` | `frontend/next.config.js` | `tests/production.spec.ts` on the production build (no violations on the problem, contest, progress, playground and exam pages); a probe confirmed third-party scripts and connections are blocked |
| The code editor (Monaco) and the face-detection model are served by the app, not CDNs, so exams do not depend on third-party hosts | `components/CodeEditor.tsx`, `scripts/copy-monaco.mjs`, `public/models/blazeface` | `tests/production.spec.ts` (no request leaves the app or API; the exam page loads the model and starts the camera) |
| `Strict-Transport-Security`, `X-Frame-Options: DENY`, `nosniff`, `Referrer-Policy`, a `Permissions-Policy` limiting camera and microphone to the site; no `X-Powered-By` | `frontend/next.config.js` | Checked on the production build |

### Access to exams, questions and sessions

Added after the November 2026 review, which found that some checks covered only part of the
API. Every row is verified by `backend/tests/test_access_hardening.py`.

| Control | Where | Verified by |
|---|---|---|
| The question bank (list, detail, "try code against a question") is staff-only; before, any student could read every question - including future exams' - and `POST /api/questions/{id}/submit` returned the expected output of every test case | `require_roles` in `app/api/questions.py` | `test_candidates_cannot_read_the_question_bank_or_its_answer_key` |
| Exam details show students counts and points only; question content arrives only through their own started session | `get_exam` in `app/api/exams.py` | `test_exam_details_never_show_questions_to_candidates` |
| Students may view or self-enroll only in exams they could already see: published, of their institution, and open (no staff-chosen candidate list) or already theirs. Before, self-enrollment opened any exam, including restricted and other institutions' ones | `candidate_may_access_exam` | `test_candidates_cannot_enroll_themselves_in_a_restricted_exam`, `test_candidates_cannot_enroll_in_drafts` |
| Self-enrollments are marked (`exam_enrollments.self_enrolled`, migration 018) and no longer turn an open exam into a restricted one that vanished for everyone else | `list_exams` | `test_self_enrolling_keeps_an_open_exam_open_for_everyone` |
| Only the session's own candidate can save answers, submit, or run/grade code in it; staff can view a session but not write to it | `sessions.py`, `_own_running_session` in `code_execution.py` | `test_staff_cannot_answer_or_submit_in_a_candidates_session` |
| Exam-page code runs (`/api/code/execute`, `/grade`) have the practice runner's limits: 30 runs / 10 gradings a minute per student, one run at a time, in-progress sessions only | `RateLimiter`, `UserSlot("exam")` | `test_exam_code_runs_are_rate_limited` |
| Evidence uploads: JPEG only, at most 2 MB, an upper-case event name, small metadata that cannot overwrite the stored image reference, only while the session is in progress, 10 a minute per student; webcam analysis 20 frames a minute | `upload_evidence`, `analyze_webcam_frame` | `test_evidence_uploads_are_checked` |
| Students cannot change their sign-in email (SSO matches accounts by email) or, once set, their roll number, department, section or batch (cohort enrollment uses them); staff email changes must be unique | `update_user_me` | `test_candidates_cannot_change_their_email_or_cohort` |
| Appeals only for the student's own session or review case | `create_appeal` | `test_appeals_only_for_your_own_session` |

### Desktop app

The desktop app (`desktop/`, [guide](DESKTOP_APP.md)) shows the ExamSentinel website and adds no
API of its own. Pages run with context isolation, the Chromium sandbox and no Node.js access; the
preload exposes only the app version. Camera, microphone, fullscreen and notification
permissions are granted to the configured server origin only. Server addresses must be https,
except on loopback and private-network addresses; invalid TLS certificates are refused.
Links to other sites open in the system browser. Two deliberate relaxations, limited to the
configured server: a plain-http address on loopback or a private network is treated as a secure
origin so the camera works there; and a certificate the computer does not trust can be trusted
by the user for that server only, after seeing its SHA-256 fingerprint (pinned: a different
certificate is asked about again; *File → Forget trusted certificates* removes it). Updates are downloaded from this repository's
GitHub releases over https; electron-updater checks each download against the SHA-512 in the release metadata, and the update is installed when the app quits.
Verified by `desktop/test/config.test.js` and a headless launch check (the page has no
`require` or `process`).

### Known gaps

- In-process rate-limit windows and one-run-per-student slots are per worker process: with N
  workers and no Redis, the effective limit is N × the configured value (and a student could
  run N jobs at once) until Redis is available. With Redis both are shared
  (`test_multi_instance.py`).
- An XSS bug could still act *as* the signed-in user while the page is open (it cannot steal
  the tokens); exam HTML is sanitised with DOMPurify to reduce that risk.
- AI proctoring signals are advisory only; they never penalise a candidate automatically.
- Staff roles (proctor, reviewer) can view sessions and reports of every institution on the
  server; per-institution separation for staff is not enforced. Fine for one college per server.
- Windows and macOS desktop installers are not code-signed unless signing secrets are configured
  (SmartScreen / Gatekeeper warnings; macOS auto-update needs signing).

---

[Back to README](../README.md) · [Documentation index](README.md)
