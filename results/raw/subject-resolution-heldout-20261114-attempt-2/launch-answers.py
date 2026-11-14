# Answer phase creates no database clones; retain128MiB floor for at most72 small responses.
# The 1GiB floor applied before generating/extracting/cloning contexts; all contexts are now frozen.
from pathlib import Path
import subprocess,fcntl,time,shutil
EXTRA=Path('/private/tmp/hermes-revision-workspace/target/debug/.cargo-lock')
KNOWN=[Path('/Users/shuruheel/Code/mindgraph/mindgraph-rs/target/debug/.cargo-lock'),Path('/Users/shuruheel/Code/mindgraph/mindgraph-rs/target/release/.cargo-lock'),Path('/private/tmp/mnestic-timing-diagnostics-target-20261114/release/.cargo-lock')]
def handoff(held,extra):
 for path,handle in held:
  if path!=extra:handle.close()
def main():
 start=time.monotonic();tries=0
 while time.monotonic()-start<1200:
  held=[]
  try:
   for path in [EXTRA,*KNOWN]:
    if path.exists():
     handle=path.open('r+');held.append((path,handle));fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
   procs=subprocess.check_output(['ps','-axo','comm'],text=True).splitlines()
   if any(Path(p.strip()).name in {'rustc','clang','clang++','keyed_txtime_timing'} for p in procs):raise BlockingIOError('native workload')
   if shutil.disk_usage('/private/tmp').free<128*1024**2:raise BlockingIOError('disk below128MiB')
   handoff(held,EXTRA)
   print('Build-free execution window acquired',flush=True)
   return subprocess.call(['python3','/Users/shuruheel/Code/mindgraph/.worktrees/cmb/cogmembench/results/raw/subject-resolution-heldout-20261114-attempt-2/execution-driver.py','answer'])
  except BlockingIOError:
   tries+=1
   if tries%6==1:print('Waiting for native builds or disk headroom; no benchmark dispatch',flush=True)
  finally:
   for _,handle in held:handle.close()
  time.sleep(10)
 raise SystemExit('No safe execution window within twenty minutes; no benchmark dispatch')
if __name__=='__main__':raise SystemExit(main())
