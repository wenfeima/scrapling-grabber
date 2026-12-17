# -*- coding: utf-8 -*-
"""扫描 TU\小黄书xChina 的错名目录，联网取真名，生成改名计划（默认只预览）。"""
import os
import re
import sys
import html
import json
import time
import urllib.parse

sys.stdout.reconfigure(encoding='utf-8', errors='replace')
os.environ.setdefault("CURL_CA_BUNDLE", r"C:\wbtmp\cacert.pem")

ROOT = r"L:\工作流\小工具\TU\小黄书xChina"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

CATS = {
    '私购流出', '秀人网', '国模套图', '日模套图', '韩模套图', '模范学院', '尤蜜荟',
    '花漾', '爱蜜社', '星颜社', 'ArtGravia', 'Graphis', 'JVID', 'X-City', 'FRIDAY',
    '街拍', '书籍扫描', 'Fantasy Factory', 'Super Pose Book', 'FLASHデジタル写真集',
    '周刊ポストデジタル写真集', '周刊大衆', '週刊大衆', 'Glamorous Nude', 'Sweet Smile',
}

_RE_P = re.compile(r'(\d+)\s*P', re.I)
_RE_V = re.compile(r'\+\s*(\d+)\s*V|(\d+)\s*V\b', re.I)
_RE_BOOK = re.compile(r'《([^》]{1,80})》')


def pv(txt):
    """标题 -> (图片数, 视频数)"""
    m = _RE_P.search(txt)
    np_ = int(m.group(1)) if m else 0
    nv = 0
    m = _RE_V.search(txt)
    if m:
        nv = int(m.group(1) or m.group(2))
    return np_, nv


def clean_book(txt, model=''):
    """从搜索结果标题里剥出书名：优先书名号，否则去掉分类/出版社/P数/人名后的残段"""
    txt = html.unescape(txt)
    m = _RE_BOOK.search(txt)
    if m:
        return m.group(1).strip()
    s = _RE_P.sub(' ', txt)
    s = _RE_V.sub(' ', s)
    toks = [t for t in re.split(r'\s+', s) if t]
    out = []
    for t in toks:
        if model and model in t:
            continue
        if re.fullmatch(r'[\d\s.+-]+', t):
            continue
        if t.startswith('jh') and re.fullmatch(r'jh\d+', t):
            out.append(t)
            continue
        if t in CATS or t in ('FANZA', '日本工作室', '雑誌', '雜誌'):
            continue
        out.append(t)
    return ' '.join(out).strip(' -–—_·')


def files_of(p):
    n = 0
    for _r, _d, fs in os.walk(p):
        n += len(fs)
    return n


def scan():
    """返回 [(model, cat, name, fullpath, nfiles)]，只列有问题的"""
    bad = []
    for model in sorted(os.listdir(ROOT)):
        mp = os.path.join(ROOT, model)
        if not os.path.isdir(mp):
            continue
        for cat in sorted(os.listdir(mp)):
            cp = os.path.join(mp, cat)
            if not os.path.isdir(cp):
                continue
            subs = [x for x in sorted(os.listdir(cp)) if os.path.isdir(os.path.join(cp, x))]
            if not subs:
                nf = files_of(cp)
                bad.append((model, cat, '', cp, nf, 'scatter'))
                continue
            for s in subs:
                sp = os.path.join(cp, s)
                nf = files_of(sp)
                if s == '全部':
                    bad.append((model, cat, s, sp, nf, 'all'))
                elif cat not in CATS and s in CATS:
                    bad.append((model, cat, s, sp, nf, 'swap'))
    return bad


def make_session():
    from curl_cffi import requests as creq
    return creq.Session(impersonate="chrome", trust_env=True)


def search(sess, q):
    u = "https://xchina01.com/search?q=" + urllib.parse.quote(q)
    r = sess.get(u, timeout=30, headers={"User-Agent": UA, "Referer": "https://xchina01.com/"})
    h = r.content.decode("utf-8", "replace")
    out, seen = [], set()
    for m in re.finditer(r'<a[^>]+href="(/photo/[0-9a-zA-Z]{10,})"[^>]*>(.*?)</a>', h, re.S):
        pid = m.group(1)
        if pid in seen:
            continue
        seen.add(pid)
        txt = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", m.group(2))).strip()
        out.append((pid, txt))
    return out


def main():
    apply_ = '--apply' in sys.argv
    sess = make_session()
    bad = scan()
    print("扫描到问题目录 %d 处\n" % len(bad))

    cache = {}

    def cand(q):
        if q not in cache:
            try:
                cache[q] = search(sess, q)
            except Exception as e:
                print("   搜索失败 %r: %s" % (q, e))
                cache[q] = []
            time.sleep(0.8)
        return cache[q]

    plan = []
    for model, cat, name, full, nf, kind in bad:
        print("[%s] %s\\%s\\%s  (%d 文件)" % (kind, model, cat, name or '-', nf))
        if kind == 'swap':
            new_rel = os.path.join(cat if cat in CATS else cat, '')
            # 交换：分类 <- 套图名，套图名 <- 分类
            plan.append((full, os.path.join(ROOT, model, name, cat), 'swap 本地', nf))
            print("   -> 交换分类与套图名: %s\\%s" % (name, cat))
            continue

        # all / scatter：联网取真名
        pool = []
        for q in (model + ' ' + cat, model):
            for pid, txt in cand(q):
                if (pid, txt) not in pool:
                    pool.append((pid, txt))
        # 匹配优先级：文件数完全相等 > 差 1 且标题不含 &（双人合集先排除）
        exact, near = [], []
        for pid, txt in pool:
            np_, nv = pv(txt)
            tot = np_ + nv
            if not tot:
                continue
            if tot == nf:
                exact.append((pid, txt))
            elif abs(tot - nf) == 1 and '&' not in txt and '＆' not in txt:
                near.append((pid, txt))
        pick = None
        if exact:
            # 完全匹配里，标题含模特名且不含 & 的优先
            exact.sort(key=lambda x: (('&' in x[1] or '＆' in x[1]), -(model in x[1])))
            pick = exact[0]
        elif near:
            pick = near[0]
        if not pick:
            print("   !! 没匹配到（候选 %d 条）" % len(pool))
            plan.append((full, None, 'unmatched', nf))
            continue
        pid, txt = pick
        book = clean_book(txt, model)
        # 分类：cat 是已知分类就保留，否则用标题首词
        first = txt.split()[0] if txt.split() else cat
        newcat = cat if cat in CATS else (first if first in CATS else '日模套图')
        if not book:
            print("   !! 书名解析为空: %r" % txt[:60])
            plan.append((full, None, 'nobook', nf))
            continue
        newp = os.path.join(ROOT, model, newcat, book)
        print("   匹配 %s (%dP) -> %s\\%s\\%s" % (pid, np_, model, newcat, book))
        plan.append((full, newp, 'auto', nf))

    print("\n=== 计划 ===")
    ok = [x for x in plan if x[1]]
    bad2 = [x for x in plan if not x[1]]
    for old, new, how, nf in ok:
        print("  %-70s -> %s" % (old.replace(ROOT + os.sep, '')[:70],
                                 new.replace(ROOT + os.sep, '')))
    print("\n可自动处理 %d 处，待人工 %d 处" % (len(ok), len(bad2)))
    for old, _n, how, nf in bad2:
        print("   待定:", old.replace(ROOT + os.sep, ''), "(%d 文件, %s)" % (nf, how))

    json.dump([{'old': o, 'new': n, 'how': h, 'files': f} for o, n, h, f in plan],
              open(r"C:\wbtmp\fix_plan.json", "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print("\n计划已存 C:\\wbtmp\\fix_plan.json")


if __name__ == '__main__':
    main()
