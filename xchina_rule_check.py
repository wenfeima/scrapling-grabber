# -*- coding: utf-8 -*-
"""xchina01 站点规则自检 —— 跑一遍就知道「规则和线上站点是否还对得上」

用法：
    python xchina_rule_check.py            # 全量自检（约 20 秒）
    python xchina_rule_check.py --quick    # 只验推导规则，不下载图片

输出每项 PASS/FAIL 与实测值；FAIL 说明站点又改了，改 site_rules.py 对应规则即可。
"""
import sys
import time

import site_rules as SR

BASE = 'https://xchina01.com'
UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36')
SAMPLE_ALBUM = '/photo/001a0cb420728'      # 66P，4 位编号
SAMPLE_VIDEO_ALBUM = '/photo/6aed71be3dcd5'  # 18P + 4V
SAMPLE_VIDEO = '/video/66720410a4118'

results = []


def ok(name, cond, detail=''):
    results.append((bool(cond), name, detail))
    print(('  PASS  ' if cond else '  FAIL  ') + name + (('  |  ' + detail) if detail else ''))
    return cond


def _session_for(port):
    """给某个出口端口造一个带 Chrome 指纹的会话"""
    from curl_cffi import requests as cr
    s = cr.Session(impersonate='chrome')
    s.trust_env = False
    s.proxies = {'http': 'socks5h://127.0.0.1:%d' % port,
                 'https': 'socks5h://127.0.0.1:%d' % port}
    return s


def _pool_get(url, headers, timeout=30, tries=5):
    """池里换出口重试：单个节点超时/被封不代表站点挂了

    池里节点是共享机场，随时会有死节点。一次失败就判定 FAIL 会误报，
    所以这里和被主程序 _pool_get 一致：失败即 report + 换下一个出口。
    """
    try:
        import proxy_pool
    except ImportError:
        return None
    pool = proxy_pool.peek_pool()
    if pool is None or not pool.alive:
        return None
    tried = set()
    for _ in range(tries):
        port = pool.pick()
        if not port or port in tried:
            break
        tried.add(port)
        try:
            s = _session_for(port)
            r = s.get(url, headers=headers, timeout=min(timeout, 20), verify=False)
        except Exception as e:
            pool.report(port, False, type(e).__name__)
            continue
        ctype = (r.headers.get('content-type') or '').lower()
        bad = r.status_code in (403, 407, 429)
        if not bad and 'html' in ctype:
            bad = proxy_pool.looks_denied((r.text or '')[:6000])
        pool.report(port, not bad, '' if not bad else 'HTTP %s' % r.status_code)
        if bad:
            continue
        return r
    return None


def fetch(url, referer=None):
    """优先走出口池（自动换节点），池不可用再直连；均带 Chrome TLS 指纹"""
    headers = {'User-Agent': UA, 'Accept-Language': 'zh-CN,zh;q=0.9'}
    if referer:
        headers['Referer'] = referer
    r = _pool_get(url, headers)
    if r is not None:
        return None, r
    try:
        from curl_cffi import requests as cr
        s = cr.Session(impersonate='chrome')
        s.trust_env = False
        return s, s.get(url, headers=headers, timeout=45)
    except ImportError:
        import requests
        s = requests.Session()
        s.trust_env = False
        return s, s.get(url, headers=headers, timeout=45, verify=False)


def magic_ok(data):
    if not data:
        return False
    return data[:2] == b'\xff\xd8' or data[:4] == b'RIFF' or data[:8] == b'\x89PNG\r\n\x1a\n' \
        or data[4:8] == b'ftyp'


def _ensure_pool_if_banned():
    """站点按 IP 封禁时先建出口池，否则后面每一项都会是 denied"""
    try:
        _, r = fetch(BASE + '/photos/new')
        body = (r.text or '')[:6000].lower()
        if r.status_code != 403 and 'denied' not in body:
            return False
        print('  检测到站点按 IP 封禁，正在用 v2rayN 节点建立出口池…')
        import proxy_pool
        proxy_pool.bootstrap_async()
        for _ in range(20):
            time.sleep(2)
            p = proxy_pool.peek_pool()
            if p and p.alive and p.status()['alive']:
                print('  IP 池就绪：%d 个出口 %s' % (p.status()['alive'], p.status()['ips']))
                return True
        print('  !! IP 池未建立起，后续请求可能继续被拒')
    except Exception as e:
        print('  (池检测跳过: %s)' % e)
    return False


def main():
    quick = '--quick' in sys.argv
    print('=' * 72)
    print('xchina01 规则自检  %s' % time.strftime('%Y-%m-%d %H:%M:%S'))
    print('=' * 72)

    _ensure_pool_if_banned()

    # 1. 站点识别
    ok('站点识别 site_of()', SR.site_of(BASE + '/photos/new') == 'xchina',
       SR.site_of(BASE) or 'None')

    # 2. 列表页可抓（Cloudflare 能过）
    sess, r = fetch(BASE + '/photos/new')
    html = r.text
    ok('列表页 HTTP 200（非 CF 挑战）', r.status_code == 200 and 'Just a moment' not in html,
       'HTTP %s / %d bytes' % (r.status_code, len(html)))

    import re
    cards = list(dict.fromkeys(re.findall(r'href="(/photo/[0-9a-f]{8,})"', html)))
    ok('列表页帖子条目识别', len(cards) >= 20, '%d 条，例 %s' % (len(cards), cards[:1]))

    # 3. 路径式翻页
    nxt = SR.next_page_url(html, BASE + '/photos/new')
    ok('翻页规则 next_page_url()', bool(nxt) and nxt.endswith('/photos/new/2'), str(nxt))
    time.sleep(1.2)
    sess2, r2 = fetch(nxt or (BASE + '/photos/new/2'))
    cards2 = list(dict.fromkeys(re.findall(r'href="(/photo/[0-9a-f]{8,})"', r2.text)))
    ok('第 2 页内容与第 1 页不同', bool(set(cards) - set(cards2)),
       '新增 %d 条' % len(set(cards2) - set(cards)))

    # 4. 相册解析
    time.sleep(1.2)
    sess3, r3 = fetch(BASE + SAMPLE_ALBUM)
    info = SR.album_info(r3.text, BASE + SAMPLE_ALBUM)
    ok('相册张数解析（66P）', info['photos'] == 66,
       'photos=%s videos=%s width=%s 依据=%s' % (info['photos'], info['videos'], info['width'], info['evidence']))
    ok('相册 ID 解析', info['album'] == '001a0cb420728', info['album'])
    ok('编号位宽继承（4 位）', info['width'] == 4, '%s 位' % info['width'])

    # 5. 原图推导
    urls = SR.expand_images(r3.text, BASE + SAMPLE_ALBUM, want_video=True)
    ok('原图推导张数 = 66', len(urls) == 66, '%d 条，首 %s' % (len(urls), urls[0] if urls else '-'))

    # 6. 内嵌视频
    time.sleep(1.2)
    sess4, r4 = fetch(BASE + SAMPLE_VIDEO_ALBUM)
    info4 = SR.album_info(r4.text, BASE + SAMPLE_VIDEO_ALBUM)
    vids = SR.inline_videos(r4.text)
    ok('内嵌视频解析（18P + 4V）', info4['photos'] == 18 and len(vids) == 4,
       'photos=%s videos=%s' % (info4['photos'], len(vids)))
    urls4 = SR.expand_images(r4.text, BASE + SAMPLE_VIDEO_ALBUM, want_video=True)
    ok('相册展开含视频直链', sum(1 for u in urls4 if u.endswith('.mp4')) == 4,
       '%d 个 mp4' % sum(1 for u in urls4 if u.endswith('.mp4')))

    if not quick:
        # 7. 原图真的能下（校验魔数，防「200 + HTML」）
        sid, ri = fetch(urls[0])
        ok('首图可下载且是 JPEG', ri.status_code == 200 and magic_ok(ri.content),
           'HTTP %s / %.0f KB / %s' % (ri.status_code, len(ri.content) / 1024,
                                       (ri.headers.get('content-type') or '?').split('/')[-1]))
        time.sleep(0.5)
        # 8. 越界编号必须被识别成「非图片」
        sid, ro = fetch(urls[0].replace('/0001.jpg', '/0067.jpg'))
        ok('越界编号返回 HTML（必须靠魔数拦截）', not magic_ok(ro.content),
           'HTTP %s / %.2f KB / %s' % (ro.status_code, len(ro.content) / 1024,
                                       (ro.headers.get('content-type') or '?').split('/')[-1]))
        time.sleep(0.5)
        # 9. 视频直链可下（只取头部 64KB，不整段下）
        try:
            from curl_cffi import requests as cr
            s9 = cr.Session(impersonate='chrome'); s9.trust_env = False
            rv = s9.get(vids[0], headers={'Range': 'bytes=0-65535'}, timeout=45)
            body = rv.content
        except ImportError:
            import requests
            rv = requests.get(vids[0], headers={'Range': 'bytes=0-65535'}, timeout=45, verify=False)
            body = rv.content
        ok('内嵌 mp4 可下（Range 64KB）', rv.status_code in (200, 206) and magic_ok(body),
           'HTTP %s / %.0f KB' % (rv.status_code, len(body) / 1024))

        # 10. 站内视频页 → m3u8
        time.sleep(0.8)
        sid, r5 = fetch(BASE + SAMPLE_VIDEO)
        m = re.search(r'id="video-player"[^>]*data-src="([^"]+)"', r5.text)
        url_m3u8 = (BASE + m.group(1)) if m and m.group(1).startswith('/') else (m.group(1) if m else '')
        ok('视频页 m3u8 解析', bool(url_m3u8), url_m3u8 or '未找到 #video-player[data-src]')
        if url_m3u8:
            time.sleep(0.6)
            sid, r6 = fetch(url_m3u8, referer=BASE + SAMPLE_VIDEO)
            ok('m3u8 播放列表可读', r6.status_code == 200 and '#EXTM3U' in r6.text,
               'HTTP %s / %d bytes' % (r6.status_code, len(r6.content)))

    total = len(results)
    passed = sum(1 for a, _b, _c in results if a)
    print('-' * 72)
    print('结果: %d/%d PASS' % (passed, total))
    if passed != total:
        print('失败项:')
        for a, n, d in results:
            if not a:
                print('  - %s  (%s)' % (n, d))
        return 1
    print('规则与线上站点一致。')
    return 0


if __name__ == '__main__':
    sys.exit(main())
