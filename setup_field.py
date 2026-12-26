"""Build an isolated Windows environment for offline MuMu screenshot recognition."""
import shutil
import subprocess
import sys
from pathlib import Path

root = Path(__file__).resolve().parent
env = root / '.runtime/vision-env'
exe = env / 'Scripts/python.exe'
deps = ['numpy==2.5.5', 'opencv-python-headless==5.1.0.95', 'onnxruntime==1.32.0']
run = subprocess.check_call
if sys.platform != 'win32':
    sys.exit('MuMu 实机适配需要本机 Windows 环境')
if shutil.which('uv'):
    if not exe.is_file():
        run(['uv', 'venv', '--python', '3.12', env])
    run(['uv','pip','install','--python',exe,'--only-binary',':all:', *deps])
else:
    if not exe.is_file():
        run([sys.executable, '-m','venv',env])
    run([exe,'-m','pip','install','--only-binary',':all:',*deps])
run([exe, '-X', 'utf8','-c','from field_vision import Vision; Vision()'], cwd=root/'tools')
print('MAA 本地 OCR 已就绪')
