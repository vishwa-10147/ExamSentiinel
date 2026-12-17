# Changelog

Notable changes, newest first. Releases are tagged on GitHub; changes before the first
release are grouped by date. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and versions follow
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Security
- DOMPurify upgraded to 3.5.1 (GHSA-qm7q-q8h9-jg8q, GHSA-hrxw-jjj6-2g2j). The code editor
  (Monaco) pins its own copy at 3.4.17, so an npm override makes it use the patched version too.

### Added
- IEEE conference paper (`docs/paper/`) and the scripts that produced its results (`scripts/paper/`).

### Changed
- Documentation: current test counts (backend 686) and `npm run lint` in place of `next lint`.

## [2.0.2] - 2026-11-30

### Security
- Web app upgraded to Next.js 15.5 and React 19: Next.js 14 is no longer patched and had critical
  advisories (remote code execution in the image optimiser among them). Production dependencies
  have no known vulnerabilities.

### Fixed
- Students saw "Exam not found" for exams they were enrolled in once an admin had opened the
  Settings page (viewing it assigned the admin to an institution). Viewing settings no longer
  changes anything, and a staff enrollment admits a student who has no institution.
- Students could be shown the sign-in page with a valid session when a page was left or
  reloaded during the session check, or the network or API briefly failed.
- Run / Ctrl+Enter on practice problems and in the playground could send the code without the
  last keystroke.

### Added
- CI runs lint, a dependency audit (pip-audit, npm audit), the real code-engine tests and the
  browser suite against a production build.

## [Desktop 2.0.1] - 2026-11-30

### Fixed
- The release workflow passes code-signing secrets only when they are set: the macOS build of
  2.0.0 failed on the empty value. macOS installers are now built for Apple silicon and Intel.

## [Desktop 2.0.0] - 2026-11-30

### Added
- Desktop app for Windows, macOS and Ubuntu (`desktop/`): same accounts as the website,
  camera access for the exam server only, automatic updates from GitHub releases, silent lab
  installation. Release workflow `.github/workflows/desktop-release.yml`; guide `docs/DESKTOP_APP.md`.
  The version is shown in the title bar and Help menu; Help offers check / download / restart-to-update.
- `start-local.cmd lan`: this laptop serves other computers on the same network (it prints the address).

### Security
- Students can no longer read the question bank or the expected output of coding test cases
  (`/api/questions`, `/api/questions/{id}/submit` are staff-only).
- Exam details no longer list questions to students; students can view or self-enroll only in
  exams open to them (published, same institution, not restricted to a candidate list).
- Staff can no longer save answers, submit or run code inside a student's session.
- Exam-page code runs are rate-limited and one-at-a-time like the practice runner.
- Evidence uploads are size-, type- and state-checked and rate-limited; webcam analysis is rate-limited.
- Students cannot change their sign-in email or, once set, their cohort fields; appeals only for their own sessions.

### Fixed
- Enrolling yourself in an open exam no longer hides it from every other student
  (migration `018_enrollment_self_enrolled`).

## [1.0.0] - 2026-10-19

First stable release. Same as 1.0.0-rc.1 except:

### Security
- `docker-compose.prod.yml`: the API (host port 8001) and web app (3001) are bound to
  `127.0.0.1` again, so only the TLS front end on the same host can reach them; in 1.0.0-rc.1
  they were published on every network interface over plain HTTP.

## [1.0.0-rc.1] - 2026-10-19

First release candidate, for a pilot on a campus server. Everything listed below under earlier
dates is included.

### Added
- Documentation: `SETUP.md` (moved from `docs/INSTALLATION.md`), a configuration reference,
  deployment, troubleshooting, and this changelog.

### Changed
- `docker-compose.prod.yml` (single-host production): the API and web app are published on host
  ports 8001 and 3001, and `ENVIRONMENT` / `DEBUG` can be overridden from the environment
  (defaults unchanged: `production`, `false`).

### Fixed
- Code engine: the 8 MB request limit is restored and the upstream image pinned by digest.
  Without it, Submit failed on the 73 of 127 problems whose tests exceed 100 kB.
- Continuous integration is green again: two tests depended on the working directory and on a
  local PostgreSQL; both now run the same on the CI runner.

## 2026-10-16

### Fixed
- Docker Compose stack: the web app is built with its `NEXT_PUBLIC_*` values, and the web app no
  longer redirects HTTP to HTTPS itself (it redirected to `https://0.0.0.0:3000`). The front door
  (nginx or the load balancer) does that.

## 2026-10-15

### Added
- Campus server kit (`deploy/campus/`): one Linux server with HTTPS, nightly backups, restore and
  update scripts; webcam evidence on local disk behind signed links.
- Exam-day hardening: answers kept in the browser, retried and flushed before submit; one session
  per exam and candidate (migration 017); a submit is only shown once the server confirms it;
  CloudWatch metrics; keyboard and screen-reader access in the exam view.
- Production rehearsal of the AWS topology (`deploy/rehearsal/`), start-up checks that refuse
  unsafe production settings, and a migration/model drift check in CI.
- Several API processes share live events, interview rooms and run slots through Redis.
- Timed contests with registration, penalties and a live leaderboard.
- Practice judging queue: Submit waits up to 20 s, then the page polls.
- httpOnly cookie sessions, a per-account sign-in limit, and the MIT license.
- C support for function-style practice problems.
- A browser test that opens every page as every role.

### Changed
- One pooled HTTP client for the code engine: judging throughput from about 6 to 33 verdicts/s.
- Environment templates list only variables the code reads.
- Light and dark mode fixed across the app; one local launcher (`start-local.cmd`).

### Fixed
- Production problems found by the rehearsal: a crash parsing `CORS_ORIGINS`, client-IP spoofing
  through headers, database connection exhaustion under load, duplicate exam sessions from
  double starts, a time-out submit that showed success without the server, and more (see
  [Production readiness](docs/PRODUCTION_READINESS.md#problems-the-rehearsal-found)).
- A dead live-event listener when Redis timed out.

## 2026-10-14

### Added
- 116-problem DSA bank and 11 SQL problems on a self-hosted, verified code-execution engine.
- LeetCode-style practice platform, problem workspace and playground.
- Single sign-on (Google, Microsoft, generic OpenID Connect).
- Live interviews with WebRTC and faster-whisper transcripts.
- Playwright role tests.
- End-to-end AI cheating detection (in-browser face detection, optional YOLO phone/person
  detection), with advisory risk scores and human review.

### Changed
- Security hardening and an AWS deployment path.

## 2026-09-17 to 2026-10-04

Initial platform: authentication and roles, the exam builder, enrollment, the candidate exam
environment with timer and auto-save, objective auto-grading, results and leaderboards, the live
proctor dashboard, reviewer cases, user management, AI question generation, password-reset
e-mails, and many fixes found while using it.

[1.0.0]: https://github.com/vishwa-10147/ExamSentiinel/releases/tag/v1.0.0
[1.0.0-rc.1]: https://github.com/vishwa-10147/ExamSentiinel/releases/tag/v1.0.0-rc.1
