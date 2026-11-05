"""Verify the project CUDA compiler, binary extensions, and GPU operations.

Run .venv/bin/python tests/manual/verify_runtime.py. No model service is started.
"""
import os
from pathlib import Path
import subprocess
import sys
import sysconfig
import tempfile


def main():
    subprocess.run([sys.executable, '-m', 'pip', 'check'], check=True)
    cuda = Path(sysconfig.get_path('purelib')) / 'nvidia' / 'cu13'
    os.environ['CUDA_HOME'] = str(cuda)
    os.environ['CUDA_PATH'] = str(cuda)
    os.environ['PATH'] = str(cuda / 'bin') + os.pathsep + os.environ['PATH']
    with tempfile.TemporaryDirectory(prefix='llm-cuda-') as directory:
        source = Path(directory) / 'check.cu'
        source.write_text('#include <cuda_runtime.h>\n#include <cuda_fp16.h>\n'
                          '#include <cuda_bf16.h>\n'
                          '__global__ void check(float* value) { *value = 1.0f; }\n')
        subprocess.run([str(cuda / 'bin' / 'nvcc'), '-arch=sm_120f', '-c',
                        str(source), '-o', str(source.with_suffix('.o'))], check=True)
    import torch
    import vllm._C_stable_libtorch
    import vllm._moe_C_stable_libtorch
    import vllm.third_party.deep_gemm
    from flashinfer.compilation_context import CompilationContext
    from flashinfer.jit.cpp_ext import get_cuda_version
    assert (12, '0f') in CompilationContext().TARGET_CUDA_ARCHS
    assert torch.cuda.get_device_capability() == (12, 0)
    value = torch.ones(16, device='cuda')
    assert (value + value).sum().item() == 32
    # Exercise a real FlashInfer JIT kernel, not only architecture detection.
    from flashinfer.sampling import sampling_from_probs
    result = sampling_from_probs(torch.tensor([[0., 1.]], device='cuda'))
    assert result.item() == 1
    torch.cuda.synchronize()
    print(f'PASS: torch {torch.__version__}, CUDA {torch.version.cuda}, '
          f'nvcc {get_cuda_version()}, vLLM/DeepGEMM imports and FlashInfer sampling')


if __name__ == '__main__':
    main()
