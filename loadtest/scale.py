"""Isolated horizontal scaling matrix; no production compose/env/volumes."""
import argparse, copy, json, time
from pathlib import Path
from loadtest import run as base
from loadtest.summarize import summarize
ROOT=base.ROOT

def configure(nodes, mode, directory):
    raw=json.loads(base.command([*ORIGINAL,"config","--format","json"],capture_output=True).stdout)
    quota=2/nodes if mode=='fixed' else 2
    backend=copy.deepcopy(raw['services']['backend'])
    override={'services':{},'networks':{}}
    names=['backend']+['backend'+str(i) for i in range(2,nodes+1)]
    for name in names:
        item=copy.deepcopy(backend);item['cpus']=quota
        # Memory also fixed in the fixed-CPU series to avoid a hidden memory benefit.
        item['mem_limit']=int(512*1024**2/nodes) if mode=='fixed' else 512*1024**2
        override['services'][name]=item
        base.LIMITS[name]=quota
    nginx=(ROOT/'frontend/nginx.conf').read_text()
    nginx=nginx.replace('server backend:8000 resolve;', '\n'.join('server '+name+':8000 resolve max_fails=1 fail_timeout=3s;' for name in names))
    nginx=nginx.replace('proxy_next_upstream off;', 'proxy_next_upstream off;\n            add_header X-Scale-Upstream $upstream_addr always;')
    (directory/'nginx.conf').write_text(nginx,encoding='utf-8')
    prom=(ROOT/'loadtest/prometheus.yml').read_text().replace('["backend:9100"]',json.dumps([name+':9100' for name in names]))
    (directory/'prometheus.yml').write_text(prom,encoding='utf-8')
    override['services']['frontend']={'volumes':[{'type':'bind','source':str(directory/'nginx.conf'),'target':'/etc/nginx/nginx.conf','read_only':True}], 'depends_on':{name:{'condition':'service_healthy'} for name in names}}
    override['services']['prometheus']={'volumes':[{'type':'bind','source':str(directory/'prometheus.yml'),'target':'/etc/prometheus/prometheus.yml','read_only':True}]}
    file=directory/'override.json';file.write_text(json.dumps(override),encoding='utf-8')
    base.COMPOSE=ORIGINAL+['-f',str(file)]
    base.validate_config()
    return names,quota

ORIGINAL=base.COMPOSE.copy()
def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--duration',type=int,default=30);parser.add_argument('--warmup',type=int,default=10)
    parser.add_argument('--repeats',type=int,default=1)
    parser.add_argument('--case', choices=['fixed-1','fixed-2','fixed-3','added-2','added-3'], help='Run one independent resource experiment; abort stops all VUs in that experiment')
    args=parser.parse_args()
    if min(args.duration,args.warmup,args.repeats)<1:parser.error('positive durations required')
    stamp=time.strftime('scale-%Y%m%d-%H%M%S');root=base.RESULTS/stamp;root.mkdir(parents=True)
    meta={'status':'running','duration':args.duration,'warmup':args.warmup,'repeats':args.repeats,'results':[],'case':args.case}
    try:
        base.compose('build','backend','frontend')
        cases=[(args.case.split('-')[0],int(args.case.split('-')[1]))] if args.case else [('fixed',1),('fixed',2),('fixed',3),('added',2),('added',3)]
        for mode,nodes in cases:
            for repeat in range(1,args.repeats+1):
                for vus in [10,50,100]:
                    base.compose('down','--remove-orphans',capture_output=True)
                    folder=root/f'{mode}-n{nodes}-r{repeat}-vu{vus}';folder.mkdir()
                    base.LIMITS={k:v for k,v in base.LIMITS.items() if not k.startswith('backend')}
                    names,quota=configure(nodes,mode,folder)
                    print(folder.name,flush=True)
                    base.compose('up','-d','--wait','--wait-timeout','120',capture_output=True)
                    base.sample_resources()
                    deadline=time.monotonic()+30
                    while True:
                        try:
                            targets=base.query('up{job=~"fastapi|postgres|loadtest-resources"}')
                            if len(targets)==nodes+2 and all(float(t['value'][1])==1 for t in targets) and base.scalar('pg_up')==1:break
                        except (OSError,RuntimeError):pass
                        if time.monotonic()>deadline:raise RuntimeError('Monitoring readiness failed')
                        time.sleep(2)
                    base.run_k6(folder,10,args.warmup,'warmup')
                    window=base.run_k6(folder,vus,args.duration,'measured')
                    base.capture(folder,window)
                    report=summarize(folder)
                    report.update(mode=mode,nodes=nodes,vus=vus,backend_cpu_total=nodes*quota)
                    samples=[json.loads(line) for line in (folder/'measured-resources.jsonl').read_text().splitlines()]
                    cores=[sum(v['cpu_ratio']*quota for k,v in s['services'].items() if k in names) for s in samples]
                    report['backend_cpu_avg_cores']=sum(cores)/len(cores)
                    report['backend_cpu_total_pct']=report['backend_cpu_avg_cores']/(nodes*quota)*100
                    report['per_backend']={name:{'cpu_quota_avg_pct':sum(s['services'][name]['cpu_ratio'] for s in samples)/len(samples)*100,
                        'memory_max_bytes':max(s['services'][name]['memory_bytes'] for s in samples)} for name in names}
                    report['distribution']=base.query('sum by(instance)(studio_http_requests_total{job="fastapi"})')
                    (folder/'images.json').write_text(base.compose('images','--format','json',capture_output=True).stdout)
                    meta['results'].append(report);(root/'summary.json').write_text(json.dumps(meta,indent=2))
        meta['status']='completed'
    except BaseException as error:
        meta.update(status='aborted',reason=str(error));base.stop_k6();raise
    finally:
        try:
            meta['host']=json.loads(base.command(['docker','info','--format','{"cpus":{{.NCPU}},"memory_bytes":{{.MemTotal}}}'],capture_output=True).stdout)
            (root/'summary.json').write_text(json.dumps(meta,indent=2),encoding='utf-8')
        finally:
            base.compose('down','--remove-orphans',capture_output=True)
            print('Test resources removed. Results:',root,flush=True)
if __name__=='__main__':main()
