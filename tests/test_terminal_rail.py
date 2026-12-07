"""Host subtitle rail: display switches are local and don't restart capture."""

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractSlider

from app.config import get, load, set_
from app.pipeline import Pipeline
from app.ui.overlay import DEFAULT_SIZE, MIN_WIDTH, READER_MIN_WIDTH, Overlay
from app.ui.settings import SettingsDialog
from app.ui.theme import PAPER, themed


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


def test_wide_reader_preserves_rows_and_returns_to_original_rail(qapp):
    p, o = rail(qapp)
    try:
        p.set_paused(True)
        rows = [dict(src=f"Paragraph {i}: " + "An English paragraph. " * 10,
                     dst=f"第 {i} 段：" + "这是一段较长的中文译文。" * 12)
                for i in range(14)]
        o._render(rows)
        sb = o.scroll.verticalScrollBar()
        for _ in range(20):
            QTest.qWait(20)
            if 0 < o._cards[3].y() < sb.maximum():
                break
        sb.setValue(o._cards[3].y() + 25)
        o._user_scrolled(sb.value())
        card, _ = o._reading_anchor()
        assert card is o._cards[3] and not o._follow
        original = o.geometry()

        QTest.mouseClick(o.btn_reader, Qt.LeftButton)
        QTest.qWait(100)
        assert o.width() > original.width()
        assert o.btn_reader.text() == "返回窄栏"
        assert o.screen().availableGeometry().contains(o.geometry())
        assert o._reading_anchor()[0] is card and o.btn_latest.isVisible()
        o._render(rows + [dict(src="New", dst="新的译文")])
        QTest.qWait(100)
        assert o._reading_anchor()[0] is card
        o._save_geometry()
        assert get(load(), "ui.size") == [original.width(), original.height()]
        assert get(load(), "ui.pos") == [original.x(), original.y()]

        QTest.keyClick(o.btn_reader, Qt.Key_Escape)
        QTest.qWait(100)
        assert o.geometry() == original and o.btn_reader.text() == "宽版阅读"
        assert o._reading_anchor()[0] is card and not o._follow
        assert o._cards[-1].target.text() == "新的译文"
        assert p.paused and p._translator.request_count == 0
    finally:
        o.close()
        p.stop()


def test_reader_keeps_follow_mode_and_can_collapse_to_control_bar(qapp):
    p, o = rail(qapp)
    try:
        o._render([dict(src=f"Line {i}", dst=f"第 {i} 行中文译文") for i in range(25)])
        QTest.mouseClick(o.btn_reader, Qt.LeftButton)
        QTest.qWait(100)
        sb = o.scroll.verticalScrollBar()
        assert o._follow and sb.maximum() > 0 and sb.value() == sb.maximum()
        o._toggle_collapse()
        assert o._rail_geometry is None and not o.content.isVisible()
        assert o.height() < 75
        o._toggle_collapse()
        assert (o.width(), o.height()) == DEFAULT_SIZE
    finally:
        o.close()
        p.stop()


def test_paper_layout_keeps_reader_controls_accessible_at_minimum_width(qapp):
    p, o = rail(qapp)
    try:
        assert o.empty_panel.isVisible()
        o.resize(MIN_WIDTH, DEFAULT_SIZE[1])
        o._render([dict(src=f"Line {i}", dst=f"第 {i} 行译文") for i in range(25)])
        sb = o.scroll.verticalScrollBar()
        for _ in range(20):
            QTest.qWait(20)
            if sb.maximum() > 0 and sb.value() == sb.maximum():
                break
        sb.triggerAction(QAbstractSlider.SliderToMinimum)
        qapp.processEvents()
        assert o.width() == MIN_WIDTH
        assert not o.empty_panel.isVisible()
        assert o.btn_latest.isVisible() and o.btn_language.isVisible() and o.btn_reader.isVisible()
        assert o.content.rect().contains(o.btn_language.geometry())
        assert o.feed_direction.geometry().right() < o.btn_latest.geometry().left()
        o._render([])
        assert o.empty_panel.isVisible() and not o.btn_latest.isVisible()
    finally:
        o.close()
        p.stop()


def test_theme_switch_previews_then_saves_without_replacing_subtitles(qapp):
    p, o = rail(qapp)
    dialog = SettingsDialog(o.cfg)
    dialog.config_changed.connect(o.apply_config)
    try:
        assert get(load(), "ui.theme") == "paper"
        o._render([dict(src="English", dst="原有译文")])
        o.btn_reader.click()
        card = o._cards[0]
        config = dialog.cb_theme
        config.setCurrentIndex(config.findData("dark"))
        assert themed(PAPER, "dark") in dialog.styleSheet()
        assert PAPER in o.styleSheet() and get(load(), "ui.theme") == "paper"
        dialog._save()
        assert get(load(), "ui.theme") == "dark"
        assert themed(PAPER, "dark") in o.styleSheet()
        assert o._cards[0] is card and card.target.text() == "原有译文"
        assert o.btn_reader.isChecked() and p._translator.request_count == 0

        restored = SettingsDialog(load())
        restored.config_changed.connect(o.apply_config)
        assert restored.cb_theme.currentData() == "dark"
        restored.cb_theme.setCurrentIndex(restored.cb_theme.findData("paper"))
        restored.reject()
        assert o.theme == "dark" and get(load(), "ui.theme") == "dark"

        restored._save()
        assert o.theme == "paper" and get(load(), "ui.theme") == "paper"
    finally:
        dialog.close()
        o.close()
        p.stop()


def test_paragraph_menu_switches_aligned_batch_without_a_new_translation(qapp):
    p, o = rail(qapp)
    try:
        row = dict(src="Original batch", dst="整段译文", cards=(("A", "甲"), ("B", "乙")))
        o._render([row])
        assert [card.target.text() for card in o._cards] == ["甲", "乙"]
        QTest.mouseClick(o.copy_subtitle, Qt.LeftButton)
        assert qapp.clipboard().text() == "乙"
        o.action_paragraph_cards.trigger()
        assert [card.target.text() for card in o._cards] == ["整段译文"]
        assert get(load(), "ui.paragraph_cards") is False
        o.action_paragraph_cards.trigger()
        assert [card.target.text() for card in o._cards] == ["甲", "乙"]
        assert p._translator.request_count == 0
    finally:
        o.close()
        p.stop()


def drag_reader_edge(qapp, handle, dx):
    local = handle.rect().center()
    origin = handle.mapToGlobal(local)
    for kind, cursor, button, buttons in (
        (QEvent.MouseButtonPress, origin, Qt.LeftButton, Qt.LeftButton),
        (QEvent.MouseMove, origin + QPoint(dx, 0), Qt.NoButton, Qt.LeftButton),
        (QEvent.MouseButtonRelease, origin + QPoint(dx, 0), Qt.LeftButton, Qt.NoButton),
    ):
        event = QMouseEvent(kind, QPointF(handle.mapFromGlobal(cursor)), QPointF(cursor),
                            button, buttons, Qt.NoModifier)
        qapp.sendEvent(handle, event)
    qapp.processEvents()


def test_reader_side_drags_only_adjust_width_and_survive_relaunch(qapp):
    p, o = rail(qapp)
    try:
        rail_geometry = o.geometry()
        assert not any(handle.isVisible() for handle in o._reader_handles)
        o.btn_reader.click()
        qapp.processEvents()
        reader = o.geometry()
        left, right = o._reader_handles
        assert all(handle.isVisible() for handle in o._reader_handles)
        assert left.cursor().shape() == right.cursor().shape() == Qt.SizeHorCursor

        drag_reader_edge(qapp, right, -90)
        assert o.width() == reader.width() - 90
        assert o.x() == reader.x() and o.height() == reader.height()
        assert get(load(), "ui.reader_width") == o.width()

        right_edge = o.geometry().right()
        drag_reader_edge(qapp, left, 10_000)
        assert o.width() == READER_MIN_WIDTH and o.geometry().right() == right_edge
        assert o.height() == reader.height()

        o.btn_reader.click()
        assert o.geometry() == rail_geometry
        assert not any(handle.isVisible() for handle in o._reader_handles)
        o.btn_reader.click()
        assert o.width() == READER_MIN_WIDTH
    finally:
        o.close()
        p.stop()

    p, reopened = rail(qapp)
    try:
        assert reopened.geometry() == rail_geometry
        reopened.btn_reader.click()
        assert reopened.width() == READER_MIN_WIDTH
        area = reopened.screen().availableGeometry()
        drag_reader_edge(qapp, reopened._reader_handles[0], -10_000)
        assert reopened.x() == area.x()
        assert area.contains(reopened.geometry())
    finally:
        reopened.close()
        p.stop()


def test_reader_clamps_to_screen_without_overwriting_preferred_width(qapp):
    p, o = rail(qapp)
    try:
        area = o.screen().availableGeometry()
        preferred = area.width() + 384
        set_(o.cfg, "ui.reader_width", preferred)
        o.btn_reader.click()
        assert o.width() == area.width()
        assert area.contains(o.geometry())
        o.btn_reader.click()
        assert get(o.cfg, "ui.reader_width") == preferred
    finally:
        o.close()
        p.stop()


def test_copy_screenshot_grabs_only_visible_subtitle_widget(qapp, monkeypatch):
    from app.ui import overlay as module

    p, o = rail(qapp)
    class Clipboard:
        images = []

        def setImage(self, image):
            self.images.append(image)

    clipboard = Clipboard()
    monkeypatch.setattr(module.QApplication, "clipboard", lambda: clipboard)
    tips = []
    monkeypatch.setattr(module.QToolTip, "showText", lambda *args: tips.append(args[1]))
    try:
        o._render([dict(src="Sample text", dst="测试字幕")])
        # Rendering must work with normal screen-capture exclusion left on.
        o.action_copy_screenshot.trigger()
        qapp.processEvents()
        assert len(clipboard.images) == 1 and len(tips) == 1
        first = clipboard.images[0]
        assert not first.isNull()
        assert first.deviceIndependentSize().toSize() == o.size()
        assert first.pixelColor(first.width() // 2, first.height() - 35).alpha() > 0

        o.btn_reader.click()
        qapp.processEvents()
        o.action_copy_screenshot.trigger()
        qapp.processEvents()
        assert clipboard.images[1].width() > first.width()
        assert clipboard.images[1].deviceIndependentSize().toSize() == o.size()
        assert p._translator.request_count == 0

        o.hide()
        o.action_copy_screenshot.trigger()
        qapp.processEvents()
        assert len(clipboard.images) == 2
    finally:
        o.close()
        p.stop()
