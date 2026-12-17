# -*- coding: utf-8 -*-
"""亚色图库 yase.im 端到端验证。

验证四件事：
  1. 解析层：只认 class="block my-1" 的正图，推荐位（12 张别的套封面）一张都不进
  2. 每套最多 46 张（用户 2026-12-07 要求）
  3. 目录两层：亚色图库\\<套图标题>\\
  4. 图片真的能下下来（不是 403/0 字节）

用法：
    _build_env315b/Scripts/python.exe _test_yase.py
"""
import json
import os
import shutil
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

HERE = os.path.dirname(os.path.abspath(__file__))
TEST_DIR = os.path.join(HERE, '_probe', 'yase_out')
APP_CFG = os.path.expanduser('~/.scrapling_grabber_config.json')
LAYOUT_CFG = os.path.expanduser('~/.scrapling_grabber_layouts.json')


def _snap(p):
    try:
        with open(p, encoding='utf-8') as f:
            return f.read()
    except Exception:
        return None


def _restore(p, txt):
    try:
        if txt is None:
            if os.path.exists(p):
                os.remove(p)
        else:
            with open(p, 'w', encoding='utf-8') as f:
                f.write(txt)
    except Exception as e:
        print('!! 还原失败 %s: %s' % (p, e))


def check_parse():
    """解析层：正图 vs 推荐位"""
    print('=' * 66)
    print('【场景 1】解析层：只认正图，推荐位不许进来')
    print('=' * 66)
    import site_rules as R
    h = open(os.path.join(HERE, '_probe', 'ys_album.html'), encoding='utf-8', errors='replace').read()
    A = R.yase_parse_album(h)
    print('正图 %d 张，标题: %s' % (A['count'], A['title']))

    # 页面里 class="rounded-lg shadow-sm w-full" 的推荐位 URL
    import re
    rec = []
    for tag in re.findall(r'<img\b[^>]*>', h, re.S):
        if 'rounded-lg shadow-sm' in tag:
            m = re.search(r'src="([^"]+)"', tag)
            if m:
                rec.append(m.group(1))
    print('页面推荐位 %d 张（这些是别的套的封面，必须全部排除）' % len(rec))
    leak = [u for u in rec if u in A['images']]
    print('漏进来的: %d 张 %s' % (len(leak), leak[:2] if leak else ''))
    ok = (A['count'] > 0 and not leak)
    print('→ %s' % ('PASS' if ok else 'FAIL'))
    return ok


def check_crawl(albums=2):
    """GUI 级：真抓 2 套，验证 ≤46 张 + 两层目录"""
    print()
    print('=' * 66)
    print('【场景 2】GUI 真抓 %d 套（每套上限 46）' % albums)
    print('=' * 66)
    import threading
    import scrapling_grabber_gui as G
    import site_rules as R

    if os.path.isdir(TEST_DIR):
        shutil.rmtree(TEST_DIR, ignore_errors=True)
    os.makedirs(TEST_DIR, exist_ok=True)

    root, dnd = G._make_root()
    root.withdraw()
    root._wb_dnd = dnd
    app = G.ScraplingGrabberGUI(root)

    app.dir_var.set(TEST_DIR)
    app.post_range_start_var.set('1')
    app.post_range_end_var.set(str(albums))
    app.page_range_start_var.set('1')
    app.page_range_end_var.set('1')
    app.web_page_var.set(True)
    app.incremental_var.set(False)
    app.force_rescan_var.set(False)
    app.min_size_var.set('0')

    app.is_running = True
    app._auth_refresh_at = 0.0
    app.stop_flag.clear()

    logs = []
    _orig = app._log

    def _tee(msg):
        logs.append(str(msg))
        try:
            _orig(msg)
        except Exception:
            pass

    app._log = _tee

    err = []

    def work():
        try:
            app._crawl_yase('https://yase.im/', TEST_DIR, 4, 25, albums, 0)
        except Exception:
            import traceback
            err.append(traceback.format_exc())
        finally:
            app.is_running = False
            try:
                root.after(0, root.quit)
            except Exception:
                pass

    t0 = time.time()
    th = threading.Thread(target=work, daemon=True)
    th.start()
    root.after(200, lambda: None)
    try:
        root.mainloop()
    except Exception:
        pass
    th.join(timeout=10)
    dt = time.time() - t0
    try:
        root.destroy()
    except Exception:
        pass
    for e in err:
        print(e)

    cap = getattr(R, 'YASE_MAX_PHOTOS', 46)
    site_dir = os.path.join(TEST_DIR, '亚色图库')
    if not os.path.isdir(site_dir):
        print('!! 没有站点目录: %s' % site_dir)
        print('最近日志:')
        for l in logs[-15:]:
            print('   ', l)
        return False

    ok_all = True
    total = 0
    for name in sorted(os.listdir(site_dir)):
        p = os.path.join(site_dir, name)
        if not os.path.isdir(p):
            print('  !! 多出来一个文件而不是目录: %s' % name)
            ok_all = False
            continue
        sub = [d for d in os.listdir(p) if os.path.isdir(os.path.join(p, d))]
        imgs = [n for n in os.listdir(p) if n.lower().endswith(('.jpg', '.jpeg', '.png', '.webp'))]
        sizes = [os.path.getsize(os.path.join(p, n)) / 1024.0 for n in imgs]
        bad = [s for s in sizes if s < 5]
        total += len(imgs)
        flag = ''
        if len(imgs) > cap:
            flag += ' << 超过上限 %d' % cap
            ok_all = False
        if bad:
            flag += ' << 有 %d 张 <5KB 的坏图' % len(bad)
            ok_all = False
        if sub:
            flag += ' << 多了一层子目录 %s' % sub[:2]
            ok_all = False
        print('  %-42s | %2d 张 | 最小 %6.1fKB 最大 %7.1fKB%s'
              % (name[:42], len(imgs), min(sizes) if sizes else 0,
                 max(sizes) if sizes else 0, flag))

    print('\n合计 %d 张，耗时 %.1fs，上限 %d/套' % (total, dt, cap))
    ok = ok_all and total > 0
    print('→ %s' % ('PASS' if ok else 'FAIL'))
    return ok


def main():
    bak_app = _snap(APP_CFG)
    bak_layout = _snap(LAYOUT_CFG)
    try:
        a = check_parse()
        b = check_crawl(2)
    finally:
        _restore(APP_CFG, bak_app)
        _restore(LAYOUT_CFG, bak_layout)
        print('\n配置已还原')
    print('\n最终: 解析 %s | 抓取 %s → %s'
          % ('PASS' if a else 'FAIL', 'PASS' if b else 'FAIL',
             'ALL PASS' if (a and b) else 'FAIL'))
    return 0 if (a and b) else 1


if __name__ == '__main__':
    sys.exit(main())
