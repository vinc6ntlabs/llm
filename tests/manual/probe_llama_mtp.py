"""Test built-in or external MTP, then restore the active profile."""
import argparse
import json
from pathlib import Path
import resource
import shlex
import subprocess
import urllib.request

from compare_native import ROOT, start, stop
from llm_framework.config import load_config


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--draft', type=Path)
    parser.add_argument('--n-max', type=int, default=3)
    parser.add_argument('--output', type=Path, default=ROOT/'docs/test/llama-mtp.json')
    cli = parser.parse_args()
    if cli.draft:
        assert cli.draft.is_file()
    base = load_config(ROOT/'.env', {}).backend_args
    live = []
    for path in Path('/proc').glob('[0-9]*'):
        try:
            argv = (path/'cmdline').read_bytes().decode().strip('\0').split('\0')
            if argv[0] == str(ROOT/'.venv/bin/llama-server'):
                live.append((path, argv))
        except (OSError, UnicodeDecodeError):
            pass
    assert len(live) == 1, 'Need exactly one running project backend'
    path, argv = live[0]
    port = argv[argv.index('--port')+1]
    with urllib.request.urlopen(f'http://127.0.0.1:{port}/slots', timeout=5) as response:
        assert not any(slot['is_processing'] for slot in json.load(response)), 'Service is busy'
    parent = int(next(line.split()[1] for line in (path/'status').read_text().splitlines()
                      if line.startswith('PPid:')))
    args = shlex.split(base)
    for flag in ['--model-draft', '--spec-draft-n-max', '--spec-type']:
        index = args.index(flag)
        del args[index:index+2]
    args += ['--spec-type', 'draft-mtp', '--spec-draft-n-max', str(cli.n_max)]
    if cli.draft:
        args += ['--model-draft', str(cli.draft.absolute())]
    report = dict(backend_args=shlex.join(args), ready=False, active_env_modified=False)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    stop(parent)
    trial = None
    try:
        trial = start(shlex.join(args), 'mtp3-test')
        report['ready'] = True
        native_args = None
        for path in Path('/proc').glob('[0-9]*'):
            try:
                candidate = (path/'cmdline').read_bytes().decode().split('\0')
                if (candidate[0] == str(ROOT/'.venv/bin/llama-server') and
                        f'PPid:\t{trial.pid}\n' in (path/'status').read_text()):
                    native_args = candidate
                    break
            except (OSError, UnicodeDecodeError):
                pass
        assert native_args is not None
        output = cli.output.with_name(cli.output.stem+'-benchmark.json')
        subprocess.run([str(ROOT/'.venv/bin/python'), 'tests/manual/benchmark_llama_dflash.py',
                        '--port', native_args[native_args.index('--port')+1],
                        '--output', str(output), '--expect-dflash'], cwd=ROOT, check=True)
        subprocess.run([str(ROOT/'.venv/bin/python'), 'tests/manual/stress_local.py',
                        str(cli.output.with_name(cli.output.stem+'-stress.json'))], cwd=ROOT,
                       check=True, stdout=subprocess.DEVNULL)
        report['benchmark_and_stress_passed'] = True
    except (RuntimeError, TimeoutError) as error:
        report['startup_error'] = str(error)
    finally:
        if trial is not None:
            stop(trial.pid)
        log = ROOT/'.venv/.llm-framework/native-mtp3-test.log'
        report['log_tail'] = log.read_text(errors='replace')[-12000:]
        restored = start(base, 'restored-after-mtp')
        report['restored_framework_pid'] = restored.pid
        cli.output.write_text(json.dumps(report, indent=2)+'\n')
        print(json.dumps({k:v for k,v in report.items() if k != 'log_tail'}), flush=True)


if __name__ == '__main__':
    main()
