"""Select repository-relative GGUF weights for native engine adapters."""
import re
from pathlib import PurePosixPath
from typing import Sequence

from llm_framework.backends.base import BackendArgsError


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

