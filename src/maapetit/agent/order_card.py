"""A small, non-activating, per-pixel-alpha Windows order card."""
import ctypes as ct
from ctypes import wintypes as wt
from dataclasses import dataclass

import cv2
import numpy as np

from .recipe_hint_window import api, g, u

_dc = api(g, "CreateCompatibleDC", wt.HDC, wt.HDC)
_delete_dc = api(g, "DeleteDC", wt.BOOL, wt.HDC)
_delete = api(g, "DeleteObject", wt.BOOL, wt.HGDIOBJ)
_select = api(g, "SelectObject", wt.HGDIOBJ, wt.HDC, wt.HGDIOBJ)
_bitmap = api(g, "CreateDIBSection", wt.HBITMAP, wt.HDC, ct.c_void_p, wt.UINT,
              ct.POINTER(ct.c_void_p), wt.HANDLE, wt.DWORD)
_font = api(g, "CreateFontW", wt.HFONT, *([ct.c_int]*5), *([wt.DWORD]*8), wt.LPCWSTR)
_draw = api(u, "DrawTextW", ct.c_int, wt.HDC, wt.LPCWSTR, ct.c_int, ct.POINTER(wt.RECT), wt.UINT)
_color = api(g, "SetTextColor", wt.COLORREF, wt.HDC, wt.COLORREF)
_bg = api(g, "SetBkMode", ct.c_int, wt.HDC, ct.c_int)
_update = api(u,"UpdateLayeredWindow",wt.BOOL,wt.HWND,wt.HDC,ct.POINTER(wt.POINT),ct.POINTER(wt.SIZE),
              wt.HDC,ct.POINTER(wt.POINT),wt.COLORREF,ct.c_void_p,wt.DWORD)


@dataclass(frozen=True)
class Notice:
    price: str
    left: str
    detail: str
    step: int


def _text(dc, label, x, y, right, bottom, size, color, weight=500, align=0):
    font = _font(-size,0,0,0,weight,0,0,0,1,0,0,4,0,"Microsoft YaHei UI")
    old = _select(dc,font)
    try:
        _color(dc, color)
        box = wt.RECT(x,y,right,bottom)
        _draw(dc, label, -1, ct.byref(box), 0x800 | 0x20 | 0x4 | 0x8000 | align)
    finally:
        _select(dc, old)
        _delete(font)


def paint(hwnd, right, top, font_size, note):
    """Draw directly into a DIB. The final alpha mask is applied after GDI text."""
    small = note.step <= 0
    f = font_size
    def px(n): return round(n*f)
    extra = .75 if len(note.price) == 4 else 0
    w = px(((13.65 if note.left else 9.75)+extra) if small else 17.8)
    h = px(2.25 if small else 4.7)
    dc = _dc(None)
    header = (ct.c_int32*10)(40,w,-h,0x00200001,0,0,0,0,0,0)
    ptr = ct.c_void_p()
    bmp = _bitmap(dc,ct.byref(header),0,ct.byref(ptr),None,0)
    if not bmp or not ptr.value:
        _delete_dc(dc)
        raise OSError("DIB")
    previous = _select(dc,bmp)
    try:
        data = np.ctypeslib.as_array((ct.c_ubyte*(w*h*4)).from_address(ptr.value)).reshape(h,w,4)
        data[:] = (50,46,18,0)
        gold = (124,220,255,255)
        y = h//2 if small else px(1.43)
        x = px(.84)
        cv2.rectangle(data,(x,y-px(.35)),(x+f,y+px(.35)),gold,max(1,px(.08)),cv2.LINE_AA)
        cv2.polylines(data,[np.array([[x,y-px(.32)],[x+f//2,y+px(.06)],[x+f,y-px(.32)]], dtype=np.int32)],
                      False,gold,max(1,px(.07)),cv2.LINE_AA)
        cv2.fillPoly(data,[np.array([[x+f+px(dx),y+px(dy)] for dx,dy in
                       [(0,-.68),(.1,-.46),(.31,-.4),(.1,-.3),(0,-.09),(-.1,-.3),(-.31,-.4),(-.1,-.46)]], dtype=np.int32)],gold,cv2.LINE_AA)
        _bg(dc,1)
        title = "星订单" if small else "星订单已刷新"
        _text(dc,title,px(2.25),y-f,px(9.8 if not small else 5.72),y+f,f,0xE9F6F9,650)
        if note.price:
            end = w-px(.90) if not small else px((8.92 if note.left else 9.0)+extra)
            size = px(1.20 if not small else .99)
            cx = end-round(len(note.price)*size*.64)-px(.58)
            cv2.circle(data,(cx,y),px(.40),(69,173,222,255),-1,cv2.LINE_AA)
            cv2.circle(data,(cx,y),px(.38),(162,229,255,255),max(1,px(.07)),cv2.LINE_AA)
            _text(dc,note.price,cx+px(.37),y-f,end,y+f,size,0x7CDCFF,700,2)
        if small and note.left:
            sx = px(9.38+extra)
            cv2.line(data,(sx,y-px(.47)),(sx,y+px(.47)),(130,135,101,255),1)
            _text(dc,"余 "+note.left+" 单",sx+px(.14),0,w-px(.48),h,px(.89),0xE4E8D8,500,1)
        if not small:
            _text(dc,note.detail,px(.84),px(2.32),w-px(7 if note.left else .8),h-px(.53),px(.9),0xE4E8D8)
            if note.left:
                _text(dc,"剩余可接 "+note.left+" 单",w-px(7),px(2.32),w-px(.85),h-px(.53),px(.9),0xF7F8FF,600,2)
            data[-max(2,px(.11)):, :round(w*note.step/60)] = gold
        g.GdiFlush()
        radius = h//2 if small else px(1.0)
        yy,xx=np.ogrid[:h,:w]
        dist=np.hypot(np.maximum(0,np.abs(xx-(w-1)/2)-(w/2-radius)),
                      np.maximum(0,np.abs(yy-(h-1)/2)-(h/2-radius)))
        alpha=(np.clip(radius+.5-dist,0,1)*241).astype(np.uint8)
        data[:,:,:3]=(data[:,:,:3].astype(np.uint16)*alpha[:,:,None]//255).astype(np.uint8)
        data[:,:,3]=alpha
        if not hwnd:
            return data.copy()
        blend=(ct.c_ubyte*4)(0,0,255,1)
        if not _update(hwnd,None,ct.byref(wt.POINT(right-w,top)),ct.byref(wt.SIZE(w,h)),dc,
                       ct.byref(wt.POINT()),0,ct.byref(blend),2):
            raise OSError("UpdateLayeredWindow")
    finally:
        _select(dc,previous)
        _delete(bmp)
        _delete_dc(dc)
