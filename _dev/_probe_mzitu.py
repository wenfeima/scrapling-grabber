# -*- coding: utf-8 -*-
"""探测 mzitu.click 真实结构：列表 + 点击弹窗后的图片接口"""
import json
import sys
import time

from playwright.sync_api import sync_playwright

URL = 'https://mzitu.click/'
OUT = '_probe/mz_dump.json'


def main():
    reqs = []
    with sync_playwright() as p:
        b = p.chromium.launch(
            headless=True,
            channel='msedge',
            args=['--ignore-certificate-errors'],
        )
        ctx = b.new_context(
            user_agent='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                       '(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36',
            viewport={'width': 1440, 'height': 900},
            ignore_https_errors=True,
        )
        page = ctx.new_page()

        def on_req(r):
            u = r.url
            if any(x in u for x in ('.js', '.css', '.woff', '.svg')):
                return
            reqs.append({'method': r.method, 'url': u,
                         'type': r.resource_type,
                         'post': (r.post_data or '')[:400]})

        page.on('request', on_req)
        page.goto(URL, wait_until='networkidle', timeout=60000)
        time.sleep(3)

        # 列表卡片
        cards = page.eval_on_selector_all(
            'article.group-card',
            'els => els.slice(0,5).map(e => ({gid: e.dataset.groupId, '
            'txt: e.innerText.replace(/\\s+/g," ").slice(0,80), '
            'html: e.outerHTML.slice(0,600)}))')
        print('=== 卡片数 ===', page.eval_on_selector_all('article.group-card', 'e=>e.length'))
        for c in cards:
            print(c['gid'], '|', c['txt'])

        # 点击第一个卡片
        mark = len(reqs)
        try:
            page.click('article.group-card button.cover-button', timeout=8000)
            time.sleep(4)
        except Exception as e:
            print('click fail', e)

        dialog = page.query_selector('[role="dialog"]')
        print('=== dialog 存在 ===', bool(dialog))
        imgs = []
        if dialog:
            imgs = page.eval_on_selector_all(
                '[role="dialog"] img', 'els => els.map(e => ({src: e.currentSrc || e.src, '
                'w: e.naturalWidth, h: e.naturalHeight, alt: (e.alt||"").slice(0,40)}))')
            print('=== dialog img 数 ===', len(imgs))
            for i in imgs[:6]:
                print('  ', i)
            dh = page.eval_on_selector('[role="dialog"]', 'e=>e.outerHTML.slice(0,3000)')
            open('_probe/mz_dialog.html', 'w', encoding='utf-8').write(dh)

        # 点击后的新请求
        print('=== 点击后请求 ===')
        for r in reqs[mark:]:
            print(' ', r['method'], r['type'], r['url'][:160])
            if r['post']:
                print('    post:', r['post'][:200])

        json.dump({'reqs': reqs, 'imgs': imgs, 'cards': cards},
                  open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        b.close()
    print('dumped ->', OUT)


if __name__ == '__main__':
    sys.exit(main())
