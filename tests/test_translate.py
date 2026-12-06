"""翻译客户端：流式解析、缓存、鉴权错误（本地假服务，不联网）。"""

from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from app.translate import ApiSettings, AuthError, Translator
from demo.corpus import PAIRS
from demo.fake_api import FakeApi


@pytest.fixture
def fake_api():
    server = FakeApi(0).start()
    yield server
    server.stop()


def _settings(server: FakeApi, key: str = "test-key") -> ApiSettings:
    return ApiSettings(
        base_url=server.base_url,
        model="fake-translator",
        api_key=key,
        timeout=10.0,
        temperature=0.0,
    )


def test_endpoint_appends_path():
    assert ApiSettings(base_url="http://x/v1").endpoint() == "http://x/v1/chat/completions"
    assert (
        ApiSettings(base_url="http://x/v1/chat/completions").endpoint()
        == "http://x/v1/chat/completions"
    )


def test_stream_translate_collects_deltas(fake_api):
    translator = Translator(_settings(fake_api))
    deltas: list[str] = []
    source, expected = PAIRS[0]
    out = translator.translate(source, "en2zh", on_delta=deltas.append)
    assert out == expected
    assert len(deltas) > 1, "流式响应应分多次返回"
    assert "".join(deltas).strip() == out


def test_unknown_text_still_translates(fake_api):
    translator = Translator(_settings(fake_api))
    out = translator.translate("Some brand new English sentence, never seen.", "en2zh")
    assert out
    assert "假翻译" in out or "never" in out


def test_cache_hit_avoids_second_request(fake_api):
    translator = Translator(_settings(fake_api))
    source = PAIRS[1][0]
    first = translator.translate(source, "en2zh")
    second = translator.translate(source, "en2zh")
    assert first == second
    assert translator.request_count == 1
    assert translator.cache_hits == 1


def test_zh2en_direction(fake_api):
    translator = Translator(_settings(fake_api))
    out = translator.translate("你好，今天天气不错。", "zh2en")
    assert out


def test_missing_key_raises_auth_error():
    translator = Translator(ApiSettings(base_url="http://127.0.0.1:9/v1", api_key=""))
    with pytest.raises(AuthError):
        translator.translate("hello", "en2zh")


class _Unauthorized(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, *args):
        pass

    def do_POST(self):  # noqa: N802
        self.send_response(401)
        self.send_header("Content-Length", "0")
        self.end_headers()


def test_401_maps_to_auth_error():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Unauthorized)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        port = server.server_address[1]
        translator = Translator(
            ApiSettings(base_url=f"http://127.0.0.1:{port}/v1", model="m", api_key="bad")
        )
        with pytest.raises(AuthError):
            translator.translate("hello", "en2zh")
    finally:
        server.shutdown()
        server.server_close()


def test_ping_reports_success(fake_api):
    translator = Translator(_settings(fake_api))
    assert translator.ping() >= 0.0
