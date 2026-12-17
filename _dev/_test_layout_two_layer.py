# -*- coding: utf-8 -*-
"""两层目录（站名 / 模特）端到端验证。

验证四件事：
  1. 目录真的只有两层：颜值即正义\\文子oil\\
  2. 图片名带套图前缀：283_img_001.jpg
  3. 同一个模特的两套图同时存在，互不覆盖（这是两层最大的坑）
  4. 三层模板下行为不变：img_001.jpg 且多一层套图目录

用法：
    _build_env315b/Scripts/python.exe _test_layout_two_layer.py
"""
import json
import os
import shutil
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

HERE = os.path.dirname(os.path.abspath(__file__))
TEST_DIR = os.path.join(HERE, '_probe', 'two_layer_out')
CFG = os.path.expanduser('~/.scrapling_grabber_layouts.json')
APP_CFG = os.path.expanduser('~/.scrapling_grabber_config.json')


def _snap(path):
    try:
        with open(path, encoding='utf-8') as f:
            return f.read()
    except Exception:
        return None


def _restore(path, txt):
    try:
        if txt is None:
            if os.path.exists(path):
                os.remove(path)
        else:
            with open(path, 'w', encoding='utf-8') as f:
                f.write(txt)
    except Exception as e:
        print('!! 还原失败 %s: %s' % (path, e))


def set_layout(tpl):
    import site_rules as R
    with open(CFG, 'w', encoding='utf-8') as f:
        json.dump({'_doc': 'test', 'mzitu': tpl}, f, ensure_ascii=False, indent=2)
    R.layout_config(reload=True)
    return R.layout_config(reload=True)


def walk_leaf(d):
    """返回 [(相对路径, 文件名列表)]，只到最深层"""
    out = []
    for root, dirs, files in os.walk(d):
        if not files:
            continue
        rel = os.path.relpath(root, d)
        imgs = [n for n in files if n.lower().endswith(('.jpg', '.jpeg', '.png', '.webp'))]
        if imgs:
            out.append((rel, imgs))
    return out


def run_crawl(groups=2):
    import threading
    import scrapling_grabber_gui as G

    if os.path.isdir(TEST_DIR):
        shutil.rmtree(TEST_DIR, ignore_errors=True)
    os.makedirs(TEST_DIR, exist_ok=True)

    root, dnd = G._make_root()
    root.withdraw()
    root._wb_dnd = dnd
    app = G.ScraplingGrabberGUI(root)

    # 直接改内存变量，不写配置文件（上次踩过：trace 会把测试参数存进用户配置）
    app.dir_var.set(TEST_DIR)
    app.post_range_start_var.set('1')
    app.post_range_end_var.set(str(groups))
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
            app._crawl_mzitu('https://mzitu.click/', TEST_DIR, 4, 20, groups, 0)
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

    # 显式销毁，避免单实例锁残留
    try:
        root.destroy()
    except Exception:
        pass

    for e in err:
        print(e)
    return logs, dt


def check_two_layer():
    print('=' * 62)
    print('【场景 1】两层模板 {site}/{model}')
    print('=' * 62)
    set_layout('{site}/{model}')
    logs, dt = run_crawl(2)

    pfx_lines = [l for l in logs if '套图前缀' in l]
    print('前缀日志 %d 条，例: %s' % (len(pfx_lines), pfx_lines[0] if pfx_lines else '(无)'))

    leaves = walk_leaf(TEST_DIR)
    ok_depth = True
    ok_prefix = True
    total = 0
    for rel, imgs in leaves:
        depth = len(rel.split(os.sep))
        total += len(imgs)
        bad_pfx = [n for n in imgs if '_img_' not in n]
        print('  %-28s | %2d 张 | 例: %s' % (rel, len(imgs), imgs[0]))
        if depth != 2:
            ok_depth = False
            print('    !! 层数是 %d，不是 2' % depth)
        if bad_pfx:
            ok_prefix = False
            print('    !! 这些文件没有前缀: %s' % bad_pfx[:3])

    # 同模特两套图是否共存（看是否有 >=2 个不同前缀）
    prefixes = set()
    for rel, imgs in leaves:
        for n in imgs:
            if '_img_' in n:
                prefixes.add(n.split('_img_')[0])
    coexist = len(prefixes) >= 2
    print('\n目录层数=2: %s | 文件名带前缀: %s | 两套共存(前缀 %s): %s | 共 %d 张 %.1fs'
          % (ok_depth, ok_prefix, sorted(prefixes), coexist, total, dt))
    return ok_depth and ok_prefix and coexist and total > 0


def check_three_layer():
    print()
    print('=' * 62)
    print('【场景 2】三层模板（确认没改坏原有行为）')
    print('=' * 62)
    set_layout('{site}/{model}/{date} {photos_p} {id}')
    logs, dt = run_crawl(1)

    leaves = walk_leaf(TEST_DIR)
    ok = True
    for rel, imgs in leaves:
        depth = len(rel.split(os.sep))
        bad = [n for n in imgs if n.startswith(('0', '1', '2', '3', '4', '5', '6', '7', '8', '9'))
               and '_img_' in n]
        print('  %-34s | %2d 张 | 例: %s' % (rel, len(imgs), imgs[0]))
        if depth != 3:
            ok = False
            print('    !! 层数是 %d，不是 3' % depth)
        if bad:
            ok = False
            print('    !! 不该有前缀: %s' % bad[:3])
    print('三层正常: %s' % ok)
    return ok


def main():
    bak_cfg = _snap(CFG)
    bak_app = _snap(APP_CFG)
    try:
        a = check_two_layer()
        b = check_three_layer()
    finally:
        _restore(CFG, bak_cfg)
        _restore(APP_CFG, bak_app)
        try:
            import site_rules as R
            R.layout_config(reload=True)
            print('\n配置已还原:', R.layout_config(reload=True))
        except Exception as e:
            print('!! 还原后重载失败:', e)

    print('\n最终: 两层 %s | 三层 %s → %s'
          % ('PASS' if a else 'FAIL', 'PASS' if b else 'FAIL',
             'ALL PASS' if (a and b) else 'FAIL'))
    return 0 if (a and b) else 1


if __name__ == '__main__':
    sys.exit(main())
