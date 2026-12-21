"""Read-only order scanning at a fishing patrol boundary."""
import numpy as np

from maapetit.agent import star_orders as so


def test_hidden_item_is_eligible_but_finished_order_is_not(monkeypatch):
    page = np.zeros((720, 1280, 3), dtype=np.uint8)
    card = so.Card(600, "来自未知星球", "", 259, 0)
    monkeypatch.setattr(so, "recognize", lambda _: "接单")
    assert so._can_accept(page, card)
    monkeypatch.setattr(so, "recognize", lambda _: "00:02")
    assert not so._can_accept(page, card)


def test_no_patrol_no_request_or_capture():
    assert not so.pending()


def test_no_order_access_without_an_hourly_request(tmp_path, monkeypatch):
    monkeypatch.setattr(so, "app_root", lambda: tmp_path)
    token = so.ACTIVE.set(so.Patrol("pond"))
    try:
        clock = [3604.]
        monkeypatch.setattr(so.time, "time", lambda: clock[0])
        assert not so.pending()
        root = tmp_path / "cache/star-orders"
        root.mkdir(parents=True)
        (root / "patrol").write_text("pond")
        (root / "pond").write_text("1")
        assert not so.pending()  # throttle
        clock[0] += 1
        assert so.pending()
        (root / "patrol").write_text("other")
        clock[0] += 1
        assert not so.pending()
        (root / "patrol").write_text("pond")
        clock[0] = 3638.
        assert not so.pending()
    finally:
        so.ACTIVE.reset(token)


def test_zero_quota_requires_two_reads(monkeypatch):
    from unittest.mock import Mock
    rt = Mock()
    page = np.zeros((720, 1280, 3), dtype=np.uint8)
    rt.capture.return_value = page
    monkeypatch.setattr(so, "order_page", lambda _: True)
    for second, expected in [(0, "none"), (1, "failed"), (None, "failed")]:
        values = iter((0, second))
        monkeypatch.setattr(so, "remaining", lambda _: next(values))
        report = {"status": "failed"}
        so._scan(rt, page, report)
        assert report["status"] == expected
    rt.swipe.assert_not_called()


def test_zero_quota_skips_the_next_hour_without_taking_a_frame(monkeypatch):
    from unittest.mock import Mock
    rt = Mock(stopped=False)
    monkeypatch.setattr(so, "requested", lambda *_: True)
    monkeypatch.setattr(so, "publish_result", Mock())
    monkeypatch.setattr(so.time, "time", lambda: 7205.)
    token = so.ACTIVE.set(so.Patrol("pond", exhausted=(so.server_day_key(), "player")))
    try:
        assert not so.check(rt, lambda _: True, "player")
        rt.capture.assert_not_called()
        rt.press_key.assert_not_called()
        assert not so.pending()
    finally:
        so.ACTIVE.reset(token)


def test_incomplete_card_is_not_reported(monkeypatch):
    page = np.zeros((720, 1280, 3), dtype=np.uint8)
    monkeypatch.setattr(so, "recognize", lambda _: "接单")
    assert not so._can_accept(page, so.Card(600, "云果", "海鲜粥", 614, 2))


def test_stock_is_not_a_filter_and_unknown_dish_is_never_inferred(monkeypatch):
    frame = np.zeros((720, 1280, 3), dtype=np.uint8)
    def details(dish, value):
        monkeypatch.setattr(so, "recognize", lambda _: value)
        return so._details(frame, so.Card(600, "未知星球", dish, 260, 0))
    assert details("番茄烤薯饼", "0")["stock"] == 0
    assert details("番茄烤薯饼", "35")["stock"] == 35
    assert details("番茄烤薯饼", "O")["stock"] is None
    assert details("接单后揭晓", "1")["stock"] is None
    assert details("", "0")["stock"] is None


def test_persisted_zero_survives_restart_but_not_account_or_day_change(tmp_path, monkeypatch):
    from unittest.mock import Mock
    monkeypatch.setattr(so, "_data_root", lambda: tmp_path)
    monkeypatch.setattr(so, "requested", lambda *_: True)
    monkeypatch.setattr(so, "publish_result", Mock())
    monkeypatch.setattr(so.time, "time", lambda: 7205.)
    so._remember_empty("CN:123456", "2026-12-21")
    for account, day, skip in [
        ("CN:123456", "2026-12-21", True),
        ("CN:654321", "2026-12-21", False),
        ("CN:123456", "2026-12-22", False),
    ]:
        monkeypatch.setattr(so, "server_day_key", lambda: day)
        rt = Mock(stopped=False, capture_horizontal_scale=1.0)
        rt.capture.return_value = None
        token = so.ACTIVE.set(so.Patrol("new-patrol"))
        try:
            assert not so.check(rt, lambda _: True, account)
            assert rt.capture.call_count == (0 if skip else 1)
            rt.press_key.assert_not_called()
        finally:
            so.ACTIVE.reset(token)


def test_no_later_patrol_interrupt_after_confirmed_zero(monkeypatch):
    from unittest.mock import Mock
    report = Mock()
    monkeypatch.setattr(so, "requested", lambda *_: True)
    monkeypatch.setattr(so, "publish_result", report)
    monkeypatch.setattr(so.time, "time", lambda: 7205.)
    session = so.Patrol("ocean", exhausted=("2026-12-21", "CN:123456"))
    token = so.ACTIVE.set(session)
    try:
        monkeypatch.setattr(so, "server_day_key", lambda: "2026-12-21")
        assert not so.pending()
        report.assert_called_once_with({"status": "none", "remaining": 0, "patrol": "ocean", "hour": 2})
        monkeypatch.setattr(so.time, "time", lambda: 10805.)
        monkeypatch.setattr(so, "server_day_key", lambda: "2026-12-22")
        assert so.pending()
    finally:
        so.ACTIVE.reset(token)


def test_unknown_account_never_creates_a_shared_quota(tmp_path, monkeypatch):
    monkeypatch.setattr(so, "_data_root", lambda: tmp_path)
    for key in [None, "default", "CN:", "other"]:
        so._remember_empty(key, "2026-12-21")
        assert not so._quota_empty(key, "2026-12-21")
    assert not so._quota_path().exists()


def test_ultrawide_panel_and_swipe_use_inverse_coordinates(monkeypatch):
    from unittest.mock import Mock
    from maapetit.agent.game_view import GameViewport
    viewport = GameViewport((3440, 1440), 0, 1440)
    raw = np.zeros((1440, 3440, 3), np.uint8)
    raw[180:600, 440+2478:440+2490] = 200
    page = viewport.normalize(raw)
    rt = Mock(stopped=False, capture_horizontal_scale=viewport.horizontal_scale, capture_vertical_scale=1.)
    rt.capture.return_value = page
    monkeypatch.setattr(so, 'order_page', lambda _: True)
    panel = so._panel(rt, page)
    assert so._thumb(panel) is not None
    monkeypatch.setattr(so, "requested", lambda *_: True)
    monkeypatch.setattr(so, "remaining", lambda _: 1)
    so._turn_page(rt, panel, {"remaining": 1, "hour": 1, "patrol": "pond"})
    assert [call.args[0] for call in rt.swipe.call_args_list] == [viewport.panel_x(1242), viewport.panel_x(614)]


def test_dim_order_panel_restores_contrast_without_touching_normal_frames():
    from types import SimpleNamespace
    rt = SimpleNamespace(capture_horizontal_scale=1., capture_vertical_scale=1.)
    normal = np.full((720, 1280, 3), 242, np.uint8)
    normal[100:200] = 41
    normal[240:260, 200:220] = [45, 162, 208]
    assert np.array_equal(so._panel(rt, normal), normal)
    for gain, offset in [(0.58, 0), (0.5, 110)]:
        low = (normal * gain + offset).astype(np.uint8)
        original = low.copy()
        corrected = so._panel(rt, low)
        assert np.max(np.abs(corrected.astype(float) - normal)) < 8
        assert np.array_equal(low, original)


def test_dim_phone_reuses_capture_and_returns_verified_label():
    from types import SimpleNamespace
    from unittest.mock import Mock
    from maapetit.agent.daily.runtime import OCRHit
    frame = np.full((720, 1280, 3), 165, np.uint8)
    frame[:40] = 40

    def detect(*, frame):
        if frame.max() < 220:
            return []
        return [OCRHit(name, (x, 260, 40, 20)) for x, name in
                [(210, "小街角"), (355, "星订单"), (438, "备忘录")]]

    runtime = SimpleNamespace(ocr=Mock(side_effect=detect))
    opened, hit = so._phone(runtime, frame)
    assert opened and hit.center == (375, 270)
    assert runtime.ocr.call_count == 2
    assert frame.max() == 165


def test_patrol_lease_and_test_mode(tmp_path, monkeypatch):
    import os
    if os.name != "nt":
        return
    monkeypatch.setattr(so, "_mailbox", lambda: tmp_path)

    @so.patrol
    def run():
        owner = (tmp_path / "patrol").read_text()
        lease = tmp_path / (owner + ".live")
        assert lease.is_file()
        so.skip_patrol_test()
        assert not (tmp_path / "patrol").exists()
        assert not so.pending()
        return lease

    assert not run().exists()
