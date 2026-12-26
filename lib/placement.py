"""Host the upstream placement model on a task-local loopback port."""
import argparse
import hashlib
import http.server
import os
from pathlib import Path
import runpy
import sys
import threading

base = Path(__file__).resolve().parents[1] / '.runtime'
root = base / 'alpha'
model = root / 'placement-v0.2.0.pt'
if hashlib.sha256(model.read_bytes()).hexdigest() != 'b5784964118a66db122afc436fba0849502b654c4b9832cf8330fe92deebf162':
    raise SystemExit('站位模型校验失败')


def watch_parent():
    # The Node process owns the writer. Stop even if it is closed during startup.
    while sys.stdin.buffer.read(1):
        pass
    os._exit(0)


class LocalServer(http.server.ThreadingHTTPServer):
    request_queue_size = 32

    def __init__(self, address, handler, *args, **kwargs):
        # The upstream handler frames every reply with Content-Length, but
        # defaults to HTTP/1.0. Let each Node worker reuse its local socket.
        class PersistentHandler(handler):
            protocol_version = 'HTTP/1.1'
            timeout = 30
            disable_nagle_algorithm = True

        super().__init__(address, PersistentHandler, *args, **kwargs)

    def server_activate(self):
        super().server_activate()
        threading.Thread(target=watch_parent, daemon=True).start()
        print('ARK_PORT', self.server_port, flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--dev', choices=('cpu', 'cuda'), default='cpu')
    parser.add_argument('--max-batch', type=int, choices=range(1, 33), default=1)
    args = parser.parse_args()
    http.server.ThreadingHTTPServer = LocalServer
    os.environ.update(SP_REPO=str(base / 'engine'), ECON_VERSION='act3autochess@V3_1_1',
                      TORCH_FORCE_WEIGHTS_ONLY_LOAD='1', SH_TABLES=str(root / 'engine/tables_v3_1_1.json'))
    script = root / 'training/train/gen/serve_gen.py'
    # Leave the reference path unbatched. Only collect concurrent requests
    # when explicitly enabled, without changing the model's precision.
    sys.argv = [str(script), str(model), '0', '--mode', 'b', '--rate-b', '0', '--threads', '1',
                '--dev', args.dev, '--max-batch', str(args.max_batch),
                '--batch-ms', '2' if args.max_batch > 1 else '0']
    runpy.run_path(str(script),run_name='__main__')
