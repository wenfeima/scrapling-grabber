# -*- coding: utf-8 -*-
"""mzitu GUI 级验证：真的把 ScraplingGrabberGUI 建起来，跑 _crawl_mzitu

用法：
    _build_env315b/Scripts/python.exe _test_mzitu_gui.py
"""
import os
import shutil
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

HERE = os.path.dirname(os.path.abspath(__file__))
TEST_DIR = os.path.join(HERE, '_probe', 'mzitu_gui_out')


def main():
    import scrapling_grabber_gui as G

    if os.path.isdir(TEST_DIR):
        shutil.rmtree(TEST_DIR, ignore_errors=True)
    os.makedirs(TEST_DIR, exist_ok=True)

    root, dnd = G._make_root()
    root.withdraw()
    root._wb_dnd = dnd
    app = G.ScraplingGrabberGUI(root)

    # 参数：只抓第 1 批，前 3 组，关掉增量与最小尺寸限制
    app.dir_var.set(TEST_DIR)
    app.post_range_start_var.set('1')
    app.post_range_end_var.set('3')
    app.page_range_start_var.set('1')
    app.page_range_end_var.set('1')
    app.web_page_var.set(True)
    app.incremental_var.set(False)
    app.force_rescan_var.set(False)
    app.min_size_var.set('0')
    app.dedupe_var.set(False) if hasattr(app, 'dedupe_var') else None

    app.is_running = True
    app._auth_refresh_at = 0.0
    app.stop_flag.clear()

    _orig_log = app._log

    def _tee(msg):
        print('[LOG] %s' % msg)
        try:
            _orig_log(msg)
        except Exception:
            pass

    app._log = _tee

    t0 = time.time()
    import threading

    err = []

    def work():
        try:
            app._crawl_mzitu('https://mzitu.click/', TEST_DIR, 4, 20, 3, 0)
        except Exception as e:
            import traceback
            err.append(traceback.format_exc())
        finally:
            app.is_running = False
            try:
                root.after(0, root.quit)
            except Exception:
                pass

    th = threading.Thread(target=work, daemon=True)
    th.start()
    # 主线程跑真实 mainloop（生产环境就是这样），否则下载线程里的 Tk 调用会抛
    # RuntimeError: main thread is not in main loop
    root.after(200, lambda: None)
    try:
        root.mainloop()
    except Exception:
        pass
    th.join(timeout=10)
    for e in err:
        print(e)

    dt = time.time() - t0
    print('\n===== 落盘检查 =====')
    total_img = 0
    ok_dirs = 0
    site_dir = os.path.join(TEST_DIR, '颜值即正义')
    if not os.path.isdir(site_dir):
        print('!! 没有站点目录: %s' % site_dir)
        return 1
    for model in sorted(os.listdir(site_dir)):
        mp = os.path.join(site_dir, model)
        if not os.path.isdir(mp):
            continue
        for alb in sorted(os.listdir(mp)):
            ap = os.path.join(mp, alb)
            if not os.path.isdir(ap):
                continue
            imgs = [n for n in os.listdir(ap) if n.lower().endswith(('.jpg', '.jpeg', '.png', '.webp'))]
            sizes = [os.path.getsize(os.path.join(ap, n)) / 1024.0 for n in imgs]
            bad = [s for s in sizes if s < 5]
            total_img += len(imgs)
            if imgs and not bad:
                ok_dirs += 1
            print('  %-14s | %-22s | %2d 张 | 最小 %.1fKB 最大 %.1fKB%s'
                  % (model, alb, len(imgs),
                     min(sizes) if sizes else 0, max(sizes) if sizes else 0,
                     '  << 有 <5KB 的坏图' if bad else ''))
    print('\n合计 %d 张，%d 个目录，耗时 %.1fs' % (total_img, ok_dirs, dt))
    print('PASS' if total_img > 0 and ok_dirs >= 1 else 'FAIL')
    return 0 if total_img > 0 else 1


if __name__ == '__main__':
    sys.exit(main())
