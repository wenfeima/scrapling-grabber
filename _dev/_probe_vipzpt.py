# -*- coding: utf-8 -*-
"""vipzpt 结构探测：从工具配置里读登录 Cookie，抓 toplist 页并打印结构。

用法（Cookie 已在工具里点「Cookie」→ 应用之后）：
    "L:/ComfyUI/python_embeded/python.exe" _probe_vipzpt.py
可带参数覆盖网址：
    ... _probe_vipzpt.py "https://vipzpt.com/user/vip-toplist.php?type=3"
"""
import io
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
CFG = os.path.join(os.path.expanduser('~'), '.scrapling_grabber_config.json')


def load_cookie():
    try:
        with io.open(CFG, encoding='utf-8') as f:
            cfg = json.load(f)
        return (cfg.get('user_cookie') or '').strip()
    except Exception:
        return ''


def main():
    url = sys.argv[1] if len(sys.argv) > 1 else 'https://vipzpt.com/user/vip-toplist.php?type=3'
    ck = load_cookie()
    print('配置文件:', CFG)
    print('Cookie 长度:', len(ck))
    if not ck:
        print('!! 配置里没有 user_cookie：请先在工具里点「Cookie」→ 粘贴 → 应用，再跑本脚本')
        return 1

    from curl_cffi import requests as creq
    H = {
        'User-Agent': ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                       '(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36'),
        'Accept': ('text/html,application/xhtml+xml,application/xml;q=0.9,'
                   'image/avif,image/webp,*/*;q=0.8'),
        'Accept-Language': 'zh-CN,zh;q=0.9',
        'Cookie': ck,
        'Referer': 'https://vipzpt.com/',
    }
    r = creq.get(url, impersonate='chrome', headers=H, timeout=25,
                 allow_redirects=True, verify=False)
    html = r.text
    print('HTTP', r.status_code, '| 长度', len(html), '| 最终URL', r.url[:100])
    t = re.search(r'<title[^>]*>(.*?)</title>', html, re.S | re.I)
    print('标题:', (t.group(1).strip()[:80] if t else '?'))
    print('img 数:', len(re.findall(r'<img', html, re.I)),
          '| a 数:', len(re.findall(r'<a\s', html, re.I)),
          '| table 数:', len(re.findall(r'<table', html, re.I)),
          '| 密码框:', len(re.findall(r'type=["\']?password', html, re.I)))

    out = os.path.join(HERE, '_vipzpt_toplist.html')
    io.open(out, 'w', encoding='utf-8').write(html)
    print('已存盘:', out)

    # 猜条目链接：站内带 id/数字的链接
    links = re.findall(r'<a[^>]+href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', html, re.S | re.I)
    seen = []
    for href, txt in links:
        txt1 = re.sub(r'<[^>]+>', '', txt).strip()
        txt1 = re.sub(r'\s+', ' ', txt1)[:28]
        if not href or href.startswith('#') or href.lower().startswith('javascript'):
            continue
        if re.search(r'\.(css|js|ico)(\?|$)', href, re.I):
            continue
        key = href
        if key in [s[0] for s in seen]:
            continue
        seen.append((key, txt1))
    print('\n--- 前 40 个链接 ---')
    for href, txt in seen[:40]:
        print('  %-52s %s' % (href[:52], txt))

    # 图片直链样本
    imgs = re.findall(r'(?:src|data-src|data-original|background)\s*[=:]\s*["\']?(https?://[^"\')\s]+)', html, re.I)
    print('\n--- 图片地址样本（前 12） ---')
    for u in list(dict.fromkeys(imgs))[:12]:
        print('  ', u[:120])

    # 分页线索
    pgs = sorted(set(re.findall(r'[?&](?:page|p|pageindex|pageno)=(\d+)', html, re.I)), key=lambda x: int(x))
    print('\n分页参数样本:', pgs[:15])
    print('页码文本:', re.findall(r'[>\s](?:下一页|下页|上一页|尾页)[<\s]', html)[:6])
    return 0


if __name__ == '__main__':
    sys.exit(main())
