"""Read-only foreground hints for the portable Windows client."""
from __future__ import annotations

import ctypes as ct
from ctypes import wintypes as wt
import json
import os
from pathlib import Path
import sys
import time
from contextlib import closing

from .recipe_hint_window import (Overlay, api, configure_dpi, foreground, game_is_foreground,
                                 get_rect, restore_dpi, service_messages, set_position, to_screen, u)

ROOT = Path(os.environ["MAAPETIT_ROOT"])
CONFIG = ROOT / "config/star-orders.json"
OBSERVED = ROOT / "cache/star-observed.json"


def active_game():
    hwnd = foreground()
    if not hwnd:
        return None
    cls, title = ct.create_unicode_buffer(80), ct.create_unicode_buffer(128)
    api(u, "GetClassNameW", ct.c_int, wt.HWND, wt.LPWSTR, ct.c_int)(hwnd, cls, len(cls))
    if cls.value != "UnityWndClass":
        return None
    api(u, "GetWindowTextW", ct.c_int, wt.HWND, wt.LPWSTR, ct.c_int)(hwnd, title, len(title))
    return hwnd if title.value.strip() in ("星布谷地", "Petit Planet", "PetitPlanet") else None


class Hint(Overlay):

    def __init__(self):
        super().__init__()
        # Avoid feeding our own hint text back into Windows frame capture.
        api(u, "SetWindowDisplayAffinity", wt.BOOL, wt.HWND, wt.DWORD)(self.hwnd, 0x11)


    def draw_surface(self, x, y, width, font_size, text):
        h = self.bounds.bottom
        w = self.bounds.right
        compact = "\n" not in text
        width = min(round(w * 0.38), max(250, 23 * font_size)) if not compact else min(width, 11 * font_size)
        super().draw_surface(self.origin.x + w - width - round(w * .022),
                             self.origin.y + round(h * .15), width, font_size, text)

    def render(self, hwnd, text):
        self.bounds, self.origin = wt.RECT(), wt.POINT()
        if not text or not get_rect(hwnd, ct.byref(self.bounds)) or not to_screen(hwnd, ct.byref(self.origin)):
            self.hide()
            return
        if game_is_foreground(hwnd):
            self.display(hwnd, text)
        else:
            self.hide()


    def show_order(self, hwnd, note):
        from .order_card import paint
        area, origin = wt.RECT(), wt.POINT()
        if not get_rect(hwnd,ct.byref(area)) or not to_screen(hwnd,ct.byref(origin)):
            self.hide()
            return
        w,h = area.right,area.bottom
        surface = (hwnd,origin.x,origin.y,w,h,note)
        if self.surface != surface:
            f = max(14,min(32,round(h*.023),round(w*.052)))
            paint(self.hwnd,origin.x+round(w*.978),origin.y+round(h*.15),f,note)
            self.surface = surface
        if game_is_foreground(hwnd):
            set_position(self.hwnd, wt.HWND(-1), 0, 0, 0, 0, 0x0053)
        else:
            self.hide()


def current_left(s,hour):
    q = s.get("quota") or {}
    if (q.get("hour",-48)+2)//24 == (hour+2)//24:
        return q.get("left")
    return None


def order_notice(s,hour,age):
    from .order_card import Notice
    left = current_left(s,hour)
    return Notice("", str(left) if left is not None else "", "打开星订单查看本轮报价",
                  max(0,60-int(10*age)))


def capture_for(hwnd):
    from maa.controller import Win32Controller
    from maa.define import MaaWin32ScreencapMethodEnum as Cap, MaaWin32InputMethodEnum as Input
    ctrl = Win32Controller(hwnd, Cap.FramePool, Input.Null, Input.Null)
    if ctrl.set_screenshot_target_short_side(720) and ctrl.post_connection().wait().succeeded:
        return ctrl
    return None


def run(parent):
    kernel = ct.WinDLL("kernel32")
    handle = api(kernel, "OpenProcess", wt.HANDLE, wt.DWORD, wt.BOOL, wt.DWORD)(0x100000, False, parent)
    if not handle:
        return
    wait = api(kernel, "WaitForSingleObject", wt.DWORD, wt.HANDLE, wt.DWORD)
    previous = configure_dpi()
    try:
        with closing(Hint()) as card:
            last = None
            ctrl = None
            config = {}
            next_poll = next_frame = shown = 0.0
            shown_hour = seen = None
            candidate = last_sent = None
            while wait(handle, 100) == 258:
                service_messages()
                now = time.monotonic()
                if now >= next_poll:
                    next_poll = now + .35
                    try:
                        config = json.loads(CONFIG.read_text(encoding="utf-8-sig"))
                    except (ValueError, OSError):
                        config = {}
                hour = int(time.time() // 3600)
                quota = current_left(config, hour)
                enabled = config.get("enabled", False) and quota != 0
                unread = enabled and config.get("unread") and config.get("lastHour")==hour and hour != seen
                watching = enabled
                hwnd = active_game() if watching else None
                if not hwnd:
                    card.hide()
                    last = ctrl = candidate = last_sent = None
                    continue
                key = (hwnd, hour, watching, unread)
                if key != last:
                    last, next_frame = key, now + .15
                    if unread and shown_hour != hour:
                        shown_hour, shown = hour, now
                    candidate = last_sent = ctrl = None
                if now >= next_frame:
                    next_frame = now + (.55 if unread else 1.0)
                    try:
                        if ctrl is None:
                            ctrl = capture_for(hwnd)
                        if ctrl is None or not game_is_foreground(hwnd):
                            next_frame = now + 3
                        else:
                            frame = ctrl.post_screencap().wait().get()
                            if frame is None or not game_is_foreground(hwnd):
                                card.hide()
                                candidate = None
                                continue
                            from .game_view import require_game_frame
                            from .star_orders import order_page, remaining, publish, order_view
                            viewport = require_game_frame(frame)
                            panel = order_view(viewport.normalize(frame), viewport.vertical_scale)
                            if watching and order_page(panel):
                                # Reading the page is independent of the two-frame quota check.
                                seen = hour
                                next_frame = time.monotonic() + .16
                                count = remaining(panel)
                                # Acknowledging the reminder does not end the observation.
                                # Read subsequent changes until the player leaves the order page.
                                if count is not None and count == candidate and count != last_sent:
                                    if json.loads(CONFIG.read_text(encoding="utf-8-sig")).get("enabled"):
                                        publish(OBSERVED,json.dumps(dict(hour=hour,left=count,at=time.time_ns()//1_000_000)))
                                        last_sent = count
                                candidate = count
                                card.hide()
                                continue
                            candidate = last_sent = None
                    except Exception as exc:
                        if candidate is not None or ctrl is not None:
                            print(f"Star order recognition unavailable: {type(exc).__name__}", file=sys.stderr)
                        candidate, ctrl = None, None
                        next_frame = now + 3
                if unread:
                    try:
                        card.show_order(hwnd, order_notice(config,hour,now-shown))
                    except (OSError, RuntimeError):
                        card.render(hwnd, "星订单已刷新")
                else:
                    card.hide()
    finally:
        restore_dpi(previous)
        api(kernel, "CloseHandle", wt.BOOL, wt.HANDLE)(handle)


if __name__ == "__main__":
    run(int(sys.argv[1]))
