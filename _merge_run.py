# -*- coding: utf-8 -*-
"""模特目录合并——双击入口的 Python 侧。

路径全部按本文件位置推导，所以 bat 里不需要写任何中文路径，
避免 cmd 用 GBK 解析 UTF-8 批处理导致的乱码/找不到路径。
"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, '_tool_merge_models.py')
PY = os.path.join(HERE, '_build_env315b', 'Scripts', 'python.exe')
ROOT = os.path.abspath(os.path.join(HERE, '..', 'TU'))


def _usable(p):
    """解释器「存在」不等于「能用」：venv 在别的机器上建的，shim 还指着那台机器的基座，
    os.path.exists 为真但一跑就 did not find executable。必须真跑一次才算数。"""
    if not p or not os.path.exists(p):
        return False
    try:
        rc = subprocess.call([p, '-c', 'import sys'], stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, timeout=20)
        return rc == 0
    except Exception:
        return False


def pick_python():
    """换机器后仍要能双击跑：优先当前解释器，其次本机官方 Python，最后才是随包的 venv。"""
    cands = [sys.executable]
    localapp = os.environ.get('LOCALAPPDATA') or ''
    if localapp:
        for ver in ('315', '314', '313', '312', '311', '310'):
            cands.append(os.path.join(localapp, 'Programs', 'Python',
                                      'Python' + ver, 'python.exe'))
    cands.append(PY)
    for p in cands:
        if _usable(p):
            return p
    return sys.executable


def run(*extra):
    cmd = [pick_python(), TOOL, '--root', ROOT] + list(extra)
    return subprocess.call(cmd, cwd=HERE)


def _fix_console_encoding():
    """Windows 控制台下 sys.stdout 走 WriteConsoleW（直接写 UTF-16），中文本来就正常，
    **绝对不要**设 PYTHONIOENCODING 或 reconfigure 成 GBK —— 那会让 TextIOWrapper 先把
    汉字编成 GBK 字节，再被 ConsoleIO 当 UTF-8 解码，反而整屏乱码。
    只有输出被重定向（管道/文件/日志）时才需要显式钉 UTF-8。"""
    if os.name != 'nt':
        return
    try:
        redirected = not sys.stdout.isatty()
    except Exception:
        redirected = True
    if not redirected:
        os.environ.pop('PYTHONIOENCODING', None)
        return
    os.environ['PYTHONIOENCODING'] = 'utf-8:replace'
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding='utf-8', errors='replace', line_buffering=True)
        except Exception:
            pass


def main():
    _fix_console_encoding()
    try:
        sys.stdout.reconfigure(line_buffering=True)   # 不然标题会排到子进程输出后面
    except Exception:
        pass
    print('=' * 58)
    print(' 模特目录合并工具（默认只预览，不动文件）')
    print(' 根目录: %s' % ROOT)
    print('=' * 58)
    print()
    if not os.path.isdir(ROOT):
        print('根目录不存在，请先确认路径: %s' % ROOT)
        return 1
    if not os.path.exists(TOOL):
        print('找不到工具本体: %s' % TOOL)
        return 1

    rc = run()
    print()
    print('-' * 58)
    if rc != 0:
        print('预览执行失败，退出码 %s，未做任何修改。' % rc)
        return rc
    print('以上只是预览，没有动任何文件。')
    try:
        ans = input('确认执行合并？输入 Y 回车执行，直接回车退出: ').strip()
    except (EOFError, KeyboardInterrupt):
        ans = ''
    if ans.lower() != 'y':
        print('已取消，未做任何修改。')
        return 0

    print()
    rc = run('--apply')
    print()
    if rc == 0:
        print('合并完成。')
    else:
        print('合并过程出现问题，退出码 %s，请把上面的输出发我。' % rc)
    return rc


if __name__ == '__main__':
    sys.exit(main())
