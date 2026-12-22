"""Run inside isolated loadtest backend only; never reads dotenv."""
import cProfile, io, json, pstats, time, sys
from multi_ai_studio.database.config import PostgresSettings
from multi_ai_studio.repositories.postgres import PostgresConversationRepository
from multi_ai_studio.domain.models import Message, Role
settings=PostgresSettings(host="postgres",database="studio_loadtest",user="loadtest",password="loadtest-local-only",schema_name="loadtest")
repo=PostgresConversationRepository(settings, pool_size=10 if "--pooled" in sys.argv else 0)
repo.initialize_schema()
def workload():
    for _ in range(200):
        room=repo.create()
        repo.get(room.conversation_id)
        repo.append_messages(room.conversation_id,(Message(role=Role.USER,content="Mock profile"),),expected_version=0)
        repo.get(room.conversation_id)
        repo.list_conversations(limit=20,offset=0)
profile=cProfile.Profile(timer=time.process_time)
start=time.perf_counter(); cpu=time.process_time();profile.runcall(workload)
print(json.dumps({"wall_seconds":time.perf_counter()-start,"cpu_seconds":time.process_time()-cpu}))
out=io.StringIO();pstats.Stats(profile,stream=out).sort_stats('cumulative').print_stats(28);print(out.getvalue())
with repo._transaction() as conn:
    for query in ["SELECT c.conversation_id,c.version,c.created_at,c.title,(SELECT count(*) FROM loadtest.messages m WHERE m.conversation_id=c.conversation_id) AS message_count FROM loadtest.conversations c ORDER BY c.created_at DESC,c.conversation_id ASC LIMIT 20 OFFSET 0", "SELECT * FROM loadtest.messages WHERE conversation_id=(SELECT conversation_id FROM loadtest.conversations LIMIT 1) ORDER BY ordinal"]:
        print(json.dumps(conn.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) "+query).fetchone(),default=str))
if hasattr(repo,"close"):repo.close()
