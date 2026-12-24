"""Run the native jesdga95/basalt server from the project environment."""
import sys
from pathlib import Path
from typing import Sequence

from llm_framework.backends.base import BackendArgsError, LaunchSpec
from llm_framework.config import PROJECT_ROOT


def select_basalt(paths: Sequence[str], args: Sequence[str]) -> list[str]:
    """Select one .basalt model pack from repository paths."""
    models = [path for path in paths if path.endswith('.basalt')]
    requested: list[str] = []
    for index, arg in enumerate(args):
        if arg in ('-m', '--model'):
            if index + 1 >= len(args):
                raise BackendArgsError('--model requires a repository-relative .basalt filename')
            requested.append(args[index + 1])
        elif arg.startswith('--model='):
            requested.append(arg.split('=', 1)[1])
    if len(requested) > 1:
        raise BackendArgsError('Specify --model only once')
    selected = requested[0] if requested else (models[0] if len(models) == 1 else None)
    if selected not in models:
        raise BackendArgsError('Select a .basalt file with BACKEND_ARGS=--model <repository-relative filename>')
    return [selected]


def _resolve_cvec_path(raw: str, root: Path, *, has_scale: bool) -> str:
    """Resolve relative control-vector path(s) to absolute paths before basalt serve chdirs."""
    resolved_items: list[str] = []
    for entry in raw.split(','):
        if has_scale and ':' in entry:
            file_part, scale_part = entry.rsplit(':', 1)
        else:
            file_part, scale_part = entry, None
        path = Path(file_part)
        if not path.is_absolute():
            path = (root / path).resolve()
        if not path.is_file():
            raise BackendArgsError(
                f'Missing control vector file: {path}; run scripts/install_basalt.sh to fetch it'
            )
        resolved_items.append(f'{path}:{scale_part}' if scale_part is not None else str(path))
    return ','.join(resolved_items)


class BasaltAdapter:
    name = 'basalt'
    requirements = ()  # Native binary + isolated server venv: scripts/install_basalt.sh.

    def select_download_set(self, paths: Sequence[str], backend_args: Sequence[str]) -> list[str]:
        return select_basalt(paths, backend_args)

    def launch_spec(self, model_dir: Path, model_id: str, port: int,
                    backend_args: Sequence[str]) -> LaunchSpec:
        executable = Path(sys.executable).parent / 'basalt'
        if not executable.is_file():
            raise BackendArgsError('Missing .venv/bin/basalt; run scripts/install_basalt.sh first')
        paths = sorted(path.relative_to(model_dir).as_posix() for path in model_dir.rglob('*.basalt'))
        selected = select_basalt(paths, backend_args)[0]

        args: list[str] = []
        index = 0
        while index < len(backend_args):
            arg = backend_args[index]
            if arg in ('-m', '--model'):
                index += 2
                continue
            if arg.startswith('--model='):
                index += 1
                continue
            if arg in ('--control-vector-scaled', '--control-vector'):
                if index + 1 >= len(backend_args):
                    raise BackendArgsError(f'{arg} requires a file path')
                resolved = _resolve_cvec_path(
                    backend_args[index + 1], PROJECT_ROOT, has_scale=(arg == '--control-vector-scaled')
                )
                args.extend([arg, resolved])
                index += 2
                continue
            if arg.startswith('--control-vector-scaled='):
                val = arg.split('=', 1)[1]
                resolved = _resolve_cvec_path(val, PROJECT_ROOT, has_scale=True)
                args.append(f'--control-vector-scaled={resolved}')
                index += 1
                continue
            if arg.startswith('--control-vector='):
                val = arg.split('=', 1)[1]
                resolved = _resolve_cvec_path(val, PROJECT_ROOT, has_scale=False)
                args.append(f'--control-vector={resolved}')
                index += 1
                continue
            args.append(arg)
            index += 1

        argv = [str(executable), 'serve', str(model_dir / selected), *args,
                '--health-loading', '503', '--alias', model_id,
                '--host', '127.0.0.1', '--port', str(port)]
        return LaunchSpec(argv=argv, upstream_model=model_id, health_path='/health')
