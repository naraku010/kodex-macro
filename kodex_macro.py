# -*- coding: utf-8 -*-
"""
Kodex Macro
- Pause 키로 시작/정지 토글
- 동작 중: Shift -> 1 -> F1 을 순서대로 빠르게 반복 입력 (스캔코드 SendInput)
- 마영전 코덱스(heroes.ko-dex.com) 일러스트 3장을 랜덤으로 표시
"""
import ctypes
import ctypes.wintypes as wt
import hashlib
import io
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
import urllib.request
import webbrowser
from tkinter import messagebox, ttk

from PIL import Image, ImageTk

APP_NAME = "Kodex Macro"
APP_VERSION = "1.0.0"
CODEX_URL = "https://heroes.ko-dex.com"
ART_PATTERN = re.compile(
    r"https://[a-z0-9]+\.supabase\.co/storage/v1/object/public/character-art/[\w/\-]+\.(?:webp|png|jpg|jpeg)"
)
THUMB_W, THUMB_H = 200, 280
GITHUB_REPO = "naraku010/kodex-macro"
EXE_ASSET = "KodexMacro.exe"

# ---------------------------------------------------------------- 키 입력
user32 = ctypes.WinDLL("user32", use_last_error=True)

VK_PAUSE = 0x13
SC_LSHIFT, SC_1, SC_F1 = 0x2A, 0x02, 0x3B
SEQUENCE = [SC_LSHIFT, SC_1, SC_F1]

INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_SCANCODE = 0x0008
ULONG_PTR = ctypes.c_size_t


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD),
                ("dwFlags", wt.DWORD), ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wt.DWORD), ("u", _INPUTUNION)]


def send_scan(sc, up=False):
    flags = KEYEVENTF_SCANCODE | (KEYEVENTF_KEYUP if up else 0)
    inp = INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(0, sc, flags, 0, 0))
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


def pause_down():
    return bool(user32.GetAsyncKeyState(VK_PAUSE) & 0x8000)


# ---------------------------------------------------------------- 게임 창 감지
GAME_EXES = {"heroes_x64.exe", "heroes.exe"}
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
user32.GetForegroundWindow.restype = wt.HWND
user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
user32.GetWindowRect.argtypes = [wt.HWND, ctypes.c_void_p]
user32.GetParent.argtypes = [wt.HWND]
user32.GetParent.restype = wt.HWND
user32.GetWindowLongW.argtypes = [wt.HWND, ctypes.c_int]
user32.SetWindowLongW.argtypes = [wt.HWND, ctypes.c_int, wt.LONG]
kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
kernel32.OpenProcess.restype = wt.HANDLE
kernel32.QueryFullProcessImageNameW.argtypes = [wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD)]
kernel32.CloseHandle.argtypes = [wt.HANDLE]


class RECT(ctypes.Structure):
    _fields_ = [("left", wt.LONG), ("top", wt.LONG), ("right", wt.LONG), ("bottom", wt.LONG)]


def foreground_game_window():
    """앞에 떠 있는 창이 마영전 클라이언트면 hwnd, 아니면 None"""
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if not h:
        return None
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wt.DWORD(len(buf))
        if not kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return None
        name = os.path.basename(buf.value).lower()
    finally:
        kernel32.CloseHandle(h)
    return hwnd if name in GAME_EXES else None


def window_rect(hwnd):
    r = RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


class Macro:
    def __init__(self, on_change):
        self.running = False
        self.alive = True
        self.on_change = on_change
        self.key_hold = 0.01
        self.key_gap = 0.01
        self.cycle_gap = 0.02
        self.game_only = True   # 마영전 창이 앞에 있을 때만 입력
        self.game_hwnd = None   # 현재 앞에 있는 마영전 창 (없으면 None)
        self._was_down = False

    def can_send(self):
        self.game_hwnd = foreground_game_window()
        return self.game_hwnd is not None or not self.game_only

    def toggle(self):
        self.running = not self.running
        self.on_change(self.running)

    def _check_hotkey(self):
        d = pause_down()
        if d and not self._was_down:
            self.toggle()
        self._was_down = d

    def loop(self):
        user32.GetAsyncKeyState(VK_PAUSE)
        while self.alive:
            self._check_hotkey()
            if self.running and not self.can_send():
                time.sleep(0.05)  # 게임 창이 아니면 대기
            elif self.running:
                for sc in SEQUENCE:
                    send_scan(sc)
                    time.sleep(self.key_hold)
                    send_scan(sc, up=True)
                    time.sleep(self.key_gap)
                    self._check_hotkey()
                    if not self.running or not self.can_send():
                        break
                time.sleep(self.cycle_gap)
            else:
                time.sleep(0.01)


# ---------------------------------------------------------------- 코덱스 일러
def http_get(url, timeout=10):
    req = urllib.request.Request(url, headers={"User-Agent": f"{APP_NAME}/{APP_VERSION}"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def fetch_random_art(n=3):
    html = http_get(CODEX_URL).decode("utf-8", "ignore")
    urls = sorted(set(ART_PATTERN.findall(html)))
    picks = random.sample(urls, min(n, len(urls)))
    images = []
    for u in picks:
        try:
            img = Image.open(io.BytesIO(http_get(u))).convert("RGB")
            img = cover(img, THUMB_W, THUMB_H)
            images.append(img)
        except Exception:
            pass
    return images


def cover(img, w, h):
    """비율 유지하며 꽉 채우고 가운데(위쪽 기준) 잘라내기"""
    scale = max(w / img.width, h / img.height)
    img = img.resize((int(img.width * scale), int(img.height * scale)), Image.LANCZOS)
    left = (img.width - w) // 2
    top = 0 if img.height > h else (img.height - h) // 2
    return img.crop((left, top, left + w, top + h))


# ---------------------------------------------------------------- 자동 업데이트
def parse_ver(v):
    nums = re.findall(r"\d+", v or "")
    return tuple(int(x) for x in nums[:3]) if nums else (0,)


def check_update():
    """새 릴리스가 있으면 (버전, exe URL, sha256) 반환, 없으면 None"""
    data = json.loads(http_get(f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"))
    latest = data.get("tag_name", "")
    if parse_ver(latest) <= parse_ver(APP_VERSION):
        return None
    assets = {a["name"]: a["browser_download_url"] for a in data.get("assets", [])}
    if EXE_ASSET not in assets or "SHA256.txt" not in assets:
        return None
    sha = http_get(assets["SHA256.txt"]).decode().split()[0].lower()
    return latest, assets[EXE_ASSET], sha


def apply_update(url, sha):
    """새 exe 다운로드 → 해시 검증 → 현재 프로세스 종료 후 교체·재실행하는 배치 실행"""
    exe = sys.executable
    new = exe + ".new"
    blob = http_get(url, timeout=120)
    if hashlib.sha256(blob).hexdigest().lower() != sha:
        raise RuntimeError("다운로드한 파일의 SHA256이 릴리스와 다릅니다.")
    with open(new, "wb") as f:
        f.write(blob)
    bat = os.path.join(tempfile.gettempdir(), "kodex_macro_update.bat")
    # 앱(및 onefile 부트로더)이 완전히 끝나 exe 잠금이 풀릴 때까지 1초 간격으로 교체 재시도
    with open(bat, "w", encoding="mbcs", newline="\r\n") as f:
        f.write(
            "@echo off\n"
            "set n=0\n"
            ":retry\n"
            "ping -n 2 127.0.0.1 >nul\n"
            f'move /y "{new}" "{exe}" >nul 2>&1 && goto ok\n'
            "set /a n+=1\n"
            "if %n% lss 30 goto retry\n"
            'del "%~f0" & exit /b 1\n'
            ":ok\n"
            f'start "" "{exe}"\n'
            'del "%~f0"\n'
        )
    no_window, breakaway = 0x08000000, 0x01000000
    try:  # 앱 프로세스 트리와 분리해서 앱 종료 후에도 살아있게
        subprocess.Popen(["cmd", "/c", bat], creationflags=no_window | breakaway, close_fds=True)
    except OSError:
        subprocess.Popen(["cmd", "/c", bat], creationflags=no_window, close_fds=True)


# ---------------------------------------------------------------- UI
BG ="#17130e"
FG = "#efe6d6"
ACCENT = "#c9a45c"
ON = "#5cc98a"
OFF = "#8a7f70"
WAIT = "#d9a441"

GWL_EXSTYLE = -20
WS_EX_LAYERED, WS_EX_TRANSPARENT = 0x00080000, 0x00000020
WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x00000080, 0x08000000


class Overlay:
    """게임 화면 위에 작게 뜨는 '매크로 동작 중' 표시 (클릭 통과, 포커스 안 뺏음)"""

    def __init__(self, root):
        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.attributes("-alpha", 0.85)
        self.win.configure(bg="#0e0b08")
        self.lbl = tk.Label(self.win, text="● 매크로 동작 중", bg="#0e0b08", fg=ON,
                            font=("Malgun Gothic", 10, "bold"), padx=10, pady=3)
        self.lbl.pack()
        self.win.withdraw()
        self.win.update_idletasks()
        hwnd = user32.GetParent(self.win.winfo_id()) or self.win.winfo_id()
        ex = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        user32.SetWindowLongW(hwnd, GWL_EXSTYLE,
                              ex | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE)
        self.shown = False

    def show(self, game_hwnd):
        if game_hwnd:  # 게임 창 위쪽 가운데
            l, t, r, _ = window_rect(game_hwnd)
        else:
            l, t, r = 0, 0, self.win.winfo_screenwidth()
        w = self.win.winfo_reqwidth()
        self.win.geometry(f"+{(l + r - w) // 2}+{t + 40}")
        if not self.shown:
            self.win.deiconify()
            self.win.attributes("-topmost", True)
            self.shown = True

    def hide(self):
        if self.shown:
            self.win.withdraw()
            self.shown = False


class App:
    def __init__(self, root):
        self.root = root
        root.title(f"{APP_NAME} v{APP_VERSION}")
        root.configure(bg=BG)
        root.resizable(False, False)

        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure("Horizontal.TScale", background=ACCENT, troughcolor="#2c241a",
                        bordercolor=BG, lightcolor=ACCENT, darkcolor=ACCENT)

        self.macro = Macro(lambda r: None)  # 화면 갱신은 _tick 에서 주기적으로
        self.photos = []
        self.overlay = Overlay(root)

        # 헤더
        head = tk.Frame(root, bg=BG)
        head.pack(fill="x", padx=16, pady=(14, 6))
        tk.Label(head, text="마영전 코덱스 매크로", bg=BG, fg=ACCENT,
                 font=("Malgun Gothic", 15, "bold")).pack(side="left")
        tk.Button(head, text="코덱스 열기 ↗", command=lambda: webbrowser.open(CODEX_URL),
                  bg=ACCENT, fg=BG, relief="flat", font=("Malgun Gothic", 10, "bold"),
                  activebackground=FG, cursor="hand2", padx=10).pack(side="right")

        # 일러스트
        self.art = tk.Frame(root, bg=BG)
        self.art.pack(padx=16, pady=6)
        self.slots = []
        for i in range(3):
            lb = tk.Label(self.art, text="불러오는 중…", bg="#231d15", fg=OFF,
                          width=THUMB_W, height=THUMB_H, cursor="hand2",
                          font=("Malgun Gothic", 9))
            lb.grid(row=0, column=i, padx=4)
            lb.bind("<Button-1>", lambda e: webbrowser.open(CODEX_URL))
            self.slots.append(lb)
        # Label width/height 는 이미지가 있을 때 픽셀 단위 → 빈 이미지로 크기 고정
        self._blank = tk.PhotoImage(width=THUMB_W, height=THUMB_H)
        for lb in self.slots:
            lb.configure(image=self._blank, compound="center")

        tk.Button(root, text="⟳ 다른 일러 보기", command=self.load_art, bg=BG, fg=OFF,
                  relief="flat", activebackground=BG, activeforeground=FG, cursor="hand2",
                  font=("Malgun Gothic", 9)).pack()

        # 상태
        st = tk.Frame(root, bg=BG)
        st.pack(fill="x", padx=16, pady=(8, 4))
        self.dot = tk.Label(st, text="●", bg=BG, fg=OFF, font=("Malgun Gothic", 16))
        self.dot.pack(side="left")
        self.state_lbl = tk.Label(st, text="정지", bg=BG, fg=FG, font=("Malgun Gothic", 12, "bold"))
        self.state_lbl.pack(side="left", padx=6)
        self.btn = tk.Button(st, text="시작 (Pause)", command=self.macro.toggle, width=14,
                             bg="#2c241a", fg=FG, relief="flat", activebackground=ACCENT,
                             cursor="hand2", font=("Malgun Gothic", 10, "bold"))
        self.btn.pack(side="right")

        tk.Label(root, text="Pause 키: 시작/정지   |   입력 순서: Shift → 1 → F1 반복",
                 bg=BG, fg=OFF, font=("Malgun Gothic", 9)).pack(anchor="w", padx=16)

        opt = tk.Frame(root, bg=BG)
        opt.pack(fill="x", padx=12, pady=(4, 0))
        self.game_only = tk.BooleanVar(value=True)
        self.show_overlay = tk.BooleanVar(value=True)
        for text, var in (("마영전 창에서만 입력", self.game_only), ("동작 중 오버레이 표시", self.show_overlay)):
            tk.Checkbutton(opt, text=text, variable=var, bg=BG, fg=FG, selectcolor="#2c241a",
                           activebackground=BG, activeforeground=FG, cursor="hand2",
                           font=("Malgun Gothic", 9)).pack(side="left", padx=(0, 10))

        # 속도 설정
        sp = tk.Frame(root, bg=BG)
        sp.pack(fill="x", padx=16, pady=(8, 14))
        self._slider(sp, "키 누름(ms)", "key_hold", 10, 0)
        self._slider(sp, "키 간격(ms)", "key_gap", 10, 1)
        self._slider(sp, "사이클 휴식(ms)", "cycle_gap", 20, 2)

        self.ver_lbl = tk.Label(root, text=f"v{APP_VERSION}", bg=BG, fg=OFF,
                                font=("Malgun Gothic", 8))
        self.ver_lbl.pack(anchor="e", padx=16, pady=(0, 8))

        threading.Thread(target=self.macro.loop, daemon=True).start()
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.load_art()
        self._tick()
        if getattr(sys, "frozen", False):  # exe로 실행할 때만 자동 업데이트
            self.root.after(1500, self.check_update)

    # ---- 자동 업데이트
    def check_update(self):
        def work():
            try:
                info = check_update()
            except Exception:
                info = None
            self.root.after(0, self._on_update_info, info)

        threading.Thread(target=work, daemon=True).start()

    def _on_update_info(self, info):
        if not info:
            self.ver_lbl.configure(text=f"v{APP_VERSION} · 최신 버전")
            return
        ver, url, sha = info
        self.ver_lbl.configure(text=f"v{APP_VERSION} → {ver} 업데이트 가능", fg=ACCENT)
        if not messagebox.askyesno(APP_NAME, f"새 버전 {ver} 이 있습니다.\n지금 업데이트할까요?\n(현재 v{APP_VERSION})"):
            return
        self.macro.running = False
        self._render_state(False)
        self.ver_lbl.configure(text=f"{ver} 다운로드 중…")

        def work():
            try:
                apply_update(url, sha)
                self.root.after(0, self.close)
            except Exception as e:
                self.root.after(0, lambda: (
                    self.ver_lbl.configure(text=f"v{APP_VERSION} · 업데이트 실패", fg=OFF),
                    messagebox.showerror(APP_NAME, f"업데이트 실패: {e}")))

        threading.Thread(target=work, daemon=True).start()

    def _slider(self, parent, label, attr, default, col):
        f = tk.Frame(parent, bg=BG)
        f.grid(row=0, column=col, padx=6, sticky="w")
        var = tk.IntVar(value=default)
        txt = tk.Label(f, text=f"{label}: {default}", bg=BG, fg=FG, font=("Malgun Gothic", 9))
        txt.pack(anchor="w")

        def on(v):
            ms = int(float(v))
            txt.configure(text=f"{label}: {ms}")
            setattr(self.macro, attr, ms / 1000)

        ttk.Scale(f, from_=1, to=200, variable=var, command=on, length=180).pack()

    def _tick(self):
        """150ms 마다 상태 표시·오버레이 갱신"""
        m = self.macro
        m.game_only = self.game_only.get()
        game = foreground_game_window()
        sending = m.running and (game is not None or not m.game_only)

        if not m.running:
            color, text = OFF, "정지"
        elif sending:
            color, text = ON, "동작 중"
        else:
            color, text = WAIT, "대기 (마영전 창이 앞에 없음)"
        self.dot.configure(fg=color)
        self.state_lbl.configure(text=text)
        self.btn.configure(text="정지 (Pause)" if m.running else "시작 (Pause)")

        if sending and self.show_overlay.get():
            self.overlay.show(game)
        else:
            self.overlay.hide()
        self.root.after(150, self._tick)

    def _render_state(self, running):
        pass  # 상태 표시는 _tick 이 담당

    def load_art(self):
        for lb in self.slots:
            lb.configure(image=self._blank, text="불러오는 중…")

        def work():
            try:
                imgs = fetch_random_art(3)
            except Exception:
                imgs = []
            self.root.after(0, self._show_art, imgs)

        threading.Thread(target=work, daemon=True).start()

    def _show_art(self, imgs):
        self.photos = [ImageTk.PhotoImage(i) for i in imgs]
        for i, lb in enumerate(self.slots):
            if i < len(self.photos):
                lb.configure(image=self.photos[i], text="")
            else:
                lb.configure(image=self._blank, text="불러오기 실패")

    def close(self):
        self.macro.alive = False
        self.root.destroy()


def main():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
