# README synchronization status

The README has been synchronized with the checkpoint workflow and the stored live artifacts. It now separates historical live measurements from the offline verification of the classifier retry fix.

- `runs/eval.json`: historical live Qwen-27B run, 30/30, evaluated source `4e67e78`.
- `runs/live-baseline.json` and `runs/live-regression.json`: matched live baseline 24/30, candidate 30/30, no regression.
- `runs/schema-baseline.json`: clean source `941ffb1`, offline before the retry fix.
- `runs/offline-eval.json`: offline after the retry fix, compared with the matching schema baseline.
- `runs/schema-unittest.log`: current full unit/integration test output, including malformed live-output and no-tool-on-classification-failure tests.

The runtime now reports a classification error after the initial model call and two failed retries. Rule classification is used only when no API key is configured. Successful live retry, memory, ownership, injection guards, citations and checkpoint recovery remain covered by the test suite.

The README describes the actual LangGraph StateGraph, interrupt/resume and SQLite saver. It also lists all 8 policy/FAQ documents, the correct demo customer, and separate commands/output names for offline and live evaluation.

No live API call was made for this follow-up. The original live artifacts are preserved and explicitly attributed to their evaluated source commit. The 150-second offline CLI replay and its real transcript are now included at docs/demo/ and runs/demo-evidence/.
