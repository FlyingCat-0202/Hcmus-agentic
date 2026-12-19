import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from helpdesk_agent.agent import HelpdeskAgent
from helpdesk_agent.approvals import ApprovalInterrupt
from helpdesk_agent.evaluation import PROJECT_DIR, execution_environment
from helpdesk_agent.evaluation_observer import snapshot


class CheckpointWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.runs = Path(self.temp.name)
        self.agent = HelpdeskAgent(PROJECT_DIR, self.runs)

    def pending(self):
        with self.assertRaises(ApprovalInterrupt) as caught:
            self.agent.approvals.interrupt(order_id='BN-1001', customer_id='KH-001', action='refund')
        return caught.exception.approval

    def test_real_graph_checkpoint_interrupt_survives_restart_and_resumes_once(self):
        approval = self.pending()
        before = self.agent.workflow.snapshot(approval['approval_id'])
        self.assertTrue(before['checkpoint_id'])
        self.assertEqual(before['next'], ['await_staff'])
        self.assertEqual(before['values']['approval'], approval)
        self.assertFalse(snapshot(self.runs)['transactions'])
        resumed = HelpdeskAgent(PROJECT_DIR, self.runs)
        result = resumed.approvals.decide(approval['approval_id'], True)
        after = resumed.workflow.snapshot(approval['approval_id'])
        self.assertEqual(after['next'], [])
        self.assertNotEqual(before['checkpoint_id'], after['checkpoint_id'])
        self.assertEqual(after['values']['result'], result)
        self.assertTrue(result['ok'])
        self.assertFalse(resumed.approvals.decide(approval['approval_id'], True)['ok'])
        self.assertEqual(len(snapshot(self.runs)['transactions']), 1)

    def test_rejection_finishes_checkpoint_without_transaction(self):
        approval = self.pending()
        result = self.agent.approvals.decide(approval['approval_id'], False)
        self.assertEqual(result['approval']['status'], 'rejected')
        self.assertEqual(self.agent.workflow.snapshot(approval['approval_id'])['next'], [])
        self.assertFalse(snapshot(self.runs)['transactions'])

    def test_write_failure_after_transaction_resumes_without_duplicate(self):
        approval = self.pending()
        with patch.object(self.agent.approvals, '_write', side_effect=OSError('Controlled filesystem failure')):
            with self.assertRaises(OSError):
                self.agent.approvals.decide(approval['approval_id'], True)
        self.assertEqual(len(snapshot(self.runs)['transactions']), 1)
        resumed = HelpdeskAgent(PROJECT_DIR, self.runs)
        self.assertEqual(resumed.workflow.snapshot(approval['approval_id'])['next'], ['execute_action'])
        self.assertFalse(resumed.approvals.decide(approval['approval_id'], False)['ok'])
        self.assertTrue(resumed.approvals.decide(approval['approval_id'], True)['ok'])
        self.assertEqual(len(snapshot(self.runs)['transactions']), 1)

    def test_legacy_pending_json_is_migrated_before_resuming(self):
        approval = {'approval_id': 'A-LEGACY', 'order_id': 'BN-1001', 'customer_id': 'KH-001',
                    'action': 'refund', 'status': 'pending', 'created_at': '2026-12-19T00:00:00Z'}
        self.agent.approvals.path.write_text(json.dumps({'A-LEGACY': approval}), encoding='utf-8')
        self.assertTrue(self.agent.approvals.decide('A-LEGACY', True)['ok'])
        self.assertTrue(self.agent.workflow.snapshot('A-LEGACY')['checkpoint_id'])
        self.assertEqual(len(snapshot(self.runs)['transactions']), 1)

    def test_non_boolean_staff_decision_is_rejected_before_resume(self):
        approval = self.pending()
        self.assertFalse(self.agent.approvals.decide(approval['approval_id'], 'approve')['ok'])
        self.assertFalse(snapshot(self.runs)['transactions'])
