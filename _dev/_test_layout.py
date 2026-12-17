# -*- coding: utf-8 -*-
"""v4.2.17 站点目录模板 —— 端到端落盘路径测试（不下载图，只算目录）

验证三件事：
  1. 配了模板 → 按模板分层
  2. 模板里没有 {model} → 第二层不再被「模特归并」改写
  3. 删掉该站点配置 → 完全回默认三层（老行为不变）
"""
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import site_rules as R
import scrapling_grabber_gui as G

CFG = R.LAYOUT_CONFIG_PATH
BAK = CFG + '.test_bak'
GID = '283'
API = R.mz_group_api(GID)
OUT_ROOT = os.path.join(HERE, '_probe', 'layout_test_out')


def load_group_json():
    p = os.path.join(HERE, '_probe', 'mz_g283.json')
    if os.path.exists(p):
        return open(p, encoding='utf-8').read()
    import urllib.request
    req = urllib.request.Request(API, headers={'User-Agent': 'Mozilla/5.0 Chrome/131'})
    with urllib.request.urlopen(req, timeout=25) as r:
        return r.read().decode('utf-8', 'replace')


def write_cfg(d):
    with open(CFG, 'w', encoding='utf-8') as f:
        json.dump(d, f, ensure_ascii=False, indent=2)


def main():
    txt = load_group_json()
    g = R.mz_parse_group(txt)
    print('组 %s / %s / %dP / %s' % (g['id'], g['nickname'], g['image_count'],
                                    g['published_at'][:10]))

    if os.path.exists(CFG):
        shutil.copyfile(CFG, BAK)
    if os.path.isdir(OUT_ROOT):
        shutil.rmtree(OUT_ROOT, ignore_errors=True)
    os.makedirs(OUT_ROOT, exist_ok=True)

    root, _dnd = G._make_root()
    root.withdraw()
    app = G.ScraplingGrabberGUI(root)
    fails = []

    try:
        cases = [
            ('默认模板（含 model）', '{site}/{model}/{date} {photos_p} {id}',
             ['颜值即正义', '文子oil', '2026-12-06 8P 283']),
            ('模板去掉 model 层', '{site}/{date} {photos_p} {id}',
             ['颜值即正义', '2026-12-06 8P 283']),
            ('模板加年份层', '{site}/{model}/{year}/{date} {photos_p}',
             ['颜值即正义', '文子oil', '2026', '2026-12-06 8P']),
        ]
        for name, tpl, want in cases:
            write_cfg({'_doc': 'test', 'mzitu': tpl})
            R.layout_config(reload=True)
            got = app._post_dir(OUT_ROOT, txt, API, '')
            rel = os.path.relpath(got, OUT_ROOT).split(os.sep)
            ok = rel == want
            print('%-20s %s  %s' % (name, 'PASS' if ok else 'FAIL', ' \\ '.join(rel)))
            if not ok:
                fails.append('%s: got=%s want=%s' % (name, rel, want))

        # 场景 3：删掉配置 → 回默认三层
        write_cfg({'_doc': 'test'})
        R.layout_config(reload=True)
        got = app._post_dir(OUT_ROOT, txt, API, '')
        rel = os.path.relpath(got, OUT_ROOT).split(os.sep)
        ok = rel == ['颜值即正义', '文子oil', '2026-12-06 8P 283']
        print('%-20s %s  %s' % ('无配置回默认', 'PASS' if ok else 'FAIL', ' \\ '.join(rel)))
        if not ok:
            fails.append('无配置回默认: got=%s' % rel)

        # 场景 4：域名当键
        write_cfg({'_doc': 'test', 'mzitu.click': '{site}/{id} {photos_p}'})
        R.layout_config(reload=True)
        got = app._post_dir(OUT_ROOT, txt, API, '')
        rel = os.path.relpath(got, OUT_ROOT).split(os.sep)
        ok = rel == ['颜值即正义', '283 8P']
        print('%-20s %s  %s' % ('域名键', 'PASS' if ok else 'FAIL', ' \\ '.join(rel)))
        if not ok:
            fails.append('域名键: got=%s' % rel)
    finally:
        app.is_running = False
        try:
            root.destroy()
        except Exception:
            pass
        if os.path.exists(BAK):
            shutil.move(BAK, CFG)
        else:
            try:
                os.remove(CFG)
            except Exception:
                pass

    print()
    if fails:
        print('FAILED %d' % len(fails))
        for f in fails:
            print('  -', f)
        return 1
    print('ALL PASS')
    return 0


if __name__ == '__main__':
    sys.exit(main())
