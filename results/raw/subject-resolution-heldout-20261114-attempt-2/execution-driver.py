"""Local execution driver; stage calls use the checked manifest, never bypass guards."""
from pathlib import Path
import json,os,sys,secrets,subprocess,time,fcntl,contextlib
base=Path('/Users/shuruheel/Code/mindgraph/.worktrees/cmb/cogmembench')
sys.path.insert(0,str(base))
from cogmembench.experiments.subject_runner import checked_manifest,http,answer_request,context_file
from cogmembench.experiments.subject_resolution import HELDOUT_SEEDS,execution_order,digest
root=base/'results/raw/subject-resolution-heldout-20261114-attempt-2';manifest=root/'manifest.json';m=checked_manifest(manifest)
# The shared $3 approval includes prior attempts. Refuse an absent/mutated carry-forward.
carry_rows=[json.loads(line) for line in (root/'spend.jsonl').read_text().splitlines()]
expected={'kind':'reserve','id':'call-0000','category':'embedding','world':HELDOUT_SEEDS[0],'bound':75,'retry':False}
assert expected in carry_rows and not any(r.get('id')=='call-0000' and r['kind']=='settle' for r in carry_rows), 'missing carry-forward reservation'
env={k:os.environ[k] for k in ('PATH','HOME','TMPDIR','SSL_CERT_FILE') if k in os.environ};env['SUBJECT_LOCAL_TOKEN']=secrets.token_urlsafe(32)
if os.environ.get('OPENROUTER_API_KEY'):env['OPENROUTER_API_KEY']=os.environ['OPENROUTER_API_KEY']
if not env.get('OPENROUTER_API_KEY'):
 for p in [Path('/Users/shuruheel/Code/mindgraph/.env'),Path('/Users/shuruheel/Code/mindgraph/cogmembench/.env')]:
  if p.exists():
   for line in p.read_text().splitlines():
    k,sep,v=line.partition('=')
    if sep and k.strip().removeprefix('export ')=='OPENROUTER_API_KEY':env['OPENROUTER_API_KEY']=v.strip().strip('"').strip("'")
if not env.get('OPENROUTER_API_KEY'):raise SystemExit('Missing upstream credential; no request made')
gateway_env=dict(env);env.pop('OPENROUTER_API_KEY')
# Retain a build-free interval without killing or modifying other sessions.
locks=[]
for name in ['/Users/shuruheel/Code/mindgraph/mindgraph-rs/target/debug/.cargo-lock','/Users/shuruheel/Code/mindgraph/mindgraph-rs/target/release/.cargo-lock','/private/tmp/mnestic-timing-diagnostics-target-20261114/release/.cargo-lock']:
 p=Path(name)
 if p.exists():
  f=p.open('r+');fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB);locks.append(f)
procs=subprocess.check_output(['ps','-axo','comm'],text=True).splitlines()
if any(Path(p.strip()).name in {'rustc','clang','clang++','keyed_txtime_timing'} for p in procs):raise SystemExit('Competing native workload; no benchmark started')
cmd=[sys.executable,str(base/'scripts/subject-resolution.py')]
def stage(name,seed=None,arm=None):
 d=root if seed is None else root/str(seed)
 args=cmd+[name,'--manifest',str(manifest),'--directory',str(d)]
 if seed is not None:args+=['--seed',str(seed)]
 if arm is not None:args+=['--arm',arm]
 log=root/(f'{name}-{seed}-{arm}.log')
 with log.open('x') as f:
  ret=subprocess.call(args,cwd=base,env=env,stdout=f,stderr=subprocess.STDOUT)
 print(json.dumps(dict(stage=name,seed=seed,arm=arm,exit_code=ret)),flush=True)
 if ret:raise SystemExit(ret)
@contextlib.contextmanager
def gateway(phase,seed):
 config=dict(run_directory=str(root),ledger_path=m['ledger_path'],models=m['provider_rates'],reserve_microdollars=m['reserve_microdollars'],upstream_url=m['provider']['upstream_url'],upstream_key_env=m['provider']['upstream_key_env'],local_token_env=m['local_token_env'],phase=phase,world=seed)
 path=root/f'gateway-{phase}-{seed}.json';path.write_text(json.dumps(config,indent=2)+'\n')
 with (root/f'gateway-{phase}-{seed}.log').open('x') as log:
  proc=subprocess.Popen(cmd+['gateway','--manifest',str(manifest),'--directory',str(root),'--gateway-config',str(path)],cwd=base,env=gateway_env,stdout=log,stderr=subprocess.STDOUT)
  try:
   for _ in range(100):
    if proc.poll() is not None:raise RuntimeError('Gateway startup failed')
    try:
     status=http(m['gateway_url'],env['SUBJECT_LOCAL_TOKEN'],'/status')
     if status['phase']==phase and status['world']==seed:break
    except Exception:pass
    time.sleep(.1)
   else:raise RuntimeError('Gateway health timed out')
   yield
  finally:
   proc.terminate();proc.wait(timeout=10)
if sys.argv[1]=='prepare-contexts':
 with gateway('sentinel',HELDOUT_SEEDS[0]):
  for i,request in enumerate(json.loads((root/'sentinels.json').read_text())):
   response=http(m['gateway_url'],env['SUBJECT_LOCAL_TOKEN'],request['path'],request['body'])
   (root/f'sentinel-{i}.json').write_text(json.dumps(response,indent=2)+'\n')
   print(json.dumps(dict(sentinel=i,provider=response.get('provider'),usage=response.get('usage'))),flush=True)
 for seed in HELDOUT_SEEDS:stage('generate',seed)
 for seed in HELDOUT_SEEDS:
  with gateway('extraction',seed):stage('extract',seed)
  with gateway('read',seed):
   for arm in ['O','L','G','B','L*','missing_bridge','missing_decision','K','F']:stage('read',seed,arm)
  stage('mechanism',seed)
elif sys.argv[1]=='answer':
 bounds=[]
 for seed,arm,repeat in execution_order():
  public=json.loads((root/str(seed)/'public.json').read_text())
  context=json.loads(context_file(root,seed,arm).read_text())['context_text']
  body=answer_request(m,seed,context,public['events'][-1]['content'])
  bound=len(json.dumps(body,ensure_ascii=False).encode())+m['provider_rates'][m['reader_model']]['framing_token_allowance']
  limit=m['reservation_bounds']['full_input' if arm=='F' else 'filtered_input']
  if bound>limit:raise SystemExit('Pre-dispatch answer envelope failed; no answer sent')
  bounds.append(dict(seed=seed,arm=arm,repeat=repeat,input_bound=bound,limit=limit,body_sha256=digest(body)))
 with (root/'all-answer-bounds.json').open('x') as f:json.dump(bounds,f,indent=2)
 with gateway('answer',HELDOUT_SEEDS[0]):stage('answer')
 stage('report')
else:raise SystemExit('Unknown stage')
