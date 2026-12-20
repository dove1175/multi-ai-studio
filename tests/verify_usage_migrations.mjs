/** In-memory PostgreSQL (PGlite) SQL validation. No network, credentials or operating DB.
 * PGLITE_MODULE=file:///.../@electric-sql/pglite/dist/index.js node tests/verify_usage_migrations.mjs
 */
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
const { PGlite } = await import(process.env.PGLITE_MODULE || '@electric-sql/pglite');
const db = new PGlite();
const migration=async(name)=>db.exec((await readFile(new URL('../multi_ai_studio/repositories/sql/'+name,import.meta.url),'utf8')).replaceAll('{schema}','usage_test'));
try {
  for(const name of ['001_init.sql','002_court.sql','003_annals.sql'])await migration(name);
  await db.exec("INSERT INTO usage_test.conversations (conversation_id,version,created_at) VALUES ('legacy',0,now()),('saved',3,now());");
  const saved={appointments:[{office_id:'ijo',provider_id:'mock',model_name:'mock-v1',system_prompt:'preserve this exact JSON'}],execution_order:['ijo'],auto_summary:false};
  await db.query('INSERT INTO usage_test.court_configs (conversation_id,version,config) VALUES ($1,7,$2)', ['saved',saved]);
  await db.exec("INSERT INTO usage_test.messages (conversation_id,message_id,ordinal,turn_version,role,content,agent_id,provider_id,model_name,prompt_tokens,completion_tokens,created_at) VALUES ('saved','old-ai',1,1,'assistant','historical','ijo','gemini','historic-model',12,8,now()), ('legacy','old-mock',1,1,'assistant','Mock','ijo','mock','mock-v1',999,999,now());");
  await migration('004_usage.sql');
  const snapshot=async()=>({
    courts:(await db.query('SELECT * FROM usage_test.court_configs ORDER BY conversation_id')).rows,
    calls:(await db.query('SELECT * FROM usage_test.usage_calls ORDER BY call_id')).rows,
    messages:(await db.query('SELECT * FROM usage_test.messages ORDER BY conversation_id,ordinal')).rows,
  });
  const first=await snapshot();
  assert.deepEqual(first.courts.find(item=>item.conversation_id==='saved').config,saved);
  assert.equal(first.courts.find(item=>item.conversation_id==='saved').version,7);
  assert.deepEqual(first.courts[0].config.execution_order,['yeonguijeong','jwauijeong']);
  assert.equal(first.courts[0].config.appointments.length,10);
  assert.equal(first.calls.length,1);
  assert.equal(first.calls[0].record.prompt_tokens,12);
  assert.equal(first.calls[0].record.reasoning_tokens,null);
  assert.equal(first.messages.length,2);
  await migration('004_usage.sql');assert.deepEqual(await snapshot(),first,'migration must be idempotent');
  await db.exec("INSERT INTO usage_test.conversations (conversation_id,version,created_at) VALUES ('new',0,now());");
  await migration('004_usage.sql');
  assert.equal((await db.query("SELECT * FROM usage_test.court_configs WHERE conversation_id='new'")).rows.length,0,'new rooms keep empty application default');
  await db.query('INSERT INTO usage_test.usage_blocks (account_scope,record) VALUES ($1,$2)', ['school:timely',{reason:'quota_exhausted',reset_at:null}]);
  await migration('004_usage.sql');
  assert.equal((await db.query('SELECT count(*) AS n FROM usage_test.usage_blocks')).rows[0].n,1,'departure survives restart');
  console.log('PASS: PostgreSQL SQL syntax, 2× idempotence, old explicit/implicit settings preserved, historical actual usage backfill, Mock exclusion, new-room default, persistent departure. (PGlite, not operating PostgreSQL)');
} finally {await db.close();}
