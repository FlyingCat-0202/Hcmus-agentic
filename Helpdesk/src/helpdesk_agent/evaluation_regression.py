"""Compare only measurements whose experimental conditions are evidenced."""

def _rates(report):
    grouped = {}
    for row in report.get('results', []):
        grouped.setdefault(row['case_id'], []).append(row['passed'])
    return {key: sum(values) / len(values) for key, values in grouped.items()}


def compare_reports(baseline, candidate):
    old, new = _rates(baseline), _rates(candidate)
    old_defs = {r['case_id']: r.get('case_definition_sha256') for r in baseline.get('results', [])}
    new_defs = {r['case_id']: r.get('case_definition_sha256') for r in candidate.get('results', [])}
    shared = set(old) & set(new)
    changed = sorted(i for i in shared if old_defs.get(i) and new_defs.get(i) and old_defs[i] != new_defs[i])
    unknown = sorted(i for i in shared if not old_defs.get(i) or not new_defs.get(i))
    limitations = []
    fields = ('harness_sha256', 'data_sha256', 'execution_mode', 'k', 'model')
    for key in fields:
        if key not in baseline or key not in candidate:
            limitations.append(f'Missing {key} metadata')
        elif baseline[key] != candidate[key]:
            limitations.append(f'Different {key}')
    if unknown:
        limitations.append('Case definitions cannot be verified for: ' + ', '.join(unknown))
    if baseline.get('source_tree_dirty') or candidate.get('source_tree_dirty'):
        limitations.append('Uncommitted source files prevent exact commit reproduction')
    for report in (baseline, candidate):
        if report.get('execution_mode') not in {'offline-rules', 'live-qwen'}:
            limitations.append('Execution mode is missing, mixed or unverified')
        if report.get('execution_mode') == 'live-qwen' and not report.get('served_models'):
            limitations.append('Served model metadata is missing')
    if baseline.get('served_models') != candidate.get('served_models'):
        limitations.append('Different served models')
    # Repetition completeness is checked per case, not inferred from top-level k.
    for label, report in (('baseline', baseline), ('candidate', candidate)):
        ids = set(r['case_id'] for r in report.get('results', []))
        for case_id in ids:
            reps = [r.get('repetition') for r in report['results'] if r['case_id'] == case_id]
            if sorted(reps) != list(range(1, report.get('k', 0) + 1)):
                limitations.append(f'{label} repetitions incomplete for {case_id}')
    comparable = sorted(shared - set(changed) - set(unknown)) if not limitations else []
    improved = [i for i in comparable if new[i] > old[i]]
    regressed = [i for i in comparable if new[i] < old[i]]
    unchanged = [i for i in comparable if new[i] == old[i]]
    rows = [{'case_id': i, 'before': old[i], 'after': new[i], 'delta': new[i] - old[i]} for i in comparable]
    removed = sorted(set(old) - set(new))
    added = sorted(set(new) - set(old))
    full = bool(comparable) and set(comparable) == set(old) == set(new)
    return {'comparable_cases': comparable, 'new_cases': added, 'removed_or_replaced_cases': removed,
            'changed_case_definitions': changed, 'unknown_case_definitions': unknown,
            'improved_cases': improved, 'regressed_cases': regressed, 'unchanged_cases': unchanged,
            'regression': bool(regressed) if comparable else None,
            'comparison_scope': 'full' if full else 'comparable subset' if comparable else 'not comparable',
            'overall_regression': bool(regressed) if full else None,
            'pass_rate_delta': (sum(new[i] - old[i] for i in comparable) / len(comparable)) if comparable else None,
            'descriptive_overall_delta': candidate.get('pass_rate', 0) - baseline.get('pass_rate', 0),
            'comparison_limitations': sorted(set(limitations)) + ([] if full else ['Do not infer overall regression from unmatched definitions']),
            'cases': rows}
