# -*- coding: utf-8 -*-
"""
吴老师远程输入 - 电脑端接收器
================================
手机（安卓 App）在局域网内把文字/语音发到本机，本机把文字送入当前焦点窗口。

端口：
  TCP 18555  HTTP:  GET /ping  POST /send {"text": "..."}
  TCP 18556  ASR 流：手机录音 PCM 直传，本机用 sherpa-onnx 离线识别，结果直接上屏
  UDP 18557  发现广播：每 2s 广播一次，手机 App 自动发现本机 IP

上屏方式：写入剪贴板 + 模拟 Ctrl+V（通吃浏览器/聊天窗/编辑器）。
语音识别：本地开源模型（中文流式 Paraformer，Apache 协议，完全免费离线，不依赖任何云端 API）。
"""
import array
import asyncio
import gzip
import json
import os
import queue
import socket
import struct
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# ---------------- 配置 ----------------
HTTP_PORT = 18555
ASR_PORT = 18556
UDP_PORT = 18557
MOUSE_PORT = 18558                           # 陀螺仪鼠标（UDP：移动/左右键/滚轮）
LOG_PATH = os.path.join(os.path.dirname(os.path.abspath(sys.executable
                if getattr(sys, "frozen", False) else __file__)), "server.log")


def log(msg):
    line = f"[{time.strftime('%m-%d %H:%M:%S')}] {msg}"
    print(line, flush=True)
    try:
        # 日志超过 2MB 时轮转，避免无限膨胀
        if os.path.exists(LOG_PATH) and os.path.getsize(LOG_PATH) > 2 * 1024 * 1024:
            old = LOG_PATH + ".old"
            if os.path.exists(old):
                os.remove(old)
            os.replace(LOG_PATH, old)
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


# ---------------- 配对码（局域网简易鉴权） ----------------
TOKEN_PATH = os.path.join(os.path.dirname(os.path.abspath(sys.executable
                if getattr(sys, "frozen", False) else __file__)), "pairing.txt")


def _load_token():
    t = ""
    try:
        with open(TOKEN_PATH, encoding="utf-8") as f:
            t = f.read().strip()
    except FileNotFoundError:
        pass
    if not t:
        import secrets
        t = str(secrets.randbelow(900000) + 100000)
        try:
            with open(TOKEN_PATH, "w", encoding="utf-8") as f:
                f.write(t)
        except Exception:
            pass
    return t


TOKEN = _load_token()


def check_token(provided) -> bool:
    # 未设置配对码时不校验
    return (not TOKEN) or (str(provided or "") == TOKEN)


# ---------------- 手机在线状态（托盘图标用） ----------------
PHONE_LAST_SEEN = 0.0
_PHONE_LOCK = threading.Lock()
PHONE_TIMEOUT = 40  # 心跳 20s 一次，40s 没消息视为离线


def mark_phone_seen():
    global PHONE_LAST_SEEN
    with _PHONE_LOCK:
        PHONE_LAST_SEEN = time.time()


def phone_connected() -> bool:
    return (time.time() - PHONE_LAST_SEEN) < PHONE_TIMEOUT

# ---------------- 剪贴板 + 模拟 Ctrl+V ----------------
import ctypes
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32")

# 64 位下必须显式声明指针大小的返回类型，否则句柄被截断
kernel32.GlobalAlloc.restype = ctypes.c_void_p
kernel32.GlobalAlloc.argtypes = (wintypes.UINT, ctypes.c_size_t)
kernel32.GlobalLock.restype = ctypes.c_void_p
kernel32.GlobalLock.argtypes = (ctypes.c_void_p,)
kernel32.GlobalUnlock.argtypes = (ctypes.c_void_p,)
user32.OpenClipboard.argtypes = (wintypes.HWND,)
user32.SetClipboardData.restype = ctypes.c_void_p
user32.SetClipboardData.argtypes = (wintypes.UINT, ctypes.c_void_p)
user32.GetClipboardData.restype = ctypes.c_void_p
user32.GetClipboardData.argtypes = (wintypes.UINT,)
user32.IsClipboardFormatAvailable.argtypes = (wintypes.UINT,)

PUL = ctypes.POINTER(ctypes.c_ulong)


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
                ("dwExtraInfo", PUL)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG),
                ("mouseData", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", PUL)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD),
                ("wParamH", wintypes.WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("ii", _INPUTUNION)]


def set_clipboard_text(text: str) -> bool:
    CF_UNICODETEXT = 13
    GMEM_MOVEABLE = 0x0002
    data = text.encode("utf-16-le") + b"\x00\x00"
    for _ in range(10):  # 剪贴板可能被其他程序短暂占用
        if user32.OpenClipboard(None):
            try:
                user32.EmptyClipboard()
                h = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
                p = kernel32.GlobalLock(h)
                if not p:
                    return False
                ctypes.memmove(p, data, len(data))
                kernel32.GlobalUnlock(h)
                user32.SetClipboardData(CF_UNICODETEXT, h)
                return True
            finally:
                user32.CloseClipboard()
        time.sleep(0.05)
    return False


def send_ctrl_v() -> None:
    VK_CONTROL, VK_V, KEYEVENTF_KEYUP, INPUT_KEYBOARD = 0x11, 0x56, 0x0002, 1
    seq = [(VK_CONTROL, 0), (VK_V, 0), (VK_V, KEYEVENTF_KEYUP), (VK_CONTROL, KEYEVENTF_KEYUP)]
    arr = (INPUT * len(seq))()
    for i, (vk, flags) in enumerate(seq):
        arr[i].type = INPUT_KEYBOARD
        arr[i].ii.ki.wVk = vk
        arr[i].ii.ki.dwFlags = flags
    user32.SendInput(len(seq), arr, ctypes.sizeof(INPUT))


def send_key(vk: int) -> None:
    """向焦点窗口发送一次按键（按下+抬起）。"""
    KEYEVENTF_KEYUP, INPUT_KEYBOARD = 0x0002, 1
    arr = (INPUT * 2)()
    for i, flags in enumerate((0, KEYEVENTF_KEYUP)):
        arr[i].type = INPUT_KEYBOARD
        arr[i].ii.ki.wVk = vk
        arr[i].ii.ki.dwFlags = flags
    user32.SendInput(2, arr, ctypes.sizeof(INPUT))


VK_BACK, VK_RETURN = 0x08, 0x0D
VK_LEFT, VK_UP, VK_RIGHT, VK_DOWN = 0x25, 0x26, 0x27, 0x28
VK_HOME, VK_END = 0x24, 0x23
ARROW_KEYS = {"left": VK_LEFT, "up": VK_UP, "right": VK_RIGHT, "down": VK_DOWN,
              "home": VK_HOME, "end": VK_END}


# ---------------- 鼠标控制（陀螺仪移动 / 左右键 / 滚轮，预留） ----------------
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_WHEEL = 0x0800


def _mouse_input(dw_flags, dx=0, dy=0, mdata=0):
    arr = (INPUT * 1)()
    arr[0].type = 0  # INPUT_MOUSE
    arr[0].ii.mi.dx = int(dx)
    arr[0].ii.mi.dy = int(dy)
    arr[0].ii.mi.mouseData = int(mdata) & 0xFFFFFFFF
    arr[0].ii.mi.dwFlags = dw_flags
    user32.SendInput(1, arr, ctypes.sizeof(INPUT))


def move_mouse_rel(dx, dy):
    _mouse_input(MOUSEEVENTF_MOVE, dx=dx, dy=dy)


def mouse_click(button):
    down, up = ((MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP) if button == "left"
                else (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP))
    _mouse_input(down)
    _mouse_input(up)


def mouse_wheel(notches):
    _mouse_input(MOUSEEVENTF_WHEEL, mdata=int(notches) * 120)


def mouse_udp_server():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(("0.0.0.0", MOUSE_PORT))
    log(f"[鼠标] 监听 UDP {MOUSE_PORT}（陀螺仪移动 / 左右键 / 滚轮）")
    while True:
        try:
            data, _addr = s.recvfrom(2048)
        except Exception:
            continue
        try:
            j = json.loads(data.decode("utf-8"))
        except Exception:
            continue
        if not check_token(j.get("token")):
            continue
        try:
            if "click" in j:
                mouse_click(str(j["click"]))
            elif "wheel" in j:
                mouse_wheel(int(j["wheel"]))
            else:
                dx, dy = int(j.get("dx", 0)), int(j.get("dy", 0))
                if dx or dy:
                    move_mouse_rel(dx, dy)
        except Exception as e:
            log(f"[鼠标] 处理异常: {e}")


def _try_voice_command(t: str) -> bool:
    """整句恰好是命令词时直接执行按键，不上屏文字。"""
    cmd = t.strip().strip("。，,！!？?；;：:、.． \n").strip()
    if cmd == "换行":
        paste_text("\n")
    elif cmd in ("回车", "确认", "确定"):
        send_key(VK_RETURN)
    elif cmd == "删除":
        send_key(VK_BACK)
    else:
        return False
    log(f"[ASR] 语音指令: {cmd}")
    return True


def handle_key(key: str, count: int = 1) -> None:
    """删除=Backspace 连击；回车=Enter；换行=粘贴一个换行符。"""
    if key == "backspace":
        for _ in range(max(1, min(count, 50))):
            send_key(VK_BACK)
    elif key in ARROW_KEYS:
        send_key(ARROW_KEYS[key])
    elif key == "enter":
        send_key(VK_RETURN)
    elif key == "newline":
        paste_text("\n")
    else:
        raise ValueError(f"unknown key: {key}")


def get_clipboard_text() -> str:
    """读取当前剪贴板文本（用于粘贴后恢复）。"""
    CF_UNICODETEXT = 13
    if not user32.OpenClipboard(None):
        return ""
    try:
        if user32.IsClipboardFormatAvailable(CF_UNICODETEXT):
            h = user32.GetClipboardData(CF_UNICODETEXT)
            if h:
                p = kernel32.GlobalLock(h)
                if p:
                    try:
                        return ctypes.wstring_at(p)
                    finally:
                        kernel32.GlobalUnlock(h)
        return ""
    finally:
        user32.CloseClipboard()


def paste_text(text: str) -> None:
    """上屏：写剪贴板 + Ctrl+V，随后恢复原剪贴板内容。"""
    saved = get_clipboard_text()
    if not set_clipboard_text(text):
        raise RuntimeError("写入剪贴板失败")
    time.sleep(0.08)
    send_ctrl_v()
    if saved and saved != text:
        time.sleep(0.2)  # 等目标应用完成粘贴，再还原剪贴板
        set_clipboard_text(saved)


# ---------------- 本地离线 ASR（sherpa-onnx 中文流式 Paraformer，Apache 协议完全免费） ----------------
_ASR_MODEL_DIR = os.path.join(os.path.dirname(os.path.abspath(sys.executable
                if getattr(sys, "frozen", False) else __file__)), "asr-model",
                              "sherpa-onnx-streaming-paraformer-bilingual-zh-en")
_ASR_RECOG = None
_ASR_RECOG_LOCK = threading.Lock()


def _get_recognizer():
    """懒加载本地流式识别器（全进程共用，每个会话各自 create_stream）。"""
    global _ASR_RECOG
    with _ASR_RECOG_LOCK:
        if _ASR_RECOG is None:
            if not os.path.isdir(_ASR_MODEL_DIR):
                raise Exception("语音模型正在后台自动下载（首次部署约需几分钟），稍后再试语音，文字功能不受影响")
            import numpy as np  # noqa: F401
            import sherpa_onnx
            _ASR_RECOG = sherpa_onnx.OnlineRecognizer.from_paraformer(
                tokens=os.path.join(_ASR_MODEL_DIR, "tokens.txt"),
                encoder=os.path.join(_ASR_MODEL_DIR, "encoder.int8.onnx"),
                decoder=os.path.join(_ASR_MODEL_DIR, "decoder.int8.onnx"),
                num_threads=2, sample_rate=16000, feature_dim=80,
                enable_endpoint_detection=True,
                rule1_min_trailing_silence=2.0,
                rule2_min_trailing_silence=0.6,
                rule3_min_utterance_length=8)
            log("[ASR] 本地识别模型加载完成（中文流式 Paraformer，离线免费）")
        return _ASR_RECOG


# 离线大模型（整句终判用，语境理解比流式小模型强）
_ASR_OFFLINE_DIR = os.path.join(os.path.dirname(os.path.abspath(sys.executable
                if getattr(sys, "frozen", False) else __file__)), "asr-model",
                                "sherpa-onnx-paraformer-zh-2024-03-09")
_ASR_OFFLINE = None
_ASR_OFFLINE_LOCK = threading.Lock()


def _get_offline():
    """懒加载离线 Paraformer-large（model.int8.onnx）。"""
    global _ASR_OFFLINE
    with _ASR_OFFLINE_LOCK:
        if _ASR_OFFLINE is None:
            import sherpa_onnx
            model = os.path.join(_ASR_OFFLINE_DIR, "model.int8.onnx")
            if not os.path.exists(model):
                log(f"[ASR] 离线终判模型缺失（{model}），只用流式结果")
                return None
            _ASR_OFFLINE = sherpa_onnx.OfflineRecognizer.from_paraformer(
                paraformer=model,
                tokens=os.path.join(_ASR_OFFLINE_DIR, "tokens.txt"),
                num_threads=2, sample_rate=16000, feature_dim=80)
            log("[ASR] 离线终判模型加载完成")
        return _ASR_OFFLINE


# ---------------- 纠错表：一行一条，格式 错误词=正确词，# 开头是注释 ----------------
CORRECTIONS_PATH = os.path.join(os.path.dirname(os.path.abspath(sys.executable
                if getattr(sys, "frozen", False) else __file__)), "corrections.txt")


def _apply_corrections(text):
    """同音字/术语纠错：按错误词长度优先替换。每次调用重读文件，改完即时生效。"""
    try:
        rules = []
        with open(CORRECTIONS_PATH, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                wrong, right = line.split("=", 1)
                if wrong.strip():
                    rules.append((wrong.strip(), right.strip()))
        rules.sort(key=lambda x: len(x[0]), reverse=True)
        for wrong, right in rules:
            if wrong in text:
                text = text.replace(wrong, right)
    except FileNotFoundError:
        pass
    except Exception as e:
        log(f"[ASR] 纠错表读取失败: {e}")
    return text


# ---------------- 语音模型自动下载（新电脑首次部署自举） ----------------
_ASR_MODEL_ROOT = os.path.join(os.path.dirname(os.path.abspath(sys.executable
                if getattr(sys, "frozen", False) else __file__)), "asr-model")
_HF_MIRROR = "https://hf-mirror.com"
_MODEL_SOURCES = [
    ("sherpa-onnx-streaming-paraformer-bilingual-zh-en", "tokens.txt"),
    ("sherpa-onnx-streaming-paraformer-bilingual-zh-en", "encoder.int8.onnx"),
    ("sherpa-onnx-streaming-paraformer-bilingual-zh-en", "decoder.int8.onnx"),
    ("sherpa-onnx-paraformer-zh-2024-03-09", "tokens.txt"),
    ("sherpa-onnx-paraformer-zh-2024-03-09", "model.int8.onnx"),
]


def _missing_model_files():
    out = []
    for sub, name in _MODEL_SOURCES:
        p = os.path.join(_ASR_MODEL_ROOT, sub, name)
        if not os.path.exists(p):
            out.append((sub, name, p))
    return out


def _download_models_async():
    """后台线程补齐缺失模型；已有模型的电脑上直接跳过。"""
    def work():
        todo = _missing_model_files()
        if not todo:
            return
        import urllib.request
        log(f"[模型] 缺少 {len(todo)} 个语音模型文件，开始自动下载（约 450MB，仅首次）")
        for sub, name, dst in todo:
            url = f"{_HF_MIRROR}/csukuangfj/{sub}/resolve/main/{name}"
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            tmp = dst + ".part"
            try:
                with urllib.request.urlopen(url, timeout=60) as resp, open(tmp, "wb") as f:
                    total = int(resp.headers.get("Content-Length") or 0)
                    got, last_pct = 0, -20
                    while True:
                        b = resp.read(1 << 20)
                        if not b:
                            break
                        f.write(b)
                        got += len(b)
                        if total:
                            pct = int(got * 100 / total)
                            if pct - last_pct >= 20:
                                last_pct = pct
                                log(f"[模型] {sub}/{name} {pct}%")
                os.replace(tmp, dst)
                log(f"[模型] {sub}/{name} 下载完成")
            except Exception as e:
                log(f"[模型] 下载失败 {sub}/{name}: {e}（网络恢复后重启服务会重试）")
                try:
                    if os.path.exists(tmp):
                        os.remove(tmp)
                except Exception:
                    pass
        if not _missing_model_files():
            log("[模型] 语音模型全部就绪 ✓")
    threading.Thread(target=work, daemon=True).start()


def _asr_run_local(sock, sample_rate):
    """手机 TCP 流 -> 本地离线识别。判停的句子实时粘贴上屏，并回传实时文本。返回 dict。"""
    import numpy as np
    recognizer = _get_recognizer()
    stream = recognizer.create_stream()
    st = {"text": "", "error": None, "pasted": 0, "last_sent": ""}
    all_text = []
    ended = threading.Event()
    audio_q = queue.Queue()
    _send_lock = threading.Lock()

    def send_json_frame(obj):
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        with _send_lock:
            sock.sendall(struct.pack(">I", len(data)) + data)

    def read_socket():
        buf = b""
        try:
            while True:
                hdr = b""
                while len(hdr) < 5:
                    chunk = sock.recv(5 - len(hdr))
                    if not chunk:
                        if hdr or buf:
                            continue
                        return  # 连接关闭
                    hdr += chunk
                ftype, size = hdr[0], struct.unpack(">I", hdr[1:5])[0]
                payload = b""
                while len(payload) < size:
                    chunk = sock.recv(size - len(payload))
                    if not chunk:
                        return
                    payload += chunk
                if ftype == 2:
                    audio_q.put(payload)
                elif ftype == 3:
                    ended.set()
                    return
        except Exception:
            ended.set()

    threading.Thread(target=read_socket, daemon=True).start()

    feed = bytearray()
    utt = []                     # 本句音频（bytes 列表），供离线大模型整句终判
    sample_bytes = int(sample_rate * 2 * 0.1)  # 每次喂 100ms

    def decode_result():
        while recognizer.is_ready(stream):
            recognizer.decode_stream(stream)
        return recognizer.get_result(stream).strip()

    def commit_sentence(text, tail=False):
        """一句判停结果：语音指令优先，否则粘贴上屏。"""
        all_text.append(text)
        st["pasted"] += 1
        st["text"] = ""
        st["last_sent"] = ""
        try:
            send_json_frame({"live": ""})
        except Exception:
            pass
        try:
            if not _try_voice_command(text):
                log(f"[ASR] {'收尾上屏' if tail else '实时上屏'}: {text}")
                paste_text(text)
        except Exception as e:
            log(f"[ASR] 粘贴失败: {e}")

    def offline_final(sample_rate_, utt_, stream_text):
        """整句终判：离线大模型重判本句音频，失败退回流式结果；再过纠错表。"""
        final = stream_text
        try:
            import numpy as np
            rec = _get_offline()
            if rec is not None and utt_:
                data = b"".join(utt_)
                if len(data) >= sample_rate_ // 5:  # <200ms 太短，直接用流式
                    samples = np.frombuffer(data, dtype=np.int16).astype(np.float32) / 32768.0
                    s = rec.create_stream()
                    s.accept_waveform(sample_rate_, samples)
                    rec.decode_stream(s)
                    off = (s.result.text or "").strip()
                    if off:
                        final = off
        except Exception as e:
            log(f"[ASR] 离线终判失败，退回流式结果: {e}")
        return _apply_corrections(final)

    try:
        while True:
            try:
                feed += audio_q.get(timeout=0.05)
            except queue.Empty:
                pass
            while len(feed) >= sample_bytes:
                chunk = bytes(feed[:sample_bytes])
                del feed[:sample_bytes]
                utt.append(chunk)
                pcm = np.frombuffer(chunk, dtype=np.int16).astype(np.float32) / 32768.0
                stream.accept_waveform(sample_rate, pcm)
                text = decode_result()
                if text and text != st["last_sent"]:
                    st["last_sent"] = text
                    st["text"] = text
                    send_json_frame({"live": _apply_corrections(text)})
                if recognizer.is_endpoint(stream):
                    if text or utt:
                        final = offline_final(sample_rate, utt, text)
                        if final:
                            commit_sentence(final)
                    utt = []
                    recognizer.reset(stream)
            if ended.is_set():
                break
        # 收尾：喂完剩余音频 + 一小段静音，用离线大模型整句终判
        if feed:
            utt.append(bytes(feed))
            pcm = np.frombuffer(bytes(feed), dtype=np.int16).astype(np.float32) / 32768.0
            feed.clear()
            stream.accept_waveform(sample_rate, pcm)
        tail_sil = np.zeros(sample_rate // 2, dtype=np.float32)
        stream.accept_waveform(sample_rate, tail_sil)
        utt.append(b"\x00" * (sample_rate))  # 半秒静音（int16 字节）
        tail_stream = decode_result()
        final = offline_final(sample_rate, utt, tail_stream)
        if final:
            commit_sentence(final, tail=True)
        send_json_frame({"live": ""})
    except Exception as e:
        st["error"] = f"{type(e).__name__}: {e}"
    return {"ok": st["error"] is None, "text": "".join(all_text), "error": st["error"]}


def _read_exact(sock, n):
    buf = b""
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("对端提前断开")
        buf += chunk
    return buf


def handle_asr_conn(conn: socket.socket, addr):
    log(f"[ASR] 手机连入 {addr[0]}")
    try:
        # 读取起始帧：采样率 + 配对码
        hdr = _read_exact(conn, 5)
        ftype, size = hdr[0], struct.unpack(">I", hdr[1:5])[0]
        payload = _read_exact(conn, size) if size else b""
        sample_rate = 16000
        token = ""
        if ftype == 1 and size:
            try:
                j = json.loads(payload.decode("utf-8"))
                sample_rate = int(j.get("sample_rate", 16000))
                token = str(j.get("token", ""))
            except Exception:
                pass
        if not check_token(token):
            err = json.dumps({"ok": False, "error": "配对码不匹配，请在手机 App 设置里填写配对码"},
                             ensure_ascii=False).encode("utf-8")
            conn.sendall(struct.pack(">I", len(err)) + err)
            log("[ASR] 拒绝未配对设备")
            return
        mark_phone_seen()  # 配对成功的语音会话 = 手机在线
        try:
            result = _asr_run_local(conn, sample_rate)
        except Exception as e:
            result = {"ok": False, "text": "", "error": f"{type(e).__name__}: {e}"}
        out = json.dumps(result, ensure_ascii=False).encode("utf-8")
        conn.sendall(struct.pack(">I", len(out)) + out)
        text = (result.get("text") or "").strip()
        if result.get("ok") and text:
            log(f"[ASR] 本次识别完成: {text}")
        elif not result.get("ok"):
            log(f"[ASR] 失败: {result.get('error')}")
    except Exception as e:
        log(f"[ASR] 异常: {e}")
    finally:
        try:
            conn.shutdown(socket.SHUT_WR)  # 发出 FIN，客户端能收到响应
        except Exception:
            pass
        try:  # 排水剩余上行数据，避免 RST 吞掉响应
            conn.settimeout(0.5)
            while conn.recv(65536):
                pass
        except Exception:
            pass
        try:
            conn.close()
        except Exception:
            pass


def asr_server():
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("0.0.0.0", ASR_PORT))
    srv.listen(4)
    log(f"[ASR] 监听 TCP {ASR_PORT}")
    while True:
        conn, addr = srv.accept()
        threading.Thread(target=handle_asr_conn, args=(conn, addr), daemon=True).start()


# ---------------- HTTP 服务 ----------------
class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        log("[HTTP] " + (fmt % args))

    def _json(self, obj, status=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.startswith("/ping"):
            if check_token(self.headers.get("X-Token")):
                mark_phone_seen()  # 带配对码的心跳 = 手机在线
            self._json({"ok": True, "app": "wu-input", "name": socket.gethostname()})
        else:
            self._json({"ok": True, "app": "wu-input", "name": socket.gethostname(),
                        "hint": 'POST /send {"text":...} PUTONG WENZI'})

    def do_POST(self):
        if not check_token(self.headers.get("X-Token")):
            self._json({"ok": False, "error": "配对码不匹配，请在手机 App 设置里填写配对码"}, 403)
            return
        if self.path.startswith("/key"):
            try:
                length = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                key = str(body.get("key", ""))
                count = int(body.get("count", 1))
                handle_key(key, count)
                mark_phone_seen()  # 带配对码的成功按键 = 手机在线
                self._json({"ok": True})
            except Exception as e:
                self._json({"ok": False, "error": str(e)}, 500)
            return
        if not self.path.startswith("/send"):
            self._json({"ok": False, "error": "unknown path"}, 404)
            return
        mark_phone_seen()  # 带配对码的成功请求 = 手机在线
        try:
            length = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            text = str(body.get("text", ""))
            if not text.strip():
                self._json({"ok": False, "error": "empty text"})
                return
            paste_text(text)
            log(f"[发送] {text[:50]}{'...' if len(text) > 50 else ''}")
            self._json({"ok": True, "len": len(text)})
        except Exception as e:
            self._json({"ok": False, "error": str(e)}, 500)


def http_server():
    srv = ThreadingHTTPServer(("0.0.0.0", HTTP_PORT), Handler)
    log(f"[HTTP] 监听 TCP {HTTP_PORT}")
    srv.serve_forever()


# ---------------- UDP 发现广播 ----------------
def udp_beacon():
    msg = json.dumps({"app": "wu-input", "http": HTTP_PORT, "asr": ASR_PORT,
                      "name": socket.gethostname()}).encode("utf-8")
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    log(f"[发现] UDP {UDP_PORT} 广播中")
    while True:
        try:
            s.sendto(msg, ("255.255.255.255", UDP_PORT))
        except Exception:
            pass
        time.sleep(2)


def local_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"
    finally:
        s.close()


def main():
    log("=" * 56)
    log("吴老师远程输入 · 电脑端接收器")
    log(f"本机局域网 IP: {local_ip()}  (手机 App 会自动发现)")
    log("用法：手机点一下要输入的窗口不动 → 在手机上打字/说话")
    log("=" * 56)
    threading.Thread(target=asr_server, daemon=True).start()
    threading.Thread(target=udp_beacon, daemon=True).start()
    threading.Thread(target=http_server, daemon=True).start()
    threading.Thread(target=mouse_udp_server, daemon=True).start()
    _download_models_async()  # 后台补齐缺失的语音模型（新电脑首次部署时自动下载）
    run_tray()


# ---------------- 托盘应用 ----------------
def _tray_image(connected: bool):
    """64x64 托盘图标：深色圆角底 + 绿/红状态灯。"""
    from PIL import Image, ImageDraw
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([3, 3, 61, 61], radius=14, fill=(28, 30, 46, 255))
    dot = (36, 208, 96, 255) if connected else (235, 62, 50, 255)
    d.ellipse([15, 15, 49, 49], fill=dot)
    # 灯上叠一个白色小麦克风杆，辨认度更高
    d.rounded_rectangle([29, 22, 35, 38], radius=3, fill=(255, 255, 255, 255))
    d.arc([22, 26, 42, 44], 20, 160, fill=(255, 255, 255, 255), width=3)
    d.line([32, 44, 32, 49], fill=(255, 255, 255, 255), width=3)
    d.line([26, 49, 38, 49], fill=(255, 255, 255, 255), width=3)
    return img


def regenerate_token():
    """随机生成新的 6 位配对码并写入 pairing.txt。"""
    global TOKEN
    import secrets
    TOKEN = str(secrets.randbelow(900000) + 100000)
    try:
        with open(TOKEN_PATH, "w", encoding="utf-8") as f:
            f.write(TOKEN)
    except Exception as e:
        log(f"[配对] 写入新配对码失败: {e}")
    log(f"[配对] 新配对码已生成: {TOKEN}")
    return TOKEN


_SHOW_EVENT = threading.Event()  # Tk 线程轮询：置位=弹出/刷新信息窗
_TK_THREAD = None


def tk_window_loop():
    """常驻 Tk 线程：信息窗创建一次，hide/reuse，避免每次点击重建。"""
    try:
        import tkinter as tk
        root = tk.Tk()
        root.title("吴老师远程输入")
        root.geometry("400x600")
        root.resizable(False, False)
        root.attributes("-topmost", True)
        root.withdraw()  # 平时隐藏

        frm = tk.Frame(root, padx=18, pady=14)
        frm.pack(fill="both", expand=True)

        title = tk.Label(frm, text="吴老师远程输入", font=("Microsoft YaHei", 15, "bold"),
                         fg="#1c1e2e")
        title.pack(pady=(0, 2))
        tk.Label(frm, text="手机当电脑的键盘 + 麦克风", font=("Microsoft YaHei", 9),
                 fg="#999").pack(pady=(0, 10))

        row_state = tk.Label(frm, font=("Microsoft YaHei", 12, "bold"), fg="#222")
        row_state.pack(anchor="w", pady=3)
        row_ip = tk.Label(frm, font=("Microsoft YaHei", 13, "bold"), fg="#222")
        row_ip.pack(anchor="w", pady=3)
        row_token = tk.Label(frm, font=("Microsoft YaHei", 20, "bold"), fg="#0a6")
        row_token.pack(anchor="w", pady=3)
        row_port = tk.Label(frm, font=("Microsoft YaHei", 10), fg="#555")
        row_port.pack(anchor="w", pady=3)
        row_last = tk.Label(frm, font=("Microsoft YaHei", 10), fg="#555")
        row_last.pack(anchor="w", pady=3)

        # 扫码配对二维码（IP 或配对码变了会自动重画）
        qr_holder = tk.Label(frm, bg="white", width=24, height=2, font=("Microsoft YaHei", 10))
        qr_holder.pack(pady=(8, 2))
        qr_img_ref = None

        def refresh():
            nonlocal qr_img_ref
            connected = phone_connected()
            row_state.config(text="手机状态：" + ("已连接 ✓（托盘绿色）" if connected
                             else "未连接（托盘红色）"),
                             fg="#0a6" if connected else "#c33")
            row_ip.config(text="电脑 IP：" + local_ip())
            row_token.config(text="配对码：" + (TOKEN or "（未设置）"))
            row_port.config(text=f"端口：HTTP {HTTP_PORT} · 语音 {ASR_PORT} · 发现 {UDP_PORT}")
            row_last.config(text="最近活动：" + (time.strftime("%H:%M:%S",
                            time.localtime(PHONE_LAST_SEEN)) if PHONE_LAST_SEEN
                            else "还没有手机连过"))
            try:
                import qrcode
                import tempfile
                if TOKEN:
                    payload = f"WUINPUT|{local_ip()}|{TOKEN}"
                    img = qrcode.make(payload).resize((150, 150))
                    path = os.path.join(tempfile.gettempdir(), "wu_input_qr.png")
                    img.save(path)
                    qr_img_ref = tk.PhotoImage(file=path)
                    qr_holder.config(image=qr_img_ref, text="", width=150, height=150)
                else:
                    qr_holder.config(text="先点“更换配对码”生成配对码", image="")
            except Exception as e:
                log(f"[托盘] 生成二维码失败: {e}")
                qr_holder.config(text="二维码生成失败", image="")

        def on_regen():
            regenerate_token()
            refresh()

        tk.Button(frm, text="更换配对码（旧码立即失效）", command=on_regen).pack(
            fill="x", pady=(10, 4))
        tk.Button(frm, text="关 闭", command=root.withdraw).pack(fill="x", pady=4)

        tip = tk.Label(frm, text="换 WiFi 后：手机打开 App → 设置 → “扫码配对”，扫上面这个码即可自动填 IP 和配对码。",
                       font=("Microsoft YaHei", 9), fg="#888", wraplength=340, justify="left")
        tip.pack(pady=(4, 2))

        # 点 ✕ 只隐藏不销毁，线程保持存活，下次还能弹
        root.protocol("WM_DELETE_WINDOW", root.withdraw)

        def poll():
            if _SHOW_EVENT.is_set():
                _SHOW_EVENT.clear()
                refresh()
                root.deiconify()
                root.lift()
                root.focus_force()
            root.after(200, poll)

        root.after(200, poll)
        root.mainloop()
    except Exception as e:
        log(f"[托盘] 信息窗线程异常: {e}")


def show_info(*_args):
    # 保险：万一 Tk 线程意外退出（如窗口被销毁），自动重启一个
    global _TK_THREAD
    if _TK_THREAD is None or not _TK_THREAD.is_alive():
        _TK_THREAD = threading.Thread(target=tk_window_loop, daemon=True)
        _TK_THREAD.start()
    _SHOW_EVENT.set()  # 唤醒常驻 Tk 线程弹出窗口

def _on_exit(*_args):
    log("[托盘] 用户退出")
    os._exit(0)


def run_tray():
    import pystray
    from pystray import Menu, MenuItem

    global _TK_THREAD
    _TK_THREAD = threading.Thread(target=tk_window_loop, daemon=True)
    _TK_THREAD.start()
    icon = pystray.Icon("wu-input", _tray_image(False), "吴老师远程输入 · 启动中",
                        menu=Menu(
                            MenuItem("连接信息（配对码 / IP）", show_info, default=True),
                            MenuItem("退出", _on_exit),
                        ))
    last_state = None

    def status_loop():
        nonlocal last_state
        while True:
            try:
                st = phone_connected()
                if st != last_state:
                    last_state = st
                    icon.icon = _tray_image(st)
                    icon.title = ("吴老师远程输入 · 手机已连接" if st
                                  else "吴老师远程输入 · 手机未连接")
                time.sleep(3)
            except Exception as e:
                log(f"[托盘] 状态刷新异常: {e}")
                time.sleep(3)

    threading.Thread(target=status_loop, daemon=True).start()
    log("[托盘] 图标已就绪（右下角，绿=手机在线，红=未连接）")
    try:
        icon.run()
    except Exception as e:
        log(f"[托盘] 托盘不可用，退回后台模式: {e}")
        while True:
            time.sleep(3600)


if __name__ == "__main__":
    try:
        import pystray  # noqa
        import PIL  # noqa
    except ImportError as e:
        log(f"缺少依赖: python -m pip install pystray pillow  ({e})")
        sys.exit(1)
    main()
