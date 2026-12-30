# -*- coding: utf-8 -*-
"""
Kodex Helper (마영전 코덱스 헬퍼, 옛 이름 Kodex Macro)
- 단축키(기본 Pause, 키보드·마우스 버튼 지정 가능)로 시작/정지 토글
- 동작 중: Shift -> 1 -> F1 을 순서대로 빠르게 반복 입력 (스캔코드 SendInput)
- 마영전 코덱스(heroes.ko-dex.com) 일러스트 3장을 랜덤으로 표시
- F3: 장비 슬롯 설정 창에서 고른 던전의 공속 세팅에 맞게 눌러야 할 칸을 표시
- 대화 중인 캐릭터가 좋아하는 인연 선물(또는 전체 목록)을 게임 화면 위에 표시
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
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from tkinter import messagebox, ttk

from PIL import Image, ImageGrab, ImageTk

from gifts import BOND_GIFTS, GIFT_ICONS
from slots import cell_box, match_rows, read_slots
from talk import load_shapes, read_talk, search_region

APP_NAME = "코덱스 헬퍼"
APP_VERSION = "1.0.0"
CODEX_URL = "https://heroes.ko-dex.com"
ART_PATTERN = re.compile(
    r"https://[a-z0-9]+\.supabase\.co/storage/v1/object/public/character-art/[\w/\-]+\.(?:webp|png|jpg|jpeg)"
)
THUMB_W, THUMB_H = 200, 280
GITHUB_REPO = "naraku010/kodex-macro"
EXE_ASSET = "KodexHelper.exe"

# ---------------------------------------------------------------- 키 입력
user32 = ctypes.WinDLL("user32", use_last_error=True)

VK_PAUSE = 0x13
VK_F3 = 0x72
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


def key_down(vk):
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


# ---------------------------------------------------------------- 단축키 이름
# 매크로가 직접 보내는 키(Shift, 1, F1)는 단축키로 쓰면 스스로 토글되므로 금지
FORBIDDEN_VK = {0x01, 0x10, 0xA0, 0xA1, 0x31, 0x70}
GENERIC_VK = {0x10, 0x11, 0x12}  # Shift/Ctrl/Alt 통합코드 → 좌/우 구분 코드를 사용
KEY_NAMES = {
    0x02: "마우스 오른쪽", 0x04: "마우스 휠 클릭", 0x05: "마우스 사이드 1 (뒤로)",
    0x06: "마우스 사이드 2 (앞으로)", 0x08: "Backspace", 0x09: "Tab", 0x0D: "Enter",
    0x13: "Pause", 0x14: "Caps Lock", 0x15: "한/영", 0x19: "한자", 0x1B: "Esc", 0x20: "Space",
    0x21: "Page Up", 0x22: "Page Down", 0x23: "End", 0x24: "Home", 0x25: "←", 0x26: "↑",
    0x27: "→", 0x28: "↓", 0x2C: "Print Screen", 0x2D: "Insert", 0x2E: "Delete",
    0x5B: "왼쪽 Win", 0x5C: "오른쪽 Win", 0x5D: "메뉴", 0x90: "Num Lock", 0x91: "Scroll Lock",
    0xA0: "왼쪽 Shift", 0xA1: "오른쪽 Shift", 0xA2: "왼쪽 Ctrl", 0xA3: "오른쪽 Ctrl",
    0xA4: "왼쪽 Alt", 0xA5: "오른쪽 Alt", 0xC0: "`", 0xBD: "-", 0xBB: "=", 0xDB: "[",
    0xDD: "]", 0xDC: "\\", 0xBA: ";", 0xDE: "'", 0xBC: ",", 0xBE: ".", 0xBF: "/",
    0x6A: "Num *", 0x6B: "Num +", 0x6D: "Num -", 0x6E: "Num .", 0x6F: "Num /",
}


def key_name(vk):
    if vk in KEY_NAMES:
        return KEY_NAMES[vk]
    if 0x30 <= vk <= 0x39 or 0x41 <= vk <= 0x5A:
        return chr(vk)
    if 0x60 <= vk <= 0x69:
        return f"Num {vk - 0x60}"
    if 0x70 <= vk <= 0x87:
        return f"F{vk - 0x6F}"
    return f"키 0x{vk:02X}"


# ---------------------------------------------------------------- 설정 저장
# 옛 이름(Kodex Macro) 때부터 쓰던 설정을 이어 쓰려고 폴더 이름은 그대로 둔다
CONFIG_PATH = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "KodexMacro", "config.json")
DEFAULTS = {"hotkey": VK_PAUSE, "key_hold": 10, "key_gap": 10, "cycle_gap": 20,
            "game_only": True, "show_overlay": True, "background": False,
            "show_gifts": True, "gifts_mode": "talk",
            "slot_name": "", "slot_raid": ""}  # gifts_mode: talk | left | right


def load_config():
    cfg = dict(DEFAULTS)
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            cfg.update({k: v for k, v in json.load(f).items() if k in DEFAULTS})
    except Exception:
        pass
    if cfg["hotkey"] in FORBIDDEN_VK:
        cfg["hotkey"] = VK_PAUSE
    return cfg


def save_config(cfg):
    try:
        os.makedirs(os.path.dirname(CONFIG_PATH), exist_ok=True)
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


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


def process_name(hwnd):
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wt.DWORD(len(buf))
        if not kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return ""
        return os.path.basename(buf.value).lower()
    finally:
        kernel32.CloseHandle(h)


def foreground_game_window():
    """앞에 떠 있는 창이 마영전 클라이언트면 hwnd, 아니면 None"""
    hwnd = user32.GetForegroundWindow()
    if hwnd and process_name(hwnd) in GAME_EXES:
        return hwnd
    return None


WNDENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
user32.EnumWindows.argtypes = [WNDENUMPROC, wt.LPARAM]
user32.IsWindowVisible.argtypes = [wt.HWND]
user32.IsWindow.argtypes = [wt.HWND]
user32.GetWindowTextLengthW.argtypes = [wt.HWND]
user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
_game_cache = {"hwnd": None, "t": 0.0}


def find_game_window():
    """앞에 있든 뒤에 있든 마영전 메인 창 hwnd (1초 캐시)"""
    now = time.monotonic()
    h = _game_cache["hwnd"]
    if h and now - _game_cache["t"] < 1.0 and user32.IsWindow(h):
        return h
    found = []

    def cb(hwnd, _):
        if user32.IsWindowVisible(hwnd) and user32.GetWindowTextLengthW(hwnd) > 0 \
                and process_name(hwnd) in GAME_EXES:
            found.append(hwnd)
            return False
        return True

    user32.EnumWindows(WNDENUMPROC(cb), 0)
    _game_cache.update(hwnd=found[0] if found else None, t=now)
    return _game_cache["hwnd"]


# 백그라운드 모드: 스캔코드 → 가상키 (PostMessage 용)
SC_TO_VK = {SC_LSHIFT: 0x10, SC_1: 0x31, SC_F1: 0x70}
WM_KEYDOWN, WM_KEYUP = 0x0100, 0x0101


def post_key(hwnd, sc, up=False):
    """창에 직접 키 메시지 전송 (게임이 무시할 수 있음 — 실험 기능)"""
    lparam = 1 | (sc << 16)
    if up:
        lparam |= 0xC0000000
    user32.PostMessageW(hwnd, WM_KEYUP if up else WM_KEYDOWN, SC_TO_VK[sc], lparam)


def pick_target(game_only, background):
    """('fg', hwnd) 앞 창에 SendInput / ('bg', hwnd) 게임 창에 PostMessage / (None, None) 대기"""
    fg = foreground_game_window()
    if fg:
        return "fg", fg
    if background:
        g = find_game_window()
        if g:
            return "bg", g
    if not game_only:
        return "fg", None
    return None, None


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
        self.background = False  # 실험: 마영전이 뒤에 있어도 게임 창에 직접 전송
        self.game_hwnd = None   # 현재 앞에 있는 마영전 창 (없으면 None)
        self.mode = None        # 'fg' | 'bg' | None
        self.hotkey = VK_PAUSE  # 시작/정지 단축키 (가상키 코드, 마우스 버튼 포함)
        self.capturing = False  # 단축키 지정 중에는 토글하지 않음
        self._was_down = False

    def can_send(self):
        self.mode, self.game_hwnd = pick_target(self.game_only, self.background)
        return self.mode is not None

    def _press(self, sc, up=False):
        if self.mode == "bg":
            post_key(self.game_hwnd, sc, up)
        else:
            send_scan(sc, up)

    def toggle(self):
        self.running = not self.running
        self.on_change(self.running)

    def _check_hotkey(self):
        d = key_down(self.hotkey)
        if d and not self._was_down and not self.capturing:
            self.toggle()
        self._was_down = d

    def loop(self):
        while self.alive:
            self._check_hotkey()
            if self.running and not self.can_send():
                time.sleep(0.05)  # 게임 창이 아니면 대기
            elif self.running:
                for sc in SEQUENCE:
                    mode = self.mode
                    self._press(sc)
                    time.sleep(self.key_hold)
                    self._press(sc, up=True)
                    time.sleep(self.key_gap)
                    self._check_hotkey()
                    if not self.running or not self.can_send() or self.mode != mode:
                        break  # 정지·창 전환 시 사이클 중단
                time.sleep(self.cycle_gap)
            else:
                time.sleep(0.01)


# ---------------------------------------------------------------- 코덱스 일러
def http_get(url, timeout=10):
    req = urllib.request.Request(url, headers={"User-Agent": f"KodexHelper/{APP_VERSION}"})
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


# ---------------------------------------------------------------- 인연 선물
def resource_path(*parts):
    """소스 실행이든 onefile exe 든 함께 넣은 파일의 경로"""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, *parts)


def load_gift_icons(size=20):
    icons = {}
    for gift, file in GIFT_ICONS.items():
        try:
            img = Image.open(resource_path("assets", "gifts", file)).convert("RGBA")
            icons[gift] = ImageTk.PhotoImage(img.resize((size, size), Image.LANCZOS))
        except Exception:
            pass  # 아이콘이 없으면 이름만 보여준다
    return icons


class TalkWatcher:
    """게임이 앞에 있을 때 대화창을 살펴 지금 대화 중인 캐릭터를 알려준다"""

    INTERVAL = 0.4
    MISSES_TO_CLEAR = 2  # 글자가 잠깐 안 읽혀도 깜빡이지 않게

    def __init__(self):
        self.enabled = False
        self.alive = True
        self.talk = None  # (캐릭터, 이름 글자의 화면 x, y, 글자 높이)

    def loop(self):
        shapes = load_shapes()
        misses = 0
        while self.alive and shapes:
            hwnd = foreground_game_window() if self.enabled else None
            if not hwnd:
                self.talk = None
            else:
                found = None
                try:
                    region = search_region(*window_rect(hwnd))
                    found = read_talk(shapes, ImageGrab.grab(region, all_screens=True))
                except Exception:
                    pass  # 창을 옮기거나 닫는 순간의 캡처 실패
                if found:
                    misses = 0
                    self.talk = found.hero, region[0] + found.x, region[1] + found.y, found.h
                else:
                    misses += 1
                    if misses >= self.MISSES_TO_CLEAR:
                        self.talk = None
            time.sleep(self.INTERVAL)


# ---------------------------------------------------------------- 공속 세팅 도우미
SLOT_API = CODEX_URL + "/api/speed-setting"


def api_get(url, timeout=30):
    """코덱스 API 응답. 실패하면 화면에 보여줄 문장을 담은 RuntimeError"""
    try:
        return json.loads(http_get(url, timeout))
    except urllib.error.HTTPError as e:
        try:
            message = json.loads(e.read())["error"]["message"]
        except Exception:
            message = "코덱스에서 정보를 받지 못했습니다."
        if e.code == 400 and "parameter" in message:
            message = "캐릭터를 찾지 못했습니다. 이름을 확인해 주세요."
        raise RuntimeError(message)
    except Exception:
        raise RuntimeError("코덱스에 연결하지 못했습니다.")


class SlotHelper:
    """F3을 누르면 슬롯 설정 창을 찾아 눌러야 할 칸을 알려준다. 창을 옮기면 따라간다"""

    INTERVAL = 0.25
    PLAN_TTL = 60       # 장비를 바꿨을 수 있으니 F3을 누를 때 이보다 오래된 계산은 새로 받는다
    LOST_SECONDS = 4    # 창이 이만큼 안 보이면 끈다
    NOTICE_SECONDS = 4

    def __init__(self):
        self.alive = True
        self.on = False
        self.name = ""
        self.raid = ""       # 전투 key
        self.blocked = False  # F3을 시작/정지 단축키로 쓰는 중
        self.view = None     # {"text", "ok", "boxes", "grid"} 화면에 그릴 것
        self._plan = None    # (이름, 전투, 받은 시각, 내용)
        self._hit = threading.Event()

    def _notice(self, text):
        self.view = {"text": text, "boxes": [], "grid": None, "until": time.monotonic() + self.NOTICE_SECONDS}

    def watch_key(self):
        """화면을 살피는 동안 짧게 누른 F3도 놓치지 않게 따로 본다"""
        was_down = False
        while self.alive:
            down = key_down(VK_F3)
            if down and not was_down and not self.blocked and foreground_game_window():
                self._hit.set()
            was_down = down
            time.sleep(0.01)

    def _load_plan(self):
        name, raid = self.name, self.raid
        plan = self._plan
        if plan and plan[:2] == (name, raid) and time.monotonic() - plan[2] < self.PLAN_TTL:
            return
        self._notice("공속 세팅 계산 중…")
        query = urllib.parse.urlencode({"character_name": name, "raid": raid})
        self._plan = name, raid, time.monotonic(), api_get(f"{SLOT_API}?{query}")

    def _start(self):
        if not self.name or not self.raid:
            self._notice("헬퍼 창에서 캐릭터 이름과 던전을 먼저 정해 주세요")
            return
        try:
            self._load_plan()
        except RuntimeError as e:
            self._notice(str(e))
            return
        if self._plan[:2] != (self.name, self.raid):
            return  # 계산하는 사이에 캐릭터나 던전을 바꿨다
        self.on = True
        self._seen = time.monotonic()

    def _stop(self):
        self.on = False
        self.view = None

    def _look(self, hwnd):
        rect = window_rect(hwnd)
        grid = read_slots(ImageGrab.grab(rect, all_screens=True))
        now = time.monotonic()
        if not grid:
            if now - self._seen > self.LOST_SECONDS:
                self.on = False
                self._notice("착용 장비 슬롯 설정 창을 열고 F3을 눌러 주세요")
            elif now - self._seen > 0.6:
                self.view = None  # 창을 닫았거나 가려졌다
            return
        self._seen = now
        plan = self._plan[3]
        rows = match_rows(grid, plan["rows"])
        if rows is None:
            self.on = False
            self._notice(f"화면의 장비가 {self._plan[0]}의 장비 정보와 다릅니다")
            return
        boxes = []
        for i, (seen, row) in enumerate(zip(grid.picks, rows)):
            for p, part in enumerate(row["parts"]):
                if part and all(part["labels"]) and seen[p] != part["pick"]:
                    x0, y0, x1, y1 = cell_box(grid, i, p, part["pick"])
                    boxes.append((x0 + rect[0], y0 + rect[1], x1 + rect[0], y1 + rect[1]))
        caps = plan["caps"]
        text = (f"크리 {plan['critical']:.0f}/{caps['critical']} · 밸런스 {plan['balance']:.0f}/{caps['balance']}"
                f" · 공속 {plan['attackSpeed']:.0f}")
        text = (f"노란 칸 {len(boxes)}개를 누르세요" if boxes else "맞췄습니다. 저장을 누르세요") + f"   {text}"
        self.view = {"text": text, "boxes": boxes,
                     "grid": (grid.x + rect[0], grid.y + rect[1], grid.pitch, len(grid.picks))}

    def loop(self):
        threading.Thread(target=self.watch_key, daemon=True).start()
        last = 0
        while self.alive:
            time.sleep(0.02)
            game = foreground_game_window()
            if self._hit.is_set():
                self._hit.clear()
                if self.on:
                    self._stop()
                else:
                    self._start()
            now = time.monotonic()
            view = self.view
            if view and view.get("until", now) < now:
                self.view = None
            if self.on and game and now - last >= self.INTERVAL:
                try:
                    self._look(game)
                except OSError:
                    pass  # 창을 옮기거나 닫는 순간의 캡처 실패
                last = time.monotonic()
            if not self.on and self.view and "until" not in self.view:
                self.view = None  # 확인하는 사이에 꺼졌다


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


OVERLAY_BG = "#0e0b08"


class Overlay:
    """게임 화면 위에 뜨는 창 (클릭 통과, 포커스 안 뺏음). 내용과 위치는 하위 클래스가 정한다"""

    def __init__(self, root):
        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.attributes("-alpha", 0.85)
        self.win.configure(bg=OVERLAY_BG)
        self.build()
        self.win.withdraw()
        self.win.update_idletasks()
        hwnd = user32.GetParent(self.win.winfo_id()) or self.win.winfo_id()
        ex = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        user32.SetWindowLongW(hwnd, GWL_EXSTYLE,
                              ex | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE)
        self.shown = False

    def build(self):
        raise NotImplementedError

    def position(self, left, top, right, bottom):
        raise NotImplementedError

    def show(self, game_hwnd):
        if game_hwnd:
            rect = window_rect(game_hwnd)
        else:
            rect = 0, 0, self.win.winfo_screenwidth(), self.win.winfo_screenheight()
        x, y = self.position(*rect)
        self.win.geometry(f"+{x}+{y}")
        if not self.shown:
            self.win.deiconify()
            self.win.attributes("-topmost", True)
            self.shown = True

    def hide(self):
        if self.shown:
            self.win.withdraw()
            self.shown = False


class StatusOverlay(Overlay):
    """위쪽 가운데의 '헬퍼 동작 중' 표시"""

    def build(self):
        tk.Label(self.win, text="● 헬퍼 동작 중", bg=OVERLAY_BG, fg=ON,
                 font=("Malgun Gothic", 10, "bold"), padx=10, pady=3).pack()

    def position(self, left, top, right, bottom):
        return (left + right - self.win.winfo_reqwidth()) // 2, top + 40


class GiftOverlay(Overlay):
    """왼쪽이나 오른쪽 가장자리의 캐릭터별 인연 선물 목록"""

    side = "right"

    def build(self):
        self.icons = load_gift_icons()
        tk.Label(self.win, text="캐릭터별 인연 선물", bg=OVERLAY_BG, fg=ACCENT,
                 font=("Malgun Gothic", 9, "bold")).grid(row=0, column=0, columnspan=3, sticky="w", padx=8, pady=(5, 2))
        for r, (hero, *gifts) in enumerate(BOND_GIFTS, start=1):
            tk.Label(self.win, text=hero, bg=OVERLAY_BG, fg=ACCENT, bd=0, pady=0,
                     font=("Malgun Gothic", 9, "bold")).grid(row=r, column=0, sticky="w", padx=(8, 6))
            for c, gift in enumerate(gifts, start=1):
                tk.Label(self.win, text=f" {gift}", image=self.icons.get(gift, ""), compound="left",
                         bg=OVERLAY_BG, fg=FG, bd=0, pady=0,
                         font=("Malgun Gothic", 9)).grid(row=r, column=c, sticky="w", padx=(0, 8))
        self.win.grid_rowconfigure(len(BOND_GIFTS) + 1, minsize=5)

    def position(self, left, top, right, bottom):
        w, h = self.win.winfo_reqwidth(), self.win.winfo_reqheight()
        x = left + 12 if self.side == "left" else right - w - 12
        return x, max(top, (top + bottom - h) // 2)


class TalkGiftOverlay(Overlay):
    """대화 상대의 초상화 옆에 그 캐릭터가 좋아하는 선물 두 가지"""

    GIFTS = {hero: gifts for hero, *gifts in BOND_GIFTS}

    def build(self):
        self.icons = load_gift_icons(40)
        self.hero = None
        self.at = (0, 0, 0)
        tk.Label(self.win, text="좋아하는 선물", bg=OVERLAY_BG, fg=ACCENT,
                 font=("Malgun Gothic", 10, "bold")).pack(anchor="w", padx=12, pady=(7, 2))
        self.rows = [tk.Label(self.win, compound="left", bg=OVERLAY_BG, fg=FG, bd=0,
                              font=("Malgun Gothic", 12, "bold")) for _ in range(2)]
        for row in self.rows:
            row.pack(anchor="w", padx=12, pady=(0, 6))

    def set_talk(self, hero, x, y, h):
        self.at = x, y, h
        if hero != self.hero:
            self.hero = hero
            for row, gift in zip(self.rows, self.GIFTS[hero]):
                row.configure(text=f"  {gift}", image=self.icons.get(gift, ""))
            self.win.update_idletasks()

    def position(self, left, top, right, bottom):
        # 이름 글자 크기를 자로 삼아 초상화 오른쪽, 대화창 바로 위에 둔다.
        # 대화창 오른쪽에 대화 주제 창이 붙으므로 대화창 끝(이름에서 약 22.7글자)을 넘지 않는다
        x, y, h = self.at
        return x + int(22.2 * h) - self.win.winfo_reqwidth(), y - 2 * h - self.win.winfo_reqheight()


class SlotOverlay(Overlay):
    """슬롯 설정 창 위에 눌러야 할 칸의 노란 테두리와 안내 한 줄"""

    CLEAR = "#010203"  # 이 색은 투명하게 비친다

    def build(self):
        self.win.attributes("-alpha", 1.0)
        self.win.configure(bg=self.CLEAR)
        self.win.attributes("-transparentcolor", self.CLEAR)
        self.canvas = tk.Canvas(self.win, bg=self.CLEAR, highlightthickness=0, bd=0)
        self.canvas.pack()
        self.drawn = None

    def set_view(self, view):
        self.view = view

    def show(self, game_hwnd):
        rect = window_rect(game_hwnd)
        if self.drawn != (self.view, rect):
            self.drawn = self.view, rect
            self.draw(*rect)
        super().show(game_hwnd)

    def draw(self, left, top, right, bottom):
        c = self.canvas
        c.delete("all")
        c.configure(width=right - left, height=bottom - top)
        grid = self.view["grid"]
        if grid:
            x, y, pitch, rows = grid
            size = max(12, round(pitch * 0.55))
            cx = x - left + 8.9 * pitch
            cy = y - top - 5.4 * pitch  # 창 바로 위
            if cy < size:
                cy = y - top + (rows + 3.6) * pitch  # 위에 자리가 없으면 창 아래
        else:
            size, cx, cy = 20, (right - left) / 2, (bottom - top) * 0.2
            pitch = 36
        for x0, y0, x1, y1 in self.view["boxes"]:
            w = max(2, round(pitch / 12))
            c.create_rectangle(x0 - left, y0 - top, x1 - left, y1 - top, outline="#ffd24a", width=w)
        label = c.create_text(cx, cy, text=self.view["text"], fill="#ffe9a8",
                              font=("Malgun Gothic", -size, "bold"))
        x0, y0, x1, y1 = c.bbox(label)
        c.tag_lower(c.create_rectangle(x0 - 12, y0 - 5, x1 + 12, y1 + 5, fill=OVERLAY_BG, outline=ACCENT), label)

    def position(self, left, top, right, bottom):
        return left, top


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

        self.cfg = load_config()
        self.macro = Macro(lambda r: None)  # 화면 갱신은 _tick 에서 주기적으로
        self.macro.hotkey = self.cfg["hotkey"]
        self.photos = []
        self.overlay = StatusOverlay(root)
        self.gift_overlay = GiftOverlay(root)
        self.talk_overlay = TalkGiftOverlay(root)
        self.watcher = TalkWatcher()
        self.slot_overlay = SlotOverlay(root)
        self.slots_helper = SlotHelper()

        # 헤더
        head = tk.Frame(root, bg=BG)
        head.pack(fill="x", padx=16, pady=(14, 6))
        tk.Label(head, text="마영전 코덱스 헬퍼", bg=BG, fg=ACCENT,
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
        self.btn = tk.Button(st, text="▶ 시작", command=self.macro.toggle, width=12,
                             bg="#2c241a", fg=FG, relief="flat", activebackground=ACCENT,
                             cursor="hand2", font=("Malgun Gothic", 10, "bold"))
        self.btn.pack(side="right")

        # 단축키
        hk = tk.Frame(root, bg=BG)
        hk.pack(fill="x", padx=16, pady=(2, 0))
        tk.Label(hk, text="시작/정지 단축키", bg=BG, fg=FG, font=("Malgun Gothic", 10)).pack(side="left")
        self.hk_lbl = tk.Label(hk, text=key_name(self.macro.hotkey), bg="#2c241a", fg=ACCENT,
                               font=("Malgun Gothic", 10, "bold"), padx=10, pady=1)
        self.hk_lbl.pack(side="left", padx=8)
        self.hk_btn = tk.Button(hk, text="변경", command=self.start_capture, bg=BG, fg=FG,
                                relief="groove", activebackground=ACCENT, cursor="hand2",
                                font=("Malgun Gothic", 9), padx=8)
        self.hk_btn.pack(side="left")
        tk.Label(hk, text="입력: Shift → 1 → F1 반복", bg=BG, fg=OFF,
                 font=("Malgun Gothic", 9)).pack(side="right")

        opt = tk.Frame(root, bg=BG)
        opt.pack(fill="x", padx=12, pady=(4, 0))
        self.game_only = tk.BooleanVar(value=self.cfg["game_only"])
        self.show_overlay = tk.BooleanVar(value=self.cfg["show_overlay"])
        self.background = tk.BooleanVar(value=self.cfg["background"])
        for text, var in (("마영전 창에서만 입력", self.game_only), ("동작 중 오버레이 표시", self.show_overlay),
                          ("백그라운드 모드 (실험)", self.background)):
            tk.Checkbutton(opt, text=text, variable=var, bg=BG, fg=FG, selectcolor="#2c241a",
                           activebackground=BG, activeforeground=FG, cursor="hand2",
                           font=("Malgun Gothic", 9)).pack(side="left", padx=(0, 10))

        gf = tk.Frame(root, bg=BG)
        gf.pack(fill="x", padx=12, pady=(2, 0))
        self.show_gifts = tk.BooleanVar(value=self.cfg["show_gifts"])
        self.gifts_mode = tk.StringVar(value=self.cfg["gifts_mode"])
        look = dict(bg=BG, fg=FG, selectcolor="#2c241a", activebackground=BG, activeforeground=FG,
                    cursor="hand2", font=("Malgun Gothic", 9))
        tk.Checkbutton(gf, text="게임 화면에 인연 선물 표시", variable=self.show_gifts,
                       **look).pack(side="left", padx=(0, 10))
        for text, value in (("대화 상대만", "talk"), ("전체 목록 (왼쪽)", "left"), ("전체 목록 (오른쪽)", "right")):
            tk.Radiobutton(gf, text=text, value=value, variable=self.gifts_mode, **look).pack(side="left")

        # 공속 세팅 도우미
        sf = tk.Frame(root, bg=BG)
        sf.pack(fill="x", padx=16, pady=(6, 0))
        tk.Label(sf, text="공속 세팅 (F3)", bg=BG, fg=ACCENT, font=("Malgun Gothic", 9, "bold")).pack(side="left")
        tk.Label(sf, text="캐릭터", bg=BG, fg=FG, font=("Malgun Gothic", 9)).pack(side="left", padx=(10, 4))
        self.slot_name = tk.StringVar(value=self.cfg["slot_name"])
        tk.Entry(sf, textvariable=self.slot_name, width=14, bg="#2c241a", fg=FG, insertbackground=FG,
                 relief="flat", font=("Malgun Gothic", 9)).pack(side="left", ipady=2)
        tk.Label(sf, text="던전", bg=BG, fg=FG, font=("Malgun Gothic", 9)).pack(side="left", padx=(10, 4))
        style.configure("Raid.TCombobox", fieldbackground="#2c241a", background="#2c241a", foreground=FG,
                        arrowcolor=ACCENT, bordercolor="#2c241a", lightcolor="#2c241a", darkcolor="#2c241a")
        style.map("Raid.TCombobox", fieldbackground=[("readonly", "#2c241a")], foreground=[("readonly", FG)],
                  selectbackground=[("readonly", "#2c241a")], selectforeground=[("readonly", FG)])
        self.raids = []
        self.raid_box = ttk.Combobox(sf, state="readonly", style="Raid.TCombobox", height=16,
                                     font=("Malgun Gothic", 9))
        self.raid_box.set("불러오는 중…")
        self.raid_box.pack(side="left", fill="x", expand=True)
        self.raid_box.bind("<<ComboboxSelected>>", self._on_raid)
        self.raid_box.bind("<Button-1>", lambda e: None if self.raids else self.load_raids())
        self.slot_raid = self.cfg["slot_raid"]
        self.slot_hint = tk.Label(root, bg=BG, fg=OFF, font=("Malgun Gothic", 8), anchor="w")
        self.slot_hint.pack(fill="x", padx=16)

        # 속도 설정
        sp = tk.Frame(root, bg=BG)
        sp.pack(fill="x", padx=16, pady=(8, 14))
        self._slider(sp, "키 누름(ms)", "key_hold", 0)
        self._slider(sp, "키 간격(ms)", "key_gap", 1)
        self._slider(sp, "사이클 휴식(ms)", "cycle_gap", 2)

        self.ver_lbl = tk.Label(root, text=f"v{APP_VERSION}", bg=BG, fg=OFF,
                                font=("Malgun Gothic", 8))
        self.ver_lbl.pack(anchor="e", padx=16, pady=(0, 8))

        threading.Thread(target=self.macro.loop, daemon=True).start()
        threading.Thread(target=self.watcher.loop, daemon=True).start()
        threading.Thread(target=self.slots_helper.loop, daemon=True).start()
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.load_art()
        root.after(100, self.load_raids)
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

    # ---- 공속 세팅 도우미
    def load_raids(self):
        def work():
            try:
                raids = api_get(SLOT_API)["raids"]
            except Exception:
                raids = []
            self.root.after(0, self._show_raids, raids)

        threading.Thread(target=work, daemon=True).start()

    def _show_raids(self, raids):
        self.raids = raids
        self.raid_box.configure(values=[f"{r['label']} (크리 {r['critical']} / 밸런스 {r['balance']})" for r in raids])
        if not raids:
            self.raid_box.set("불러오기 실패 (눌러서 다시)")
            return
        keys = [r["key"] for r in raids]
        if self.slot_raid in keys:
            self.raid_box.current(keys.index(self.slot_raid))
        else:
            self.slot_raid = ""
            self.raid_box.set("던전을 고르세요")

    def _on_raid(self, _):
        self.slot_raid = self.raids[self.raid_box.current()]["key"]
        self.raid_box.selection_clear()
        self.save()

    # ---- 단축키 지정
    def start_capture(self):
        """다음에 눌리는 키보드 키/마우스 버튼을 단축키로 지정 (Esc: 취소)"""
        if self.macro.capturing:
            return
        self.macro.capturing = True
        self.hk_lbl.configure(text="키 또는 마우스 버튼을 누르세요… (Esc 취소)", fg=WAIT)
        self.hk_btn.configure(state="disabled")
        # 지금 눌려 있는 것(방금 누른 왼쪽 클릭 등)은 떼어질 때까지 무시
        self._held = {vk for vk in range(1, 255) if key_down(vk)}
        self.root.after(20, self._poll_capture)

    def _poll_capture(self):
        for vk in range(1, 255):
            down = key_down(vk)
            if vk in self._held:
                if not down:
                    self._held.discard(vk)
                continue
            if not down or vk in GENERIC_VK:
                continue
            if vk == 0x1B:  # Esc
                return self._end_capture(None)
            if vk in FORBIDDEN_VK:
                self._held.add(vk)
                self.hk_lbl.configure(text=f"{key_name(vk) if vk != 1 else '마우스 왼쪽'} 은(는) 쓸 수 없어요. 다른 키…")
                continue
            return self._end_capture(vk)
        self.root.after(20, self._poll_capture)

    def _end_capture(self, vk):
        if vk is not None:
            self.macro.hotkey = vk
            self.macro._was_down = True  # 지금 누르고 있는 그 키로 바로 토글되지 않게
            self.cfg["hotkey"] = vk
            self.save()
        self.hk_lbl.configure(text=key_name(self.macro.hotkey), fg=ACCENT)
        self.hk_btn.configure(state="normal")
        self.macro.capturing = False

    def save(self):
        self.cfg.update(game_only=self.game_only.get(), show_overlay=self.show_overlay.get(),
                        background=self.background.get(),
                        show_gifts=self.show_gifts.get(), gifts_mode=self.gifts_mode.get(),
                        slot_name=self.slot_name.get().strip(), slot_raid=self.slot_raid,
                        hotkey=self.macro.hotkey)
        save_config(self.cfg)

    def _slider(self, parent, label, attr, col):
        f = tk.Frame(parent, bg=BG)
        f.grid(row=0, column=col, padx=6, sticky="w")
        default = int(self.cfg[attr])
        setattr(self.macro, attr, default / 1000)
        var = tk.IntVar(value=default)
        txt = tk.Label(f, text=f"{label}: {default}", bg=BG, fg=FG, font=("Malgun Gothic", 9))
        txt.pack(anchor="w")

        def on(v):
            ms = int(float(v))
            txt.configure(text=f"{label}: {ms}")
            setattr(self.macro, attr, ms / 1000)
            self.cfg[attr] = ms

        ttk.Scale(f, from_=1, to=200, variable=var, command=on, length=180).pack()

    def _tick(self):
        """150ms 마다 상태 표시·오버레이 갱신"""
        m = self.macro
        m.game_only = self.game_only.get()
        m.background = self.background.get()
        mode, hwnd = pick_target(m.game_only, m.background)

        if not m.running:
            color, text = OFF, "정지"
        elif mode == "bg":
            color, text = ON, "동작 중 (백그라운드)"
        elif mode == "fg":
            color, text = ON, "동작 중"
        else:
            color, text = WAIT, "대기 (마영전 창이 앞에 없음)"
        self.dot.configure(fg=color)
        self.state_lbl.configure(text=text)
        self.btn.configure(text="■ 정지" if m.running else "▶ 시작")

        # 오버레이는 게임이 앞에 보일 때만 (백그라운드일 땐 다른 앱 위에 뜨지 않게)
        if m.running and mode == "fg" and self.show_overlay.get():
            self.overlay.show(hwnd)
        else:
            self.overlay.hide()

        # 선물은 자동 입력 시작 여부와 상관없이 게임이 앞에 있으면 표시
        game = foreground_game_window() if self.show_gifts.get() else None
        gifts = self.gifts_mode.get()
        self.watcher.enabled = bool(game) and gifts == "talk"
        talk = self.watcher.talk
        if self.watcher.enabled and talk:
            self.talk_overlay.set_talk(*talk)
            self.talk_overlay.show(game)
        else:
            self.talk_overlay.hide()
        if game and gifts != "talk":
            self.gift_overlay.side = gifts
            self.gift_overlay.show(game)
        else:
            self.gift_overlay.hide()

        # 공속 세팅: F3을 누른 동안만 슬롯 설정 창 위에 표시
        helper = self.slots_helper
        name = self.slot_name.get().strip()
        if (name, self.slot_raid) != (helper.name, helper.raid):
            helper.name, helper.raid = name, self.slot_raid
            helper.on, helper.view = False, None
        helper.blocked = m.hotkey == VK_F3 or m.capturing
        self.slot_hint.configure(text=(
            "F3이 시작/정지 단축키라 쓸 수 없습니다. 단축키를 바꿔 주세요" if m.hotkey == VK_F3 else
            "게임에서 착용 장비 슬롯 설정 창을 열고 F3을 누르면 눌러야 할 칸을 표시합니다 (다시 누르면 끔)"))
        view, game = helper.view, foreground_game_window()
        if view and game:
            self.slot_overlay.set_view(view)
            self.slot_overlay.show(game)
        else:
            self.slot_overlay.hide()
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
        self.watcher.alive = False
        self.slots_helper.alive = False
        self.save()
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
