"""Host subtitle rail: display switches are local and don't restart capture."""

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractSlider

from app.config import get, load, set_
from app.pipeline import Pipeline
from app.ui.overlay import DEFAULT_SIZE, Overlay


def rail(qapp):
    cfg = load()
    set_(cfg, "api.api_key_enc", "test-fixture")
    set_(cfg, "capture.region", [10, 10, 400, 200])
    p = Pipeline(cfg)
    o = Overlay(p, cfg)
    o.show()
    qapp.processEvents()
    return p, o


def test_compact_start_and_on_demand_reply(qapp):
    p, o = rail(qapp)
    try:
        assert o.width() <= 400
        assert o.height() == DEFAULT_SIZE[1]
        assert not o.composer.isVisible()
        QTest.mouseClick(o.btn_compose, Qt.LeftButton)
        assert o.composer.isVisible() and get(load(), "ui.composer_open")
        QTest.mouseClick(o.btn_compose, Qt.LeftButton)
        assert not o.composer.isVisible()
        p.set_paused(True)
        o._toggle_collapse()
        assert not o.content.isVisible()
        assert o.height() < 75
        o.focus_input()
        assert o.content.isVisible() and o.composer.isVisible()
        assert p.paused  # composing doesn't restart capture
    finally:
        o.close()
        p.stop()


def test_language_switch_keeps_current_result_and_copies_latest(qapp):
    p, o = rail(qapp)
    try:
        o._render([dict(src="An English line.", dst="一行英文。"),
                   dict(src="A pending line.", dst="")])
        card = o._cards[0]
        qapp.processEvents()
        assert card.source.isVisible()
        QTest.mouseClick(o.btn_language, Qt.LeftButton)
        assert o._cards[0] is card and not card.source.isVisible()
        assert card.target.text() == "一行英文。"
        assert not get(load(), "ui.show_original")
        QTest.mouseClick(o.copy_subtitle, Qt.LeftButton)
        assert qapp.clipboard().text() == "一行英文。"
        assert p._translator.request_count == 0
    finally:
        o.close()
        p.stop()


def test_reading_old_text_does_not_jump_to_new_reply(qapp):
    p, o = rail(qapp)
    try:
        rows = [dict(src=f"English {i}", dst=f"在看第 {i} 行中文回覆。") for i in range(25)]
        o._render(rows)
        sb = o.scroll.verticalScrollBar()
        for _ in range(20):
            QTest.qWait(20)
            if sb.maximum() > 0 and sb.value() == sb.maximum():
                break
        assert sb.maximum() > 0 and sb.value() == sb.maximum()
        sb.triggerAction(QAbstractSlider.SliderToMinimum)
        assert o.btn_latest.isVisible()
        o._render(rows + [dict(src="new", dst="新的一条")])
        QTest.qWait(30)
        assert sb.value() < sb.maximum()
        QTest.mouseClick(o.btn_latest, Qt.LeftButton)
        for _ in range(20):
            QTest.qWait(20)
            if sb.value() == sb.maximum():
                break
        assert sb.value() == sb.maximum() and not o.btn_latest.isVisible()
    finally:
        o.close()
        p.stop()


def test_capture_actions_and_rail_dock(qapp):
    p, o = rail(qapp)
    requests = []
    o.region_requested.connect(lambda: requests.append("host crop"))
    try:
        QTest.mouseClick(o.btn_region, Qt.LeftButton)
        assert requests == ["host crop"]
        o.dock("left")
        left = o.x()
        o.dock("right")
        assert o.x() >= left and get(load(), "ui.rail_version") == 1
    finally:
        o.close()
        p.stop()
