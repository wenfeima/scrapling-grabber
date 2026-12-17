# -*- coding: utf-8 -*-
"""mzitu 真实入口验证：模拟用户点「开始」，走 _start_crawl → _crawl_worker → _crawl_mzitu

用法：
    _build_env315b/Scripts/python.exe _test_mzitu_entry.py
"""
import os
import shutil
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

HERE = os.path.dirname(os.path.abspath(__file__))
TEST_DIR = os.path.join(HERE, '_probe', 'mzitu_entry_out')
CFG = os.path.expanduser('~/.scrapling_grabber_config.json')


def _cfg_backup():
    """测试会改界面参数并落盘配置 —— 必须先备份，跑完原样还回去。

    2026-12-06 踩过：直接跑测试把用户的 save_dir 改成了 _probe 目录、
    范围改成 1-2，用户再点「开始」只看到「增量跳过 2 组」→ 以为功能没用。
    """
    if os.path.exists(CFG):
        import shutil as _sh
        _sh.copyfile(CFG, CFG + '.testbak')
        return True
    return False


def _cfg_restore(had):
    if had and os.path.exists(CFG + '.testbak'):
        import shutil as _sh
        _sh.move(CFG + '.testbak', CFG)


def main():
    import scrapling_grabber_gui as G

    had_cfg = _cfg_backup()
    try:
        return _run(G)
    finally:
        _cfg_restore(had_cfg)


def _run(G):
    if os.path.isdir(TEST_DIR):
        shutil.rmtree(TEST_DIR, ignore_errors=True)
    os.makedirs(TEST_DIR, exist_ok=True)

    root, dnd = G._make_root()
    root.withdraw()
    root._wb_dnd = dnd
    app = G.ScraplingGrabberGUI(root)

    logs = []
    _orig_log = app._log

    def _tee(msg):
        logs.append(str(msg))
        try:
            _orig_log(msg)
        except Exception:
            pass

    app._log = _tee

    app.url_var.set('https://mzitu.click/')
    app.dir_var.set(TEST_DIR)
    app.grab_mode_var.set('全站')
    app.post_range_start_var.set('1')
    app.post_range_end_var.set('2')
    app.page_range_start_var.set('1')
    app.page_range_end_var.set('1')
    app.web_page_var.set(True)
    app.incremental_var.set(False)
    app.force_rescan_var.set(False)
    app.min_size_var.set('0')
    app.threads_var.set(4)
    app.render_mode_var.set('直连模式(HTTP)')

    state = {'done': False, 't0': time.time()}

    def tick():
        try:
            if app.is_running:
                root.after(300, tick)
                return
            state['done'] = True
            root.quit()
        except Exception:
            root.quit()

    def kick():
        app._start_crawl()
        root.after(800, tick)

    root.after(200, kick)
    try:
        root.mainloop()
    except Exception:
        pass
    dt = time.time() - state['t0']

    print('\n===== 关键日志 =====')
    for ln in logs:
        if any(k in ln for k in ('mzitu', '识别为', '第 1 批', '组', '→', '下载完成',
                                 '抓取完成', '登录态', 'TLS', '保存到')):
            print(' ', ln)
    print('\n===== 落盘 =====')
    total, dirs = 0, 0
    site_dir = os.path.join(TEST_DIR, '颜值即正义')
    if os.path.isdir(site_dir):
        for model in sorted(os.listdir(site_dir)):
            mp = os.path.join(site_dir, model)
            if not os.path.isdir(mp):
                continue
            for alb in sorted(os.listdir(mp)):
                ap = os.path.join(mp, alb)
                if not os.path.isdir(ap):
                    continue
                imgs = [n for n in os.listdir(ap)
                        if n.lower().endswith(('.jpg', '.jpeg', '.png', '.webp'))]
                total += len(imgs)
                dirs += 1
                print('  %-12s | %-20s | %d 张' % (model, alb, len(imgs)))
    print('\n合计 %d 张 / %d 目录，耗时 %.1fs' % (total, dirs, dt))
    print('PASS' if total > 0 else 'FAIL')
    try:
        root.destroy()
    except Exception:
        pass
    return 0 if total > 0 else 1


if __name__ == '__main__':
    sys.exit(main())
