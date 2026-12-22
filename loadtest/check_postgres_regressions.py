"""Existing CI PostgreSQL suite in a temporary secret-free source copy."""
import json,os,shutil,subprocess,sys,tempfile,time,uuid
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def run(*args,**kwargs):return subprocess.run(args,check=True,text=True,encoding='utf-8',**kwargs)
def main():
 name='studio-distributed-pg-'+uuid.uuid4().hex[:10]
 try:
  run('docker','run','-d','--name',name,'--label','studio.test=distributed-regression','--cpus','1','--memory','512m','--tmpfs','/var/lib/postgresql/data:rw,size=256m','-p','127.0.0.1::5432','-e','POSTGRES_USER=court_test','-e','POSTGRES_DB=court_test','-e','POSTGRES_PASSWORD=court_test_only','postgres:16',capture_output=True)
  deadline=time.monotonic()+60
  while subprocess.run(['docker','exec',name,'pg_isready','-U','court_test','-d','court_test'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode:
   if time.monotonic()>deadline:raise RuntimeError('Disposable PostgreSQL readiness failed')
   time.sleep(1)
  port=run('docker','port',name,'5432/tcp',capture_output=True).stdout.strip().rsplit(':',1)[1]
  with tempfile.TemporaryDirectory(prefix='studio-distributed-pg-source-') as folder:
   stage=Path(folder).resolve()
   assert stage.name.startswith('studio-distributed-pg-source-') and not stage.is_relative_to(ROOT)
   for directory in ['multi_ai_studio','tests','monitoring','loadtest']:
    for source in (ROOT/directory).rglob('*'):
     if source.is_file() and source.suffix in ['.py','.sql']:
      target=stage/source.relative_to(ROOT);target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(source,target)
   env=dict(os.environ,STUDIO_CI_POSTGRES_PORT=port,PYTHONPATH=str(stage),PYTHONUTF8='1')
   result=subprocess.run([sys.executable,'-B','-m','tests.run_ci_postgres'],cwd=stage,env=env,text=True,encoding='utf-8',capture_output=True)
   log=ROOT/'loadtest/results/distributed-postgres-regression.log';log.write_text(result.stdout+result.stderr,encoding='utf-8')
   print((result.stdout+result.stderr)[-1800:]);return result.returncode
 finally:
  assert name.startswith('studio-distributed-pg-')
  run('docker','rm','-f',name,capture_output=True)
  print('Removed disposable regression DB.')
if __name__=='__main__':raise SystemExit(main())
