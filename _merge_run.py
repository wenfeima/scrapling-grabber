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
    # 父进程和子进程必须是同一套编码，否则谁跟控制台代码页对上谁正常、另一个整屏乱码。
    # bat 已经 chcp 65001，这里父子统一钉 UTF-8。
    env = dict(os.environ)
    env['PYTHONIOENCODING'] = 'utf-8:replace'
    env['PYTHONUTF8'] = '1'
    cmd = [pick_python(), TOOL, '--root', ROOT] + list(extra)
    return subprocess.call(cmd, cwd=HERE, env=env)


def _fix_console_encoding():
    """bat 里 chcp 65001 把控制台切成 UTF-8，Python 3.15 默认也是 UTF-8，
    这里把两个流显式钉死（重定向到管道/文件时同样成立），保证中文不乱码。"""
    if os.name != 'nt':
        return
    os.environ['PYTHONIOENCODING'] = 'utf-8:replace'
    os.environ['PYTHONUTF8'] = '1'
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

    rc = run('--unify-sites')     # 预览：结构体检 + 同站归并计划 + 同模特合并计划
    print()
    print('-' * 58)
    if rc != 0:
        print('预览执行失败，退出码 %s，未做任何修改。' % rc)
        return rc
    print('以上只是预览，没有动任何文件。')
    print('  Y = 只合并同模特的多个写法')
    print('  U = 连同一站的多个目录一起归并（xchina.com 挂到 小黄书xChina 下）')
    try:
        ans = input('选 Y / U，直接回车退出: ').strip().lower()
    except (EOFError, KeyboardInterrupt):
        ans = ''
    if ans not in ('y', 'u'):
        print('已取消，未做任何修改。')
        return 0

    print()
    if ans == 'u':
        rc = run('--unify-sites', '--apply')
    else:
        rc = run('--apply')
    print()
    if rc == 0:
        print('完成。')
    else:
        print('执行过程出现问题，退出码 %s，请把上面的输出发我。' % rc)
    return rc


if __name__ == '__main__':
    sys.exit(main())
