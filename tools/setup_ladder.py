"""Verify or restore the Windows runtime locally. Does not connect to MuMu."""
import argparse
import hashlib
from pathlib import Path
import shutil
import tempfile
import urllib.request
import zipfile

ROOT=Path(__file__).resolve().parents[1]/'.runtime'
RELEASE='https://github.com/ArkStrongholdRL/ArkHarness/releases/download/v0.4.0/'
ARCHIVES={
    'portable':('ark-kit','ark-parts','6c9dfb8297356f29683384193a81bc7ae2bbf2be2c36da69891b181b1d9a473e'),
    'full':('ark-full','ark-full-parts','17770157e68dbf4cf01a1a49d9218e143fa3476e99d5529adec469abf0612750')
}

def install(kind):
    dest,cache,digest=ARCHIVES[kind]
    target=ROOT/dest
    local=ROOT/cache/'bundle.zip'
    local.parent.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
        source=local
        if not source.is_file():
            source=Path(tmp)/'package.zip'
            url=RELEASE+f'ArkHarness-v0.4.0-windows-x64-{kind}.zip'
            print('正在下载',url,flush=True)
            with urllib.request.urlopen(url,timeout=120) as response,source.open('xb') as f:
                shutil.copyfileobj(response,f)
        with source.open('rb') as f:
            if hashlib.file_digest(f,'sha256').hexdigest()!=digest:
                raise RuntimeError('发布包校验失败，未解压 '+str(source))
        if source!=local:
            source.replace(local)
        with zipfile.ZipFile(local) as z:
            if target.exists():
                for info in z.infolist():
                    if info.is_dir():
                        continue
                    file=target/info.filename
                    with z.open(info) as entry, file.open('rb') as f:
                        if hashlib.file_digest(entry,'sha256').digest()!=hashlib.file_digest(f,'sha256').digest():
                            raise RuntimeError('已有文件与发布包不同，不覆盖 '+str(file))
            else:
                staging=Path(tmp)/'unpack'
                z.extractall(staging)
                staging.rename(target)
    print(kind,'v0.4.0 已验证',target)

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--package',choices=[*ARCHIVES,'all'],default='all')
    option=parser.parse_args().package
    for kind in ARCHIVES if option=='all' else [option]:
        install(kind)
