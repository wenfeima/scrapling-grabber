# -*- coding: utf-8 -*-
"""量化限速器给抓取速度设的地板（不联网），验证 v4.2.14 图片分类修复的效果

跑法：_build_env315b/Scripts/python.exe -u _bench_rate.py
（ComfyUI 那个 python 没装 scrapling，导入会失败）
"""
import importlib.util
import sys
import threading
import time

spec = importlib.util.spec_from_file_location('g', 'scrapling_grabber_gui.py')
G = importlib.util.module_from_spec(spec)
sys.modules['g'] = G
spec.loader.exec_module(G)


def bench(label, n, threads, url_tpl, page_gap):
    G.set_rate_gap(page_gap)          # 由 page_gap 推出图片间隔（page/6）
    G._RATE_NEXT.clear()
    t0 = time.time()

    def worker(k):
        for i in range(k, n, threads):
            G._rate_wait(url_tpl % i)

    ts = [threading.Thread(target=worker, args=(t,)) for t in range(threads)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    dt = time.time() - t0
    print('%-44s %2d 张 / %d 线程 → %6.2f 秒 (%.1f 张/秒)'
          % (label, n, threads, dt, n / dt))
    return dt


print('=== 分类正确性（v4.2.14 新判据）===')
cases = [
    ('https://img.xchina01.com/6a4f/001.jpg', True, 'CDN 前缀'),
    ('https://i0.wp.com/pic.4khd.com/2024/01/a.webp', True, '4KHD 的 i0.wp.com'),
    ('https://vipzpt.com/upload/2024/a.jpg', True, '主域 /upload 图'),
    ('https://xchina01.com/photo/6a4f612260092', False, '正文页'),
    ('https://e-hentai.org/s/0ab38f0191/4291935-2', False, '图集子页（HTML）'),
    ('https://e-hentai.org/g/4291935/6013990204/?p=3', False, '列表页带查询串'),
]
bad = 0
for u, want, why in cases:
    got = G._is_img_url(u)
    flag = 'OK  ' if got == want else 'FAIL'
    bad += (got != want)
    print('%s %-55s 图片=%-5s (%s)' % (flag, u[:55], got, why))
G.set_rate_gap(1.2)
print('间隔: 图片 %.3fs / 页面 %.3fs' % (G._RATE_GAP['cdn'], G._RATE_GAP['page']))

print()
print('=== 同一台主机上的 30 张图：修复前 vs 修复后 ===')
# 修复前：图被当页面，按 1.2s/张排队 → 用 page_gap=7.2 让图片间隔等于 1.2
before = bench('修复前（图被当页面，1.2s/张）', 30, 4, 'https://vipzpt.com/upload/%d.jpg', 7.2)
after = bench('修复后（图片 0.2s/张）', 30, 4, 'https://vipzpt.com/upload/%d.jpg', 1.2)
print('  → 同一批 30 张：%.1f 秒 → %.1f 秒（快 %.1f 倍）' % (before, after, before / after))

print()
print('=== 线程数 vs 间隔（图片 0.2s 基准）===')
bench('默认 1.2s / 4 线程', 30, 4, 'https://img.xchina01.com/%d.jpg', 1.2)
bench('默认 1.2s / 8 线程', 30, 8, 'https://img.xchina01.com/%d.jpg', 1.2)
bench('间隔 0.6s / 4 线程（图片 0.1s）', 30, 4, 'https://img.xchina01.com/%d.jpg', 0.6)

print()
print('=== 全站：12 列表页 + 259 详情页（这些是 HTML，走 1.2s 门）===')
for gap in (1.2, 0.6):
    print('  间隔 %.1fs → 光翻页/开详情就要 %.1f 分钟' % (gap, (12 + 259) * gap / 60))
print()
print('参考：浏览器渲染一页约 6 条连接并发、无人工间隔，30 张图通常 1~3 秒。')
sys.exit(1 if bad else 0)
