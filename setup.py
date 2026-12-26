"""Install only the upstream simulator dependency used by the local runner."""
import hashlib
import os
import shutil
import sys
import tarfile
import tempfile
import time
import urllib.request
from pathlib import Path

REVISION = "a75e4b7e358dc9be0f88ace0d1a406c08422e791"
SOURCE = f"https://codeload.github.com/sganggs/Stronghold-Protocol/tar.gz/{REVISION}"
SHA256 = "ee9655fd4e335a074bbef0288512ec109dd3dfc46d479c7c40a32903c64b20f3"
ROOT = Path(__file__).resolve().parent / ".runtime"
DEST = ROOT / "engine"


def fetch(archive):
    for attempt in range(5):
        try:
            with urllib.request.urlopen(SOURCE, timeout=60) as source, archive.open('wb') as out:
                shutil.copyfileobj(source, out)
            return
        except OSError as error:
            if attempt == 4:
                raise
            print(error, flush=True)
            time.sleep(attempt + 1)


def install():
    ROOT.mkdir(exist_ok=True)
    if (DEST / "tools/versions/runtime.mjs").is_file():
        print("已安装网页模拟引擎。")
        return
    with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
        archive = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tmp) / 'engine.tgz'
        if len(sys.argv) == 1:
            print("正在从 GitHub 下载指定版本的模拟引擎…", flush=True)
            fetch(archive)
        if hashlib.sha256(archive.read_bytes()).hexdigest() != SHA256:
            raise SystemExit("压缩包校验失败，未安装。请核对来源与版本。")
        stage = Path(tmp) / 'engine'
        with tarfile.open(archive) as source:
            for entry in source:
                if not entry.isfile():
                    continue
                name = entry.name.partition('/')[2]
                keep = name in ('LICENSE', 'NOTICE.md', 'package.json', 'tools/botbench.mjs',
                                'docs/BOT_STRATEGIES.md') or name.startswith((
                    'server/', 'shared/', 'tools/versions/', 'tools/ai/',
                    'data/versions/act3autochess-v3_1_1/'))
                if keep and '/i18n/' not in name:
                    target = (stage / name).resolve()
                    if not target.is_relative_to(stage.resolve()):
                        raise ValueError(name)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(source.extractfile(entry).read())
        os.rename(stage, DEST)
    print("已安装网页模拟引擎。")


if __name__ == "__main__":
    install()
