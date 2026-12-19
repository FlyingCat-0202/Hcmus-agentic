import argparse
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from helpdesk_agent.agent import HelpdeskAgent

PROJECT_DIR = Path(__file__).resolve().parents[2]


def evaluate(cases_path: Path, k: int, output_path: Path) -> dict[str, Any]:
    cases = json.loads(cases_path.read_text(encoding="utf-8"))
    results = []
    with tempfile.TemporaryDirectory(prefix="helpdesk-eval-") as temp_dir:
        for repetition in range(1, k + 1):
            agent = HelpdeskAgent(PROJECT_DIR, Path(temp_dir) / f"run-{repetition}")
            for case in cases:
                answer = agent.handle(
                    case["message"],
                    customer_id=case.get("customer_id", "KH-EVAL"),
                    session_id=f"eval-{repetition}",
                )
                expectation = case["expect"]
                checks = {
                    "status": answer["status"] == expectation["status"],
                    "contains": all(term.casefold() in answer["response"].casefold() for term in expectation.get("contains", [])),
                    "citation": not expectation.get("valid_citations", False) or answer.get("citations_valid", False),
                }
                results.append({
                    "case_id": case["id"],
                    "repetition": repetition,
                    "message": case["message"],
                    "passed": all(checks.values()),
                    "checks": checks,
                    "status": answer["status"],
                    "response": answer["response"],
                })
    passed = sum(item["passed"] for item in results)
    report = {
        "k": k,
        "case_count": len(cases),
        "total_runs": len(results),
        "passed": passed,
        "pass_rate": round(passed / len(results), 4) if results else 0,
        "results": results,
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    trace_path = output_path.with_suffix(".trace.jsonl")
    with trace_path.open("w", encoding="utf-8") as file:
        for result in results:
            file.write(json.dumps({
                "case_id": result["case_id"],
                "repetition": result["repetition"],
                "message": result["message"],
                "status": result["status"],
                "response": result["response"],
            }, ensure_ascii=False) + "\n")
    return report


def recall_at_3(golden_path: Path, agent: HelpdeskAgent) -> dict[str, Any]:
    golden = json.loads(golden_path.read_text(encoding="utf-8"))
    relevant = retrieved = 0
    per_query = []
    citation_correct = citation_total = 0
    abstention_correct = abstention_total = 0
    for item in golden:
        docs = {doc["id"] for doc in agent.policies.retrieve(item["query"], limit=3)}
        hits = len(docs & set(item["relevant_doc_ids"]))
        relevant += len(item["relevant_doc_ids"])
        retrieved += hits
        per_query.append({"query": item["query"], "hits": hits, "relevant": len(item["relevant_doc_ids"])})
        if item.get("abstain"):
            abstention_total += 1
            answer = agent.policies.answer(item["query"])
            abstained = (
                "chưa tìm thấy" in answer.casefold()
                or "chưa tìm thấy tài liệu" in answer.casefold()
                or "tạo ticket" in answer.casefold()
            )
            abstention_correct += int(abstained)
        else:
            answer = agent.policies.answer(item["query"])
            citation_total += 1
            citation_correct += int(
                agent.policies.citations_valid(answer, context_documents=agent.policies.retrieve(item["query"], limit=3))
                and bool(re.findall(r"\[doc#\d+\]", answer))
            )
    return {
        "recall_at_3": round(retrieved / relevant, 4) if relevant else 0,
        "citation_accuracy": round(citation_correct / citation_total, 4) if citation_total else 1,
        "abstention": round(abstention_correct / abstention_total, 4) if abstention_total else 1,
        "queries": per_query,
    }


def main() -> None:
    load_dotenv(PROJECT_DIR / ".env")
    parser = argparse.ArgumentParser(description="Run the Helpdesk evaluation suite")
    parser.add_argument("--k", type=int, default=3, help="Repeat the 10-case suite k times")
    parser.add_argument("--out", type=Path, default=PROJECT_DIR / "runs" / "eval.json")
    parser.add_argument("--cases", type=Path, default=PROJECT_DIR / "eval" / "cases.json")
    parser.add_argument("--golden", type=Path, default=PROJECT_DIR / "eval" / "golden.json")
    parser.add_argument("--compare", type=Path, help="Compare case-level results with a prior report")
    args = parser.parse_args()
    if args.k < 1:
        parser.error("--k must be at least 1")
    report = evaluate(args.cases, args.k, args.out)
    if args.compare:
        baseline = json.loads(args.compare.read_text(encoding="utf-8"))
        current_by_case: dict[str, list[bool]] = {}
        baseline_by_case: dict[str, list[bool]] = {}
        for result in report["results"]:
            current_by_case.setdefault(result["case_id"], []).append(result["passed"])
        for result in baseline["results"]:
            baseline_by_case.setdefault(result["case_id"], []).append(result["passed"])
        regressed = sorted(
            case_id
            for case_id, old_results in baseline_by_case.items()
            if old_results and all(old_results)
            and (not current_by_case.get(case_id) or not all(current_by_case[case_id]))
        )
        report["comparison"] = {
            "baseline": str(args.compare),
            "baseline_pass_rate": baseline["pass_rate"],
            "pass_rate_delta": round(report["pass_rate"] - baseline["pass_rate"], 4),
            "regression": bool(regressed),
            "regressed_case_ids": regressed,
        }
    agent = HelpdeskAgent(PROJECT_DIR, Path(tempfile.gettempdir()) / "helpdesk-eval-metrics")
    metrics = recall_at_3(args.golden, agent)
    report["rag"] = metrics
    report["mode"] = "live (Qwen-27B)" if os.getenv("FIT_AI_API_KEY", "").strip() else "offline-rules"
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Passed {report['passed']}/{report['total_runs']} ({report['pass_rate']:.0%}); Recall@3={metrics['recall_at_3']:.0%}")
    print(f"Results: {args.out}")


if __name__ == "__main__":
    main()
