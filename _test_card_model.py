# -*- coding: utf-8 -*-
"""v4.2.9 列表页卡片模特名 —— 离线验收（不联网、不改真实数据目录）

验证链：列表页 HTML → register_xc_card_models() → 持久化 → card_model()
        → save_subpath() 第二层用结构化模特名，不再落 `X\\X_6位hex`。
"""
import os
import sys
import json
import tempfile
import shutil

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import site_rules as S

_TMP = tempfile.mkdtemp(prefix='xc_card_test_')
os.environ['LOCALAPPDATA'] = _TMP          # 隔离，绝不碰真实 %LOCALAPPDATA%
S._XC_CARD_CACHE = None
FAIL = []


def ck(cond, msg):
    print(('  OK   ' if cond else '  FAIL ') + msg)
    if not cond:
        FAIL.append(msg)


def card(pid, title, model='', date='2026-01-30'):
    second = ''
    if model is not None:
        second = ('<span class="mt-1 flex items-center gap-2 text-subtle">'
                  '<span class="min-w-0 flex-1 truncate">%s</span>'
                  '<span class="shrink-0 tabular-nums">%s</span></span>'
                  % (model, date))
    return ('<a href="/photo/%s" class="group block">'
            '<div style="background-image:url(xx)"></div>'
            '<span class="mt-2 block text-sm truncate">%s</span>%s</a>'
            % (pid, title, second))


# 与用户 2026-12-04 截图同构的列表页：4 张有模特名 + 1 张老帖 + 1 张只有日期
LIST_HTML = '<html><body>' + ''.join([
    card('6a935caaaaaa', '国模韩珊人体私拍套图', '韩珊'),
    card('6a95f4bbbbbb', 'jk人前露出1', '小薯条'),
    card('6ab304cccccc', '皮草露出', '尤妮丝 松果儿'),
    card('6ab22fdddddd', '超美素人小姐姐苏苏', '苏苏'),
    card('5a1111eeeeee', '2012年老帖无第二行', None),
    card('5a2222ffffff', '露出合集', '2026-01-30'),
]) + '</body></html>'

print('== 1. 列表页卡片解析 ==')
n = S.register_xc_card_models(LIST_HTML)
ck(n == 4, '登记 4 条（有模特名的卡片），实际 %d' % n)
ck(S.card_model('https://xchina.co/photo/6a935caaaaaa') == '韩珊', '韩珊 命中')
ck(S.card_model('https://xchina.co/photo/6a95f4bbbbbb') == '小薯条', '小薯条 命中（标题是 jk人前露出1）')
ck(S.card_model('https://xchina.co/photo/6ab304cccccc') == '尤妮丝 松果儿', '多人名整串保留')
ck(S.card_model('https://xchina.co/photo/6a935caaaaaa/4') == '韩珊', '相册第 N 页 URL 同样命中')
ck(S.card_model('https://xchina.co/photo/5a1111eeeeee') == '', '老帖无第二行 → 不误抓标题')
ck(S.card_model('https://xchina.co/photo/5a2222ffffff') == '', '第二行只有日期 → 不当模特名')
ck(S.register_xc_card_models('<html><a href="/tag/x">x</a></html>') == 0,
   '非相册列表页 → 0 条')
ck(S.register_xc_card_models(LIST_HTML) == 0, '重复注册 → 幂等，0 条新增')

print('== 2. 持久化 / 模拟重启 ==')
p = os.path.join(_TMP, 'WebGrabber', 'xc_card_models.json')
ck(os.path.isfile(p), 'xc_card_models.json 已落盘')
with open(p, 'r', encoding='utf-8') as f:
    obj = json.load(f)
ck(obj.get('6a935caaaaaa') == '韩珊', 'json 内容正确（共 %d 条）' % len(obj))
S._XC_CARD_CACHE = None                    # 模拟 exe 重启后冷加载
ck(S.card_model('https://xchina.co/photo/6ab22fdddddd') == '苏苏', '冷启动后仍能查到')

print('== 3. save_subpath 三层目录 ==')


def detail(title, pid):
    h = ('<html><head><title>%s</title></head><body><h1>%s</h1></body></html>'
         % (title, title))
    return h, 'https://xchina.co/photo/%s' % pid


h, u = detail('国模韩珊人体私拍套图 - 国模套图 - 小黄书 xChina', '6a935caaaaaa')
parts = S.save_subpath(h, u, '')
ck(len(parts) == 3, '韩珊：3 层，实际 %r' % (parts,))
ck(parts[1] == '韩珊', '韩珊：第二层用卡片模特名，实际 %r' % parts[1])
ck(parts[2] and parts[2] != parts[1], '韩珊：第三层是独立书名，实际 %r' % parts[2])
ck('_6a935c' not in parts[2], '韩珊：不再触发 `_6a935c` 防撞后缀')

h2, u2 = detail('jk人前露出1 - 国模套图 - 小黄书 xChina', '6a95f4bbbbbb')
p2 = S.save_subpath(h2, u2, '')
ck(len(p2) == 3 and p2[1] == '小薯条', 'jk人前露出1：第二层不再拿作品名当人名，实际 %r' % (p2,))
ck(p2[2] != p2[1] and '_6a95f4' not in p2[2], 'jk人前露出1：无 X\\X、无 id 后缀，实际 %r' % p2[2])

h3, u3 = detail('黎芷的艺术人生 - 国模套图 - 小黄书 xChina', '5a1111eeeeee')
p3 = S.save_subpath(h3, u3, '')
ck(len(p3) == 3 and all(str(x).strip() for x in p3),
   '无卡片映射的老帖：安全回落原有规则，实际 %r' % (p3,))

h4, u4 = detail('皮草露出 - 国模套图 - 小黄书 xChina', '6ab304cccccc')
p4 = S.save_subpath(h4, u4, '')
ck(p4[1] == '尤妮丝 松果儿', '多人名整体作为模特层，实际 %r' % p4[1])

shutil.rmtree(_TMP, ignore_errors=True)
print('\n结果：%s' % ('全部通过' if not FAIL else '失败 %d 项 -> %s' % (len(FAIL), FAIL)))
sys.exit(1 if FAIL else 0)
