# -*- coding: utf-8 -*-
"""把「站点目录规则」窗口渲染成 PNG（PrintWindow 精确抓窗口，不受 DPI/多屏影响）

只构造窗口，不动配置文件；截完就销毁。
"""
import ctypes
import os
import sys
import time
from ctypes import wintypes

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import scrapling_grabber_gui as G

OUT = os.path.join(HERE, '_probe', 'layout_ui.png')


class _BIH(ctypes.Structure):
    _fields_ = [('biSize', wintypes.DWORD), ('biWidth', wintypes.LONG),
                ('biHeight', wintypes.LONG), ('biPlanes', wintypes.WORD),
                ('biBitCount', wintypes.WORD), ('biCompression', wintypes.DWORD),
                ('biSizeImage', wintypes.DWORD), ('biXPelsPerMeter', wintypes.LONG),
                ('biYPelsPerMeter', wintypes.LONG), ('biClrUsed', wintypes.DWORD),
                ('biClrImportant', wintypes.DWORD)]


def grab_window(hwnd):
    u, g = ctypes.windll.user32, ctypes.windll.gdi32
    r = wintypes.RECT()
    u.GetWindowRect(hwnd, ctypes.byref(r))
    w, h = r.right - r.left, r.bottom - r.top
    if w <= 0 or h <= 0:
        raise RuntimeError('窗口尺寸异常 %dx%d' % (w, h))
    hdc = u.GetWindowDC(hwnd)
    mdc = g.CreateCompatibleDC(hdc)
    bmp = g.CreateCompatibleBitmap(hdc, w, h)
    g.SelectObject(mdc, bmp)
    u.PrintWindow(hwnd, mdc, 2)          # PW_RENDERFULLCONTENT
    bi = _BIH()
    bi.biSize = ctypes.sizeof(_BIH)
    bi.biWidth, bi.biHeight = w, -h
    bi.biPlanes, bi.biBitCount, bi.biCompression = 1, 32, 0
    buf = ctypes.create_string_buffer(w * h * 4)
    g.GetDIBits(mdc, bmp, 0, h, buf, ctypes.byref(bi), 0)
    from PIL import Image
    img = Image.frombuffer('RGBA', (w, h), buf, 'raw', 'BGRA', 0, 1).convert('RGB')
    g.DeleteObject(bmp)
    g.DeleteDC(mdc)
    u.ReleaseDC(hwnd, hdc)
    return img


def main():
    root, _ = G._make_root()
    try:
        root.geometry('1x1+4000+4000')
    except Exception:
        pass
    app = G.ScraplingGrabberGUI(root)
    app._layout_dialog()
    win = app.layout_win
    win.deiconify()
    win.geometry('800x860+140+20')
    win.lift()
    win.focus_force()
    for _ in range(60):
        root.update_idletasks()
        root.update()
        time.sleep(0.03)
    time.sleep(0.8)
    root.update_idletasks()
    root.update()

    hwnd = int(win.frame(), 16)
    img = grab_window(hwnd)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    img.save(OUT)
    print('saved %s  %dx%d  hwnd=%s' % (OUT, img.width, img.height, hex(hwnd)))

    win.destroy()
    app.is_running = False
    root.destroy()
    return 0


if __name__ == '__main__':
    sys.exit(main())
