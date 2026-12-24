"""Durable HITL snapshots; phase result and state are committed together."""
import copy
from time import perf_counter
from datetime import datetime, UTC
from psycopg import sql
from psycopg.types.json import Jsonb
from multi_ai_studio.repositories.postgres import PostgresConversationRepository
from multi_ai_studio.domain.exceptions import ConversationConflictError, ConversationNotFoundError

class WorkflowStore:

    def __init__(self, repo):
        self.repo = repo
        self.pg = isinstance(repo, PostgresConversationRepository)
        if not self.pg:
            with repo._lock:
                if not hasattr(repo, '_workflows'):
                    repo._workflows = {}
                    repo._workflow_calls = {}

    def create(self, room, key, record):
        self.repo.get(room)
        if self.pg:
            with self.repo._transaction() as c:
                c.execute(sql.SQL('INSERT INTO {}.workflows(workflow_id,conversation_id,record) VALUES(%s,%s,%s) ON CONFLICT DO NOTHING').format(self.repo._schema), (key, room, Jsonb(record)))
        else:
            with self.repo._lock:
                self.repo._workflows.setdefault(key, {'workflow_id': key, 'conversation_id': room, 'version': 0, 'record': copy.deepcopy(record), 'created_at':datetime.now(UTC)})
        return self.get(room, key)

    def get(self, room, key):
        if self.pg:
            with self.repo._transaction() as c:
                row = c.execute(sql.SQL('SELECT workflow_id,conversation_id,version,record,created_at FROM {}.workflows WHERE workflow_id=%s AND conversation_id=%s').format(self.repo._schema), (key, room)).fetchone()
                observations = c.execute(sql.SQL('SELECT request_id,state,observations FROM {}.executions WHERE workflow_id=%s ORDER BY created_at').format(self.repo._schema), (key,)).fetchall()
        else:
            with self.repo._lock:
                row = copy.deepcopy(self.repo._workflows.get(key))
                observations = copy.deepcopy(self.repo._workflow_calls.get(key, []))
        if not row or row['conversation_id'] != room:
            raise ConversationNotFoundError('Workflow does not exist.')
        return {**copy.deepcopy(row['record']), 'workflow_id': str(row['workflow_id']), 'version': row['version'], 'created_at':row.get('created_at'), 'attempts': observations}

    def list(self, room):
        if self.pg:
            with self.repo._transaction() as c:
                rows = c.execute(sql.SQL('SELECT workflow_id FROM {}.workflows WHERE conversation_id=%s ORDER BY created_at DESC, workflow_id ASC LIMIT 20').format(self.repo._schema), (room,)).fetchall()
            ids = [str(row['workflow_id']) for row in rows]
        else:
            with self.repo._lock:
                rows = sorted(self.repo._workflows.values(), key=lambda row: (-(row.get('created_at') or datetime(1970,1,1,tzinfo=UTC)).timestamp(), row['workflow_id']))
                ids = [row['workflow_id'] for row in rows if row['conversation_id']==room][:20]
        return [self.get(room, key) for key in ids]

    def attach(self, key, claim):
        if self.pg:
            with self.repo._transaction() as c:
                c.execute(sql.SQL("UPDATE {}.executions SET workflow_id=%s WHERE request_id=%s AND owner=%s AND state='running'").format(self.repo._schema), (key, claim.request_id, claim.owner))

    def observe(self, key, claim, observation):
        if self.pg:
            with self.repo._transaction() as c:
                row = c.execute(sql.SQL("UPDATE {}.executions SET observations=observations||%s WHERE request_id=%s AND owner=%s AND state='running' RETURNING request_id").format(self.repo._schema), (Jsonb([observation]), claim.request_id, claim.owner)).fetchone()
                if not row:
                    raise ConversationConflictError('Execution ownership changed.')
        else:
            with self.repo._lock:
                self.repo._workflow_calls.setdefault(key, []).append({'request_id': None, 'state': 'observed', 'observations': [observation]})

class PhaseRepository:

    def __init__(self, store, key, room, version, record, stage, source, config):
        self.store, self.key, self.room, self.version = (store, key, room, version)
        self.record, self.stage, self.source, self.config = (record, stage, source, config)
        self.started = perf_counter()

    def __getattr__(self, name):
        return getattr(self.source, name)

    def get_court(self, _):
        return self.config

    def check(self, conn):
        row = conn.execute(sql.SQL('SELECT version FROM {}.workflows WHERE workflow_id=%s FOR UPDATE').format(self.store.repo._schema), (self.key,)).fetchone()
        if not row or row['version'] != self.version:
            raise ConversationConflictError('Workflow changed; review again.')

    def updated(self, messages, turn_version):
        record = copy.deepcopy(self.record)
        record['stage'] = self.stage
        record.setdefault('outputs', {})[self.stage] = [m.message_id for m in messages if m.role.value == 'assistant']
        record['turn_version'] = turn_version
        record.setdefault('phase_metrics', {})[self.stage] = {'server_elapsed_ms': (perf_counter() - self.started) * 1000}
        return record

    def commit(self, conn, messages, turn_version):
        conn.execute(sql.SQL('UPDATE {}.workflows SET record=%s,version=version+1 WHERE workflow_id=%s AND version=%s').format(self.store.repo._schema), (Jsonb(self.updated(messages, turn_version)), self.key, self.version))

    def append_messages(self, room, messages, **kwargs):
        if self.store.pg:
            return self.source.append_messages(room, messages, **kwargs, workflow=self)
        with self.store.repo._lock:
            old = self.store.repo._workflows[self.key]
            if old['version'] != self.version:
                raise ConversationConflictError('Workflow changed; review again.')
            saved = self.source.append_messages(room, messages, **kwargs)
            old.update(version=self.version + 1, record=self.updated(messages, saved.version))
            return saved

def decide(store, room, key, version, decision):
    record = store.get(room, key)
    if record['version'] != version or record['stage'] not in ['final_review', 'single_review']:
        raise ConversationConflictError('Review the final result before deciding.')
    record = {k: v for k, v in record.items() if k not in ('workflow_id', 'version', 'attempts', 'created_at')}
    record.update(stage='decided', king_decision=decision)
    if store.pg:
        with store.repo._transaction() as c:
            row = c.execute(sql.SQL('UPDATE {}.workflows SET record=%s,version=version+1 WHERE workflow_id=%s AND conversation_id=%s AND version=%s RETURNING workflow_id').format(store.repo._schema), (Jsonb(record), key, room, version)).fetchone()
            if not row:
                raise ConversationConflictError('Workflow changed; review again.')
    else:
        with store.repo._lock:
            old = store.repo._workflows[key]
            if old['version'] != version:
                raise ConversationConflictError('Workflow changed; review again.')
            old.update(version=version + 1, record=record)
    return store.get(room, key)


def review_plan(store, room, key, version, *, tasks=None, rejection=None, note=''):
    """Human-only CAS edit/rejection; cannot race a global execution claim."""
    from multi_ai_studio.services.orchestration import apply_tasks

    def updated(state):
        if state['version'] != version or state['stage'] != 'plan_review':
            raise ConversationConflictError('Review current plan first')
        record = {k:copy.deepcopy(v) for k,v in state.items() if k not in ('workflow_id','version','attempts','created_at')}
        audit = {'action':'reject' if rejection is not None else 'edit', 'at':datetime.now(UTC).isoformat(), 'previous_tasks':copy.deepcopy(record['tasks']), 'previous_dependencies':copy.deepcopy(record.get('task_dependencies',{})), 'notes':rejection if rejection is not None else note}
        if rejection is not None:
            if not rejection.strip():raise ValueError('Rejection reason required')
            record.update(stage='rejected', rejection_reason=rejection.strip())
        else:
            apply_tasks(record,tasks)
        record.setdefault('plan_reviews',[]).append(audit)
        return record

    if store.pg:
        with store.repo._transaction() as c:
            c.execute(sql.SQL('SELECT conversation_id FROM {}.conversations WHERE conversation_id=%s FOR UPDATE').format(store.repo._schema),(room,))
            active=c.execute(sql.SQL("SELECT request_id FROM {}.executions WHERE conversation_id=%s AND state='running'").format(store.repo._schema),(room,)).fetchone()
            if active:raise ConversationConflictError('An execution is already accepted')
            row=c.execute(sql.SQL('SELECT version,record FROM {}.workflows WHERE workflow_id=%s AND conversation_id=%s FOR UPDATE').format(store.repo._schema),(key,room)).fetchone()
            if not row:raise ConversationNotFoundError('Workflow does not exist')
            record=updated({**row['record'],'version':row['version']})
            c.execute(sql.SQL('UPDATE {}.workflows SET record=%s,version=version+1 WHERE workflow_id=%s').format(store.repo._schema),(Jsonb(record),key))
    else:
        with store.repo._lock:
            record=updated(store.get(room,key))
            store.repo._workflows[key].update(record=record,version=version+1)
    return store.get(room,key)
