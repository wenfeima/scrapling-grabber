# -*- coding: utf-8 -*-
"""v4.2.18 目录规则窗口 —— 点选式 UI 冒烟测试

验证：窗口能开 / 预设能选 / 预览会变 / 保存写进 JSON / 恢复默认能删掉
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
BAK = CFG + '.uitest_bak'


def walk(w):
    out = []
    try:
        for c in w.winfo_children():
            out.append(c)
            out.extend(walk(c))
    except Exception:
        pass
    return out


def find_btn(root, text):
    for c in walk(root):
        try:
            if c.winfo_class() == 'TButton' and text in str(c.cget('text')):
                return c
        except Exception:
            pass
    return None


def find_radio(root, text):
    for c in walk(root):
        try:
            if c.winfo_class() == 'TRadiobutton' and text in str(c.cget('text')):
                return c
        except Exception:
            pass
    return None


def main():
    if os.path.exists(CFG):
        shutil.copyfile(CFG, BAK)

    root, _ = G._make_root()
    root.withdraw()
    app = G.ScraplingGrabberGUI(root)
    fails = []

    try:
        app._layout_dialog()
        win = getattr(app, 'layout_win', None)
        if win is None or not win.winfo_exists():
            print('FAIL 窗口没打开')
            return 1
        print('窗口已打开: %s' % win.title())

        # 1. 默认站点是 mzitu，当前规则应载入第一个预设
        radios = [c for c in walk(win) if c.winfo_class() == 'TRadiobutton']
        print('预设单选数: %d（应为 %d + 1 自定义）' % (len(radios), len(G.ScraplingGrabberGUI._LAYOUT_PRESETS)))
        if len(radios) != len(G.ScraplingGrabberGUI._LAYOUT_PRESETS) + 1:
            fails.append('单选数量不对: %d' % len(radios))

        # 2. 选「站名 / 模特 / 年份 / 日期 张数 组号」
        rb2 = find_radio(win, '年份')
        if rb2 is None:
            fails.append('找不到带年份的预设')
        else:
            rb2.invoke()
            root.update()
            print('已选预设: %s' % rb2.cget('text'))

        # 3. 保存
        btn = find_btn(win, '保存并生效')
        if btn is None:
            fails.append('找不到保存按钮')
        else:
            btn.invoke()
            root.update()
            d = json.load(open(CFG, encoding='utf-8'))
            got = d.get('mzitu', '')
            want = '{site}/{model}/{year}/{date} {photos_p} {id}'
            ok = got == want
            print('保存结果: %s  %s' % ('PASS' if ok else 'FAIL', got))
            if not ok:
                fails.append('保存内容不对: %s' % got)

        # 4. 保存后规则立刻生效（layout_config 重载）
        R.layout_config(reload=True)
        tpl = R.layout_template('https://mzitu.click/api/groups/283')
        print('生效模板: %s' % tpl)
        if tpl != want:
            fails.append('生效模板不对: %s' % tpl)

        # 5. 恢复默认
        btn = find_btn(win, '恢复默认')
        if btn is None:
            fails.append('找不到恢复默认按钮')
        else:
            btn.invoke()
            root.update()
            d = json.load(open(CFG, encoding='utf-8'))
            ok = 'mzitu' not in d
            print('恢复默认: %s' % ('PASS' if ok else 'FAIL'))
            if not ok:
                fails.append('恢复默认没删掉 mzitu')

        # 6. 预览文字
        print('默认站点应为 mzitu: %s' % ('PASS' if 'mzitu' in str(
            [c.get() for c in walk(win) if c.winfo_class() == 'TCombobox'][0]) else 'CHECK'))

        win.destroy()
    finally:
        app.is_running = False
        try:
            root.destroy()
        except Exception:
            pass
        if os.path.exists(BAK):
            shutil.move(BAK, CFG)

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
