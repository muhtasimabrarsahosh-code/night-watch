# AI_ASSISTANCE_LOG: BYTE CITY Mission 01 — Night Watch

Required by RB §4.1 and §7 (AI coding assistants must be listed in the README). Record every AI use, including planning, review, prompts and code. Update this file as work continues.

**AI tools used:** Claude (Anthropic), chat interface. ChatGPT (OpenAI), see entry 6.

---

## Entries

| # | Date | AI tool | Purpose of assistance | Work reviewed or accepted |
|---|---|---|---|---|
| 1 | 2026-12-10 | Claude (chat) | Analysis of the Night Watch Problem Statement, Rule Language and Night 0 file. Produced an implementation blueprint: API contract, event types, state model, sequencing, ledger, rule compilation, keyword coverage, concurrency, deployment. Identified ambiguities and conflicts. | Approved in conversation by Sahosh as the planning baseline. Team review pending. Ambiguities remain open pending organizer answers. |
| 2 | 2026-12-10 | Claude (chat) | Review of the Official Rulebook v1.0 against the blueprint. Identified rulebook constraints (repository timing, code-writing rules, AI disclosure, submission contents, uptime to 14 Dec) and conflicts with the Problem Statement. | Incorporated into the planning baseline. Team review pending. Conflicts C1–C7 remain open pending organizer answers. |
| 3 | 2026-12-10 | Claude (chat) | Implementation readiness report: components independent of open questions, module structure, data structure descriptions, isolation of the combination policy, parser vs LLM comparison, persistence and hosting requirements. | Approved in conversation by Sahosh as the planning baseline, with the restriction that no source code is written before the official 6:00 PM release. Team review pending. |
| 4 | 2026-12-10 | Claude (chat) | Pre-release implementation checklist, decisions to make after release, and testing checklist. No code. | Requested by Sahosh. Team review pending. |
| 5 | 2026-12-10 | Claude (chat) | Drafting of PLANNING.md and this log. Later revisions for visibility, scoring, uptime explanation and log accuracy. No code. | Pending team review before commit. |
| 6 | 2026-12-10 | ChatGPT (OpenAI) | Technical planning review, implementation recommendations, repository setup guidance, Claude prompt preparation, team task allocation and document review. | Recommendations reviewed by Sahosh. Team review pending. |

---

## Usage notes

- No AI-generated source code has been created as of entry 6. All entries are planning, analysis, review, documentation and prompt preparation.
- Entries 1–3 and 6 record approvals or reviews by Sahosh in conversation. No team-wide acceptance is claimed.
- Any future AI use for code, tests, prompts, compiler logic or README text must be added as a new row before the commit that contains it.
- Prompts prepared with any AI tool must be logged with their purpose.
- The runtime AI API used by the rule compiler, if chosen, is a product feature and must be credited in the README separately from this development log.
- Team members must be able to explain every part of the submitted code (RB §4.1).
