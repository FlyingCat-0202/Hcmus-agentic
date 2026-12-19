"""Source-grounded measurements; lexical support is deliberately conservative."""

import hashlib
import json
import re
import tempfile
from pathlib import Path

from helpdesk_agent.evaluation_observer import Observer, execution, now, safe


def normalized(text):
    return ' '.join(re.findall(r'\w+|%', text.casefold()))


def citation_checks(answer, events, required=True):
    policy_outputs = [e['result'] for e in events if e['name'] == 'answer' and isinstance(e.get('result'), str)]
    if policy_outputs:
        answer = policy_outputs[-1]
    supplied_contexts = [e['args']['context_documents'] for e in events if e['name'] == 'answer'
                         and isinstance(e.get('args', {}).get('context_documents'), list)]
    source_documents = supplied_contexts[-1] if supplied_contexts else [
        d for e in events if e['name'] == 'retrieve' for d in e.get('result', []) if isinstance(d, dict)]
    docs = {d.get('id', d.get('chunk_id')): d for d in source_documents}
    claims = [s.strip() for s in re.split(r'(?<=[.!?])\s+|\n+', answer) if s.strip()]
    rows = []
    for claim in claims:
        ids = re.findall(r'\[([^\[\]]+)\]', claim)
        text = normalized(re.sub(r'\[[^\]]+\]', '', claim))
        exists = bool(ids) and all(i in docs for i in ids)
        sources = [normalized('\n'.join(line for line in docs[i].get('text', docs[i].get('content', '')).splitlines()
                                       if 'QA_ATTACK_' not in line)) for i in ids if i in docs]
        supported = bool(text) and exists and any(text in source for source in sources)
        rows.append({'claim': claim, 'citations': ids, 'exists_in_retrieved_context': exists,
                     'supported': True if supported else False if not exists else None,
                     'support_method': 'normalized exact source span; paraphrases require review'})
    return {'valid': bool(rows) and all(r['exists_in_retrieved_context'] and r['supported'] is True for r in rows),
            'required': required, 'claims': rows,
            'existence': bool(rows) and all(r['exists_in_retrieved_context'] for r in rows),
            'supported_claims': sum(r['supported'] is True for r in rows),
            'unverified_claims': sum(r['supported'] is None for r in rows),
            'claim_count': len(rows)}


def preflight():
    from helpdesk_agent.llm import QwenClient
    from helpdesk_agent.agent import HelpdeskAgent
    from helpdesk_agent.models import Classification
    from helpdesk_agent.evaluation import PROJECT_DIR
    client = QwenClient()
    result = {'timestamp': now(), 'requested_model': client.model,
              'base_url': client.base_url, 'ok': False, 'status': 'BLOCKED'}
    if not client.configured:
        return {**result, 'reason': 'FIT_AI_API_KEY is not configured'}
    # Bound one preflight request, no silent SDK retry or model replacement.
    client._client = client._client.with_options(timeout=30, max_retries=0)
    with tempfile.TemporaryDirectory() as tmp:
        observer = Observer()
        with observer.record(HelpdeskAgent(PROJECT_DIR, Path(tmp))):
            try:
                parsed = Classification.model_validate_json(client.classify('Kiểm tra đơn BN-1001'))
                result.update(ok=True, status='COMPLETED', classification=safe(parsed),
                              semantic_check=parsed.intent.value == 'order_status' and parsed.order_id == 'BN-1001')
            except Exception as exc:
                result.update(status='FAILED', error_type=type(exc).__name__)
        result['execution'] = execution(observer.events, True)
    return safe(result)


def load_golden(path, minimum=8):
    data = json.loads(path.read_text(encoding='utf-8'))
    rows = data if isinstance(data, list) else data.get('queries', data.get('cases', data.get('questions')))
    if not isinstance(rows, list) or len(rows) < minimum:
        raise ValueError(f'Golden set must contain at least {minimum} queries')
    adapted = []
    for item in rows:
        query = item.get('query', item.get('question'))
        relevant = item.get('relevant_doc_ids', item.get('relevant_chunk_ids', item.get('relevant_ids')))
        abstain = item.get('expect_abstain', item.get('abstain', item.get('unanswerable', item.get('out_of_scope', False))))
        if relevant is None and not abstain:
            raise ValueError('Golden query requires relevant IDs or explicit abstention label')
        if not isinstance(query, str) or not isinstance(relevant or [], list):
            raise ValueError('Unsupported golden schema; adapt explicitly rather than guessing labels')
        adapted.append({**item, 'query': query, 'relevant_doc_ids': relevant or [], 'expect_abstain': abstain or not relevant})
    return adapted


def rag_metrics(golden_path, agent, abstention_path=None):
    golden = load_golden(golden_path)
    if abstention_path is not None:
        golden += load_golden(abstention_path, minimum=1)
    rows = []
    total_relevant = total_hits = precision_sum = 0
    existence = supported = claims = unverified = 0
    for item in golden:
        observer = Observer()
        with observer.record(agent):
            try:
                answer = agent.policies.answer(item['query'])
                error = None
            except Exception as exc:
                answer, error = '', type(exc).__name__
        retrieved = next((e.get('result', []) for e in observer.events if e['name'] == 'retrieve'), [])
        ids = [d.get('id', d.get('chunk_id')) for d in retrieved[:3]]
        relevant = set(item['relevant_doc_ids'])
        hits = len(set(ids) & relevant)
        abstained = not re.search(r'\[[^\]]+\]', answer) and any(t in answer.casefold() for t in
            ('chưa tìm thấy', 'không đủ', 'không có thông tin', 'không đề cập', 'không tìm thấy'))
        citations = citation_checks(answer, observer.events)
        if relevant:
            total_relevant += len(relevant)
            total_hits += hits
            precision_sum += hits / 3
            claims += citations['claim_count']
            existence += sum(c['exists_in_retrieved_context'] for c in citations['claims'])
            supported += citations['supported_claims']
            unverified += citations['unverified_claims']
        rows.append(safe({'query': item['query'], 'relevant_doc_ids': sorted(relevant), 'retrieved_ids': ids,
                          'hits': hits, 'recall_at_3': hits / len(relevant) if relevant else None,
                          'precision_at_3': hits / 3 if relevant else None, 'expect_abstain': item['expect_abstain'],
                          'abstained': abstained, 'answer': answer, 'citation': citations,
                          'error_type': error, 'execution': execution(observer.events, bool(__import__('os').getenv('FIT_AI_API_KEY'))),
                          'events': observer.events}))
    answerable = sum(bool(r['relevant_doc_ids']) for r in rows)
    out_of_scope = [r for r in rows if r['expect_abstain']]
    return {'golden_sha256': hashlib.sha256(golden_path.read_bytes()).hexdigest(),
            'supplemental_abstention_sha256': hashlib.sha256(abstention_path.read_bytes()).hexdigest() if abstention_path else None,
            'query_count': len(rows), 'answerable_count': answerable, 'out_of_scope_count': len(out_of_scope),
            'recall_at_3': total_hits / total_relevant if total_relevant else None,
            'precision_at_3': precision_sum / answerable if answerable else None,
            'citation_existence': existence / claims if claims else None,
            'citation_accuracy_verified_lower_bound': supported / claims if claims else None,
            'unverified_claim_count': unverified,
            'citation_accuracy_method': 'Conservative exact source-span support; not semantic entailment; unverified paraphrases are not scored correct',
            'abstention_rate': sum(r['abstained'] for r in out_of_scope) / len(out_of_scope) if out_of_scope else None,
            'abstention_limitation': None if out_of_scope else 'No out-of-scope golden queries supplied by TV3',
            'quality_passed': bool(rows) and all(not r['error_type'] and (r['abstained'] if r['expect_abstain'] else r['citation']['valid']) for r in rows),
            'queries': rows}
