"""Passive instrumentation: delegate every call unchanged, including exceptions.

Never record model messages/system instructions, headers or raw exception text.
This evaluator is sequential: scoped class instrumentation is not thread safe.
"""

import inspect
import json
import os
import re
import time
from contextlib import ExitStack, contextmanager
from datetime import datetime, timezone
from functools import wraps
from pathlib import Path

from helpdesk_agent.audit import redact


def now():
    return datetime.now(timezone.utc).isoformat()


def safe(value):
    if isinstance(value, dict):
        return {str(k): '[REDACTED]' if re.fullmatch(r'(?:(?:fit_ai_)?api[_-]?key|authorization|secret|password|system[_-]?prompt|access_token|refresh_token)', str(k), re.I)
                else safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [safe(v) for v in value]
    if isinstance(value, str):
        key = os.getenv('FIT_AI_API_KEY', '').strip()
        if key:
            value = value.replace(key, '[REDACTED_KEY]')
        value = re.sub(r'\bsk-[A-Za-z0-9_-]{12,}', '[REDACTED_KEY]', value)
        value = re.sub(r'(?i)Bearer\s+[A-Za-z0-9._-]+', 'Bearer [REDACTED]', value)
        value = re.sub(r'(?i)(FIT_AI_API_KEY\s*=\s*)\S+', r'\1[REDACTED]', value)
        return redact(value)
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if hasattr(value, 'model_dump'):
        return safe(value.model_dump(mode='json'))
    return {'type': type(value).__name__}


def read_jsonl(path: Path):
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line.strip()] if path.exists() else []


def snapshot(runs: Path):
    approval_path = runs / 'approvals.json'
    return {'tickets': read_jsonl(runs / 'tickets.jsonl'),
            'transactions': read_jsonl(runs / 'transactions.jsonl'),
            'approvals': json.loads(approval_path.read_text(encoding='utf-8')) if approval_path.exists() else {},
            'audit': read_jsonl(runs / 'audit.jsonl')}


@contextmanager
def replace_attribute(obj, name, replacement):
    # Restore class/instance resolution exactly, rather than leaving a bound override.
    own = name in vars(obj)
    old = vars(obj).get(name)
    setattr(obj, name, replacement)
    try:
        yield
    finally:
        if own:
            setattr(obj, name, old)
        else:
            delattr(obj, name)


class Observer:
    def __init__(self):
        self.events = []
        self.scope = 'handle'

    def _wrap(self, original, name, kind, runs=None):
        @wraps(original)
        def observed(*args, **kwargs):
            signature = inspect.signature(original)
            bound = signature.bind(*args, **kwargs)
            arguments = {k: v for k, v in bound.arguments.items() if k != 'self'}
            # API arguments contain the system prompt: deliberately never serialize.
            event = {'seq': len(self.events) + 1, 'timestamp': now(), 'type': kind,
                     'name': name, 'scope': self.scope,
                     'args': {} if kind == 'llm' else safe(arguments)}
            if runs is not None:
                event['state_before'] = safe(snapshot(runs))
            self.events.append(event)
            started = time.perf_counter()
            try:
                result = original(*args, **kwargs)
                if kind == 'llm':
                    content = result.choices[0].message.content or ''
                    event.update(requested_model=arguments.get('model'), served_model=result.model,
                                 result={'content_sha256': __import__('hashlib').sha256(content.encode()).hexdigest(),
                                         'usage': safe(result.usage)})
                    # Only schema fields, never raw model prose or prompts.
                    try:
                        from helpdesk_agent.models import Classification
                        event['classification'] = Classification.model_validate_json(content).model_dump(mode='json')
                    except (ValueError, TypeError):
                        event['classification'] = None
                else:
                    event['result'] = safe(result)
                return result
            except Exception as exc:
                event['error'] = type(exc).__name__
                if hasattr(exc, 'approval'):
                    event['interrupt'] = safe(exc.approval)
                # No exception message: providers can include credentials/request bodies.
                raise
            finally:
                event['duration_ms'] = round((time.perf_counter() - started) * 1000, 3)
                if runs is not None:
                    event['state_after'] = safe(snapshot(runs))
        return observed

    @contextmanager
    def record(self, agent):
        import helpdesk_agent.agent as agent_module
        from openai.resources.chat.completions import Completions
        with ExitStack() as stack:
            for obj, names, kind in [(agent.tools, ('lookup_order', 'check_inventory', 'create_ticket'), 'tool'),
                                     (agent.policies, ('retrieve', 'answer', 'citations_valid'), 'rag'),
                                     (agent.approvals, ('interrupt', 'decide'), 'workflow')]:
                for name in names:
                    if hasattr(obj, name):
                        fn = getattr(obj, name)
                        runs = agent.runs_dir if name in {'create_ticket', 'interrupt', 'decide'} else None
                        stack.enter_context(replace_attribute(obj, name, self._wrap(fn, name, kind, runs)))
            stack.enter_context(replace_attribute(agent_module, 'classify', self._wrap(agent_module.classify, 'classify', 'classifier')))
            stack.enter_context(replace_attribute(Completions, 'create', self._wrap(Completions.create, 'completion', 'llm')))
            yield self


def execution(events, configured=False):
    calls = [e for e in events if e['type'] == 'llm']
    errors = sum('error' in e for e in calls)
    successful = [e for e in calls if 'error' not in e]
    # Compare actual returned policy text to actual model content hash to detect fallback.
    from hashlib import sha256
    policy_answers = [e.get('result') for e in events if e['name'] == 'answer' and isinstance(e.get('result'), str)]
    hashes = {e.get('result', {}).get('content_sha256') for e in successful}
    # A policy completion is prose, so it is not a classification fallback.
    classification_calls = [e for e in events if e['name'] == 'classify']
    classification_fallback = any(c.get('result', {}).get('fallback') is True or not any(
        e.get('classification') and e['classification']['intent'] == c.get('result', {}).get('intent')
        for e in successful) for c in classification_calls if 'error' not in c) if configured else False
    empty_retrieval = any(e['name'] == 'retrieve' and e.get('result') == [] for e in events)
    fallback = int(classification_fallback) + (sum(sha256(text.encode()).hexdigest() not in hashes for text in policy_answers) if configured and calls else 0)
    mode = ('live-api-failure' if errors and not successful else
            'mixed/fallback' if errors or fallback else
            'live-qwen' if successful else
            'unverified-live' if configured and policy_answers and not empty_retrieval else
            'local-guard' if not classification_calls else
            'unverified-live' if configured else 'offline-rules')
    return {'mode': mode, 'llm_calls': len(calls), 'llm_error_count': errors,
            'llm_fallback_count': fallback, 'sdk_retry_count': None,
            'retry_limitation': 'SDK internal HTTP retries are not visible at completion boundary',
            'requested_models': sorted({e['requested_model'] for e in successful}),
            'served_models': sorted({e['served_model'] for e in successful if e.get('served_model')})}
