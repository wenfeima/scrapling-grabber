# -*- coding: utf-8 -*-
"""站点目录规则（储存结构）命令行工具

配置文件：%USERPROFILE%\\.scrapling_grabber_layouts.json
改完立刻生效，不用重启程序（按文件 mtime 自动失效缓存）。

用法
----
    python _tool_layout.py                      # 看当前配置 + 可用变量
    python _tool_layout.py init                 # 生成默认配置（已存在则不动）
    python _tool_layout.py set mzitu "{site}/{model}/{date} {photos_p} {id}"
    python _tool_layout.py del mzitu            # 删除该站点规则（回默认三层）
    python _tool_layout.py demo "{site}/{model}/{year}/{date}"   # 用假数据试渲染
    python _tool_layout.py test mzitu           # 拉真实接口，看实际落盘路径
    python _tool_layout.py test mzitu 283       # 指定组号
    python _tool_layout.py presets              # 内置推荐方案

模板变量
--------
    {site}     站名（显示名：颜值即正义 / 小黄书xChina …）
    {model}    模特名（取不到 → 该层自动消失）
    {title}    默认逻辑算出的套图文件夹名
    {date}     YYYY-MM-DD          {ymd} YYYYMMDD
    {year} {month} {day}
    {photos}   张数（数字）        {photos_p} 8P（0 张时为空）
    {id}       组号 / 相册 ID
    {host}     域名（不含 www.）   {site_key} 站点标识
分层：`/` 或 `\\` 都行。渲染后为空的层会被自动丢弃。
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import site_rules as R          # noqa: E402

PRESETS = [
    ('现状（日期+张数+组号）', '{site}/{model}/{date} {photos_p} {id}'),
    ('按年分一层',            '{site}/{model}/{year}/{date} {photos_p} {id}'),
    ('日期在前，模特进名字',  '{site}/{year}/{date} {model} {photos_p} {id}'),
    ('组号放最前好排序',      '{site}/{model}/{id} {date} {photos_p}'),
    ('不要模特层',            '{site}/{date} {photos_p} {id}'),
    ('带方括号更醒目',        '{site}/{model}/{date} [{id}] {photos_p}'),
]

DEFAULT_CFG = {
    '_doc': ('站点目录规则。键 = 站点标识（mzitu / xchina / 4khd …）或域名；'
             '值 = 路径模板，/ 或 \\ 分层，空层自动丢弃。'
             '可用变量见 _tool_layout.py --help。删掉某站点键即回默认三层结构。'),
    'mzitu': '{site}/{model}/{date} {photos_p} {id}',
}


def _load():
    try:
        with open(R.LAYOUT_CONFIG_PATH, 'r', encoding='utf-8-sig') as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _save(d):
    p = R.LAYOUT_CONFIG_PATH
    tmp = p + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(d, f, ensure_ascii=False, indent=2)
        f.write('\n')
    os.replace(tmp, p)


def cmd_show():
    print('配置文件: %s' % R.LAYOUT_CONFIG_PATH)
    print('存在    : %s' % os.path.exists(R.LAYOUT_CONFIG_PATH))
    cfg = R.layout_config(reload=True)
    print()
    if not cfg:
        print('（没有任何站点规则，所有站点都走默认三层：站名/模特/套图）')
        return
    print('生效规则:')
    for k, v in cfg.items():
        print('  %-10s %s' % (k, v))
    print()
    print('预览（用假数据渲染）:')
    fake = {'site': '颜值即正义', 'model': '文子oil', 'title': '2026-12-06 8P 283',
            'folder': '2026-12-06 8P 283', 'date': '2026-12-06', 'ymd': '20261206',
            'year': '2026', 'month': '12', 'day': '06', 'photos': '8', 'photos_p': '8P',
            'id': '283', 'host': 'mzitu.click', 'site_key': 'mzitu'}
    for k, v in cfg.items():
        print('  %-10s -> %s' % (k, ' / '.join(R.render_layout(v, fake)) or '(空)'))


def cmd_init():
    if os.path.exists(R.LAYOUT_CONFIG_PATH):
        print('已存在，未改动: %s' % R.LAYOUT_CONFIG_PATH)
        return 0
    _save(DEFAULT_CFG)
    print('已生成: %s' % R.LAYOUT_CONFIG_PATH)
    return 0


def cmd_set(site, tpl):
    d = _load()
    d[str(site).strip().lower()] = tpl.strip()
    _save(d)
    print('已设置 %s = %s' % (site, tpl))
    got = R.render_layout(tpl, {'site': '站名', 'model': '模特', 'title': '套图',
                                'date': '2026-12-06', 'ymd': '20261206', 'year': '2026',
                                'month': '12', 'day': '06', 'photos': '8', 'photos_p': '8P',
                                'id': '283', 'host': 'host', 'site_key': site})
    print('渲染示例: %s' % (' / '.join(got) if got else '(空 —— 模板有问题)'))
    return 0


def cmd_del(site):
    d = _load()
    k = str(site).strip().lower()
    if k in d:
        del d[k]
        _save(d)
        print('已删除 %s（该站点回默认三层结构）' % k)
    else:
        print('没有这个站点规则: %s' % k)
    return 0


def cmd_demo(tpl):
    fake = {'site': '颜值即正义', 'model': '文子oil', 'title': '2026-12-06 8P 283',
            'date': '2026-12-06', 'ymd': '20261206', 'year': '2026', 'month': '12',
            'day': '06', 'photos': '8', 'photos_p': '8P', 'id': '283',
            'host': 'mzitu.click', 'site_key': 'mzitu'}
    got = R.render_layout(tpl, fake)
    print('模板: %s' % tpl)
    print('渲染: %s' % (' / '.join(got) if got else '(空 —— 模板有问题)'))
    return 0


def cmd_presets():
    print('内置方案（直接复制到 set 命令里）:')
    for name, tpl in PRESETS:
        print('  %-18s %s' % (name, tpl))
    return 0


def cmd_test(site, gid=''):
    """拉真实接口，走完整 save_subpath，打印实际落盘路径"""
    site = (site or '').strip().lower()
    if site != 'mzitu':
        print('目前只支持 test mzitu（其他站点要联网抓整页，请直接在程序里跑一套看效果）')
        return 2
    if not gid:
        import urllib.request
        url = R.mz_list_url('https://mzitu.click/', limit=1)
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 Chrome/131'})
            with urllib.request.urlopen(req, timeout=20) as r:
                items = R.mz_parse_list(r.read().decode('utf-8', 'replace'))['items']
            gid = items[0]['id'] if items else ''
        except Exception as e:
            print('取列表失败: %s' % e)
            return 2
    if not gid:
        print('没取到组号')
        return 2

    import urllib.request
    api = R.mz_group_api(gid)
    try:
        req = urllib.request.Request(api, headers={'User-Agent': 'Mozilla/5.0 Chrome/131'})
        with urllib.request.urlopen(req, timeout=25) as r:
            txt = r.read().decode('utf-8', 'replace')
    except Exception as e:
        print('取详情失败: %s' % e)
        return 2

    g = R.mz_parse_group(txt)
    parts = R.save_subpath(txt, api, '')
    tpl = R.layout_template(api)
    print('组号    : %s' % g['id'])
    print('模特    : %s' % g['nickname'])
    print('张数    : %d' % g['image_count'])
    print('发布    : %s' % g['published_at'])
    print('模板    : %s' % (tpl or '（未配置，走默认三层）'))
    print('落盘    : %s' % os.path.join('L:\\工作流\\小工具\\TU', *parts))
    print('完整    : %s' % os.path.join('L:\\工作流\\小工具\\TU', *parts, 'img_001.jpg'))
    return 0


def main(argv):
    if not argv or argv[0] in ('-h', '--help', 'help'):
        print(__doc__)
        return 0
    cmd = argv[0].lower()
    if cmd == 'init':
        return cmd_init()
    if cmd == 'show':
        cmd_show()
        return 0
    if cmd == 'set':
        if len(argv) < 3:
            print('用法: set <站点> "<模板>"')
            return 2
        return cmd_set(argv[1], argv[2])
    if cmd in ('del', 'delete', 'rm'):
        if len(argv) < 2:
            print('用法: del <站点>')
            return 2
        return cmd_del(argv[1])
    if cmd == 'demo':
        if len(argv) < 2:
            print('用法: demo "<模板>"')
            return 2
        return cmd_demo(argv[1])
    if cmd == 'presets':
        return cmd_presets()
    if cmd == 'test':
        if len(argv) < 2:
            print('用法: test mzitu [组号]')
            return 2
        return cmd_test(argv[1], argv[2] if len(argv) > 2 else '')
    print('未知命令: %s（用 --help 看用法）' % cmd)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
