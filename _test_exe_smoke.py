# -*- coding: utf-8 -*-
"""v4.2.8 exe 冒烟：启动 → 读主窗口标题 → 结束整个进程树

不联网、不点「开始抓取」，只确认打包出来的 exe 真能拉起窗口且版本号正确。
onefile 会 fork 子进程跑实际 GUI，所以按窗口所属 pid 用 taskkill /T 连树收掉，
避免残留进程（下午目录乱的一部分原因就是旧进程还在写）。
"""
import ctypes
import subprocess
import sys
import time
from ctypes import wintypes

EXE = r"L:\工作流\小工具\全能网页助手\全能网页助手_GUI_v4.2.8.exe"
CB = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


def find_window():
    found = []

    def cb(hwnd, _lparam):
        if not ctypes.windll.user32.IsWindowVisible(hwnd):
            return True
        n = ctypes.windll.user32.GetWindowTextLengthW(hwnd)
        if n:
            buf = ctypes.create_unicode_buffer(n + 1)
            ctypes.windll.user32.GetWindowTextW(hwnd, buf, n + 1)
            if '全能网页助手' in buf.value:
                pid = wintypes.DWORD()
                ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                found.append((buf.value, pid.value))
        return True

    ctypes.windll.user32.EnumWindows(CB(cb), 0)
    return found


def main():
    p = subprocess.Popen([EXE])
    hits = []
    try:
        for _ in range(25):
            time.sleep(1)
            hits = find_window()
            # 只认 v4.2.8；万一有旧版残留窗口，别让它抢先结束循环
            if any('v4.2.8' in t for t, _ in hits):
                break
    finally:
        for _title, pid in hits:
            subprocess.run(['taskkill', '/PID', str(pid), '/T', '/F'],
                           capture_output=True)
        subprocess.run(['taskkill', '/PID', str(p.pid), '/T', '/F'],
                       capture_output=True)
        try:
            p.wait(timeout=5)
        except Exception:
            pass
    print('窗口标题:', [t for t, _ in hits])
    ok = any('v4.2.8' in t for t, _ in hits)
    print('SMOKE:', 'PASS' if ok else 'FAIL')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
