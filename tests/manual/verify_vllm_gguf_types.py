"""Check actual tensor types against the installed GGUF plugin, without a server."""
import argparse
from collections import Counter
import json


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('model')
    args = parser.parse_args()
    from gguf import GGUFReader
    from vllm_gguf_plugin.quantization.utils import DEQUANT_TYPES, UNQUANTIZED_TYPES

    reader = GGUFReader(args.model)
    counts = Counter(t.tensor_type.name for t in reader.tensors)
    supported = {t.name for t in DEQUANT_TYPES | UNQUANTIZED_TYPES}
    missing = sorted(set(counts) - supported)
    print(json.dumps(dict(tensor_types=counts, unsupported=missing)))
    return 2 if missing else 0


if __name__ == '__main__':
    raise SystemExit(main())
