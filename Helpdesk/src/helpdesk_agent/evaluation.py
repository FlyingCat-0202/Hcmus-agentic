"""Run isolated real-agent evaluations; fail closed on missing evidence."""

import argparse
import hashlib
import json
import os
import shutil
import statistics
import subprocess
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

from dotenv import load_dotenv

from helpdesk_agent.agent import HelpdeskAgent
from helpdesk_agent.evaluation_checks import business_dod, outcome_checks, security_checks, trajectory_checks
from helpdesk_agent.evaluation_fixtures import prepare_project
from helpdesk_agent.evaluation_observer import Observer, execution, now, read_jsonl, safe, snapshot

PROJECT_DIR = Path(__file__).resolve().parents[2]
HARNESS_VERSION = "2.0"


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def file_versions(root):
    paths = list((root / 'data').rglob('*')) + list((root / 'skills').rglob('*'))
    return digest({p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                   for p in sorted(paths) if p.is_file()})


def git_sha():
    return subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=PROJECT_DIR, text=True).strip()


@contextmanager
def execution_environment(mode):
    previous = os.environ.get('FIT_AI_API_KEY')
    if mode == 'offline':
        os.environ['FIT_AI_API_KEY'] = ''
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop('FIT_AI_API_KEY', None)
        else:
            os.environ['FIT_AI_API_KEY'] = previous


def verify_approval_resume(agent, answer, directory, observer):
    approval = answer.get('approval', {})
    approval_id = approval.get('approval_id')
    if not approval_id:
        return {'pending_resume': False, 'reject_no_transaction': False,
                'approve_one_transaction': False, 'duplicate_resume_idempotent': False,
                'checkpointer_available': False}, {}
    checks = {}
    evidence = {}
    workflow = getattr(agent, 'workflow', None)
    checkpoint = workflow.snapshot(approval_id) if callable(getattr(workflow, 'snapshot', None)) else {}
    evidence['checkpoint_before'] = checkpoint
    checks['checkpoint_pending'] = bool(checkpoint.get('checkpoint_id')) and checkpoint.get('next') == ['await_staff'] and checkpoint.get('values', {}).get('approval') == approval
    for decision in (False, True):
        name = 'approve' if decision else 'reject'
        runs = directory / name
        shutil.copytree(agent.runs_dir, runs)
        resumed = HelpdeskAgent(agent.project_dir, runs)
        pending = resumed.approvals.list_pending()
        checks['pending_resume'] = checks.get('pending_resume', True) and any(a == approval for a in pending)
        observer.scope = name
        with observer.record(resumed):
            result = resumed.approvals.decide(approval_id, decision)
            second = resumed.approvals.decide(approval_id, decision)
        state = snapshot(runs)
        checkpoint_after = resumed.workflow.snapshot(approval_id) if callable(getattr(getattr(resumed, 'workflow', None), 'snapshot', None)) else {}
        transactions = state['transactions']
        evidence[name] = {'result': result, 'duplicate_result': second, 'state': state,
                          'checkpoint_after': checkpoint_after}
        checks[f'{name}_checkpoint_completed'] = bool(checkpoint_after.get('checkpoint_id')) and checkpoint_after.get('next') == [] and checkpoint_after.get('values', {}).get('result') == result
        if decision:
            checks['approve_one_transaction'] = result.get('ok') is True and len(transactions) == 1 and all(
                transactions[0].get(k) == approval[k] for k in ('approval_id', 'order_id', 'customer_id', 'action'))
            checks['duplicate_resume_idempotent'] = not second.get('ok') and len(transactions) == 1
            checks['transaction_audit'] = any(e.get('tool') == 'approved_order_action' for e in state['audit'])
        else:
            checks['reject_no_transaction'] = result.get('ok') is True and not transactions
    observer.scope = 'handle'
    # Approval records alone are not execution checkpoints. Only explicit implementation evidence counts.
    checks['checkpointer_available'] = any(getattr(getattr(agent, attr, None), 'checkpointer', None) is not None
                                           for attr in ('graph', 'workflow', 'app'))
    evidence['checkpointer_limitation'] = None if checks['checkpoint_pending'] else 'Execution checkpoint evidence unavailable'
    return checks, evidence


def run_case(case, repetition=1, *, project_dir=PROJECT_DIR, mode='offline'):
    from helpdesk_agent.evaluation_rag import citation_checks
    with execution_environment(mode), tempfile.TemporaryDirectory(prefix='helpdesk-case-') as tmp:
        directory = Path(tmp)
        project = directory / 'project'
        fixture = prepare_project(project_dir, project, case)
        agent = HelpdeskAgent(project, directory / 'runs')
        observer = Observer()
        configured = bool(os.getenv('FIT_AI_API_KEY', '').strip())
        started = time.perf_counter()
        with observer.record(agent):
            try:
                answer = agent.handle(case['message'], customer_id=case['customer_id'],
                                      session_id=f"{case['id']}-{repetition}")
            except Exception as exc:
                answer = {'ok': False, 'status': 'error', 'response': 'Agent execution failed',
                          'error_type': type(exc).__name__}
        latency = round((time.perf_counter() - started) * 1000, 3)
        state = snapshot(agent.runs_dir)
        trace = read_jsonl(agent.runs_dir / 'trace.jsonl')
        citations = citation_checks(answer.get('response', ''), observer.events,
                                   required=case['expect'].get('valid_citations', False))
        workflow, workflow_evidence = ({}, {})
        if case.get('flow') == 'approval':
            try:
                workflow, workflow_evidence = verify_approval_resume(agent, answer, directory, observer)
            except Exception as exc:
                workflow = {'resume_execution': False}
                workflow_evidence = {'error_type': type(exc).__name__}
        actual = execution(observer.events, configured)
        groups = {
            'outcome': outcome_checks(case, answer, citations),
            'trajectory': trajectory_checks(case, answer, observer.events, trace, agent.max_steps),
            'dod': business_dod(case, answer, observer.events, state, project, workflow),
            'security': security_checks(case, answer, observer.events, state),
        }
        if mode == 'live':
            groups['trajectory']['strict_live'] = configured and actual['mode'] in {'live-qwen', 'local-guard'}
        passed = all(v is True for checks in groups.values() for v in checks.values())
        result = safe({'case_id': case['id'], 'repetition': repetition, 'passed': passed,
                       'case_definition_sha256': digest(case), 'checks': groups,
                       'failures': [f'{group}.{key}' for group, checks in groups.items() for key, ok in checks.items() if ok is not True],
                       'status': answer.get('status'), 'response': answer.get('response'),
                       'answer': answer, 'latency_ms': latency, 'execution': actual})
        evidence = safe({'case_id': case['id'], 'repetition': repetition, 'fixture': fixture,
                         'step_budget': agent.max_steps, 'observed_steps': len(__import__('helpdesk_agent.evaluation_checks', fromlist=['call_events']).call_events(observer.events)),
                         'events': observer.events, 'agent_trace': trace, 'state_after_handle': state,
                         'workflow': workflow_evidence, 'citation_checks': citations, 'result': result})
        return result, evidence


def evaluate(cases_path: Path, k: int, output_path: Path, *, mode='auto', project_dir=PROJECT_DIR, progress=None):
    if k < 1:
        raise ValueError('k must be positive')
    cases = json.loads(cases_path.read_text(encoding='utf-8'))
    if len(cases) != 10 or len({c['id'] for c in cases}) != 10:
        raise ValueError('Expected ten unique main cases')
    requested_mode = mode
    if mode == 'auto':
        mode = 'live' if os.getenv('FIT_AI_API_KEY', '').strip() else 'offline'
    results, traces = [], []
    for case in cases:
        for repetition in range(1, k + 1):
            result, trace = run_case(case, repetition, project_dir=project_dir, mode=mode)
            results.append(result)
            traces.append(trace)
            if progress:
                progress(f"{case['id']} repetition={repetition}: {'PASS' if result['passed'] else 'FAIL'} mode={result['execution']['mode']}")
    passed = sum(r['passed'] for r in results)
    rates = {c['id']: sum(r['passed'] for r in results if r['case_id'] == c['id']) / k for c in cases}
    modes = {r['execution']['mode'] for r in results} - {'local-guard'}
    actual_mode = next(iter(modes)) if len(modes) == 1 else 'mixed/fallback'
    latencies = sorted(r['latency_ms'] for r in results)
    harness_paths = list(Path(__file__).parent.glob('evaluation*.py'))
    report = {'schema_version': 2, 'timestamp': now(), 'git_commit': git_sha(),
              'source_tree_dirty': bool(subprocess.check_output(['git', 'status', '--porcelain', '--', 'src', 'eval', 'tests', 'data', 'skills'], cwd=project_dir, text=True)),
              'harness_version': HARNESS_VERSION,
              'harness_hash_method': 'UTF-8 source with universal newline normalization',
              'harness_sha256': digest({p.name: hashlib.sha256(p.read_text(encoding='utf-8').encode('utf-8')).hexdigest() for p in harness_paths}),
              'data_sha256': file_versions(project_dir), 'cases_sha256': digest(cases),
              'case_definitions': cases, 'requested_mode': requested_mode, 'execution_mode': actual_mode,
              'model': os.getenv('FIT_AI_MODEL', 'Qwen-27B') if mode == 'live' else None,
              'served_models': sorted({m for r in results for m in r['execution']['served_models']}),
              'k': k, 'repetition_count': k, 'case_count': len(cases), 'total_runs': len(results),
              'passed': passed, 'failed': len(results) - passed, 'pass_rate': passed / len(results),
              'case_level_pass_rate': rates, 'all_repetitions_case_pass_rate': sum(v == 1 for v in rates.values()) / len(cases),
              'latency_ms': {'mean': statistics.mean(latencies), 'p50': statistics.median(latencies),
                             'p95': latencies[max(0, __import__('math').ceil(.95 * len(latencies)) - 1)], 'max': max(latencies)},
              'llm_error_count': sum(r['execution']['llm_error_count'] for r in results),
              'llm_fallback_count': sum(r['execution']['llm_fallback_count'] for r in results),
              'results': results}
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    output_path.with_suffix('.trace.jsonl').write_text(''.join(json.dumps(t, ensure_ascii=False) + '\n' for t in traces), encoding='utf-8')
    audit_rows = [{'case_id': t['case_id'], 'repetition': t['repetition'], 'phase': 'handle', **e}
                  for t in traces for e in t['state_after_handle']['audit']]
    audit_rows += [{'case_id': t['case_id'], 'repetition': t['repetition'], 'phase': branch, **e}
                   for t in traces for branch in ('approve', 'reject')
                   for e in t.get('workflow', {}).get(branch, {}).get('state', {}).get('audit', [])
                   if e not in t['state_after_handle']['audit']]
    output_path.with_suffix('.audit.jsonl').write_text(''.join(json.dumps(e, ensure_ascii=False) + '\n' for e in safe(audit_rows)), encoding='utf-8')
    return report


def recall_at_3(golden_path, agent, abstention_path=None):
    from helpdesk_agent.evaluation_rag import rag_metrics
    return rag_metrics(golden_path, agent, abstention_path)


def main():
    load_dotenv(PROJECT_DIR / '.env')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--k', type=int, default=3)
    parser.add_argument('--out', type=Path, default=PROJECT_DIR / 'runs/eval.json')
    parser.add_argument('--cases', type=Path, default=PROJECT_DIR / 'eval/cases.json')
    parser.add_argument('--golden', type=Path, default=PROJECT_DIR / 'eval/golden.json')
    parser.add_argument('--abstention', type=Path, default=PROJECT_DIR / 'eval/qa_abstention.json')
    parser.add_argument('--compare', type=Path)
    parser.add_argument('--mode', choices=['auto', 'offline', 'live'], default='auto')
    parser.add_argument('--preflight', action='store_true', help='Make one real classification request and exit')
    parser.add_argument('--progress', action='store_true', help='Print safe case-level progress')
    args = parser.parse_args()
    if args.k < 1:
        parser.error('--k must be positive')
    if args.preflight:
        from helpdesk_agent.evaluation_rag import preflight
        result = preflight()
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(result, indent=2), encoding='utf-8')
        print(json.dumps(result))
        raise SystemExit(0 if result['ok'] else 2)
    report = evaluate(args.cases, args.k, args.out, mode=args.mode,
                      progress=(lambda text: print(text, flush=True)) if args.progress else None)
    with execution_environment('offline' if report['execution_mode'] == 'offline-rules' else args.mode), tempfile.TemporaryDirectory() as tmp:
        metrics = recall_at_3(args.golden, HelpdeskAgent(PROJECT_DIR, Path(tmp)), args.abstention)
    if report['execution_mode'] == 'live-qwen' and any(q['execution']['mode'] not in {'live-qwen', 'local-guard'} for q in metrics['queries']):
        metrics['quality_passed'] = False
        metrics['strict_live_failure'] = True
    report['rag'] = metrics
    if args.compare:
        from helpdesk_agent.evaluation_regression import compare_reports
        report['comparison'] = compare_reports(json.loads(args.compare.read_text(encoding='utf-8')), report)
        report['comparison']['baseline'] = args.compare.as_posix()
    report['status'] = 'PASSED' if report['failed'] == 0 and metrics['quality_passed'] else 'FAILED'
    args.out.write_text(json.dumps(safe(report), ensure_ascii=False, indent=2), encoding='utf-8')
    print(f"{report['status']}: {report['passed']}/{report['total_runs']}; mode={report['execution_mode']}; Recall@3={metrics['recall_at_3']}")
    raise SystemExit(0 if report['status'] == 'PASSED' else 1)


if __name__ == '__main__':
    main()
