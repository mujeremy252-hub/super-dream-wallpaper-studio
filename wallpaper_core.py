# -*- coding: utf-8 -*-
"""DreamCube Studio —— 桌面层壁纸内核（在已验证的 Dream Cube 嵌入逻辑上演进）。

职责（只负责“窗口与桌面层”，不负责素材库/HTTP）：
  * 找到 Edge，用 kiosk 全屏打开本地播放器；
  * 给 Progman 发 0x052C 生成 WorkerW，把播放窗口 SetParent 到桌面图标层后面；
  * 裁剪 Edge 残留标题条、校正客户区几何；
  * --watch 常驻看护：Explorer 重启 / 窗口被顶出后自动重新嵌入；
  * --show / --hide / --stop：显示、瞬间隐藏并重绘露出原壁纸、写退出标志并关闭。

明确不做：不调用 SystemParametersInfo 改壁纸、不写 HKCU\\Control Panel\\Desktop、
不做 ERASE 整桌面擦除。解除时只隐藏自家窗口 + 温和 RedrawWindow，用户原壁纸自然露出。

窗口识别：类名 Chrome_WidgetWin_1 且标题以 WINDOW_PREFIX 开头（由 player.html 的 <title> 决定）。
"""
import ctypes
import ctypes.wintypes as wt
import json
import os
import subprocess
import sys
import time

WINDOW_PREFIX = "DreamCube Studio WP"
MUTEX_NAME = "Global\\DreamCubeStudioHost"

u32 = ctypes.windll.user32
k32 = ctypes.WinDLL("kernel32", use_last_error=True)
try:
    u32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
except Exception:
    try:
        u32.SetProcessDPIAware()
    except Exception:
        pass

WS_CHILD = 0x40000000
WS_VISIBLE = 0x10000000
WS_POPUP = 0x80000000
WS_CAPTION = 0x00C00000
WS_THICKFRAME = 0x00040000
GWL_STYLE = -16
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
WS_EX_APPWINDOW = 0x00040000
WM_CLOSE = 0x0010
SW_HIDE = 0

SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020
SWP_SHOWWINDOW = 0x0040
FLAGS = SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED | SWP_SHOWWINDOW

P = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)


# ---------------------------------------------------------------- 路径 / 日志

def data_dir():
    d = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
                     "DreamCubeStudio")
    os.makedirs(d, exist_ok=True)
    return d


def config_path():
    return os.path.join(data_dir(), "config.json")


def stop_flag_path():
    return os.path.join(data_dir(), "stop.flag")


def kiosk_profile_dir():
    p = os.path.join(data_dir(), "kiosk-profile")
    os.makedirs(p, exist_ok=True)
    return p


def log(msg):
    try:
        line = time.strftime("%Y-%m-%d %H:%M:%S") + " " + str(msg) + "\n"
        with open(os.path.join(data_dir(), "host.log"), "a", encoding="utf-8") as f:
            f.write(line)
    except Exception:
        pass


def read_playback_state():
    """从 config.json 读 host 关心的状态。

    返回 (active, player_url, revision)：
      active = enabled 且当前素材文件仍存在；
      player_url 由控制服务写入（含端口与一次性 token）；
      revision 每次应用/解除都会 +1，用来识别“用户刚点了应用”。
    """
    try:
        with open(config_path(), "r", encoding="utf-8") as f:
            cfg = json.load(f)
    except Exception:
        return False, None, 0
    rev = int(cfg.get("revision", 0) or 0)
    if not cfg.get("enabled"):
        return False, cfg.get("player_url"), rev
    cur = cfg.get("current") or {}
    path = cur.get("path")
    if not path or not os.path.isfile(path):
        return False, cfg.get("player_url"), rev
    return True, cfg.get("player_url"), rev


# ---------------------------------------------------------------- Edge 发现

def find_edge():
    cands = []
    try:
        import winreg
        for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            try:
                with winreg.OpenKey(
                        root,
                        r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe") as h:
                    cands.append(winreg.QueryValue(h, ""))
            except Exception:
                pass
    except Exception:
        pass
    cands += [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ]
    for c in cands:
        if c and os.path.isfile(c):
            return c
    return None


# ---------------------------------------------------------------- 窗口枚举 / 几何

def _title(h):
    n = u32.GetWindowTextLengthW(h)
    if n <= 0:
        return ""
    b = ctypes.create_unicode_buffer(n + 1)
    u32.GetWindowTextW(h, b, n + 1)
    return b.value


def _cls(h):
    b = ctypes.create_unicode_buffer(256)
    u32.GetClassNameW(h, b, 256)
    return b.value


def _area(h):
    r = wt.RECT()
    u32.GetWindowRect(h, ctypes.byref(r))
    return max(0, r.right - r.left) * max(0, r.bottom - r.top), r


def _geom(h):
    pt = wt.POINT(0, 0)
    u32.ClientToScreen(h, ctypes.byref(pt))
    c = wt.RECT()
    u32.GetClientRect(h, ctypes.byref(c))
    return (pt.x, pt.y), (c.right - c.left, c.bottom - c.top)


def studio_windows():
    hits = []

    def cb(h, _l):
        if _cls(h) == "Chrome_WidgetWin_1" and _title(h).startswith(WINDOW_PREFIX):
            hits.append(h)
        return True

    u32.EnumWindows(P(cb), 0)
    u32.EnumChildWindows(u32.GetDesktopWindow(), P(cb), 0)
    seen = []
    for h in hits:
        if h not in seen:
            seen.append(h)
    return seen


def find_workerw():
    progman = u32.FindWindowW("Progman", None)
    if not progman:
        return None
    res = wt.DWORD()
    u32.SendMessageTimeoutW(progman, 0x052C, 0, 0, 0, 1000, ctypes.byref(res))
    time.sleep(0.4)

    defv = u32.FindWindowExW(progman, None, "SHELLDLL_DefView", None)
    child = u32.GetWindow(progman, 5)
    after = False
    cand = None
    while child:
        if child == defv:
            after = True
        elif after and _cls(child) == "WorkerW":
            cand = child
            break
        child = u32.GetWindow(child, 2)
    if cand:
        return cand

    extra = []

    def cb(h, _l):
        if _cls(h) == "WorkerW" and not u32.FindWindowExW(h, None, "SHELLDLL_DefView", None):
            extra.append(h)
        return True

    u32.EnumWindows(P(cb), 0)
    return extra[0] if extra else progman


def dip_size():
    sw, sh = u32.GetSystemMetrics(0), u32.GetSystemMetrics(1)
    dpi = u32.GetDpiForSystem() if hasattr(u32, "GetDpiForSystem") else 96
    return sw, sh, int(round(sw * 96 / dpi)), int(round(sh * 96 / dpi))


def _clip_to_client(hwnd):
    (cx, cy), (cw, ch) = _geom(hwnd)
    w = wt.RECT()
    u32.GetWindowRect(hwnd, ctypes.byref(w))
    x0, y0 = cx - w.left, cy - w.top
    gdi = ctypes.windll.gdi32
    hrgn = gdi.CreateRectRgn(x0, y0, x0 + cw, y0 + ch)
    u32.SetWindowRgn(hwnd, hrgn, True)
    u32.InvalidateRect(hwnd, None, True)
    u32.RedrawWindow(hwnd, None, None, 0x0001 | 0x0004 | 0x0100)


def _place(hwnd, sw, sh):
    for _ in range(12):
        (cx, cy), (cw, ch) = _geom(hwnd)
        if (cx, cy) == (0, 0) and (cw, ch) == (sw, sh):
            _clip_to_client(hwnd)
            return True
        w = wt.RECT()
        u32.GetWindowRect(hwnd, ctypes.byref(w))
        ww, wh = w.right - w.left, w.bottom - w.top
        u32.SetWindowPos(hwnd, 0, -cx, -cy, ww + (sw - cw), wh + (sh - ch), FLAGS)
        time.sleep(0.35)
    _clip_to_client(hwnd)
    return False


def _launch_edge(url):
    edge = find_edge()
    if not edge:
        raise RuntimeError("未找到 Microsoft Edge（Win10/11 自带）。")
    # 独立 user-data-dir：即使用户日常 Edge 开着，也强制起独立 kiosk 实例。
    args = [
        edge, "--kiosk", url, "--edge-kiosk-type=fullscreen",
        "--no-first-run", "--no-default-browser-check",
        "--window-position=0,0",
        "--default-background-color=FF0B0E14",
        "--user-data-dir=" + kiosk_profile_dir(),
    ]
    subprocess.Popen(args, close_fds=True)


def embed_once(url=None):
    """把最大的 Studio 播放窗口嵌进 WorkerW；没有窗口时用 url 启动 Edge。"""
    sw, sh, _, _ = dip_size()
    wins = studio_windows()

    if not wins:
        if not url:
            return "NO_URL"
        _launch_edge(url)
        for _ in range(150):  # 最多等 30s
            time.sleep(0.2)
            wins = studio_windows()
            if wins:
                for h in wins:
                    u32.ShowWindow(h, SW_HIDE)  # 首帧前先藏，防黑/防标题条闪烁
                break
    if not wins:
        return "NO_WINDOW"

    wins.sort(key=lambda h: _area(h)[0], reverse=True)
    hwnd = wins[0]
    workerw = find_workerw()
    if not workerw:
        return "NO_WORKERW"

    time.sleep(1.2)  # 等播放器首帧

    st = u32.GetWindowLongW(hwnd, GWL_STYLE)
    st = (st & ~(WS_POPUP | WS_CAPTION | WS_THICKFRAME)) | WS_CHILD | WS_VISIBLE
    u32.SetWindowLongW(hwnd, GWL_STYLE, st)
    ex = u32.GetWindowLongW(hwnd, GWL_EXSTYLE)
    u32.SetWindowLongW(hwnd, GWL_EXSTYLE,
                       (ex | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE) & ~WS_EX_APPWINDOW)
    u32.SetParent(hwnd, workerw)
    u32.SetWindowPos(hwnd, 0, 0, 0, sw, sh, FLAGS)
    time.sleep(0.3)
    ok = _place(hwnd, sw, sh)
    u32.ShowWindow(hwnd, 5)

    for h in studio_windows():
        if h == hwnd:
            continue
        u32.ShowWindow(h, SW_HIDE)
        u32.PostMessageW(h, WM_CLOSE, 0, 0)
    return "OK hwnd=%d workerw=%d fit=%s" % (hwnd, workerw, ok)


def is_placed():
    workerw = find_workerw()
    if not workerw:
        return False
    sw, sh, _, _ = dip_size()
    for h in studio_windows():
        if u32.GetParent(h) == workerw and u32.IsWindowVisible(h):
            (cx, cy), (cw, ch) = _geom(h)
            if cw > 600 and ch > 400:
                if (cx, cy) != (0, 0) or (cw, ch) != (sw, sh):
                    _place(h, sw, sh)
                return True
    return False


def reveal():
    """显示并校正已有窗口（应用/重新应用时调用，尽量快）。"""
    sw, sh, _, _ = dip_size()
    wins = studio_windows()
    if not wins:
        return False
    hwnd = max(wins, key=lambda h: _area(h)[0])
    workerw = find_workerw()
    if workerw and u32.GetParent(hwnd) != workerw:
        try:
            u32.SetParent(hwnd, workerw)
        except Exception:
            pass
    u32.ShowWindow(hwnd, 5)
    u32.SetWindowPos(hwnd, 0, 0, 0, sw, sh, FLAGS)
    _place(hwnd, sw, sh)
    return True


def hide_and_repaint():
    """瞬间撤掉播放画面并让底下原壁纸露出；不碰壁纸 API/注册表。"""
    try:
        for h in studio_windows():
            u32.ShowWindow(h, SW_HIDE)
    except Exception:
        pass
    time.sleep(0.7)
    rdw = 0x0001 | 0x0100  # INVALIDATE | UPDATENOW，不擦背景
    for cls in ("Progman", "WorkerW"):
        h = u32.FindWindowW(cls, None)
        if h:
            u32.RedrawWindow(h, None, None, rdw)


def close_windows():
    for h in studio_windows():
        try:
            u32.PostMessageW(h, WM_CLOSE, 0, 0)
        except Exception:
            pass


# ---------------------------------------------------------------- 旧版 Dream Cube 让位
# 旧安装版与本程序共用同一个 WorkerW 桌面壁纸层，且各自带看护循环；同时运行会
# 互相 SetParent / 重绘 / 重启 Edge，外在表现就是壁纸反复闪退。Windows 同一桌面
# 只有一个壁纸层，无法真正并排显示两个动态壁纸，因此采用“后操作者优先”的单活覆盖：
#   * 新版被主动应用时，用旧版自带的 stop.flag + "--stop" 协议请旧看护退出
#     （不卸载旧版、不删素材、不按进程名滥杀 Edge）；
#   * 用户手动打开旧版时，新版检测到旧播放层在显示就自动让位，且不周期抢回，
#     直到 revision 再次增长（用户在新版重新点“应用”）。

LEGACY_WINDOW_PREFIX = "Dream Cube"
LEGACY_DIR = os.path.join(
    os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "DreamCube")
LEGACY_EXE = os.path.join(LEGACY_DIR, "DreamCubeWallpaper.exe")


def legacy_stop_flag_paths():
    """旧冻结版的 flag 在 exe 同目录；源码直接运行时在 wallpaper_host.py 目录。"""
    paths = [os.path.join(LEGACY_DIR, "stop.flag")]
    try:
        import glob
        root = os.path.expanduser(
            r"~\DoubaoWork\chats\*\new-chat\DreamCube-Safe-Source-*")
        for d in glob.glob(root):
            paths.append(os.path.join(d, "stop.flag"))
    except Exception:
        pass
    out = []
    for p in paths:
        if p not in out:
            out.append(p)
    return out


def _is_embedded_layer(h):
    """窗口是否已被嵌入桌面壁纸层（WorkerW/Progman 的子窗口，或带 WS_CHILD）。

    只认嵌入态，避免把用户普通 Edge 里标题恰好以 “Dream Cube” 开头的网页窗口
    （商店页/GitHub 等）误判成壁纸并发送关闭。
    """
    try:
        parent = u32.GetParent(h)
        if parent and _cls(parent) in ("WorkerW", "Progman"):
            return True
        if u32.GetWindowLongW(h, GWL_STYLE) & WS_CHILD:
            return True
    except Exception:
        return False
    return False


def legacy_windows():
    """已嵌入桌面层的旧版播放窗口（标题前缀 'Dream Cube'，不会匹配 'DreamCube Studio'）。"""
    hits = []

    def cb(h, _l):
        try:
            if (_cls(h) == "Chrome_WidgetWin_1"
                    and _title(h).startswith(LEGACY_WINDOW_PREFIX)
                    and _is_embedded_layer(h)):
                hits.append(h)
        except Exception:
            pass
        return True

    try:
        u32.EnumWindows(P(cb), 0)
        u32.EnumChildWindows(u32.GetDesktopWindow(), P(cb), 0)
    except Exception:
        pass
    seen = []
    for h in hits:
        if h not in seen:
            seen.append(h)
    return seen


def legacy_is_showing():
    """旧播放窗口可见且已是壁纸尺寸（或挂在 WorkerW 后）。只查询，不发 0x052C。"""
    for h in legacy_windows():
        try:
            if not u32.IsWindowVisible(h):
                continue
            parent = u32.GetParent(h)
            if parent and _cls(parent) == "WorkerW":
                return True
            (_cx, _cy), (cw, ch) = _geom(h)
            if cw > 600 and ch > 400:
                return True
        except Exception:
            continue
    return False


def request_legacy_stop(timeout=7.0):
    """请旧版壁纸引擎停止并让看护退出。只操作旧前缀窗口与旧 stop.flag。"""
    for fp in legacy_stop_flag_paths():
        try:
            os.makedirs(os.path.dirname(fp), exist_ok=True)
            with open(fp, "w", encoding="utf-8") as f:
                f.write("stop")
        except OSError:
            pass
    if os.path.isfile(LEGACY_EXE):
        try:
            # 旧 main 对 --stop 是一次性处理：写 flag、隐藏重绘、关窗后退出，
            # 不会因为互斥体而新起一个 watch。
            subprocess.Popen([LEGACY_EXE, "--stop"], close_fds=True)
        except OSError:
            pass
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not legacy_windows():
            break
        time.sleep(0.4)
    for h in legacy_windows():
        try:
            u32.PostMessageW(h, WM_CLOSE, 0, 0)
        except Exception:
            pass
    try:
        log("legacy stop requested, windows_left=%d" % len(legacy_windows()))
    except Exception:
        pass


def write_stop_flag():
    try:
        with open(stop_flag_path(), "w", encoding="utf-8") as f:
            f.write("stop")
    except OSError:
        pass


def clear_stop_flag():
    try:
        os.remove(stop_flag_path())
    except OSError:
        pass


WAKE_EVENT_NAME = "Global\\DreamCubeStudioWake"


def create_wake_event():
    """自动复位事件：控制进程 SetEvent 后，看护循环立即醒来处理。"""
    return k32.CreateEventW(None, False, False, WAKE_EVENT_NAME)


def wake_host():
    """唤醒看护进程。返回 True 表示命名事件存在（host 大概率在运行）。"""
    EVENT_MODIFY_STATE = 0x0002
    SYNCHRONIZE = 0x00100000
    h = k32.OpenEventW(EVENT_MODIFY_STATE | SYNCHRONIZE, False, WAKE_EVENT_NAME)
    if not h:
        return False
    try:
        k32.SetEvent(h)
        return True
    finally:
        k32.CloseHandle(h)


# ---------------------------------------------------------------- 看护循环

def host_loop(url=None):
    k32.CreateMutexW(None, False, MUTEX_NAME)
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        log("host already running, exit")
        return 0

    log("host watch start url=%s" % (url or "<from config>"))
    # 新实例被拉起即代表进入运行态：清掉上一代 --stop 残留标记，
    # 否则开机自启或再次“应用”时会一进循环就退出。
    clear_stop_flag()
    for _ in range(40):  # 开机时等 Explorer
        if u32.FindWindowW("Progman", None):
            break
        time.sleep(1.0)

    was_active = False
    yielded = False        # 是否已把桌面层让给手动打开的旧引擎
    handled_rev = None     # 已执行过“应用/接管”的 revision
    wake_ev = create_wake_event()
    while True:
        if os.path.isfile(stop_flag_path()):
            log("stop flag -> release and exit")
            hide_and_repaint()
            close_windows()
            return 0

        active, cfg_url, rev = read_playback_state()
        player_url = url or cfg_url

        try:
            if not active:
                # 只在 运行->解除 的跳变时收一次画面，避免反复重绘。
                if was_active or yielded:
                    log("disabled -> hide/repaint/close")
                    hide_and_repaint()
                    close_windows()
                was_active = False
                yielded = False
                handled_rev = rev

            elif yielded:
                # 已让给旧版：不调用 is_placed/embed（那会发 0x052C 并抢 z-order），
                # 只等用户在新版重新点应用（revision 增长）后接管。
                if rev > (handled_rev or 0):
                    log("new revision %s -> resume and take over" % rev)
                    yielded = False

            if active and not yielded:
                if handled_rev != rev:
                    # 用户主动应用，或 host 在应用态被拉起：先请旧引擎停止，再嵌入。
                    if legacy_windows():
                        log("takeover: requesting legacy stop")
                        request_legacy_stop()
                    log("embed: %s" % embed_once(player_url))
                    handled_rev = rev
                    was_active = True
                elif legacy_is_showing():
                    # 同一播放周期内用户手动打开了旧版：后操作者优先，新版让位一次，
                    # 之后不再每 5 秒把画面抢回来（这是旧版反复闪退的根源）。
                    log("legacy engine became active -> yield desktop layer")
                    hide_and_repaint()
                    close_windows()
                    yielded = True
                    was_active = False
                elif not is_placed():
                    log("embed: %s" % embed_once(player_url))
                    was_active = True
                else:
                    was_active = True
        except Exception as e:
            log("loop error: %r" % e)

        # 最多等 5 秒；控制进程 set 命名事件时立即醒来处理应用/解除。
        if wake_ev:
            k32.WaitForSingleObject(wake_ev, 5000)
        else:
            time.sleep(5)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    url = None
    if "--url" in argv:
        i = argv.index("--url")
        if i + 1 < len(argv):
            url = argv[i + 1]

    if "--hide" in argv:
        hide_and_repaint()
        print("hidden")
        return 0

    if "--show" in argv:
        ok = reveal()
        print("shown" if ok else "no-window")
        return 0

    if "--stop" in argv:
        write_stop_flag()
        hide_and_repaint()
        time.sleep(0.4)
        close_windows()
        print("stopped")
        return 0

    if "--host" in argv or "--watch" in argv:
        return host_loop(url)

    # 默认：尝试嵌入一次（便于调试）
    print(embed_once(url))
    return 0


if __name__ == "__main__":
    sys.exit(main())
