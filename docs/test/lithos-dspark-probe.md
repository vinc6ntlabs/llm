# Lithos DSpark direct-loading experiment

The user requested a DSpark startup attempt while retaining the 9B target.
The published Lithos repository has safetensors shards and no GGUF. The saved
probe invokes the native server with `draft-dspark` and `--spec-draft-hf` pointing
to that actual repository. It does not fabricate or rename weights.

An initial parallel GPU probe exhausted the remaining VRAM while duplicating
the target. That failure does not establish draft incompatibility. The final
probe runs on CPU, uses a temporary loopback port, 512 context and no projector
or warmup. It leaves the existing 32K multimodal DFlash service unchanged.

Observed final result: exit code 1, `loading draft model ''`, followed by
`failed to load draft model, ''`. The native repository resolver did not yield
a loadable local draft path. This is a direct-loading failure, not a test of
converted Lithos tensors, inference compatibility or numerical correctness.
No draft weights were downloaded. The original backend still reports 32768
context after the experiment.

Reproduce using the project Python:

```sh
.venv/bin/python tests/manual/probe_lithos_dspark.py \
  --model /path/to/cached/Qwen3.8-9B-NVFP4.gguf \
  --output /tmp/lithos-dspark-probe.json
```

Static checkpoint evidence is separate: the published feature projection is
5120 by 25600 and requests target layers 5, 19, 33, 47, 61. The current target
is 4096 wide with 32 layers. General speculative decoding does not require
equal target/draft layer counts or widths; this trained feature interface is
the specific issue. Conversion or adapting the feature interface remains
untested. CPU probe and Python syntax checks pass; git diff --check passes.
