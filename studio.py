# -*- coding: utf-8 -*-
"""DreamCube Studio —— 壁纸工坊控制中心。

一个纯标准库的本地程序（Win10/11 + Edge）：

  * 127.0.0.1 本地 HTTP 服务（随机 token），给控制台和播放器提供页面/API/媒体；
  * 用 Edge --app 打开无地址栏控制台（看起来像原生窗口）；
  * 素材只登记用户文件的绝对路径，不复制、不删除；
  * 应用/解除通过 config.json + 命名事件与 wallpaper_core 的 --host 看护进程协作；
  * 开机自启 = Startup 目录里指向 `studio --host` 的快捷方式。

用法：
  python studio.py            启动控制服务并打开控制台
  python studio.py --host     壁纸看护（由应用动作/开机自启拉起，一般不手动用）
"""
import ctypes
import json
import mimetypes
import os
import re
import secrets
import subprocess
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import wallpaper_core as core

# 内部稳定标识：数据目录 / 互斥体 / 服务版本均沿用英文，不随界面语言变化。
# 注意：APP_NAME / 数据目录 / 互斥体是内部稳定标识，不随对外品牌名变化，
# 改动会让已有配置、开机项、壁纸看护单实例和窗口查找全部失效。
APP_NAME = "DreamCubeStudio"
STARTUP_LNK_LEGACY = "DreamCube Studio.lnk"
STARTUP_LNK_ZH = "超级梦幻壁纸工坊.lnk"
STARTUP_LNK_EN = "Super Dream Wallpaper Studio.lnk"
# 上一版误带 “Cube” 的英文开机名，切换时一并清理。
STARTUP_LNK_EN_OLD = "DreamCube Wallpaper Studio.lnk"
STARTUP_ALL_LNKS = (
    STARTUP_LNK_LEGACY, STARTUP_LNK_EN_OLD,
    STARTUP_LNK_ZH, STARTUP_LNK_EN,
)
NO_WIN = 0x08000000
DETACHED = 0x00000008

DEFAULT_SETTINGS = {
    "audio": False,
    "loop": True,
    "fade": False,
    "fit": "cover",          # cover=crop-fill / contain=fit-inside / fill=stretch
    "autoStart": False,
    "minimizeTray": True,
    "language": "zh",        # zh | en
}

MESSAGES = {
    "zh": {
        "select_first": "请先选择一个素材。",
        "file_missing": "素材文件不存在（可能被移动或删除）：%s",
        "applying": "应用中：%s",
        "released": "已解除，原壁纸已恢复；素材保留。",
        "bad_paths": "paths 必须是数组",
        "asset_not_found": "素材不存在",
        "autostart_failed": "开机自启快捷方式创建失败",
        "pick_title": "选择要作为壁纸的视频或 GIF",
        "pick_filter": "视频/GIF (*.mp4;*.webm;*.mov;*.mkv;*.avi;*.gif)|"
                       "*.mp4;*.webm;*.mov;*.mkv;*.avi;*.gif|所有文件 (*.*)|*.*",
        "startup_desc": "超级梦幻壁纸工坊壁纸看护进程",
        "upload_bad_type": "不支持的文件类型（仅 MP4/WebM/MOV/MKV/AVI/GIF）。",
        "upload_empty": "文件为空或上传中断。",
        "upload_too_large": "文件过大（单个上限 8 GB）。",
        "upload_failed": "导入文件失败。",
    },
    "en": {
        "select_first": "Please select a media item first.",
        "file_missing": "Media file is missing (it may have been moved or deleted): %s",
        "applying": "Applying: %s",
        "released": "Wallpaper released and the original wallpaper restored. Your files are kept.",
        "bad_paths": "paths must be an array",
        "asset_not_found": "Media item not found",
        "autostart_failed": "Failed to create the startup shortcut.",
        "pick_title": "Choose a video or GIF for your wallpaper",
        "pick_filter": "Video/GIF (*.mp4;*.webm;*.mov;*.mkv;*.avi;*.gif)|"
                       "*.mp4;*.webm;*.mov;*.mkv;*.avi;*.gif|All files (*.*)|*.*",
        "startup_desc": "Super Dream Wallpaper Studio wallpaper host",
        "upload_bad_type": "Unsupported file type (MP4/WebM/MOV/MKV/AVI/GIF only).",
        "upload_empty": "The file is empty or the upload was interrupted.",
        "upload_too_large": "File is too large (8 GB per file limit).",
        "upload_failed": "Failed to import the file.",
    },
}

_assets_lock = threading.Lock()


def get_lang(cfg):
    try:
        lang = (cfg.get("settings") or {}).get("language")
    except Exception:
        lang = None
    return "en" if str(lang).lower().startswith("en") else "zh"


def tr(cfg, key, *args):
    lang = get_lang(cfg)
    text = MESSAGES.get(lang, {}).get(key) or MESSAGES["zh"].get(key, key)
    if args:
        try:
            return text % args
        except Exception:
            return text
    return text


# ---------------------------------------------------------------- 路径 / 配置

def here():
    if getattr(sys, "frozen", False):
        return getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def web_dir():
    return os.path.join(here(), "web")


# 网页选择/拖入的媒体无法拿到原始绝对路径（浏览器安全限制），
# 由后端把字节保存到应用素材库后再按普通素材登记。
MEDIA_EXTS = {".mp4", ".webm", ".mov", ".mkv", ".avi", ".gif"}
MAX_UPLOAD_BYTES = 8 * 1024 ** 3


def library_dir():
    d = os.path.join(data_dir(), "library")
    os.makedirs(d, exist_ok=True)
    return d


def safe_import_name(name):
    name = os.path.basename(str(name or ""))
    name = re.sub(r'[\x00-\x1f<>:"/\\|?*]', "_", name).strip().strip(".")
    if not name:
        name = "media"
    if len(name) > 140:
        stem, ext = os.path.splitext(name)
        name = stem[:120] + ext
    return name


def unique_dest(folder, filename):
    stem, ext = os.path.splitext(filename)
    candidate = filename
    n = 2
    while os.path.exists(os.path.join(folder, candidate)):
        candidate = "%s (%d)%s" % (stem, n, ext)
        n += 1
    return os.path.join(folder, candidate)


def data_dir():
    return core.data_dir()


def config_file():
    return core.config_path()


def default_config():
    token = secrets.token_urlsafe(18)
    port = find_free_port(47831)
    return {
        "port": port,
        "token": token,
        "enabled": False,
        "currentId": None,
        "current": None,
        "revision": 0,
        "settings": dict(DEFAULT_SETTINGS),
        "assets": [],
        "player_url": "",
    }


def load_config():
    p = config_file()
    cfg = None
    try:
        with open(p, "r", encoding="utf-8") as f:
            cfg = json.load(f)
    except Exception:
        cfg = None
    if not isinstance(cfg, dict):
        cfg = default_config()
    # 补齐新增字段
    base = default_config()
    for k, v in base.items():
        cfg.setdefault(k, v)
    if not isinstance(cfg.get("settings"), dict):
        cfg["settings"] = dict(DEFAULT_SETTINGS)
    else:
        for k, v in DEFAULT_SETTINGS.items():
            cfg["settings"].setdefault(k, v)
    if not isinstance(cfg.get("assets"), list):
        cfg["assets"] = []
    return cfg


def save_config(cfg):
    p = config_file()
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    os.replace(tmp, p)


def find_free_port(preferred):
    import socket
    for port in [preferred] + list(range(47832, 47860)):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            s.bind(("127.0.0.1", port))
            s.close()
            return port
        except OSError:
            s.close()
    # 最后交给系统分配
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def player_url(cfg):
    return "http://127.0.0.1:%d/player?token=%s" % (cfg["port"], cfg["token"])


# ---------------------------------------------------------------- 素材登记

def guess_kind(path):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".gif":
        return "gif"
    return "video"


def add_paths(cfg, paths):
    added = []
    existing = {a["path"].lower() for a in cfg["assets"]}
    max_n = 0
    for a in cfg["assets"]:
        try:
            max_n = max(max_n, int(str(a["id"]).lstrip("m")))
        except Exception:
            pass
    for path in paths:
        path = os.path.normpath(path.strip().strip('"'))
        if not path or not os.path.isfile(path):
            continue
        key = path.lower()
        if key in existing:
            continue
        max_n += 1
        try:
            size = os.path.getsize(path)
        except OSError:
            size = 0
        item = {
            "id": "m%d" % max_n,
            "name": os.path.basename(path),
            "path": path,
            "kind": guess_kind(path),
            "size": size,
            "addedAt": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        cfg["assets"].append(item)
        existing.add(key)
        added.append(item)
    if added and not cfg.get("currentId"):
        cfg["currentId"] = added[0]["id"]
    return added


def find_asset(cfg, asset_id):
    for a in cfg["assets"]:
        if a["id"] == asset_id:
            return a
    return None


# ---------------------------------------------------------------- 原生文件选择

def pick_files_dialog(lang="zh"):
    """弹系统文件选择框（PowerShell WinForms），返回绝对路径列表。不依赖 tkinter。"""
    title = MESSAGES[lang]["pick_title"].replace("'", "''")
    flt = MESSAGES[lang]["pick_filter"].replace("'", "''")
    ps = (
        "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8;"
        "Add-Type -AssemblyName System.Windows.Forms;"
        "$d=New-Object System.Windows.Forms.OpenFileDialog;"
        "$d.Title='%(title)s';"
        "$d.Filter='%(flt)s';"
        "$d.Multiselect=$true;"
        "if($d.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK){"
        "$d.FileNames | ForEach-Object { [Console]::Out.WriteLine($_) } }"
    ) % {"title": title, "flt": flt}
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-STA", "-WindowStyle", "Hidden", "-Command", ps],
            capture_output=True, timeout=600, creationflags=NO_WIN)
        text = (r.stdout or b"").decode("utf-8", "replace")
        return [ln.strip() for ln in text.splitlines() if ln.strip()]
    except Exception as e:
        core.log("pick dialog error: %r" % e)
        return []


# ---------------------------------------------------------------- host 进程 / 唤醒

def host_command():
    if getattr(sys, "frozen", False):
        return [sys.executable, "--host"]
    exe = sys.executable
    pyw = os.path.join(os.path.dirname(exe), "pythonw.exe")
    if os.path.isfile(pyw):
        exe = pyw
    return [exe, os.path.abspath(__file__), "--host"]


def ensure_host(cfg):
    """拉起看护进程；已在跑时由命名互斥体让新实例自行退出。"""
    try:
        core.clear_stop_flag()
    except Exception:
        pass
    try:
        with open(os.path.join(data_dir(), "host.pid"), "w") as f:
            f.write(str(os.getpid()))  # 仅记录请求方；真正单实例靠 host mutex
    except OSError:
        pass
    try:
        subprocess.Popen(
            host_command(),
            cwd=here(),
            creationflags=NO_WIN | DETACHED,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
        )
    except Exception as e:
        core.log("spawn host error: %r" % e)
    # 给 host 一点时间创建唤醒事件，再 set 一次
    def _wake_soon():
        time.sleep(1.2)
        core.wake_host()
    threading.Thread(target=_wake_soon, daemon=True).start()


def apply_current(cfg, asset_id=None):
    if asset_id:
        cfg["currentId"] = asset_id
    asset = find_asset(cfg, cfg.get("currentId")) if cfg.get("currentId") else None
    if not asset:
        return False, tr(cfg, "select_first")
    if not os.path.isfile(asset["path"]):
        return False, tr(cfg, "file_missing", asset["name"])
    cfg["current"] = {
        "id": asset["id"], "name": asset["name"],
        "path": asset["path"], "kind": asset["kind"],
    }
    cfg["enabled"] = True
    cfg["revision"] = int(cfg.get("revision", 0)) + 1
    cfg["player_url"] = player_url(cfg)
    save_config(cfg)
    ensure_host(cfg)
    core.wake_host()
    return True, tr(cfg, "applying", asset["name"])


def release_wallpaper(cfg):
    cfg["enabled"] = False
    cfg["revision"] = int(cfg.get("revision", 0)) + 1
    save_config(cfg)
    # 视觉上立即撤画面（跨进程隐藏是安全的），host 随后关闭播放器并保持空闲。
    try:
        core.hide_and_repaint()
    except Exception as e:
        core.log("release repaint error: %r" % e)
    core.wake_host()
    return True, tr(cfg, "released")


# ---------------------------------------------------------------- 开机自启

def startup_dir():
    return os.path.join(
        os.environ.get("APPDATA", ""),
        r"Microsoft\Windows\Start Menu\Programs\Startup")


def startup_lnk_path(lang="zh"):
    name = STARTUP_LNK_EN if lang == "en" else STARTUP_LNK_ZH
    return os.path.join(startup_dir(), name)


def _remove_all_startup_links():
    folder = startup_dir()
    for name in STARTUP_ALL_LNKS:
        try:
            os.remove(os.path.join(folder, name))
        except OSError:
            pass


def set_autostart(on, lang="zh"):
    # 先清掉旧英文名/中文名，避免多个开机项并存。
    _remove_all_startup_links()
    if not on:
        return True
    lnk = startup_lnk_path(lang)
    target_args = host_command()
    target = target_args[0]
    args = " ".join('"%s"' % a for a in target_args[1:])
    workdir = here()
    desc = MESSAGES[lang]["startup_desc"].replace("'", "''")
    ps = (
        "$s=(New-Object -ComObject WScript.Shell).CreateShortcut('%s');"
        "$s.TargetPath='%s';$s.Arguments='%s';$s.WorkingDirectory='%s';"
        "$s.Description='%s';"
        "$s.Save()"
        % (lnk, target, args.replace("'", "''"), workdir, desc)
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
        capture_output=True, timeout=30, creationflags=NO_WIN)
    return os.path.isfile(lnk)


# ---------------------------------------------------------------- HTTP Handler

class Handler(BaseHTTPRequestHandler):
    server_version = "DreamCubeStudio/1.0"

    def log_message(self, fmt, *args):
        core.log("http " + (fmt % args))

    # ---- 工具 ----
    def _token_ok(self, query):
        token = self.server.cfg["token"]
        qs = urllib.parse.parse_qs(query)
        if qs.get("token", [""])[0] == token:
            return True
        if self.headers.get("X-DCS-Token", "") == token:
            return True
        return False

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _file(self, path, content_type=None):
        try:
            with open(path, "rb") as f:
                data = f.read()
        except OSError:
            self.send_error(404)
            return
        ctype = content_type or mimetypes.guess_type(path)[0] or "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _read_json_body(self):
        try:
            n = int(self.headers.get("Content-Length", 0))
            raw = self.rfile.read(n) if n > 0 else b"{}"
            return json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            return {}

    def _media_for(self, asset_id):
        cfg = self.server.cfg
        a = find_asset(cfg, asset_id)
        if not a:
            return None
        # 只允许服务登记在案、且文件仍存在的素材
        if not os.path.isfile(a["path"]):
            return None
        return a

    # ---- GET ----
    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path, query = parsed.path, parsed.query

        if path in ("/", "/index.html", "/console"):
            if not self._token_ok(query):
                self.send_error(403, "bad token")
                return
            return self._file(os.path.join(web_dir(), "console.html"), "text/html; charset=utf-8")

        if path == "/player":
            if not self._token_ok(query):
                self.send_error(403, "bad token")
                return
            return self._file(os.path.join(web_dir(), "player.html"), "text/html; charset=utf-8")

        if path == "/api/state":
            if not self._token_ok(query):
                return self._json({"ok": False, "error": "unauthorized"}, 403)
            cfg = self.server.cfg
            host_alive = core.wake_host()
            return self._json({
                "ok": True,
                "assets": cfg["assets"],
                "currentId": cfg.get("currentId"),
                "enabled": cfg.get("enabled"),
                "current": cfg.get("current"),
                "settings": cfg["settings"],
                "revision": cfg.get("revision"),
                "hostAlive": bool(host_alive),
            })

        if path.startswith("/media/"):
            if not self._token_ok(query):
                self.send_error(403, "bad token")
                return
            asset_id = urllib.parse.unquote(path.split("/media/", 1)[1])
            a = self._media_for(asset_id)
            if not a:
                self.send_error(404)
                return
            return self._serve_range(a["path"])

        self.send_error(404)

    def _serve_range(self, fpath):
        ctype = mimetypes.guess_type(fpath)[0] or "application/octet-stream"
        size = os.path.getsize(fpath)
        rng = self.headers.get("Range")
        start, end = 0, size - 1
        partial = False
        if rng and rng.startswith("bytes="):
            try:
                spec = rng[6:].split(",")[0]
                s, e = spec.split("-")
                start = int(s) if s else 0
                end = int(e) if e else size - 1
                if not s:  # bytes=-N 后缀范围
                    start = max(0, size - int(e))
                    end = size - 1
                end = min(end, size - 1)
                partial = start <= end < size
            except Exception:
                partial = False
        if partial:
            length = end - start + 1
            self.send_response(206)
            self.send_header("Content-Type", ctype)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
            self.send_header("Content-Length", str(length))
            self.end_headers()
            with open(fpath, "rb") as f:
                f.seek(start)
                remaining = length
                while remaining > 0:
                    chunk = f.read(min(1024 * 1024, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
        else:
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(size))
            self.end_headers()
            with open(fpath, "rb") as f:
                while True:
                    chunk = f.read(1024 * 1024)
                    if not chunk:
                        break
                    self.wfile.write(chunk)

    def handle_upload(self, cfg, query):
        qs = urllib.parse.parse_qs(query)
        raw_name = qs.get("name", [""])[0]
        if not raw_name:
            raw_name = self.headers.get("X-DCS-Filename", "")
        raw_name = urllib.parse.unquote(raw_name or "")
        ext = os.path.splitext(raw_name)[1].lower()
        if ext not in MEDIA_EXTS:
            return self._json({"ok": False, "error": tr(cfg, "upload_bad_type")}, 400)
        try:
            length = int(self.headers.get("Content-Length", 0) or 0)
        except (TypeError, ValueError):
            length = 0
        if length <= 0:
            return self._json({"ok": False, "error": tr(cfg, "upload_empty")}, 400)
        if length > MAX_UPLOAD_BYTES:
            return self._json({"ok": False, "error": tr(cfg, "upload_too_large")}, 413)

        folder = library_dir()
        final_path = unique_dest(folder, safe_import_name(raw_name))
        tmp_path = final_path + ".part"
        remaining = length
        try:
            with open(tmp_path, "wb") as f:
                while remaining > 0:
                    chunk = self.rfile.read(min(1024 * 1024, remaining))
                    if not chunk:
                        raise IOError("unexpected end of request body")
                    f.write(chunk)
                    remaining -= len(chunk)
            os.replace(tmp_path, final_path)
        except Exception as e:
            try:
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)
            except OSError:
                pass
            core.log("upload error: %r" % e)
            return self._json({"ok": False, "error": tr(cfg, "upload_failed")}, 500)

        with _assets_lock:
            added = add_paths(cfg, [final_path])
            for item in added:
                item["imported"] = True
            save_config(cfg)
        if not added:
            return self._json({"ok": False, "error": tr(cfg, "upload_failed")}, 400)
        return self._json({"ok": True, "added": added})

    # ---- POST / DELETE ----
    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        if not self._token_ok(parsed.query):
            return self._json({"ok": False, "error": "unauthorized"}, 403)

        cfg = self.server.cfg
        if path == "/api/upload":
            return self.handle_upload(cfg, parsed.query)

        body = self._read_json_body()

        if path == "/api/pick-files":
            paths = pick_files_dialog(get_lang(cfg))
            with _assets_lock:
                added = add_paths(cfg, paths)
                save_config(cfg)
            return self._json({"ok": True, "added": added, "cancelled": not paths})

        if path == "/api/add-paths":
            # 按绝对路径登记素材（命令行集成 / 自动化 / 后续拖拽引用用）。
            paths = body.get("paths") or []
            if isinstance(paths, str):
                paths = [paths]
            if not isinstance(paths, list):
                return self._json({"ok": False, "error": tr(cfg, "bad_paths")}, 400)
            with _assets_lock:
                added = add_paths(cfg, [str(x) for x in paths])
                save_config(cfg)
            return self._json({"ok": True, "added": added})

        if path == "/api/select":
            aid = body.get("id")
            if not find_asset(cfg, aid):
                return self._json({"ok": False, "error": tr(cfg, "asset_not_found")}, 404)
            cfg["currentId"] = aid
            save_config(cfg)
            return self._json({"ok": True, "currentId": aid})

        if path == "/api/apply":
            with _assets_lock:
                ok, msg = apply_current(cfg, body.get("id"))
            return self._json({"ok": ok, "message": msg}, 200 if ok else 400)

        if path == "/api/release":
            with _assets_lock:
                ok, msg = release_wallpaper(cfg)
            return self._json({"ok": ok, "message": msg})

        if path == "/api/settings":
            s = cfg["settings"]
            lang_before = get_lang(cfg)
            for k in DEFAULT_SETTINGS:
                if k in body:
                    s[k] = body[k]
            # 类型规整
            for k in ("audio", "loop", "fade", "autoStart", "minimizeTray"):
                s[k] = bool(s.get(k))
            if s.get("fit") not in ("cover", "contain", "fill"):
                s["fit"] = "cover"
            if s.get("language") not in ("zh", "en"):
                s["language"] = lang_before
            lang = get_lang(cfg)
            save_config(cfg)
            if "autoStart" in body:
                ok = set_autostart(s["autoStart"], lang)
                if s["autoStart"] and not ok:
                    return self._json({"ok": False, "error": tr(cfg, "autostart_failed")}, 500)
            elif "language" in body and s.get("autoStart"):
                # 语言切换后让开机快捷方式名称同步。
                set_autostart(True, lang)
            core.wake_host()
            return self._json({"ok": True, "settings": s})

        if path == "/api/open-startup-folder":
            try:
                os.startfile(startup_dir())  # noqa: S606
            except Exception:
                pass
            return self._json({"ok": True})

        self.send_error(404)

    def do_DELETE(self):
        parsed = urllib.parse.urlparse(self.path)
        if not self._token_ok(parsed.query):
            return self._json({"ok": False, "error": "unauthorized"}, 403)
        cfg = self.server.cfg
        path = parsed.path
        if path.startswith("/api/assets/"):
            aid = urllib.parse.unquote(path.rsplit("/", 1)[1])
            imported_path = None
            with _assets_lock:
                a = find_asset(cfg, aid)
                if not a:
                    return self._json({"ok": False, "error": tr(cfg, "asset_not_found")}, 404)
                if a.get("imported"):
                    imported_path = a.get("path")
                if cfg.get("currentId") == aid or (cfg.get("current") or {}).get("id") == aid:
                    release_wallpaper(cfg)
                    cfg["currentId"] = None
                    cfg["current"] = None
                cfg["assets"] = [x for x in cfg["assets"] if x["id"] != aid]
                save_config(cfg)
            # 仅删除应用导入到 library 的副本；外部路径登记的原始文件绝不删除。
            if imported_path:
                try:
                    lib = os.path.normcase(os.path.abspath(library_dir()))
                    ap = os.path.normcase(os.path.abspath(imported_path))
                    if os.path.commonpath([lib, ap]) == lib and os.path.isfile(ap):
                        os.remove(ap)
                except Exception as e:
                    core.log("remove imported copy error: %r" % e)
            return self._json({"ok": True})
        self.send_error(404)


# ---------------------------------------------------------------- 控制台窗口

CONSOLE_MUTEX = "Global\\DreamCubeStudioConsole"
_console_mutex_handle = None


def acquire_console_mutex():
    """已有控制台实例时返回 False。互斥体句柄需在进程生命周期内保活。"""
    global _console_mutex_handle
    try:
        _console_mutex_handle = core.k32.CreateMutexW(None, False, CONSOLE_MUTEX)
        return core.ctypes.get_last_error() != 183  # ERROR_ALREADY_EXISTS
    except Exception:
        return True  # 探测失败不应阻塞启动


def console_alive(cfg):
    """带 token 请求一次状态接口，确认端口上确实是本程序的存活实例。"""
    try:
        import http.client
        conn = http.client.HTTPConnection("127.0.0.1", int(cfg.get("port", 0)), timeout=0.6)
        conn.request("GET", "/api/state?token=%s" % cfg.get("token", ""))
        resp = conn.getresponse()
        resp.read()
        conn.close()
        return resp.status == 200
    except Exception:
        return False


def open_console(cfg):
    edge = core.find_edge()
    url = "http://127.0.0.1:%d/?token=%s&lang=%s" % (
        cfg["port"], cfg["token"], get_lang(cfg))
    if not edge:
        # 没有 Edge 时退化为系统浏览器
        os.startfile(url)  # noqa: S606
        return
    profile = os.path.join(data_dir(), "console-profile")
    os.makedirs(profile, exist_ok=True)
    subprocess.Popen([
        edge, "--app=" + url,
        "--no-first-run", "--no-default-browser-check",
        "--user-data-dir=" + profile,
        "--window-size=1240,840",
    ], close_fds=True)


def run_console(force_lang=None):
    cfg = load_config()
    if force_lang in ("zh", "en"):
        cfg["settings"]["language"] = force_lang
        save_config(cfg)

    # 已有控制台在跑：只唤起它的窗口，绝不起第二个 HTTP 服务。
    if not acquire_console_mutex() and console_alive(cfg):
        if os.environ.get("DCS_NO_OPEN") != "1":
            open_console(cfg)
        return 0

    # 绑定配置端口；若被其他程序占用则自动退让到空闲端口并回写。
    httpd = None
    for _ in range(25):
        try:
            httpd = ThreadingHTTPServer(("127.0.0.1", cfg["port"]), Handler)
            break
        except OSError:
            cfg["port"] = find_free_port(47831)
    if httpd is None:
        raise RuntimeError("无法在 127.0.0.1 找到可用端口")

    # 端口/token 落定后再生成播放器地址并持久化。
    cfg["player_url"] = player_url(cfg)
    save_config(cfg)

    httpd.cfg = cfg
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    core.log("console serving on %d" % cfg["port"])
    if os.environ.get("DCS_NO_OPEN") != "1":
        open_console(cfg)

    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        pass
    finally:
        httpd.shutdown()


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--host" in argv or "--watch" in argv:
        cfg = load_config()
        sys.exit(core.host_loop(cfg.get("player_url")))
    lang = None
    if "--lang" in argv:
        i = argv.index("--lang")
        if i + 1 < len(argv) and argv[i + 1] in ("zh", "en"):
            lang = argv[i + 1]
    # 控制台模式
    run_console(lang)


if __name__ == "__main__":
    main()
