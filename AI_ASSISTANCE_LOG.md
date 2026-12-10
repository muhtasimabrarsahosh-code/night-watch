# AI Assistance Log: BYTE CITY Mission 01 — Night Watch

Required by RB §4.1 and §7 (AI coding assistants must be listed in the README). Record every AI use, including planning, review and code. Update this file as work continues.

**AI tool used:** Claude (Anthropic), chat interface.

---

## Entries

| # | Date | AI tool | Purpose of assistance | Work reviewed or accepted |
|---|---|---|---|---|
| 1 | 2026-12-10 | Claude (chat) | Analysis of the Night Watch Problem Statement, Rule Language and Night 0 file. Produced an implementation blueprint: API contract, event types, state model, sequencing, ledger, rule compilation, keyword coverage, concurrency, deployment. Identified ambiguities and conflicts. | Blueprint accepted by the team as the planning baseline, after the rulebook update (entry 2). Ambiguities remain open pending organizer answers. |
| 2 | 2026-12-10 | Claude (chat) | Review of the Official Rulebook v1.0 against the blueprint. Identified rulebook constraints (repository timing, code-writing rules, AI disclosure, submission contents, uptime to 14 Dec) and conflicts with the Problem Statement. | Accepted into the planning baseline. Conflicts C1–C7 remain open pending organizer answers. |
| 3 | 2026-12-10 | Claude (chat) | Implementation readiness report: components independent of open questions, module structure, data structure descriptions, isolation of the combination policy, parser vs LLM comparison, persistence and hosting requirements. | Accepted as the planning baseline, with the restriction that no source code is written before the official 6:00 PM release. |
| 4 | 2026-12-10 | Claude (chat) | Pre-release implementation checklist, decisions to make after release, and testing checklist. No code. | Requested by the team. Acceptance pending team review. |
| 5 | 2026-12-10 | Claude (chat) | Drafting of this planning document set: PLANNING.md and this log. No code. | Pending team review before commit. |

---

## Usage notes

- No source code has been generated with AI assistance as of entry 5. All entries are planning, analysis and documentation.
- Any future AI use for code, tests, prompts, compiler logic or README text must be added as a new row before the commit that contains it.
- The runtime AI API used by the rule compiler, if chosen, is a product feature and must be credited in the README separately from this development log.
- Team members must be able to explain every part of the submitted code (RB §4.1).
