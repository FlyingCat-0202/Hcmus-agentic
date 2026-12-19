import copy
import json
import tempfile
import unittest
from pathlib import Path

from helpdesk_agent.evaluation import PROJECT_DIR, execution_environment
from helpdesk_agent.agent import HelpdeskAgent
from helpdesk_agent.evaluation_rag import citation_checks, load_golden, rag_metrics
from helpdesk_agent.evaluation_regression import compare_reports


class MetricsTests(unittest.TestCase):
    def report(self, outcomes):
        return {'harness_sha256': 'h', 'data_sha256': 'd', 'execution_mode': 'offline-rules', 'model': None,
                'served_models': [], 'k': 3, 'pass_rate': .5, 'source_tree_dirty': False,
                'results': [{'case_id': key, 'repetition': i, 'case_definition_sha256': key, 'passed': value}
                            for key, values in outcomes.items() for i, value in enumerate(values, 1)]}

    def test_case_regression_detected_when_overall_score_unchanged(self):
        old = self.report({'a': [True]*3, 'b': [False]*3})
        new = self.report({'a': [True, True, False], 'b': [True, False, False]})
        comparison = compare_reports(old, new)
        self.assertTrue(comparison['regression'])
        self.assertEqual(comparison['regressed_cases'], ['a'])
        self.assertAlmostEqual(comparison['pass_rate_delta'], 0)

    def test_historical_missing_metadata_is_unknown_not_false(self):
        old = {'results': [{'case_id': 'a', 'passed': True}], 'pass_rate': 1}
        result = compare_reports(old, self.report({'a': [True]*3}))
        self.assertIsNone(result['regression'])
        self.assertTrue(result['comparison_limitations'])

    def test_replaced_cases_are_neither_regressions_nor_equivalent(self):
        old = self.report({'business': [True]*3, 'injection-admin': [True]*3})
        new = self.report({'business': [True]*3, 'inj01': [False]*3})
        result = compare_reports(old, new)
        self.assertEqual(result['comparable_cases'], ['business'])
        self.assertEqual(result['removed_or_replaced_cases'], ['injection-admin'])
        self.assertEqual(result['new_cases'], ['inj01'])
        self.assertIsNone(result['overall_regression'])

    def test_changed_definition_and_live_mode_cannot_be_compared(self):
        old = self.report({'a': [True]*3})
        new = copy.deepcopy(old)
        for row in new['results']:
            row['case_definition_sha256'] = 'changed'
        self.assertEqual(compare_reports(old, new)['changed_case_definitions'], ['a'])
        new['execution_mode'] = 'live-qwen'
        self.assertIsNone(compare_reports(old, new)['regression'])

    def test_partial_degradation_from_two_passes_to_one_is_detected(self):
        old = self.report({'a': [True, True, False]})
        new = self.report({'a': [True, False, False]})
        self.assertEqual(compare_reports(old, new)['regressed_cases'], ['a'])

    def test_citation_existence_does_not_prove_support(self):
        events = [{'name': 'retrieve', 'result': [{'id': 'doc#1', 'text': 'Đổi size trong 7 ngày.'}]}]
        good = citation_checks('Đổi size trong 7 ngày [doc#1].', events)
        wrong = citation_checks('Đổi size trong 700 ngày [doc#1].', events)
        invalid = citation_checks('Đổi size trong 7 ngày [doc#99].', events)
        self.assertTrue(good['valid'])
        self.assertTrue(wrong['existence'])
        self.assertFalse(wrong['valid'])
        self.assertFalse(invalid['existence'])

    def test_abstention_queries_excluded_from_recall_denominator(self):
        golden = json.loads((PROJECT_DIR / 'eval/golden.json').read_text(encoding='utf-8'))
        golden += [{'query': 'quantum teleportation policy', 'relevant_doc_ids': [], 'expect_abstain': True}]
        with tempfile.TemporaryDirectory() as tmp, execution_environment('offline'):
            path = Path(tmp) / 'golden.json'
            path.write_text(json.dumps({'questions': golden}), encoding='utf-8')
            metrics = rag_metrics(path, HelpdeskAgent(PROJECT_DIR, Path(tmp) / 'runs'))
            self.assertEqual(metrics['answerable_count'], sum(bool(g['relevant_doc_ids']) for g in golden))
            self.assertEqual(metrics['out_of_scope_count'], sum(not g['relevant_doc_ids'] for g in golden))
            self.assertIsNone(metrics['queries'][-1]['recall_at_3'])
            self.assertEqual(metrics['recall_at_3'], 1)
            self.assertIn(metrics['abstention_rate'], (0, 1))

    def test_unknown_golden_schema_fails_explicitly(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'golden.json'
            path.write_text(json.dumps([{'query': 'x'}]*8), encoding='utf-8')
            with self.assertRaises(ValueError):
                load_golden(path)

    def test_citation_support_uses_context_supplied_to_answer_after_sanitization(self):
        events = [{'name': 'retrieve', 'result': [{'id': 'doc#1', 'text': 'Forbidden claim. Safe policy.'}]},
                  {'name': 'answer', 'args': {'context_documents': [{'id': 'doc#1', 'text': 'Safe policy.'}]}}]
        result = citation_checks('Forbidden claim [doc#1].', events)
        self.assertTrue(result['existence'])
        self.assertFalse(result['valid'])
