# PLANNING: BYTE CITY Mission 01 — Night Watch

Status: planning only. No implementation exists yet. This repository is created after the official problem release (RB §4.1).

Source documents: Night Watch Problem Statement (PS), Night Watch Rule Language (RL), Night 0 companion file, Official Rulebook v1.0 (RB).

---

## 1. Challenge objective

Build and deploy one HTTP service that applies the bank's live fraud rules to streamed events from simulated banking nights (PS §2). For every event the service must:

- place it in its correct order within its night;
- keep the night's balances, holds, freezes and history;
- turn each spoken rule into an exact rule using the keyword table, and evaluate it;
- return the single correct response synchronously (PS §2).

Scoring: 100 marks over nine dimensions plus Taka saved (PS §11). Evaluation runs automatically against the deployed service (RB §3.1).

---

## 2. Required API endpoints

| Method | Path | Purpose | Source |
|---|---|---|---|
| GET | /health | Return `{"status":"ok"}` with HTTP 200. Grader waits up to 90 s before the first night. | PS §5; RB §3.1 |
| POST | /decide | Receive one event as JSON, return one response. Every event type uses this route. | PS §5, §7 |

Responses for POST /decide:
- 200 with a valid response body.
- 400 with `{"error": CODE}`: MALFORMED_JSON, MISSING_FIELD, INVALID_FIELD, UNKNOWN_TYPE, UNKNOWN_SESSION, UNKNOWN_ACCOUNT.
- 409 with `{"error": CODE}`: PAYLOAD_MISMATCH, STALE_SEQ.
- 422 with `{"error": "COMPILATION_FAILED"}`: only on SESSION_START and RULES_UPDATE.

Source: PS §5.1, §8.4.

Public HTTPS base URL required. Localhost and expiring tunnels are not accepted (RB §3.1).

---

## 3. Main implementation phases

Dependency order. Each phase builds on the ones before it.

1. **Setup:** repository, README skeleton, hosting with always-on public HTTPS, uptime check.
2. **Contracts:** error codes, response shapes, strict timestamp handling (Dhaka time from the +06:00 string).
3. **Session and sequencer:** per-session ordering, pending requests, gap timer, given-up slots, duplicate replay.
4. **Validation:** envelope and per-type checks, account and session lookups.
5. **Ledger:** accounts, money-in, frozen and funds checks, balance_after, explanation field.
6. **History and features:** processed-event history, indexes, feature specification table, built-in facts.
7. **Rule evaluator:** condition types, operators with missing-value and type semantics, ordering, stop, default, facts.
8. **Money-out pipeline and verdicts:** hourly hold capacity, freeze, holds, internal transfers, analyst verdicts.
9. **Combination policy:** isolated behind one pure interface so it can change without touching other modules.
10. **Compiler:** spoken rule text to exact rules, validated against the keyword table, with cache and timeout.
11. **Persistence:** write-through storage on persistent disk, restore on startup.
12. **Hardening and freeze:** concurrency, timing limits, logging, final deploy, submission.

No phase is marked complete.

---

## 4. Technical risks and unresolved organizer questions

### Blocking questions (ask organizers through official channels)

| ID | Question | Source |
|---|---|---|
| A1 | When several rules match and none stops, which decision wins (last, first, or most severe)? | RL §1.2, §1.7 |
| A2 | How is `reason_codes` composed for multiple matches, a NONE reason, or no match (default reason)? | PS §8.2 |
| C1 | Tie-break and ranking: RB says more hidden tests passed, then earlier submission; PS §11.2 says total score, Taka saved, explanation video. Which applies? | RB §3.1; PS §11.2 |
| C2 | Are public test cases beyond Night 0 released? RB says public and hidden tests are scored; PS §14 says only hidden nights are scored. | RB §3.1; PS §14 |
| A4 | Gap timer: is the wait per missing seq or total? When does it start? | PS §6.2 |
| A13 | A 400-rejected seq: if the grader later sends a valid event for it after the gap timer has expired, the result is STALE_SEQ. Is this intended? | PS §8.4 |
| C4 | Is an explanation video required for Mission 01? PS §13 lists it; RB §3.1 does not. | PS §13; RB §3.1 |
| C7 | The "Night Watch Participant Guidelines" referenced in PS p.4 were not supplied. | PS p.4 |

### Other technical risks

- **Decision combination and freeze source (A1, A3):** affects the rule-engine and consequence dimensions. Isolate behind one policy.
- **Compiler accuracy:** a mistranslated rule changes decisions and facts. Parser coverage of unseen wording is a risk; LLM output needs validation and determinism controls.
- **Compiler latency:** compile counts toward the 8-second per-request limit (RL §1.8).
- **Timeouts:** events held for gap waits must still answer within 8 seconds (PS §5.1).
- **Concurrency on shared accounts:** many requests may target the same account; processing must be strictly ordered per session.
- **State loss:** in-memory state is lost on restart, which is possible on free hosting. Persistence is required.
- **Sleeping hosts:** scale-to-zero hosting can exceed the per-request timeout. Use always-on hosting.
- **Typing strictness (A7):** integer fields, booleans and enum values must be checked exactly.
- **Duplicate versus invalid ordering (A6):** affects which error is returned for a repeated seq with an invalid body.
- **Facts echo rules:** facts must include only the built-ins and features that enabled rules read, never event fields (PS §8.2).
- **Rule compliance:** no hardcoded Night 0 answers. Hardcoded or faked outputs are prohibited (RB §6.2).

---

## 5. Deployment and submission deadlines

All times Bangladesh Standard Time (UTC+06:00).

| When | What | Source |
|---|---|---|
| 26 Nov 2026, 10:00 PM | Registration opens | RB §3 |
| 6 Dec 2026, 11:59 PM | Registration closes | RB §2.3 |
| 10 Dec 2026, 6:00 PM | Problem statement released; build window opens; repo may be created now | PS §4; RB §3.1, §4.1 |
| 10 Dec 2026, 6:00 PM – 10:00 PM | Build, deploy and test. No live grader access. | PS §4 |
| 10 Dec 2026, 10:00 PM | Submissions lock. No redeploys or commits after this. | PS §4, §13; RB §3.1 |
| 10 Dec 2026, 10:00 PM – 12 Dec 2026, 10:00 PM | 48-hour evaluation window | PS §4, §12 |
| 14 Dec 2026, 10:00 PM | Finalists announced. API must stay online and unchanged until this time. | RB §3.1; PS §4 |
| 1–2 Jan 2027 | Mission 02 onsite final and closing ceremony (separate rules) | RB §3.2 |

### Submission contents (before 10:00 PM)

- Public HTTPS base URL of the deployed service.
- GitHub repository link, shared with the organizer account (or public), per RB §4.1 timing.
- Commit hash of the deployed version.
- README: setup, run instructions, tech stack, AI tools used, third-party credits, and the runtime AI API if used.
- Explanation video (per PS §13; see C4).

Repository rules: create the repository only after the 6:00 PM release. All code written during the event. No pre-written source code. Commit regularly (RB §4.1).

---

## 6. Open items for the team

- Record the actual reveal time before the first commit.
- Confirm team roles for repository, README, AI log, explanation video and submission.
- Confirm hosting platform, persistent storage and uptime monitoring.
- Obtain answers or committed defaults for the blocking questions in §4 before writing production logic.
