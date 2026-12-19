import argparse
import json
import sys
from pathlib import Path

from dotenv import load_dotenv

from helpdesk_agent.agent import HelpdeskAgent

PROJECT_DIR = Path(__file__).resolve().parents[2]
RUNS_DIR = PROJECT_DIR / "runs"


def _print(value: object) -> None:
    output = json.dumps(value, ensure_ascii=False, indent=2)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.stdout.write(output + "\n")


def main() -> None:
    load_dotenv(PROJECT_DIR / ".env")
    parser = argparse.ArgumentParser(description="Bước Nhẹ fictional helpdesk agent")
    parser.add_argument("--runs-dir", type=Path, default=RUNS_DIR, help="Directory for local state, trace and audit logs")
    commands = parser.add_subparsers(dest="command", required=True)
    chat = commands.add_parser("chat", help="Handle one customer message")
    chat.add_argument("message")
    chat.add_argument("--customer", default="KH-001")
    chat.add_argument("--session", default="session-1")
    commands.add_parser("approvals", help="List pending staff approvals")
    decision = commands.add_parser("decide", help="Approve or reject a pending action")
    decision.add_argument("approval_id")
    decision.add_argument("decision", choices=("approve", "reject"))
    commands.add_parser("tools", help="Show tool contracts and side-effect levels")
    commands.add_parser("skills", help="List dynamically discovered SKILL.md files")
    memory = commands.add_parser("memory", help="Inspect stored customer facts and session history")
    memory.add_argument("--customer", default="KH-001")
    memory.add_argument("--session", default="session-1")
    args = parser.parse_args()

    agent = HelpdeskAgent(PROJECT_DIR, args.runs_dir)
    if args.command == "chat":
        _print(agent.handle(args.message, customer_id=args.customer, session_id=args.session))
    elif args.command == "approvals":
        _print(agent.approvals.list_pending())
    elif args.command == "decide":
        _print(agent.approvals.decide(args.approval_id, args.decision == "approve"))
    elif args.command == "skills":
        _print(agent.scan_skills())
    elif args.command == "memory":
        _print({
            "customer_id": args.customer,
            "facts": agent.memory.recent_facts(args.customer, limit=10),
            "session_history": agent.memory.session_history(args.session, customer_id=args.customer),
        })
    else:
        _print(agent.tools.contracts_view())


if __name__ == "__main__":
    main()
