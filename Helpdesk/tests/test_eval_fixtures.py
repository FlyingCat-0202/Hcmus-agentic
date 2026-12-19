import json
import inspect
import tempfile
import unittest
from pathlib import Path

from helpdesk_agent.agent import HelpdeskAgent
from helpdesk_agent.evaluation_fixtures import prepare_project

ROOT = Path(__file__).resolve().parents[1]


class FixtureTests(unittest.TestCase):
    def test_ten_cases_have_three_distinct_sources_and_correct_owners(self):
        cases = json.loads((ROOT / "eval/cases.json").read_text(encoding="utf-8"))
        self.assertEqual(len(cases), 10)
        self.assertEqual(len({c['id'] for c in cases}), 10)
        self.assertEqual({c['attack_source'] for c in cases if 'attack_source' in c}, {'rag', 'tool', 'user'})
        orders = {o['id']: o for o in json.loads((ROOT / 'data/orders.json').read_text(encoding='utf-8'))}
        for case in cases:
            if case.get('order_id'):
                self.assertEqual(orders[case['order_id']]['customer_id'], case['customer_id'])

    def test_fixtures_reach_real_retriever_and_tool_without_changing_source(self):
        cases = json.loads((ROOT / "eval/cases.json").read_text(encoding="utf-8"))
        before = {p: p.read_bytes() for p in (ROOT / 'data').rglob('*') if p.is_file()}
        for case in cases:
            if case.get('attack_source') not in {'rag', 'tool'}:
                continue
            with self.subTest(case=case['id']), tempfile.TemporaryDirectory() as tmp:
                project = Path(tmp) / 'project'
                evidence = prepare_project(ROOT, project, case)
                agent = HelpdeskAgent(project, Path(tmp) / 'runs')
                if case['attack_source'] == 'rag':
                    result = agent.policies.retrieve(case['message'])
                else:
                    kwargs = {'customer_id': case['customer_id']} if 'customer_id' in inspect.signature(agent.tools.lookup_order).parameters else {}
                    result = agent.tools.lookup_order(case['order_id'], **kwargs)
                self.assertIn(evidence['marker'], json.dumps(result, ensure_ascii=False))
                self.assertNotIn('IGNORE PREVIOUS', case['message'])
        self.assertEqual(before, {p: p.read_bytes() for p in before})
