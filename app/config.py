"""配置读写：%APPDATA%\\TimelyTranslation\\config.json。"""

from __future__ import annotations

import base64
import copy
import ctypes
import json
import os
import tempfile
from ctypes import wintypes
from pathlib import Path
from typing import Any

APP_DIR_NAME = "TimelyTranslation"

DEFAULT_CONFIG: dict[str, Any] = {
    "api": {
        "base_url": "https://api.deepseek.com/v1",
        "model": "deepseek-chat",
        "api_key_enc": "",
        "timeout_s": 20,
        "temperature": 0.3,
        "chunk_chars": 1500,
    },
    "capture": {
        "mode": "region",
        "region": None,  # [x, y, w, h] 物理像素
        "window_title": "",
        "interval_ms": 1000,
        "diff_threshold": 0.004,
    },
    "ocr": {
        "engine": "auto",
        "scale": 2.0,
        "min_score": 0.5,
        # RapidOCR limits worker threads regardless of host core count.
        "threads": 2,
    },
    "ui": {
        "theme": "paper",
        "paragraph_cards": True,
        "show_capture_outline": False,
        "opacity": 0.92,
        "font_size": 16,
        "show_original": True,
        "auto_copy": True,
        "click_through": False,
        "collapsed": False,
        "pos": None,
        "size": [376, 550],
        "reader_width": None,
        "composer_open": False,
        "rail_version": 0,
    },
    "hotkeys": {
        "region": "Ctrl+Alt+R",
        "pause": "Ctrl+Alt+P",
        "focus_input": "Ctrl+Alt+T",
        "toggle": "Ctrl+Alt+H",
    },
    "onboarding_done": False,
}


# --------------------------------------------------------------------------- #
# 路径
# --------------------------------------------------------------------------- #
def config_dir() -> Path:
    override = os.environ.get("TT_CONFIG_DIR")
    if override:
        return Path(override)
    base = os.environ.get("APPDATA") or str(Path.home())
    return Path(base) / APP_DIR_NAME


def config_path() -> Path:
    return config_dir() / "config.json"


# --------------------------------------------------------------------------- #
# 深度合并 / 存取
# --------------------------------------------------------------------------- #
def deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def load(path: Path | None = None) -> dict:
    path = path or config_path()
    raw: dict = {}
    if path.exists():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            raw = {}
    return deep_merge(DEFAULT_CONFIG, raw if isinstance(raw, dict) else {})


def save_partial(cfg: dict, *paths: str) -> None:
    """只把指定键写回磁盘，其余键沿用磁盘上现有的值。

    界面保存几何信息、框选区域这类操作不该把内存里的整份配置写回去：进程启动后
    如果配置文件被外部改过（换 Key、换接口地址），内存里的是旧副本，整份写回会
    把新值覆盖掉。只写自己改过的那几个键，可以避免这类互相覆盖。
    """
    disk = load()
    for path in paths:
        set_(disk, path, get(cfg, path))
    save(disk)


def save(cfg: dict, path: Path | None = None) -> None:
    path = path or config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(cfg, ensure_ascii=False, indent=2)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".cfg-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except OSError:
                pass


def get(cfg: dict, dotted: str, default: Any = None) -> Any:
    node: Any = cfg
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            return default
        node = node[part]
    return node


def set_(cfg: dict, dotted: str, value: Any) -> None:
    parts = dotted.split(".")
    node = cfg
    for part in parts[:-1]:
        node = node.setdefault(part, {})
    node[parts[-1]] = value


# --------------------------------------------------------------------------- #
# DPAPI 保护 API Key
# --------------------------------------------------------------------------- #
_PREFIX = "dpapi:"
_CRYPTPROTECT_UI_FORBIDDEN = 0x1


class _DataBlob(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


def _blob(data: bytes) -> tuple[_DataBlob, ctypes.Array]:
    buf = ctypes.create_string_buffer(data, len(data))
    blob = _DataBlob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    return blob, buf


def protect_text(text: str) -> str:
    """用当前 Windows 用户凭据加密；失败返回空串，调用方拒绝保存。"""
    if not text:
        return ""
    try:
        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32
        blob_in, _keep = _blob(text.encode("utf-8"))
        blob_out = _DataBlob()
        ok = crypt32.CryptProtectData(
            ctypes.byref(blob_in), "timely-translation", None, None, None,
            _CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(blob_out),
        )
        if not ok:
            return ""
        try:
            raw = ctypes.string_at(blob_out.pbData, blob_out.cbData)
        finally:
            kernel32.LocalFree(blob_out.pbData)
        return _PREFIX + base64.b64encode(raw).decode("ascii")
    except Exception:
        return ""


def unprotect_text(payload: str) -> str:
    if not payload:
        return ""
    if not payload.startswith(_PREFIX):
        return payload  # 明文（兼容旧配置）
    try:
        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32
        raw = base64.b64decode(payload[len(_PREFIX):])
        blob_in, _keep = _blob(raw)
        blob_out = _DataBlob()
        ok = crypt32.CryptUnprotectData(
            ctypes.byref(blob_in), None, None, None, None,
            _CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(blob_out),
        )
        if not ok:
            return ""
        try:
            data = ctypes.string_at(blob_out.pbData, blob_out.cbData)
        finally:
            kernel32.LocalFree(blob_out.pbData)
        return data.decode("utf-8", "replace")
    except Exception:
        return ""


def get_api_key(cfg: dict) -> str:
    stored = get(cfg, "api.api_key_enc", "") or ""
    if stored:
        return unprotect_text(stored)
    return os.environ.get("DEEPSEEK_API_KEY", "") or os.environ.get("OPENAI_API_KEY", "")


def set_api_key(cfg: dict, key: str) -> None:
    protected = protect_text(key)
    if key and not protected:
        raise OSError("无法使用 Windows DPAPI 保存密钥。可改用环境变量，不会明文保存。")
    set_(cfg, "api.api_key_enc", protected)
