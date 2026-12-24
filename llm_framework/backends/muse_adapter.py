"""Run the native stort0/muse server from the project environment."""
import sys
from pathlib import Path
from typing import Sequence

from llm_framework.backends.base import BackendArgsError, LaunchSpec


def select_muse(paths: Sequence[str], args: Sequence[str]) -> list[str]:
    """Select one .muse model pack from repository paths."""
    models = [path for path in paths if path.endswith('.muse')]
    requested: list[str] = []
    for index, arg in enumerate(args):
        if arg in ('-m', '--model'):
            if index + 1 >= len(args):
                raise BackendArgsError('--model requires a repository-relative .muse filename')
            requested.append(args[index + 1])
        elif arg.startswith('--model='):
            requested.append(arg.split('=', 1)[1])
    if len(requested) > 1:
        raise BackendArgsError('Specify --model only once')
    selected = requested[0] if requested else (models[0] if len(models) == 1 else None)
    if selected not in models:
        raise BackendArgsError('Select a .muse file with BACKEND_ARGS=--model <repository-relative filename>')
    return [selected]


class MuseAdapter:
    name = 'muse'
    requirements = ()  # Native binary: scripts/install_muse.sh.

    def select_download_set(self, paths: Sequence[str], backend_args: Sequence[str]) -> list[str]:
        return select_muse(paths, backend_args)

    def launch_spec(self, model_dir: Path, model_id: str, port: int,
                    backend_args: Sequence[str]) -> LaunchSpec:
        executable = Path(sys.executable).parent / 'muse'
        if not executable.is_file():
            raise BackendArgsError('Missing .venv/bin/muse; run scripts/install_muse.sh first')
        paths = sorted(path.relative_to(model_dir).as_posix() for path in model_dir.rglob('*.muse'))
        selected = select_muse(paths, backend_args)[0]
        args: list[str] = []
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
                '--serve', '--served-model-name', model_id,
                '--host', '127.0.0.1', '--port', str(port)]
        return LaunchSpec(argv=argv, upstream_model=model_id, health_path='/health')
