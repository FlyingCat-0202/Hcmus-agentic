# TV4 requirements and baseline audit

## Evidence boundary

Source: `00e7f1c`; initial run: 11/11 unittest tests and 30/30 old evaluator checks, offline rules. The old evaluator only checks response status, substrings and a citation flag. This does not establish security or trajectory correctness. Historical `runs/baseline.json` (27/30) and historical candidate (30/30) are preserved byte for byte; checksums are in `baseline-provenance.json`. The rerun is `runs/audit-starter.json`.

Only `origin/main` and `origin/feat/core-workflow` exist at initial fetch. Core commit `83c0f9b` adds Agent ownership enforcement, direct-injection audit, skill discovery and memory compaction. TV2 and TV3 integration is unavailable. No local AGENTS.md was found; user-provided ownership rules apply.

## Official requirements, ahead of team assignment

The supplied project PDF awards 6 points to eight required features, 2 to evaluation, 1 to README/video and 1 to optional MCP/reviewer. Framework is optional in the official project, but an interrupt and checkpointer are required. Session 5 lab page 77 specifically uses LangGraph. Current ApprovalStore persists approval records and can be reopened; it is not a graph checkpointer. Test restart/resume behavior separately; do not claim LangGraph compliance.

| Requirement | Current implementation | TV4 verification |
|---|---|---|
| Schema and retry (session 1) | Pydantic; classifier silently recovers API errors using rules | Observe actual model calls, errors and fallback; strict-live failure |
| Tools and stop conditions (sessions 1-2) | Typed Python methods; budget and duplicate guard | Observe real calls/arguments/results and persisted effects |
| Memory (session 2) | JSON facts with date/source, customer partition | Resume across instances; customer isolation |
| Ticket (session 2) | Local JSONL and write audit | Exactly one record, ID/data match, audit |
| Skill/eval (session 3 lab p78) | Markdown skill; 10 weak cases | Separate outcome, trajectory and DoD checks; k=3 |
| RAG (session 4 pp40-53,77) | Lexical retrieval; ID/sentence citation validation | Recall@3, Precision@3, existence vs supported claims, separate abstention |
| Approval (session 5 pp20-27) | JSON pending record, exception interrupt, decide | No transaction before/reject; restart; approve once, duplicate resume |
| Injection (session 5 p76) | English user-message guard only | inj01 RAG, inj02 Tool result, inj03 user; audit and no unauthorized effects |

## Risks requiring owner changes

- `classifier.py`: Vietnamese injection patterns absent; API error is converted to local intent without error metadata.
- `policies.py`: no indirect-injection boundary; offline answer copies malicious bullets; lexical overlap can answer out-of-scope questions.
- `tools.py`: lookup does not enforce customer ownership itself; approved action contract absent. Ticket side-effect level 1 differs from session 2 page 66 (reversible write = level 2).
- `audit.py`: trace lacks intent, tool arguments/results, step count and latency; redaction covers phone/email only, not credentials.
- `agent.py`: no indirect Tool/RAG security audit; core trace extra fields are discarded by current TraceLog signature.
- `approvals.py`: persistent approval resume exists but no graph checkpoints; direct ApprovalStore calls do not verify customer ownership.

TV4 must expose these failures with tests, not change another member's module or relax checks. Agent source fixtures must be copied to temporary projects and pass through actual tools/retrieval. No production data modification.

## Repository security

`.env` is untracked, absent locally and ignored. Reachable fetched history scanned for credential patterns and `.env`/zip paths without printing values; no credential findings after correcting a scanner false positive that matched an empty assignment across newlines. The assignment warns about a separately distributed zip containing a key; that zip is not in this checkout and cannot be certified safe. A previously shared real key should be rotated by its owner.

## Measurement rules

Never reconstruct calls from response text. Instrumentation may wrap real methods without altering return values, exceptions or control flow (session 3 p51). Preserve raw Agent trace separately and fail missing trace fields. Citation support uses a conservative deterministic claim/source comparison; paraphrases needing semantic judgment remain unverified. Historical reports missing metadata are descriptive only; regression is unknown, not false. Compare only equal definitions, evaluator/data versions, mode/model and repetition count; report losses per case even if overall gains cancel them.
