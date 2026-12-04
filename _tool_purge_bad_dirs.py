# -*- coding: utf-8 -*-
"""清理 v4.2.6 之前的错层目录（`全部` / `全部套图` / `正片` / 空壳）

为什么必须删而不是改名：
    第三层退化成「全部」或「正片」时，同一模特同一分类下的**多本套图共用一套
    img_001.jpg…** 文件名，后下的直接覆盖前面的 —— 目录里剩下的是混装+丢图，
    改个名也救不回来。只能删了重下（v4.2.6 起目录规则已修正，重下会落到
    模特/分类/书名）。

用法：
    python _tool_purge_bad_dirs.py                # 只预览
    python _tool_purge_bad_dirs.py --apply        # 走回收站删除（可还原）
    python _tool_purge_bad_dirs.py --apply --root "D:/tu"
"""
import os
import sys
import io
import ctypes
from ctypes import wintypes

if hasattr(sys.stdout, 'buffer'):
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

BAD_NAMES = {'全部', '全部套图', 'untitled', '正片'}
DEFAULT_ROOT = r'L:\工作流\小工具\TU'


# ---------- 回收站删除 ----------
class SHFILEOPSTRUCTW(ctypes.Structure):
    _fields_ = [
        ('hwnd', wintypes.HWND),
        ('wFunc', wintypes.UINT),
        ('pFrom', wintypes.LPCWSTR),
        ('pTo', wintypes.LPCWSTR),
        ('fFlags', ctypes.c_uint16),
        ('fAnyOperationsAborted', wintypes.BOOL),
        ('hNameMappings', ctypes.c_void_p),
        ('lpszProgressTitle', wintypes.LPCWSTR),
    ]


FO_DELETE = 3
FOF_SILENT = 0x0004
FOF_NOCONFIRMATION = 0x0010
FOF_ALLOWUNDO = 0x0040
FOF_NOERRORUI = 0x0400


def to_recycle(paths):
    """批量送回收站；返回失败的路径列表"""
    if not paths:
        return []
    buf = '\0'.join(os.path.abspath(p) for p in paths) + '\0\0'
    op = SHFILEOPSTRUCTW()
    op.hwnd = None
    op.wFunc = FO_DELETE
    op.pFrom = buf
    op.pTo = None
    op.fFlags = FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI
    rc = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    if rc != 0 or op.fAnyOperationsAborted:
        return list(paths)
    return []


def scan(root):
    """返回 (待删目录列表, 说明)"""
    hits, notes = [], []
    if not os.path.isdir(root):
        return hits, ['根目录不存在: %s' % root]
    for site in sorted(os.listdir(root)):
        sp = os.path.join(root, site)
        if not os.path.isdir(sp):
            continue
        for model in sorted(os.listdir(sp)):
            mp = os.path.join(sp, model)
            if not os.path.isdir(mp):
                continue
            for third in sorted(os.listdir(mp)):
                tp = os.path.join(mp, third)
                if not os.path.isdir(tp):
                    continue
                if third in BAD_NAMES:
                    n = len([f for f in os.listdir(tp) if os.path.isfile(os.path.join(tp, f))])
                    hits.append(tp)
                    notes.append('%s  (%d 个文件)' % (os.path.join(site, model, third), n))
                else:
                    # 分类层下的空壳
                    for fourth in sorted(os.listdir(tp)):
                        dp = os.path.join(tp, fourth)
                        if os.path.isdir(dp) and fourth in BAD_NAMES:
                            n = len([f for f in os.listdir(dp)
                                     if os.path.isfile(os.path.join(dp, f))])
                            hits.append(dp)
                            notes.append('%s  (%d 个文件)'
                                         % (os.path.join(site, model, third, fourth), n))
    return hits, notes


def main():
    args = [a for a in sys.argv[1:]]
    apply = '--apply' in args
    root = DEFAULT_ROOT
    if '--root' in args:
        i = args.index('--root')
        if i + 1 < len(args):
            root = args[i + 1]
    print('扫描根目录: %s' % root)
    hits, notes = scan(root)
    print('发现 %d 个错层目录:' % len(hits))
    for n in notes:
        print('   ', n)
    if not hits:
        return
    if not apply:
        print('\n[预览模式] 加 --apply 才会真正删除（走回收站，可还原）')
        return
    ok, fail = 0, []
    # 分批 ≤10，逐批校验
    for i in range(0, len(hits), 10):
        batch = hits[i:i + 10]
        bad = to_recycle(batch)
        if bad:
            fail.extend(bad)
        else:
            ok += len(batch)
        print('  批次 %d: 删除 %d，失败 %d' % (i // 10 + 1, len(batch) - len(bad), len(bad)))
    print('\n完成：成功 %d，失败 %d' % (ok, len(fail)))
    for f in fail:
        print('   失败:', f)


if __name__ == '__main__':
    main()
