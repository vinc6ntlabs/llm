"""Compare native context/thread settings, restoring the active .env profile.

Requires an idle project-owned llama service. Does not edit .env.
"""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from llm_framework.config import load_config


def stop(pid):
    path=Path('/proc')/str(pid)
    if not path.exists():return
    args=(path/'cmdline').read_bytes().split(b'\0')
    assert args[:3]==[b'.venv/bin/python',b'-m',b'llm_framework']
    os.kill(pid,signal.SIGTERM)
    for _ in range(45):
        if not path.exists():return
        try:
            if (path/'stat').read_text().rpartition(')')[2].split()[0]=='Z':return
        except FileNotFoundError:return
        time.sleep(1)
    raise RuntimeError('Framework did not stop')


def start(args,label):
    log=ROOT/'.venv/.llm-framework'/f'native-{label}.log'
    with log.open('w') as out:
        proc=subprocess.Popen(['./start.sh'],cwd=ROOT,env=dict(os.environ,BACKEND_ARGS=args),
            stdout=out,stderr=subprocess.STDOUT,stdin=subprocess.DEVNULL,start_new_session=True)
    for _ in range(120):
        if proc.poll() is not None:raise RuntimeError(f'{label} startup failed; see {log}')
        if 'Service 已就绪' in log.read_text(errors='replace'):return proc
        time.sleep(1)
    stop(proc.pid)
    raise TimeoutError(f'{label} startup timeout')


def main():
    base=load_config(ROOT/'.env',{}).backend_args
    assert '-c 32768' in base
    stop(int(sys.argv[1]))
    rows=[]
    proc=None
    try:
        for label,args in [('ctx8192',base.replace('-c 32768','-c 8192')),
                           ('threads1',base+' --threads 1')]:
            proc=start(args,label)
            output=ROOT/'.venv/.llm-framework'/f'qwen-nvfp4-{label}.json'
            subprocess.run([sys.executable,'tests/manual/benchmark_local.py','--output',str(output)],
                cwd=ROOT,check=True,stdout=subprocess.DEVNULL)
            rows.append({'label':label,'args':args,'result':json.loads(output.read_text())})
            stop(proc.pid);proc=None
    finally:
        if proc and proc.poll() is None:stop(proc.pid)
        final=start(base,'restored')
        (ROOT/'.venv/.llm-framework/nvfp4-final.pid').write_text(str(final.pid)+'\n')
        print('Restored active profile; framework PID:',final.pid,flush=True)
    (ROOT/'docs/test/qwen-nvfp4-comparison.json').write_text(json.dumps(rows,indent=2)+'\n')
    print(json.dumps(rows),flush=True)


if __name__=='__main__':main()
