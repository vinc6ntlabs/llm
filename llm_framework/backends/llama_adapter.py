"""Run the native llama.cpp server from the project environment."""
import sys
from pathlib import Path
from typing import Sequence

from llm_framework.backends.base import BackendArgsError
from llm_framework.backends.base import LaunchSpec
from llm_framework.backends.gguf import select_gguf


class LlamaAdapter:
    name = 'llama'
    requirements = ()  # Native binary: scripts/install_llama.sh.

    def select_download_set(self, paths, backend_args):
        return select_gguf(paths, backend_args)

    def launch_spec(self, model_dir: Path, model_id: str, port: int,
                    backend_args: Sequence[str]) -> LaunchSpec:
        executable = Path(sys.executable).parent / 'llama-server'
        if not executable.is_file():
            raise BackendArgsError('Missing .venv/bin/llama-server; run scripts/install_llama.sh first')
        paths = [path.relative_to(model_dir).as_posix() for path in model_dir.rglob('*.gguf')]
        selected = select_gguf(paths, backend_args)[0]
        args = []
        skip = False
        for arg in backend_args:
            if skip:
                skip = False
                continue
            if arg in ('-m', '--model'):
                skip = True
            elif not arg.startswith('--model='):
                args.append(arg)
        argv = [str(executable), *args, '--model', str(model_dir / selected),
                '--alias', model_id, '--host', '127.0.0.1', '--port', str(port)]
        return LaunchSpec(argv=argv, upstream_model=model_id)
