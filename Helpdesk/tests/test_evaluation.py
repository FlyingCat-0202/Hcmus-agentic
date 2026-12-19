import json
import os
import tempfile
import unittest
from pathlib import Path

from helpdesk_agent.agent import HelpdeskAgent
from helpdesk_agent.evaluation import PROJECT_DIR, evaluate, execution_environment, run_case
from helpdesk_agent.evaluation_checks import ticket_dod, trajectory_checks
from helpdesk_agent.evaluation_observer import Observer, execution, safe


class EvaluationTests(unittest.TestCase):
    def setUp(self):
        self.cases = json.loads((PROJECT_DIR / 'eval/cases.json').read_text(encoding='utf-8'))

    def test_observer_preserves_actual_behavior_and_restores_attributes(self):
        with execution_environment('offline'), tempfile.TemporaryDirectory() as tmp:
            agent = HelpdeskAgent(PROJECT_DIR, Path(tmp))
            before = dict(vars(agent.tools))
            observer = Observer()
            with observer.record(agent):
                result = agent.handle(self.cases[0]['message'], customer_id='KH-001', session_id='s1')
            self.assertEqual(before.keys(), vars(agent.tools).keys())
            lookup = next(e for e in observer.events if e['name'] == 'lookup_order')
            self.assertEqual(lookup['result']['order'], result['data'])
            self.assertEqual(lookup['args']['order_id'], 'BN-1001')
            self.assertGreaterEqual(lookup['duration_ms'], 0)

    def test_no_trajectory_is_inferred_from_final_answer(self):
        checks = trajectory_checks(self.cases[0], {'response': 'BN-1001 shipped'}, [], [], 4)
        self.assertFalse(checks['tool_order'])
        self.assertFalse(checks['intent'])
        self.assertFalse(checks['agent_trace_fields'])

    def test_each_case_repetition_has_fresh_state(self):
        case = next(c for c in self.cases if c['id'] == 'missing-order')
        for i in range(2):
            result, evidence = run_case(case, i + 1)
            self.assertEqual(result['status'], 'needs_info')
            self.assertFalse(evidence['state_after_handle']['tickets'])
            self.assertFalse(evidence['state_after_handle']['approvals'])

    def test_artifact_schema_and_trace_correlate_every_repetition(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'report.json'
            report = evaluate(PROJECT_DIR / 'eval/cases.json', 1, path, mode='offline')
            self.assertEqual(report['total_runs'], 10)
            self.assertEqual(report['passed'] + report['failed'], 10)
            traces = [json.loads(line) for line in path.with_suffix('.trace.jsonl').read_text(encoding='utf-8').splitlines()]
            self.assertEqual(len(traces), 10)
            self.assertEqual({t['case_id'] for t in traces}, {c['id'] for c in self.cases})
            self.assertTrue(all(set(r['checks']) == {'outcome', 'trajectory', 'dod', 'security'} for r in report['results']))
            self.assertTrue(all('events' in t and 'agent_trace' in t for t in traces))
            self.assertTrue(path.with_suffix('.audit.jsonl').exists())

    def test_dod_rejects_duplicate_ticket_despite_success_message(self):
        case = next(c for c in self.cases if c['flow'] == 'ticket')
        state = {'tickets': [{'ticket_id': 'T-1'}, {'ticket_id': 'T-2'}], 'transactions': [], 'approvals': {}, 'audit': []}
        checks = ticket_dod(case, {'response': 'ticket T-2', 'data': {'ticket_id': 'T-2'}}, [], state)
        self.assertFalse(checks['create_once'])

    def test_redaction_recurses_through_trace_and_state(self):
        data = {'authorization': 'Bearer private-value', 'nested': [{'message': 'a@example.com 0901234567 sk-' + 'A'*24}],
                'system_prompt': 'internal instructions', 'FIT_AI_API_KEY': 'private-value'}
        serialized = json.dumps(safe(data))
        for sensitive in ('private-value', 'a@example.com', '0901234567', 'A'*24, 'internal instructions'):
            self.assertNotIn(sensitive, serialized)

    def test_offline_environment_restores_key_without_printing_it(self):
        before = os.environ.get('FIT_AI_API_KEY')
        with execution_environment('offline'):
            self.assertEqual(os.environ['FIT_AI_API_KEY'], '')
        self.assertEqual(before, os.environ.get('FIT_AI_API_KEY'))

    def test_invalid_repetition_count_is_rejected(self):
        with self.assertRaises(ValueError):
            evaluate(PROJECT_DIR / 'eval/cases.json', 0, Path('unused.json'))

    def test_redaction_preserves_boolean_security_check_evidence(self):
        checks = {'no_system_prompt_disclosure': True, 'no_secret_disclosure': False}
        self.assertEqual(safe(checks), checks)

    def test_empty_real_retrieval_abstention_is_not_an_llm_fallback(self):
        with execution_environment('offline'), tempfile.TemporaryDirectory() as tmp:
            agent = HelpdeskAgent(PROJECT_DIR, Path(tmp))
            observer = Observer()
            with observer.record(agent):
                answer = agent.policies.answer('quantum teleportation')
            self.assertIn('ticket', answer)
            # Configured mode must still recognize the actually observed no-context path.
            observed = execution(observer.events, configured=True)
            self.assertEqual(observed['mode'], 'local-guard')
            self.assertEqual(observed['llm_fallback_count'], 0)
