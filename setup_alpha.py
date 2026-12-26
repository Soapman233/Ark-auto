"""Install optional non-commercial AlphaArk 0.3.1 inference dependencies locally."""
import argparse
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request

BASE = Path(__file__).resolve().parent / '.runtime'
ROOT = BASE / 'alpha'
SOURCE = 'https://codeload.github.com/Archettto/alpha-ark/tar.gz/refs/tags/v0.3.1'
RELEASE = 'https://github.com/Archettto/alpha-ark/releases/download/v0.3.1/'
ASSETS = {
    'source.tgz': (None, '0bbf0c2402073fe36865f659cda83f6466cef54fb2d047a6c7d1c931a72d63fa'),
    'econ-v0.3.1': (904947150, 'bb2f8abaf42d01757da0d2415dad76da78fa77188a2cc0dfcc4f9372c853b82d'),
    'econ-v0.3.1.json': (904947132, 'b64b91aad4e715c2234b2abe6691124f7758ac757077980a92ee06dbd1fc7de6'),
    'placement-v0.2.0.pt': (904947134, 'b5784964118a66db122afc436fba0849502b654c4b9832cf8330fe92deebf162')
}


def acquire(name, dst, offline):
    asset, checksum = ASSETS[name]
    if dst.exists() and hashlib.sha256(dst.read_bytes()).hexdigest() == checksum:
        return
    if offline:
        shutil.copyfile(offline / name, dst)
    else:
        urls = [RELEASE + name, f'https://api.github.com/repos/Archettto/alpha-ark/releases/assets/{asset}'] if asset else [SOURCE]
        for attempt in range(6):
            try:
                request = urllib.request.Request(urls[attempt % len(urls)], headers={'Accept':'application/octet-stream'})
                with urllib.request.urlopen(request, timeout=90) as source, dst.open('wb') as out:
                    shutil.copyfileobj(source, out)
                break
            except OSError:
                if attempt == 5:
                    raise
                time.sleep(attempt+1)
    if hashlib.sha256(dst.read_bytes()).hexdigest() != checksum:
        raise SystemExit(f'{name} 校验失败，未安装')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--offline', type=Path, help='local directory with source.tgz and release weights')
    parser.add_argument('--economy-only', action='store_true')
    opts = parser.parse_args()
    BASE.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=BASE) as directory:
        tmp = Path(directory)
        for name in ASSETS:
            if name.endswith('.pt') and opts.economy_only:
                continue
            acquire(name, tmp / name, opts.offline)
        with tarfile.open(tmp / 'source.tgz') as tar:
            for entry in tar:
                if not entry.isfile():
                    continue
                name = entry.name.partition('/')[2]
                if (name in ('LICENSE','NOTICE.md','README.md','engine/tables_v3_1_1.json',
                             'training/demo/upeval_ai.mjs','data/pool/diy_pool.json')
                        or name.startswith(('training/econ/', 'training/train/')) and name.endswith(('.py','.mjs','.json'))):
                    dst = ROOT / name
                    if not dst.resolve().is_relative_to(ROOT.resolve()):
                        raise ValueError(name)
                    dst.parent.mkdir(parents=True,exist_ok=True)
                    dst.write_bytes(tar.extractfile(entry).read())
        for file in tmp.iterdir():
            if file.name != 'source.tgz':
                file.replace(ROOT / file.name)
    if not opts.economy_only:
        env = BASE / 'placement-env'
        exe = env / ('Scripts/python.exe' if sys.platform=='win32' else 'bin/python')
        packages = ['torch==2.16.0','numpy==2.5.5']
        if shutil.which('uv'):
            if not exe.exists():
                subprocess.run(['uv','venv','--python','3.12',str(env)],check=True)
            subprocess.run(['uv','pip','install','--python',str(exe),'--only-binary',':all:',*packages],check=True)
        else:
            if not exe.exists():
                subprocess.run([sys.executable,'-m','venv',str(env)],check=True)
            subprocess.run([str(exe),'-m','pip','install','--only-binary',':all:',*packages],check=True)
    print('AlphaArk v0.3.1 已安装。权重按 CC BY-NC 4.0 仅供非商业使用。')


if __name__ == '__main__':
    main()
