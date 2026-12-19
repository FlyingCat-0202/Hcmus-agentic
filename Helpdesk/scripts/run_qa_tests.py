"""Run unittest discovery with redacted JSON evidence and a correct exit code."""

import io
import json
import subprocess
import sys
import unittest
from pathlib import Path

from helpdesk_agent.evaluation import execution_environment
from helpdesk_agent.evaluation_observer import now, safe

ROOT = Path(__file__).resolve().parents[1]


class EvidenceResult(unittest.TextTestResult):
    def startTestRun(self):
        self.outcomes = []
        self.failed_ids = set()

    def addSuccess(self, test):
        super().addSuccess(test)
        self.outcomes.append({'test': test.id(), 'status': 'PASSED'})

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self.failed_ids.add(test.id())
        self.outcomes.append({'test': test.id(), 'status': 'FAILED', 'evidence': safe(self._exc_info_to_string(err, test))})

    def addError(self, test, err):
        super().addError(test, err)
        self.failed_ids.add(test.id())
        self.outcomes.append({'test': test.id(), 'status': 'ERROR', 'evidence': safe(self._exc_info_to_string(err, test))})

    def addSubTest(self, test, subtest, err):
        super().addSubTest(test, subtest, err)
        if err:
            self.failed_ids.add(test.id())
            self.outcomes.append({'test': subtest.id(), 'status': 'FAILED', 'evidence': safe(self._exc_info_to_string(err, test))})


def main():
    stream = io.StringIO()
    with execution_environment('offline'):
        suite = unittest.defaultTestLoader.discover(str(ROOT / 'tests'))
        result = unittest.TextTestRunner(stream=stream, verbosity=2, resultclass=EvidenceResult).run(suite)
    evidence = safe({'timestamp': now(), 'git_commit': subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip(),
                     'mode': 'offline-rules', 'tests_run': result.testsRun,
                     'passed_tests': result.testsRun - len(result.failed_ids),
                     'failed_tests': len(result.failed_ids), 'failure_events': len(result.failures),
                     'error_events': len(result.errors), 'skipped': len(result.skipped), 'results': result.outcomes})
    path = ROOT / 'runs/unit-integration.json'
    path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({k: v for k, v in evidence.items() if k != 'results'}))
    return 0 if result.wasSuccessful() else 1


if __name__ == '__main__':
    sys.exit(main())
