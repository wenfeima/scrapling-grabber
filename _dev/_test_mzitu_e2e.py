# -*- coding: utf-8 -*-
"""mzitu 端到端验证：列表 → 详情 → 落盘，全程走真实接口

用法：
    _build_env315b/Scripts/python.exe _test_mzitu_e2e.py
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import site_rules as R
import scrapling_grabber_gui as G

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '_probe', 'mzitu_out')


def main():
    print('[1] 列表接口')
    api = R.mz_list_url('https://mzitu.click/', limit=3)
    print('   ', api)
    txt = G.http_get(api, timeout=25).text
    L = R.mz_parse_list(txt)
    print('    items=%d has_more=%s cursor=%s' % (len(L['items']), L['has_more'],
                                                  (L['next_cursor'] or '')[:24]))
    if not L['items']:
        print('!! 列表为空'); return 1
    for it in L['items'][:3]:
        print('    %-5s %-12s %2dP %s' % (it['id'], it['nickname'], it['image_count'],
                                          it['published_at'][:10]))

    print('\n[2] 详情接口 + 目录命名')
    gid = L['items'][0]['id']
    dapi = R.mz_group_api(gid)
    print('   ', dapi)
    dtxt = G.http_get(dapi, timeout=25).text
    g = R.mz_parse_group(dtxt)
    print('    id=%s nick=%s count=%s imgs=%d' % (g['id'], g['nickname'],
                                                  g['image_count'], len(g['images'])))
    sub = R.save_subpath(dtxt, dapi, '')
    print('    目录三层:', sub)
    ai = R.album_info(dtxt, dapi)
    print('    album_info: photos=%s album=%s evidence=%s'
          % (ai['photos'], ai['album'], ai['evidence']))

    print('\n[3] 真下 2 张图')
    tdir = os.path.join(OUT, *sub)
    os.makedirs(tdir, exist_ok=True)
    got = 0
    for i, u in enumerate(g['images'][:2], 1):
        r = G.http_get(u, timeout=30, referer='https://mzitu.click/')
        body = r.content
        if r.status_code == 200 and len(body) > 5000 and body[:2] == b'\xff\xd8':
            p = os.path.join(tdir, 'img_%03d.jpg' % i)
            with open(p, 'wb') as f:
                f.write(body)
            got += 1
            print('    ok %5.1fKB  %s' % (len(body) / 1024.0, os.path.basename(p)))
        else:
            print('    BAD code=%s len=%d head=%r' % (r.status_code, len(body), body[:8]))
        time.sleep(0.3)

    print('\n[4] 结果')
    files = [n for n in os.listdir(tdir) if n.lower().endswith('.jpg')] if os.path.isdir(tdir) else []
    print('    目录: %s' % tdir)
    print('    文件: %d 个 %s' % (len(files), files))
    ok = got == 2 and len(files) == 2 and len(sub) == 3 and sub[0] == '颜值即正义'
    print('    PASS' if ok else '    FAIL')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
