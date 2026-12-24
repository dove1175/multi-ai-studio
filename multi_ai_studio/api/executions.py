"""Public safe execution state; explicit stale interruption, never retry."""
from uuid import UUID,uuid4
from fastapi import APIRouter,Request,Response
from fastapi.responses import StreamingResponse
import json
from multi_ai_studio.services.distributed import acquire,replay,status,interrupt
from multi_ai_studio.domain.exceptions import ExecutionConflictError,StorageConnectionError
router=APIRouter()

def begin(request,room,payload,path,response=None):
    request_id=payload.request_id or uuid4()
    if response is not None:
        response.headers['X-Studio-Request-ID']=str(request_id);response.headers['Cache-Control']='no-store'
    try:claim,old=acquire(request.app.state.repository,room,request_id,payload,path)
    except ExecutionConflictError as exc:
        if not exc.request_id:exc.request_id=str(request_id)
        raise
    return claim,old,request_id

def replay_stream(repo,room,row,request_id,extra=None):
    result=replay(repo,room,row)
    events=[{'type':'meeting_started','execution_order':[m.agent_id for m in result.messages]},
            {'type':'meeting_completed',**result.model_dump(mode='json'),**(extra or {})}]
    content=''.join('data: '+json.dumps({'request_id':str(request_id),'sequence':i+1,**event})+'\n\n' for i,event in enumerate(events))
    return StreamingResponse(iter([content]),media_type='text/event-stream',headers={'Cache-Control':'no-store','X-Studio-Replayed':'true','X-Studio-Request-ID':str(request_id)})

def pg_repo(request):
    from multi_ai_studio.repositories.postgres import PostgresConversationRepository
    repo=request.app.state.repository
    if not isinstance(repo,PostgresConversationRepository):raise StorageConnectionError('Execution ledger requires postgres')
    return repo

@router.get('/conversations/{conversation_id}/executions/{request_id}')
def execution_status(conversation_id:UUID,request_id:UUID,request:Request,response:Response):
    response.headers["Cache-Control"]="no-store"
    return status(pg_repo(request),str(conversation_id),request_id)

@router.post('/conversations/{conversation_id}/executions/{request_id}/interrupt')
def confirm_interrupted(conversation_id:UUID,request_id:UUID,request:Request,response:Response):
    response.headers["Cache-Control"]="no-store"
    return interrupt(pg_repo(request),str(conversation_id),request_id)
