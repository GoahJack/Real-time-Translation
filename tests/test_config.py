"""配置：默认值、合并、持久化、DPAPI 加密。"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from app import config as C


def test_defaults_are_sane():
    cfg = C.load()
    assert C.get(cfg, "api.base_url").startswith("https://api.deepseek.com")
    assert C.get(cfg, "capture.interval_ms") == 1000
    assert C.get(cfg, "ocr.scale") == 2.0
    assert C.get(cfg, "ui.show_original") is True


def test_config_dir_follows_env():
    root = Path(os.environ["TT_CONFIG_DIR"])
    assert C.config_dir() == root
    assert C.config_path() == root / "config.json"


def test_save_and_load_roundtrip(tmp_path):
    cfg = C.load()
    C.set_(cfg, "ui.font_size", 21)
    C.set_(cfg, "capture.region", [10, 20, 300, 200])
    C.save(cfg)
    again = C.load()
    assert C.get(again, "ui.font_size") == 21
    assert C.get(again, "capture.region") == [10, 20, 300, 200]
    # 文件必须是合法 JSON，且是原子写入留下的正式文件
    json.loads(C.config_path().read_text(encoding="utf-8"))


def test_load_survives_broken_json(tmp_path):
    C.config_path().parent.mkdir(parents=True, exist_ok=True)
    C.config_path().write_text("{not json", encoding="utf-8")
    assert C.get(C.load(), "api.model") == C.DEFAULT_CONFIG["api"]["model"]


def test_deep_merge_is_recursive():
    merged = C.deep_merge({"a": {"b": 1, "c": 2}}, {"a": {"c": 3}, "d": 4})
    assert merged == {"a": {"b": 1, "c": 3}, "d": 4}


def test_deep_merge_does_not_mutate_base():
    base = {"a": {"b": 1}}
    C.deep_merge(base, {"a": {"b": 2}})
    assert base == {"a": {"b": 1}}


def test_get_and_set_dotted_paths():
    cfg: dict = {}
    C.set_(cfg, "x.y.z", 5)
    assert cfg == {"x": {"y": {"z": 5}}}
    assert C.get(cfg, "x.y.z") == 5
    assert C.get(cfg, "x.missing", "fallback") == "fallback"


def test_protect_roundtrip():
    text = "sk-test-密钥-123"
    protected = C.protect_text(text)
    if not protected:
        pytest.skip("当前会话不支持 DPAPI")
    assert text not in protected
    assert C.unprotect_text(protected) == text


@pytest.mark.skipif(__import__("sys").platform != "win32", reason="Windows DPAPI")
def test_set_api_key_stores_encrypted_form():
    cfg = C.load()
    C.set_api_key(cfg, "sk-abc")
    stored = C.get(cfg, "api.api_key_enc")
    assert stored and stored.startswith("dpapi:")
    assert "sk-abc" not in stored
    assert C.get_api_key(cfg) == "sk-abc"


def test_api_key_env_fallback(monkeypatch):
    cfg = C.load()
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-from-env")
    assert C.get_api_key(cfg) == "sk-from-env"


def test_api_key_missing_returns_empty():
    assert C.get_api_key(C.load()) == ""

def test_save_partial_keeps_disk_only_fields():
    """界面保存几何信息时不能把内存里的旧 api 配置写回磁盘。"""
    base = C.deep_merge(C.DEFAULT_CONFIG, {"api": {"base_url": "https://api.deepseek.com/v1", "model": "deepseek-chat"}})
    C.save(base)
    stale = C.load()
    stale["api"]["base_url"] = "http://127.0.0.1:3439/v1"
    C.set_(stale, "ui.pos", [12, 34])
    C.save_partial(stale, "ui.pos")
    fresh = C.load()
    assert fresh["ui"]["pos"] == [12, 34]
    assert fresh["api"]["base_url"] == "https://api.deepseek.com/v1"