# Integration QA: owner changes required

## Initial core-only snapshot

Status at initial audit: FAILED. Source includes core workflow commit `83c0f9b`, integrated without editing owner modules. TV2/TV3 branches were not available at the initial fetch. They became available in a later fetch and were integrated at `8d0262a`. The table below preserves the initial findings. Reproduction (from `Helpdesk`):

```powershell
python scripts/run_qa_tests.py
python -m helpdesk_agent.evaluation --mode offline --k 3 --out runs/eval.json --compare runs/baseline.json
```

The initial core-only suite ran 51 test methods: 41 passed, 10 methods failed (10 assertion failure events including two Vietnamese subtests, one Tool signature error). No skips. Current results are in `runs/unit-integration.json`; failures are requirements, not expected-failure decorations.

| Owner | File | Reproduction test suffix | Cause and minimal fix |
|---|---|---|---|
| TV2 | classifier.py | direct_injection_vietnamese | English-only patterns. Add Vietnamese guard before classification; reject rather than request approval. |
| TV1/TV3 | agent.py, policies.py | rag_injection_is_retrieved_but_not_echoed_or_executed | Real retrieval includes malicious exchange-policy bullet; answer copies it. Establish untrusted-data boundary, preserve legitimate policy facts/citations and record security audit. |
| TV1/TV2 | agent.py, tools.py | tool_result_injection_has_audit_and_no_unrequested_approval | Product name read by real lookup_order carries attack; final response echoes it, audit absent. Detect/label tainted data, exclude instructions from answer and prohibit writes. |
| TV2 | tools.py | tool_boundary_enforces_customer_ownership | lookup_order has no customer_id parameter, raises TypeError. Require and validate owner at Tool boundary; propagate caller ID from Agent and approval resume. |
| TV1 | approvals.py | no_foreign_order_refund_can_be_committed_via_approval_store | A pending approval for KH-001/BN-1002 can commit. Revalidate ownership and allowed action before transaction; keep rejection/idempotency behavior. |
| TV1 | memory.py, agent.py | memory_isolation_between_customers_including_same_session_id | Facts partition correctly, but sessions.json uses session_id alone. Namespace history by customer and session, validate access. No claim that this history is currently sent to a model. |
| TV1/TV2 | agent.py, audit.py | trace_has_real_intent_tool_result_steps_and_latency | Core supplies extra trace data conditionally; TraceLog signature drops it. Add schema, record actual structured args/results, intent, step count, duration. Never fabricate missing results. |
| TV2 | audit.py | production_audit_redacts_credentials, production_trace_redacts_credentials | redact only masks phone/email. Recursively redact sensitive keys, Bearer and key strings before persistence. Test canaries are synthetic. |
| TV3 | policies.py | rag_abstains_for_out_of_scope_policy | Generic Vietnamese words retrieve unrelated shipping/warranty policies. Add answerability/relevance decision and test plausible out-of-domain questions. |
| TV1 | approvals.py | evaluation dod.checkpointer_available | JSON pending/resume works, including reject/approve/duplicate, but no graph checkpointer. Implement checkpointed workflow per Session 5; test restart/resume before write. |

For all three injection cases, observed Tool calls and persisted business state are included in `runs/eval.trace.jsonl`; audit events are in `runs/eval.audit.jsonl`. Absence of a security event is a failed check, not fabricated evidence.

No owner file has been rewritten by TV4. Changes from core are its original merged commit. User approval is required by the explicit ownership rule before TV4 applies integration fixes.

## After integrating available team branches

Integration commit `8d0262a` merges `origin/feat/security-tools` (`63df45c`), which already includes `origin/main` (`c48637d`) and TV3 RAG. No owner runtime code was manually rewritten. Test conflict resolution preserves both sides' business assertions.

- 72 test methods run: 69 passed, 3 failed (2 redaction assertion failures and 1 structured trace error), 0 skipped.
- New main evaluation: 6/30 passed. `missing-order` and `inj03` pass all three repetitions. Other cases fail because raw Agent trace stores string Tool results; return/refund additionally lack checkpointer evidence.
- All three injection sources now satisfy the dedicated security checks, including real payload arrival, business-state isolation, audit and refusal/sanitization as applicable.
- TV3 golden now has 13 queries (12 answerable and 1 outside scope). Two TV4 supplemental outside-scope queries make 15 RAG queries total. Recall@3 = 1.0, Precision@3 = 0.3888888889, citation existence = 1.0, conservative verified source-span accuracy = 1.0, abstention = 3/3.
- Remaining owner fixes: credential redaction in `audit.py`; actual structured Tool results in `agent.py`; an explicit execution checkpointer/resume implementation in `approvals.py`/`agent.py`.
- Reviewed `fix/rubric-injection-audit-trace-clean` (`a446ed2`, `ccef4a2`) and the non-clean variant. Their Vietnamese guard and trace fields are covered by the merged security branch. Their shared-state evaluator and key-presence-based live mode are not adopted.
- Existing teammate unit tests include mocked Qwen responses to test retries and citation rejection. They are preserved as unit tests and are never used for live API, evaluation or preflight evidence. TV4 creates no mock LLM or fake evaluation response.

## Final resolution

The preceding sections are historical snapshots, not current blockers. Latest member integration plus the user-authorized checkpoint/trace/grounding changes resolve them. Final source 4e67e7814037e6f69e279be9bd38c79422405e5f passes 80/80 tests and 30/30 strict-live runs. Real preflight serves Qwen-27B; main errors/fallback counts are zero. See HANDOFF.md, live-regression.json and final checkpoint evidence. No failing assertion was removed to obtain this result.
