# -*- coding: utf-8 -*-
"""v4.2.8 三层目录规则离线验证（不联网、不开窗口）

    python _test_flat_dir.py

验收口径（用户 2026-12-04 定稿）：
    站名 / 模特名 / 套图文件夹
    文件夹沿用原来的整条标题命名，只去掉站名后缀 / 模特名 / 尾部分类，书名号保留。
对照：
    慕慕Momo《蛙吹梅雨 学生服 Asui Tsuyu》 - 国模套图 - 小黄书 xChina
    → 小黄书xChina\\慕慕Momo\\《蛙吹梅雨 学生服 Asui Tsuyu》
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import site_rules as sr

XC = 'https://xchina01.com/photo/'
BAD = {'全部', '全部套图', '正片', 'untitled', '未命名', '未识别模特', ''}


def page(crumbs, title, h1=''):
    ld = {
        '@context': 'https://schema.org',
        '@type': 'BreadcrumbList',
        'itemListElement': [
            {'@type': 'ListItem', 'position': i + 1, 'name': n}
            for i, n in enumerate(crumbs)
        ],
    }
    return ('<html><head><meta charset="utf-8"><title>%s</title>'
            '<script type="application/ld+json">%s</script></head>'
            '<body><h1>%s</h1></body></html>'
            % (title, json.dumps(ld, ensure_ascii=False), h1 or title))


def xc(last, cat, title, pid='693f33278efc3'):
    # 返回 (page_html, url, title)，方便 CASES/UNIQ 直接展开成 check() 的参数
    return page(['首页', '套图', '中国工作室', cat, last], title), XC + pid, title


CASES = [
    # (名字, page_html, url, title, 期望第三层 or None)
    ('用户示例·书名号', *xc(
        '慕慕Momo《蛙吹梅雨 学生服 Asui Tsuyu》', '国模套图',
        '慕慕Momo《蛙吹梅雨 学生服 Asui Tsuyu》 - 国模套图 - 小黄书 xChina',
        '693f33278efc3'), '《蛙吹梅雨 学生服 Asui Tsuyu》'),
    ('有期号', *xc(
        '杨晨晨Yome（Vol. 08996）', '私购流出',
        '杨晨晨Yome（Vol. 08996） - 私购流出 - 小黄书 xChina',
        '6a98940bb9a27'), 'Vol.08996'),
    ('分类与书名同名', *xc(
        '小薯条nienie《私购流出》（Vol. 8181）', '私购流出',
        '小薯条nienie《私购流出》（Vol. 8181） - 私购流出 - 小黄书 xChina',
        '685aed0005eaf'), '《私购流出》（Vol. 8181）'),
    ('街拍·第X篇：模特', *xc(
        '醉美龙亚湾 第六篇：朱可儿 绿色瑜伽裤', '街拍',
        '醉美龙亚湾 第六篇：朱可儿 绿色瑜伽裤 - 街拍 - 小黄书 xChina',
        '6af1a2b3c4d5e'), None),
    ('无面包屑·只标题',
     '<html><head><title>蠢沫沫《学妹的兼职》 - 国模套图 - 小黄书 xChina</title>'
     '</head><body><h1>蠢沫沫《学妹的兼职》</h1></body></html>',
     XC + '6b1c2d3e4f5a6',
     '蠢沫沫《学妹的兼职》 - 国模套图 - 小黄书 xChina', '《学妹的兼职》'),
    ('日本工作室·书名', *xc(
        '三上悠亚《书房内性感狂撩》', 'JVID',
        '三上悠亚《书房内性感狂撩》 - JVID - 小黄书 xChina',
        '6c1d2e3f4a5b6'), '《书房内性感狂撩》'),
    ('lesmao', '<html><head><title>XiuRen 秀人 Vol.n560 '
     '鱼子酱蕾丝文胸开衩长裙 - 蕾丝猫</title></head><body></body></html>',
     'https://lesmao.co/thread-40887-1-1.html',
     'XiuRen 秀人 Vol.n560 鱼子酱蕾丝文胸开衩长裙 - 蕾丝猫', None),
    ('e-hentai', '<html><head><title>(C86) Rodol - Lynae</title></head>'
     '<body></body></html>', 'https://e-hentai.org/g/4291935/6013990204/',
     '(C86) Rodol - Lynae', None),
]

# 同一模特三本不同套图 —— 第三层必须两两不同（防 img_001.jpg 互相覆盖）
UNIQ = [
    (*xc('慕慕Momo《蛙吹梅雨 学生服 Asui Tsuyu》', '国模套图',
         '慕慕Momo《蛙吹梅雨 学生服 Asui Tsuyu》 - 国模套图 - 小黄书 xChina',
         'aaaaaaaaaaaa'),),
    (*xc('慕慕Momo《碧蓝航线 爱宕》', '国模套图',
         '慕慕Momo《碧蓝航线 爱宕》 - 国模套图 - 小黄书 xChina',
         'bbbbbbbbbbbb'),),
    (*xc('慕慕Momo《约会大作战 时崎狂三》', '国模套图',
         '慕慕Momo《约会大作战 时崎狂三》 - 国模套图 - 小黄书 xChina',
         'cccccccccccc'),),
]


def check(name, html, url, title, expect):
    parts = sr.save_subpath(html, url, title)
    shown = ' \\ '.join(parts)
    site = sr.site_of(url)
    want = 2 if site == 'ehentai' else 3
    assert len(parts) == want, '%s: 层数 %d != %d -> %s' % (name, len(parts), want, shown)
    folder = parts[-1]
    assert folder.strip() and folder not in BAD, '%s: 文件夹名是固定串/空 -> %s' % (name, shown)
    if want == 3:
        model = parts[1]
        assert '小黄书' not in folder and 'xChina' not in folder.lower(), \
            '%s: 第三层还带站名 -> %s' % (name, shown)
        if model != '未识别模特':
            assert model not in folder, '%s: 第三层还带模特名 -> %s' % (name, shown)
    if expect is not None:
        assert folder == expect, '%s: 期望 %r 实际 %r' % (name, expect, folder)
    print('  OK  %-18s %s' % (name, shown))
    return folder


def main():
    print('=== v4.2.8 三层目录规则 ===')
    for row in CASES:
        check(*row)
    print('--- 同模特三本套图唯一性 ---')
    folders = []
    for row in UNIQ:
        html, url, title = row[0], row[1], row[2]
        folders.append(check('唯一性样本', html, url, title, None))
    assert len(set(folders)) == len(folders), '同模特不同套图撞名: %r' % folders
    print('  唯一性 OK: %r' % folders)
    print('\n全部通过')


if __name__ == '__main__':
    main()
