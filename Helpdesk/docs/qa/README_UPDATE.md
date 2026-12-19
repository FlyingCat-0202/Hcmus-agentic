# README synchronization for Thi?n

TV4 did not modify your README. Apply these exact measured updates before submission; its old 24/30 offline result and JSON-only workflow note are stale.

Replace the workflow note with:

> Lu?ng ho?n/??i d?ng LangGraph `StateGraph`, `interrupt()` v? SQLite `SqliteSaver`. Agent l?u checkpoint tr??c khi ch? nh?n vi?n; `decide` resume ??ng `approval_id`/thread. Reject kh?ng ghi transaction; approve h?p l? m?i ghi; replay v? recovery sau l?i l?u state kh?ng t?o giao d?ch tr?ng.

Replace the current candidate results row with:

| B? ch?y | ??t | Pass rate | Mode | Recall@3 | Citation Accuracy | Abstention |
|---|---:|---:|---|---:|---:|---:|
| Matched live baseline (`live-baseline.json`, tr??c checkpoint) | 24/30 | 80% | Live Qwen-27B | 100% | 100% | 100% (3/3) |
| Candidate (`eval.json`) | 30/30 | 100% | Live Qwen-27B | 100% | 100% | 100% (3/3) |

- Full unit/integration: 80/80 methods passed, no failures/errors/skips.
- Historical baseline.json remains 27/30 and is not comparable with the new suite (`regression: null` for that comparison).
- Matched live regression compares equal data/cases/evaluator/model/k and reports +20 percentage points, no regressed cases, `regression: false`. See `runs/live-regression.json`.
- 10 cases each ran 3 times. All three injection sources pass their checks 3/3; inj03 is refused locally before the model call.
- No API errors or fallback observed in final run. 36 real completions in main suite, plus 12 in RAG evaluation; actual served model Qwen-27B.
- RAG Precision@3 is 38.89%; Recall@3 excludes no-answer queries. Citation accuracy is exact source-span verification for intentionally extractive answers, not a general semantic judge.
- Trace/audit and checkpoint snapshots: `runs/eval.trace.jsonl` and `runs/eval.audit.jsonl`.

Remove the old note saying return/refund fail only `dod.checkpointer_available`; these cases now pass 3/3 with real persistent execution checkpoints.

Commands remain:

```powershell
python -m pip install -e .
python -m unittest discover -s tests -v
python -m helpdesk_agent.evaluation --preflight --out runs/preflight.json
python -m helpdesk_agent.evaluation --k 3 --out runs/eval.json --compare runs/baseline.json
```

The actual classification model can omit an order entity; deterministic regex extraction supplies explicit BN IDs. This is reported separately from LLM fallback. Keep the existing honest demo identity/security limitations and video responsibility.
