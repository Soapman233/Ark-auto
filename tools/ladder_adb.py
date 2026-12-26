"""Local ADB transport shared by the guard and the calibrated outer controller."""
import os
import socket
import struct
import subprocess


def local_server():
    return not any(os.environ.get(key) for key in
                   ('ADB_SERVER_SOCKET', 'ANDROID_ADB_SERVER_PORT', 'ANDROID_ADB_SERVER_ADDRESS'))


def shell(serial, command):
    """Use the existing local adb server, including the shell v2 exit status."""
    with socket.create_connection(('127.0.0.1', 5037), timeout=2) as sock, sock.makefile('rb') as f:
        for service in ('host:transport:' + serial, 'shell,v2,raw:' + command):
            data = service.encode('ascii')
            sock.sendall(b'%04x' % len(data) + data)
            if f.read(4) != b'OKAY':
                raise OSError('ADB 未接受请求')
        out = bytearray()
        while True:
            header = f.read(5)
            if len(header) != 5:
                raise OSError('ADB 回执中断')
            channel, size = struct.unpack('<BI', header)
            if len(out) + size > 4 * 1024 * 1024:
                raise OSError('ADB 回执过大')
            payload = f.read(size)
            if len(payload) != size:
                raise OSError('ADB 回执不完整')
            if channel == 3 and payload == b'\x00':
                return bytes(out)
            if channel != 1:
                raise OSError('ADB 命令未正常完成')
            out.extend(payload)


def foreground(adb, serial, direct=True):
    if direct and local_server():
        try:
            return shell(serial, 'dumpsys activity activities')
        except OSError:
            pass  # Safe to retry only this read-only query.
    return subprocess.check_output([str(adb), '-s', serial, 'shell', 'dumpsys',
        'activity', 'activities'], timeout=3, creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
