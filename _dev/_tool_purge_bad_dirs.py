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
import re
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


def _count_files(p):
    n = 0
    for _r, _d, fs in os.walk(p):
        n += len(fs)
    return n


def _miss_count(p):
    """返回 (文件数, 最大编号, 缺号数, 是否含无关文件)

    混装判据：多本套图落进同一目录时，后下的短本从 001 重新编号覆盖前面的，
    目录里就会出现「最大编号 > 文件数」的缺号。缺号=图已被覆盖丢失。
    """
    n = 0
    other = 0
    idx = set()
    maxi = 0
    for _r, _d, fs in os.walk(p):
        for f in fs:
            n += 1
            m = re.search(r'(\d+)', f)
            if m:
                v = int(m.group(1))
                idx.add(v)
                if v > maxi:
                    maxi = v
            else:
                other += 1
    return n, maxi, max(maxi - len(idx), 0), other


def scan(root):
    """返回 (待删目录列表, 说明, 分类标记)

    v4.2.7：改成全深度 walk。原来只看到第 3/4 层，漏了两类现场：
      * 五层倒置残留 `三上悠亚/Glamorous Nude/Graphis/全部`（「全部」在第 5 层）
      * 同名套层   `小薯条nienie/私购流出/私购流出`
    判据：目录名 ∈ BAD_NAMES，或目录名 == 父目录名（同名套层）。
    命中即整棵删除并剪枝，避免子目录被重复计入。

    v4.2.7b：每条再算一次「编号缺号」，区分三种性质完全不同的问题：
      * miss == 0        → 编号连续，单本套图完整，**只是目录名难看，删了纯亏**
      * 1 <= miss <= 3   → 多半是个别图 404/下载失败，**不是混装**，补一遍即可
      * miss >  3        → 疑混装覆盖，图大概率已丢，只能删了重下
    """
    hits, notes, kinds = [], [], []
    if not os.path.isdir(root):
        return hits, ['根目录不存在: %s' % root], kinds
    for cur, dirs, _files in os.walk(root):
        keep = []
        for d in dirs:
            dp = os.path.join(cur, d)
            parent = os.path.basename(cur)
            if d in BAD_NAMES or (parent and d == parent):
                rel = os.path.relpath(dp, root)
                n, maxi, miss, other = _miss_count(dp)
                if n == 0:
                    kind, tag = 'empty', '空壳'
                elif miss == 0:
                    kind, tag = 'intact', '编号连续(单本完整)'
                elif miss <= 3:
                    kind, tag = 'sparse', '个别图缺失 最大%05d/实有%05d 缺%d' % (maxi, n, miss)
                else:
                    kind, tag = 'mixed', '疑混装覆盖 最大%05d/实有%05d 缺%d' % (maxi, n, miss)
                hits.append(dp)
                kinds.append(kind)
                notes.append('%-50s (%d 个文件, %s)' % (rel, n, tag))
            else:
                keep.append(d)
        dirs[:] = keep
    return hits, notes, kinds


def main():
    args = [a for a in sys.argv[1:]]
    apply = '--apply' in args
    only_mixed = '--only-mixed' in args
    root = DEFAULT_ROOT
    if '--root' in args:
        i = args.index('--root')
        if i + 1 < len(args):
            root = args[i + 1]
    print('扫描根目录: %s' % root)
    hits, notes, kinds = scan(root)
    if only_mixed:
        keep = [(h, n, k) for h, n, k in zip(hits, notes, kinds) if k == 'mixed']
        hits = [h for h, _n, _k in keep]
        notes = [n for _h, n, _k in keep]
        kinds = [k for _h, _n, k in keep]
    n_empty = kinds.count('empty')
    n_mixed = kinds.count('mixed')
    n_sparse = kinds.count('sparse')
    n_intact = kinds.count('intact')
    print('发现 %d 个可疑目录（空壳 %d / 疑混装覆盖 %d / 个别图缺失 %d / 编号连续 %d）:'
          % (len(hits), n_empty, n_mixed, n_sparse, n_intact))
    for n in notes:
        print('   ', n)
    if not hits:
        return
    if n_intact:
        print('\n提示：标记「编号连续(单本完整)」的目录只是**目录名难看**，图一张没少。'
              '\n      删了就得重下，纯亏；想只清真丢图的，加 --only-mixed。')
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
