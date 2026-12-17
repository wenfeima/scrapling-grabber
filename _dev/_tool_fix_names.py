# -*- coding: utf-8 -*-
"""按「模特名 + 卡片上的 N P + M V」反查真实书名，给错名目录改名（默认只预览）

为什么能不改重下：
    xchina 搜索结果卡片上直接写着 `1131P + 63V`（图片数/视频数），
    而本地目录里文件数是确定的。用「模特名搜出来的候选」× 「文件数相等」
    就能唯一定位到是哪一本，从而拿到真正书名，原地改名即可。
    只有混装覆盖过的目录（文件数对不上任何单本）才需要重下。

用法：
    python _tool_fix_names.py                  # 预览全部
    python _tool_fix_names.py --limit 20       # 只抽样前 20 个，看命中率
    python _tool_fix_names.py --apply          # 真改名
    python _tool_fix_names.py --apply --only ok   # 只改高置信的
"""
import os
import re
import sys
import io
import json
import time
import html
from urllib.parse import quote

if hasattr(sys.stdout, 'buffer'):
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
os.environ.setdefault('CURL_CA_BUNDLE', r'C:\wbtmp\cacert.pem')

ROOT = r'L:\工作流\小工具\TU\小黄书xChina'
PX = 'http://127.0.0.1:10819'
BAD_NAMES = {'正片', '全部', '全部套图', 'untitled'}

# 分类词：从标题里剥掉，不当书名
CATS = {
    '私购流出', '秀人网', '国模套图', '日模套图', '韩模套图', '模范学院', '尤蜜荟',
    '花漾', '爱蜜社', '星颜社', 'ArtGravia', 'Graphis', 'JVID', 'X-City', 'FRIDAY',
    '街拍', '书籍扫描', 'Fantasy Factory', 'Super Pose Book', 'FLASHデジタル写真集',
    '周刊ポストデジタル写真集', '周刊大衆', '週刊大衆', 'Glamorous Nude', 'Sweet Smile',
    'Pure Media', 'PANS', 'Cosplay', 'Video', '视频', '写真', '套图',
}

_RE_P = re.compile(r'(\d+)\s*P\b', re.I)
_RE_V = re.compile(r'\+\s*(\d+)\s*V\b|(\d+)\s*V\b', re.I)
_RE_BOOK = re.compile(r'《([^》]{1,120})》')
_RE_CARD = re.compile(
    r'<a href="/photo/([0-9a-f]{6,})"[^>]*>(.*?)</a>\s*(?=<a href="/photo/|</div>)', re.S)


def files_of(p):
    n = 0
    for _r, _d, fs in os.walk(p):
        n += len(fs)
    return n


def scan_bad(limit=0):
    """扫出名字可疑的目录：BAD_NAMES 本身，或与父目录同名（同名套层）"""
    out = []
    for cur, dirs, _f in os.walk(ROOT):
        keep = []
        for d in dirs:
            dp = os.path.join(cur, d)
            parent = os.path.basename(cur)
            if d in BAD_NAMES or (parent and d == parent):
                rel = os.path.relpath(dp, ROOT)
                parts = rel.split(os.sep)
                model = parts[0] if len(parts) > 1 else ''
                cat = parts[1] if len(parts) > 2 else (parts[1] if len(parts) == 2 else '')
                # v4.2.7c 防呆：标准是 模特/分类/书名 三层。
                # 四层以上（如 模特/书名/分类/全部）是旧版「书名与分类倒置」残留，
                # parts[1] 其实是书名、parts[2] 才是分类。绝不能按文件数联网匹配
                # —— 实测三个不同套图都 200 文件，一起撞到同一个 photo id，全被
                # 改成「&户田真琴」。这类只能本地交换或留给重下，不参与自动改名。
                depth = len(parts)
                out.append({'path': dp, 'rel': rel, 'model': model, 'cat': cat,
                            'files': files_of(dp), 'depth': depth})
            else:
                keep.append(d)
        dirs[:] = keep
        if limit and len(out) >= limit:
            break
    return out[:limit] if limit else out


def make_session():
    from curl_cffi import requests as creq
    s = creq.Session(impersonate='chrome')
    s.proxies = {'http': PX, 'https': PX}
    return s


def parse_cards(h):
    """搜索页 -> [(pid, 标题, 分类标签, np, nv)]"""
    out = []
    for m in re.finditer(r'<a href="/photo/([0-9a-f]{6,})"', h):
        pid = m.group(1)
        seg = h[m.start():m.start() + 4000]
        end = seg.find('</a>')
        block = seg[:end if end > 0 else 4000]
        title = ''
        mt = re.search(r'class="mt-2[^"]*"[^>]*>(.*?)</span>', block, re.S)
        if mt:
            title = re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', '', mt.group(1))).strip()
        if not title:
            ma = re.search(r'alt="([^"]+)"', block)
            if ma:
                title = re.sub(r'\s+', ' ', html.unescape(ma.group(1))).strip()
        mcp = re.search(r'cover-pill min-w-0[^>]*>([^<]{1,30})<', block)
        cat = mcp.group(1).strip() if mcp else ''
        mnp = _RE_P.search(block)
        np_ = int(mnp.group(1)) if mnp else 0
        nv = 0
        mvv = re.search(r'\+\s*(\d+)\s*V', block, re.I)
        if mvv:
            nv = int(mvv.group(1))
        if pid and (title or np_):
            out.append((pid, title, cat, np_, nv))
    # 去重保序
    seen, uniq = set(), []
    for x in out:
        if x[0] in seen:
            continue
        seen.add(x[0])
        uniq.append(x)
    return uniq


def search_all(sess, kw, maxpage=4):
    """关键词搜索 + 翻页"""
    out, seen = [], set()
    for page in range(1, maxpage + 1):
        u = 'https://xchina01.com/search?q=' + quote(kw)
        if page > 1:
            u += '&page=%d' % page
        try:
            r = sess.get(u, headers={'Referer': 'https://xchina01.com/'}, timeout=30, verify=False)
        except Exception as e:
            print('     搜索异常 %r: %s' % (kw, type(e).__name__))
            break
        if r.status_code != 200:
            break
        cards = parse_cards(r.text)
        if not cards:
            break
        new = 0
        for c in cards:
            if c[0] in seen:
                continue
            seen.add(c[0])
            out.append(c)
            new += 1
        if new == 0:
            break
        time.sleep(0.5)
    return out


def clean_book(title, model='', cat=''):
    """卡片标题 -> 书名"""
    t = html.unescape(title or '')
    m = _RE_BOOK.search(t)
    if m:
        return m.group(1).strip()
    t = _RE_P.sub(' ', t)
    t = re.sub(r'\+\s*\d+\s*V', ' ', t, flags=re.I)
    toks = [x for x in re.split(r'\s+', t) if x]
    out = []
    for x in toks:
        if model and x == model:
            continue
        if model and len(model) > 1 and x.startswith(model):
            x = x[len(model):].strip(' -–—_·:：')
            if not x:
                continue
        if x in CATS or x in ('FANZA', '日本工作室', '雑誌', '雜誌', '小黄书', 'xChina'):
            continue
        if re.fullmatch(r'[\d\s.+-]+', x):
            continue
        out.append(x)
    book = ' '.join(out).strip(' -–—_·:：')
    if not book or book in (model, cat):
        return ''
    return book


def safe_name(s):
    s = re.sub(r'[\\/:*?"<>|]', '_', s or '')
    return s.strip(' .')[:80]


def main():
    apply_ = '--apply' in sys.argv
    only_ok = '--only' in sys.argv
    limit = 0
    if '--limit' in sys.argv:
        i = sys.argv.index('--limit')
        if i + 1 < len(sys.argv):
            limit = int(sys.argv[i + 1])

    bad = scan_bad(limit)
    print('可疑目录 %d 个（模特长/分类层可能是「正片/全部/同名」）\n' % len(bad))
    sess = make_session()
    cache = {}
    plan = []

    for i, item in enumerate(bad, 1):
        rel = item['rel']
        model = item['model']
        nf = item['files']
        cat = item['cat']
        print('[%d/%d] %s  (%d 文件)' % (i, len(bad), rel, nf))
        if nf == 0:
            plan.append(dict(item, new=None, how='empty', conf='-'))
            print('   -> 空目录，跳过')
            continue
        # v4.2.7c：深度 > 3 的一律不联网匹配（详见 scan_bad 注释）。
        # 这类是「模特/书名/分类/全部」的倒置残留，按文件数猜书名会张冠李戴。
        if item.get('depth', 3) > 3:
            plan.append(dict(item, new=None, how='inverted', conf='-'))
            print('   -> 五层倒置残留，跳过（需重下或人工交换，不自动改名）')
            continue
        # v4.2.7c：同一 photo id 被多个目录匹配 = 猜错了，全部作废。
        # 实测三个不同套图都 200 文件，一起撞到 6518b0398d9c6，全写成「&户田真琴」。
        if model not in cache:
            cache[model] = search_all(sess, model)
        cands = cache[model]
        exact = [c for c in cands if (c[3] + c[4]) == nf]
        near = [c for c in cands if abs((c[3] + c[4]) - nf) == 1]
        pick, conf = None, ''
        if exact:
            exact.sort(key=lambda c: (('&' in c[1] or '＆' in c[1]), -(model in c[1])))
            pick, conf = exact[0], 'ok'
        elif near:
            pick, conf = near[0], 'near'
        if not pick:
            print('   !! 未匹配（候选 %d 条，文件数 %d 对不上任何 P+V）' % (len(cands), nf))
            plan.append(dict(item, new=None, how='unmatched', conf='-'))
            continue
        pid, title, ccat, np_, nv = pick
        book = clean_book(title, model, cat or ccat)
        if not book:
            print('   !! 书名解析为空: %r' % title[:60])
            plan.append(dict(item, new=None, how='nobook', conf=conf))
            continue
        use_cat = cat if cat and cat not in BAD_NAMES else (ccat or cat)
        if not use_cat or use_cat in BAD_NAMES:
            use_cat = ccat or '未分类'
        newpath = os.path.join(ROOT, model, safe_name(use_cat), safe_name(book))
        print('   %s %s (%dP+%dV) -> %s' % ('[ok]' if conf == 'ok' else '[near]',
                                            pid, np_, nv,
                                            os.path.relpath(newpath, ROOT)))
        plan.append(dict(item, new=newpath, how='auto', conf=conf, pid=pid,
                         title=title, np=np_, nv=nv))

    # v4.2.7c：同一个 photo id 撞到多个目录 → 这些匹配全是猜的，作废。
    # 一本套图只可能对应一个目录；撞车说明「文件数相等」这个判据不够唯一。
    from collections import Counter
    pidcnt = Counter(p['pid'] for p in plan if p.get('pid'))
    for p in plan:
        if p.get('pid') and pidcnt[p['pid']] > 1:
            print('   撤销误配: %-40s (pid %s 被 %d 处共用)'
                  % (p['rel'][:40], p['pid'], pidcnt[p['pid']]))
            p['new'] = None
            p['how'] = 'dup_pid'
            p['conf'] = '-'

    ok = [p for p in plan if p.get('new')]
    print('\n=== 汇总 ===')
    print('可改名 %d / 共 %d（其中高置信 %d，差1张 %d）'
          % (len(ok), len(plan), len([p for p in ok if p['conf'] == 'ok']),
             len([p for p in ok if p['conf'] == 'near'])))
    for p in plan:
        if not p.get('new'):
            print('   待定: %-46s (%s)' % (p['rel'][:46], p['how']))

    planfile = r'C:\wbtmp\fix_names_plan.json'
    with open(planfile, 'w', encoding='utf-8') as f:
        json.dump(plan, f, ensure_ascii=False, indent=1)
    print('\n计划已存 %s' % planfile)

    if not apply_:
        print('\n[预览模式] 加 --apply 才会真正改名')
        return

    todo = [p for p in ok if (p['conf'] == 'ok' or not only_ok)]
    done = skip = fail = 0
    for p in todo:
        old, new = p['path'], p['new']
        if not os.path.isdir(old):
            continue
        if os.path.exists(new):
            print('   跳过（目标已存在）: %s' % os.path.relpath(new, ROOT))
            skip += 1
            continue
        try:
            os.makedirs(os.path.dirname(new), exist_ok=True)
            os.rename(old, new)
            done += 1
        except Exception as e:
            print('   失败 %s: %s' % (os.path.relpath(old, ROOT), e))
            fail += 1
    print('\n改名完成：成功 %d，跳过 %d，失败 %d' % (done, skip, fail))


if __name__ == '__main__':
    main()
