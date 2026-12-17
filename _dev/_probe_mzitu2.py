# -*- coding: utf-8 -*-
"""探测 mzitu.click 排序/分页请求参数"""
import json
import time

from playwright.sync_api import sync_playwright

URL = 'https://mzitu.click/'


def main():
    api, js = [], []
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True, channel='msedge',
                             args=['--ignore-certificate-errors'])
        ctx = b.new_context(
            user_agent='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                       '(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36',
            viewport={'width': 1440, 'height': 900}, ignore_https_errors=True)
        page = ctx.new_page()

        def on_req(r):
            u = r.url
            if '/_next/static/chunks/' in u and u.endswith('.js'):
                js.append(u)
            if '/api/' in u or '_rsc' in u:
                api.append('%s %s  post=%s' % (r.method, u[:200],
                                               (r.post_data or '')[:150]))

        page.on('request', on_req)
        page.goto(URL, wait_until='networkidle', timeout=60000)
        time.sleep(2)

        print('=== 初始 api ===')
        for x in api:
            print(' ', x)
        base = len(api)

        for label in ('近一年', '历史热门', '最新'):
            try:
                page.click('nav.ranking-switch button:has-text("%s")' % label, timeout=6000)
                time.sleep(3)
                print('=== 点 %s 后 ===' % label)
                for x in api[base:]:
                    print(' ', x)
                base = len(api)
                print('   卡片数:', page.eval_on_selector_all('article.group-card', 'e=>e.length'))
            except Exception as e:
                print('click %s fail: %s' % (label, e))

        # 滚动加载
        base = len(api)
        page.mouse.wheel(0, 6000)
        time.sleep(4)
        print('=== 滚动后 ===')
        for x in api[base:]:
            print(' ', x)
        print('   卡片数:', page.eval_on_selector_all('article.group-card', 'e=>e.length'))

        print('=== JS chunks ===')
        for u in sorted(set(js)):
            print(' ', u.split('/_next/static/chunks/')[-1])
        b.close()


if __name__ == '__main__':
    main()
