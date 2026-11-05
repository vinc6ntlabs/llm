"""Install pinned static FFmpeg tools inside .venv for llama.cpp video input."""
import gzip
import hashlib
import platform
from pathlib import Path
import shutil
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
DIGESTS = {
    'ffmpeg': 'bfe8a8fc511530457b528c48d77b5737527b504a3797a9bc4866aeca69c2dffa',
    'ffprobe': '25d9b6ccb05e3d9de9e04e31e2506d8dd7f9f0418981965ac6df12e8d3afd067',
}


def main():
    if platform.system() != 'Linux' or platform.machine() != 'x86_64':
        raise RuntimeError('This pinned media bundle supports Linux x86_64 only')
    target = ROOT/'.venv/.llm-framework/ffmpeg-b6.1.1'
    target.mkdir(parents=True, exist_ok=True)
    for name, digest in DIGESTS.items():
        archive = target/(name+'.gz')
        if not archive.exists() or hashlib.sha256(archive.read_bytes()).hexdigest()!=digest:
            url=f'https://github.com/eugeneware/ffmpeg-static/releases/download/b6.1.1/{name}-linux-x64.gz'
            with urllib.request.urlopen(url, timeout=60) as src, archive.open('wb') as dst:
                shutil.copyfileobj(src,dst)
        assert hashlib.sha256(archive.read_bytes()).hexdigest()==digest
        with gzip.open(archive,'rb') as src, (target/name).open('wb') as dst:
            shutil.copyfileobj(src,dst)
        (target/name).chmod(0o755)
        link=ROOT/'.venv/bin'/name
        link.unlink(missing_ok=True)
        link.symlink_to(target/name)
        print('Installed',name,flush=True)


if __name__ == '__main__':
    main()
