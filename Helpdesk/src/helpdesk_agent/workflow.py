"""Durable staff gate: LangGraph interrupt, SQLite checkpoints, idempotent writer.

The caller holds ApprovalStore's cross-process lock while invoking this graph.
The only business writer is executed after the persisted human decision.
"""

from contextlib import contextmanager
from pathlib import Path
from typing import Any, TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt


class ApprovalState(TypedDict, total=False):
    approval: dict[str, Any]
    decision: bool
    result: dict[str, Any]


class SQLiteCheckpoints:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)

    @contextmanager
    def open(self):
        # Each operation closes its connection, so state can be copied/reopened safely.
        with SqliteSaver.from_conn_string(str(self.path)) as saver:
            yield saver


class ApprovalWorkflow:
    def __init__(self, store):
        self.store = store
        self.checkpointer = SQLiteCheckpoints(store.path.parent / 'state' / 'approval-checkpoints.sqlite')

    def _graph(self, saver):
        def await_staff(state: ApprovalState):
            decision = interrupt({'approval': state['approval'], 'allowed_decisions': ['approve', 'reject']})
            if not isinstance(decision, bool):
                raise ValueError('Approval decision must be boolean')
            return {'decision': decision}

        def execute_action(state: ApprovalState):
            result = self.store._decide_locked(state['approval']['approval_id'], state['decision'])
            return {'result': result, 'approval': result.get('approval', state['approval'])}

        graph = StateGraph(ApprovalState)
        graph.add_node('await_staff', await_staff)
        graph.add_node('execute_action', execute_action)
        graph.add_edge(START, 'await_staff')
        graph.add_edge('await_staff', 'execute_action')
        graph.add_edge('execute_action', END)
        return graph.compile(checkpointer=saver)

    @staticmethod
    def _config(approval_id):
        return {'configurable': {'thread_id': approval_id}}

    def start(self, approval):
        with self.checkpointer.open() as saver:
            return self._graph(saver).invoke({'approval': approval}, self._config(approval['approval_id']))

    def snapshot(self, approval_id):
        with self.checkpointer.open() as saver:
            state = self._graph(saver).get_state(self._config(approval_id))
            return {'values': state.values, 'next': list(state.next),
                    'checkpoint_id': (state.config or {}).get('configurable', {}).get('checkpoint_id')}

    def resume(self, approval, approve):
        with self.checkpointer.open() as saver:
            graph = self._graph(saver)
            config = self._config(approval['approval_id'])
            state = graph.get_state(config)
            if not state.values:
                # Backward-compatible migration of a pending JSON approval.
                graph.invoke({'approval': approval}, config)
                state = graph.get_state(config)
            if 'decision' in state.values and state.values['decision'] != approve:
                return {'ok': False, 'error': 'Decision conflicts with saved checkpoint',
                        'hint': 'Resume the original staff decision.'}
            if not state.next:
                # Recover JSON persistence after a completed graph, without a second transaction.
                return self.store._decide_locked(approval['approval_id'], approve)
            resumed = graph.invoke(Command(resume=approve) if 'await_staff' in state.next else None, config)
            return resumed['result']
