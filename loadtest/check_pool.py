"""Execute only inside the isolated test backend, after measured load ends."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier
from multi_ai_studio.database.config import PostgresSettings
from multi_ai_studio.repositories.postgres import PostgresConversationRepository
from multi_ai_studio.domain.models import Message, Role
from multi_ai_studio.domain.exceptions import ConversationConflictError, StorageConnectionError, StorageTransactionError
s=PostgresSettings(host="postgres",database="studio_loadtest",user="loadtest",password="loadtest-local-only",schema_name="loadtest",connect_timeout=1)
r=PostgresConversationRepository(s,pool_size=2)
try:
    room=r.create()
    try:
        with r._transaction() as c:
            c.execute("UPDATE loadtest.conversations SET title='must roll back' WHERE conversation_id=%s",(room.conversation_id,))
            c.execute("SELECT 1/0")
    except StorageTransactionError:pass
    else:raise AssertionError("Expected rollback")
    assert r.get(room.conversation_id).title==""
    gate=Barrier(2)
    def append():
        gate.wait()
        try:r.append_messages(room.conversation_id,(Message(role=Role.USER,content="concurrent mock"),),expected_version=0);return 'saved'
        except ConversationConflictError:return 'conflict'
    with ThreadPoolExecutor(2) as ex:
        assert sorted(ex.map(lambda _:append(),range(2)))==['conflict','saved']
    assert len(r.get(room.conversation_id).messages)==1
    with r._pool.connection() as a, r._pool.connection() as b:
        try:r.check_connection()
        except StorageConnectionError:pass
        else:raise AssertionError("Expected bounded pool timeout")
    r.check_connection()
    stats=r._pool.get_stats();assert stats['pool_size']<=2
    print("PASS: transaction rollback, one-writer version conflict, bounded acquisition timeout, recovery and reuse",stats)
finally:r.close()
assert r._pool.closed
print("PASS: pool closed")
