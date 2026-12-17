# -*- coding: utf-8 -*-
"""
EXE 冒烟测试：检查窗口标题是否包含 v4.2.15
"""
import sys
import time
import subprocess
from subprocess import Popen, PIPE
import ctypes

exe_path = r"L:\工作流\小工具\全能网页助手\_specs\old_exe\全能网页助手_GUI_v4.2.15.exe"

def main():
    print(f"Starting: {exe_path}")
    try:
        p = Popen([exe_path], stdout=PIPE, stderr=PIPE)
        time.sleep(5)
        
        pid = p.pid
        print(f"pid: {pid}")
        
        # 尝试通过 ctypes.windll.user32 的 GetWindowTextW 获取标题
        user32 = ctypes.windll.user32
        
        found_title = ctypes.c_wchar_p(None)
        found_handle = ctypes.c_void_p(0)
        count = 0
        
        # 定义回调函数类型：EnumWindows 回调签名是 (HWND, LPARAM)，返回 BOOL
        # ctypes.c_void_p 可以接受 None 和 0
        EnumWindowsType = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        
        def callback(hwnd, lParam):
            nonlocal count
            try:
                # 跳过 None 句柄
                if hwnd is None:
                    print(f"EnumWindows callback - hwnd=None, lParam={lParam!r}")
                    return True
                
                # 跳过 0 句柄
                if hwnd == 0:
                    print(f"EnumWindows callback - hwnd=0, lParam={lParam!r}")
                    return True
                
                count += 1
                print(f"EnumWindows #{count}: hwnd={hwnd} (hex: {hex(hwnd)})")
                
                # 获取窗口标题 - 增加 buffer 大小
                length = 256
                buffer = ctypes.create_unicode_buffer(length)
                ret = user32.GetWindowTextW(hwnd, buffer, length)
                print(f"  -> GetWindowTextW returned {ret} chars")
                
                if ret > 0:
                    title = buffer.value
                    print(f"  -> title={title[:100]}...")
                    if "v4.2.15" in title:
                        found_title.value = title
                        found_handle.value = hwnd
                        print(f"Found title: {title}")
                        return False  # 找到后停止
                else:
                    print(f"  -> GetWindowTextW returned 0 or less for hwnd={hwnd}")
            except Exception as e:
                print(f"EnumWindows callback error: {e}")
            return True  # continue
        
        # 加载 EnumWindows 并回调
        print(f"EnumWindowsType: {EnumWindowsType}")
        print(f"Callback: {callback}")
        
        # 直接用 ctypes 调用 - 传 callback 和 None 作为 lParam
        # 注意：EnumWindows 接受 (WNDENUMPROC, LPARAM)，第一个参数是回调函数
        # 先包装回调函数
        try:
            callback_ptr = EnumWindowsType(callback)
            print(f"callback_ptr: {callback_ptr}")
            result = user32.EnumWindows(callback_ptr, None)
            print(f"EnumWindows called, count={count}, result={result}")
        except Exception as e:
            print(f"EnumWindows call error: {e}")
            print("RESULT: FAIL EnumWindows call error")
            return 1
        
        # 检查是否找到
        if found_title.value:
            print("Found matching window")
            if found_title.value and "v4.2.15" in found_title.value:
                print("RESULT: PASS")
            else:
                print("RESULT: FAIL no v4.2.15 title")
        else:
            print(f"EnumWindows count: {count}")
            print("found_title: None")
            print("RESULT: FAIL no matching window")
        p.kill()
        return 0
    except Exception as e:
        print(f"Error: {e}")
        return 1

if __name__ == "__main__":
    sys.exit(main())