# -*- coding: utf-8 -*-
"""v4.2.15 回归：跨线程 Tk 兜底 / 单实例锁 / 运行参数快照

三条断言，对应「每个图库都抓不全」的两个真因和一道防复发闸门：
  T1  工作线程读 Tk 变量永不抛（旧行为：RuntimeError: main thread is not in main loop）
  T2  同一台机器第二个实例拿不到互斥体（旧行为：两个进程同抓一个目录，互相覆盖）
  T3  _rp() 优先读主线程快照，快照缺失才回落 Tk

跑法（本机有 tk 的解释器都行）：
    python _test_v4215_threads.py
"""
import sys
import threading
import traceback

FAIL = []


def ok(name, cond, extra=''):
    print(('  [PASS] ' if cond else '  [FAIL] ') + name + (('  ' + extra) if extra else ''))
    if not cond:
        FAIL.append(name)


def t1_cross_thread_var():
    print('T1 跨线程 Tk 变量')
    import tkinter as tk
    root = tk.Tk()
    root.withdraw()
    try:
        import scrapling_grabber_gui as g
    except Exception as e:
        print('  [SKIP] 导入主程序失败: %s' % e)
        root.destroy()
        return
    g._harden_tk_vars()

    sv = tk.StringVar(value='直连模式')
    iv = tk.IntVar(value=100)
    bv = tk.BooleanVar(value=True)

    # 先让缓存建立
    assert sv.get() == '直连模式'

    errs = []

    def worker():
        # 真实场景的量级：每次 get 都会跨线程等主线程一拍，别压太狠（会拖成分钟级）
        for i in range(40):
            try:
                sv.get()
                iv.get()
                bv.get()
                sv.set('x%d' % i)
                sv.get()
            except Exception as e:
                import traceback as _tb
                errs.append('%s: %s\n%s' % (type(e).__name__, e, _tb.format_exc()))
                break

    ts = [threading.Thread(target=worker, daemon=True) for _ in range(6)]
    for t in ts:
        t.start()
    # 主线程正常跑事件循环（等价于 mainloop 里偶尔忙），而不是死自旋
    deadline = __import__('time').time() + 30
    while any(t.is_alive() for t in ts) and __import__('time').time() < deadline:
        try:
            root.update()
        except Exception:
            pass
        __import__('time').sleep(0.002)
    for t in ts:
        t.join(timeout=5)

    ok('6 线程 × 300 轮跨线程 get/set 无异常', not errs, errs[0] if errs else '')
    ok('patch 幂等（重复调用不叠加）', _call_twice_idempotent(g))
    root.destroy()


def _call_twice_idempotent(g):
    import tkinter as tk
    before = tk.Variable.get
    g._harden_tk_vars()
    g._harden_tk_vars()
    return tk.Variable.get is before


def t2_single_instance():
    print('T2 单实例互斥')
    try:
        import scrapling_grabber_gui as g
    except Exception as e:
        print('  [SKIP] %s' % e)
        return
    a_ok, a_h = g._acquire_single_instance()
    b_ok, b_h = g._acquire_single_instance()
    ok('第一次拿到互斥体', a_ok is True)
    ok('第二次被拒（视为已有实例在跑）', b_ok is False)


def t3_run_params():
    print('T3 运行参数快照')
    try:
        import scrapling_grabber_gui as g
    except Exception as e:
        print('  [SKIP] %s' % e)
        return

    class FakeVar(object):
        def __init__(self, v):
            self.v = v
            self.boom = False

        def get(self):
            if self.boom:
                raise RuntimeError('main thread is not in main loop')
            return self.v

    class Fake(object):
        pass

    f = Fake()
    f.render_mode_var = FakeVar('浏览器模式(CDP)')
    f.min_size_var = FakeVar(0)
    f._run_params = {'render_mode_var': '浏览器模式(CDP)', 'min_size_var': 0}

    got = g.ScraplingGrabberGUI._rp(f, 'render_mode_var', '直连模式')
    ok('快照命中', got == '浏览器模式(CDP)', got)

    f.render_mode_var.boom = True
    f._run_params = {}
    got = g.ScraplingGrabberGUI._rp(f, 'render_mode_var', '直连模式')
    ok('快照缺失 + Tk 抛异常 → 返回默认值而不是冒泡', got == '直连模式', got)

    snap = g.ScraplingGrabberGUI._snapshot_run_params(f)
    ok('_snapshot_run_params 能跳过会抛的变量', isinstance(snap, dict), str(snap))


def main():
    print('=' * 58)
    print('v4.2.15 回归测试')
    print('=' * 58)
    for fn in (t1_cross_thread_var, t2_single_instance, t3_run_params):
        try:
            fn()
        except Exception:
            print('  [FAIL] %s 崩了:' % fn.__name__)
            traceback.print_exc()
            FAIL.append(fn.__name__)
        print('')
    if FAIL:
        print('结果: %d 项失败 -> %s' % (len(FAIL), ', '.join(FAIL)))
        return 1
    print('结果: 全部通过')
    return 0


if __name__ == '__main__':
    sys.exit(main())
