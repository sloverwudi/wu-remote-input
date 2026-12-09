# -*- coding: utf-8 -*-
"""吴老师远程输入 · 看门狗：每 30 秒探测服务端口，挂了自动拉起。
exe 部署版：拉起同目录的 WuInputServer.exe。"""
import os
import socket
import subprocess
import sys
import time

FROZEN = getattr(sys, "frozen", False)
HERE = os.path.dirname(os.path.abspath(sys.executable if FROZEN else __file__))

# 服务主程序：优先 WuInputServer.exe（同目录 / onedir 子目录），开发环境退回 .py
CANDIDATES = [
    os.path.join(HERE, "WuInputServer.exe"),
    os.path.join(HERE, "WuInputServer", "WuInputServer.exe"),
    os.path.join(HERE, "wu_input_server.py"),
]
SERVER = next((p for p in CANDIDATES if os.path.exists(p)), None)


def alive() -> bool:
    try:
        s = socket.create_connection(("127.0.0.1", 18555), timeout=2)
        s.close()
        return True
    except Exception:
        return False


if __name__ == "__main__":
    while True:
        if SERVER and not alive():
            try:
                subprocess.Popen([SERVER], cwd=os.path.dirname(SERVER))
            except Exception:
                pass
        time.sleep(30)
