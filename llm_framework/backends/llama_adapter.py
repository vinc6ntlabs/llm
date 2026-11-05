"""Run the native llama.cpp server from the project environment."""
import re
import sys
from pathlib import Path, PurePosixPath
from typing import Sequence

from llm_framework.backends.base import BackendArgsError
from llm_framework.backends.base import LaunchSpec


def select_gguf(paths: Sequence[str], args: Sequence[str]) -> list[str]:
    """Select one quantization, including all shards when it is split."""
    models = [path for path in paths if path.endswith('.gguf')
              and not PurePosixPath(path).name.startswith('mmproj')]
    requested = []
    for index, arg in enumerate(args):
        if arg in ('-m', '--model'):
            if index + 1 >= len(args):
                raise BackendArgsError('--model requires a repository-relative GGUF filename')
            requested.append(args[index + 1])
        elif arg.startswith('--model='):
            requested.append(arg.split('=', 1)[1])
    if len(requested) > 1:
        raise BackendArgsError('Specify --model only once')
    selected = requested[0] if requested else (models[0] if len(models) == 1 else None)
    if selected not in models:
        raise BackendArgsError('Select a GGUF with BACKEND_ARGS=--model <repository-relative filename>')
    match = re.fullmatch(r'(.*)-\d{5}-of-(\d{5})\.gguf', selected)
    if match:
        prefix, count = match.groups()
        shards = [f'{prefix}-{i:05d}-of-{count}.gguf' for i in range(1, int(count) + 1)]
        if not all(path in models for path in shards):
            raise BackendArgsError('The selected GGUF shard set is incomplete')
        return shards
    return [selected]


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
