# -*- coding: utf-8 -*-
"""把「放错层级 / 名字带模特名」的套图目录归位 —— 只处理 v4.1.x 的三层结构

要解决的两类历史错位（2026-12 之前的版本产生的）
------------------------------------------------
1) 模特名那一层其实是**套图标题**
       TU\\小黄书xChina\\醉美龙亚湾 第七篇：朱可儿 黑色深V泳装\\街拍\\...
   应该收进对应的模特目录：
       TU\\小黄书xChina\\朱可儿\\醉美龙亚湾 第七篇 黑色深V泳装\\...
   （新版本 v4.1.8 起不会再生出这种目录：面包屑末项是套图标题时，
     模特从 `：` 后面取，标题本身当第三层。）

2) 第三层目录名是**模特名 + 期号**
       TU\\小黄书xChina\\周妍希\\Carol周妍希（Vol. 07625）
   同一个期号往往已经有一份正确命名的：
       TU\\小黄书xChina\\周妍希\\私购流出 Vol.07625
   这时内容一致就整份丢进 `_重复待删\\`（不删文件），不一致就合并进去。

用法
----
    # 预览（默认，不动任何文件）
    python _tool_fix_layout.py --root "L:\\工作流\\小工具\\TU"

    # 执行
    python _tool_fix_layout.py --root "L:\\工作流\\小工具\\TU" --apply

安全约定
--------
· 从不删除任何文件：判为重复的目录整体移到 `<root>\\_重复待删\\<站名>\\<原相对路径>`；
· 合并时同名文件加 `_2` 后缀，绝不覆盖；
· 目标模特目录认不出来时整项跳过，只在报告里列出来。
"""
import argparse
import os
import re
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import site_rules as sr
from _tool_merge_models import count_files, merge_tree, free_name

# `Carol周妍希（Vol. 07625）` / `（Vol. 09409）`
_RE_VOL_TAIL = re.compile(
    r'^\s*(.*?)\s*[（(]\s*(?:Vol|No)\.?\s*[Nn]?\s*(\d{1,5})\s*[)）]\s*$', re.I)
# 目录名里带 `Vol.07625` 这类期号
_RE_VOL_ANY = re.compile(r'(?:Vol|No)\.?\s*[Nn]?\s*0*(\d{1,5})', re.I)
# 套图标题特征（同 site_rules 的 _RE_ALBUM_HINT）
_RE_ALBUM_HINT = re.compile(r'[：:]|第\s*[一二三四五六七八九十百零〇\d]{1,4}\s*[篇期章]', re.I)
# 中间那层没有信息量的分类目录，搬过去时拍平
_FLAT_DIRS = {'街拍', '套图', '模特', '全部作品', '相册'}


def list_dirs(path):
    try:
        return sorted(n for n in os.listdir(path)
                      if os.path.isdir(os.path.join(path, n)))
    except Exception:
        return []


def same_tree(a, b):
    """两个目录内容是否完全一致（相对路径 + 文件大小），不看时间戳"""
    fa, fb = {}, {}
    for root, _d, files in os.walk(a):
        for f in files:
            p = os.path.join(root, f)
            fa[os.path.relpath(p, a)] = os.path.getsize(p)
    for root, _d, files in os.walk(b):
        for f in files:
            p = os.path.join(root, f)
            fb[os.path.relpath(p, b)] = os.path.getsize(p)
    return fa == fb and bool(fa)


def dominant_series(model_path, exclude=''):
    """该模特下其他套图目录统一用的合集名（`私购流出` / `秀人网` …）

    只有**所有**带期号的目录都指向同一个合集时才返回它，
    否则返回 ''（宁可留 `Vol.n`，也不瞎猜一个错的合集名）。
    """
    votes = {}
    for d in list_dirs(model_path):
        if d == exclude or _RE_VOL_TAIL.match(d):
            continue
        head = re.split(r'\s+(?:Vol|No)', d, maxsplit=1, flags=re.I)[0].strip()
        if head and head != d:
            votes[head] = votes.get(head, 0) + 1
    if len(votes) != 1:
        return ''
    return list(votes)[0]


def merge_missing_only(src, dst):
    """把 src 里 dst 没有的文件补进 dst；同名文件保留 dst 那份（不覆盖、不加 _2）"""
    added = 0
    for root, _dirs, files in os.walk(src):
        rel = os.path.relpath(root, src)
        out = dst if rel == '.' else os.path.join(dst, rel)
        for f in files:
            sp = os.path.join(root, f)
            tp = os.path.join(out, f)
            if os.path.exists(tp):
                continue
            os.makedirs(out, exist_ok=True)
            shutil.move(sp, tp)
            added += 1
    return added



def move_aside(root, site, src_rel, src_abs):
    """判为重复的目录整体搬到 _重复待删，保留原相对路径"""
    dst = os.path.join(root, '_重复待删', site, src_rel)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    if os.path.exists(dst):
        dst = dst + '_' + str(len(os.listdir(os.path.dirname(dst))) + 1)
    shutil.move(src_abs, dst)
    return dst


def flatten_single_subdir(path):
    """`<album>\\街拍\\img...` → `<album>\\img...`（只拍平无信息量的单层分类目录）"""
    subs = list_dirs(path)
    if len(subs) != 1 or subs[0] not in _FLAT_DIRS:
        return 0
    inner = os.path.join(path, subs[0])
    n = 0
    for name in list(os.listdir(inner)):
        sp = os.path.join(inner, name)
        target = free_name(path, name)
        shutil.move(sp, os.path.join(path, target))
        n += 1
    try:
        os.rmdir(inner)
    except OSError:
        pass
    return n


def find_model_dir(site_path, name):
    """按指纹在站点目录里找已有的模特目录"""
    core = sr.model_core(name)
    if not core:
        return ''
    for d in list_dirs(site_path):
        if d == name:
            return d
        if sr.model_core(d) == core:
            return d
    return ''


def plan_site(site, site_path, root, four_layer=False):
    """返回 (动作列表, 跳过列表)；动作 = dict(kind, src, dst, note)"""
    acts, skips = [], []
    names = list_dirs(site_path)

    # ---- 情况 1：模特层其实是套图标题 ----
    for name in names:
        if not _RE_ALBUM_HINT.search(name):
            continue
        split = sr._xc_album_split(name)
        if not split:
            skips.append((site, name, '看不出模特名'))
            continue
        head, model, desc = split
        album = ' '.join(x for x in (head, desc) if x).strip()
        if not album:
            skips.append((site, name, '拼不出套图名'))
            continue
        owner = find_model_dir(site_path, model)
        if not owner or owner == name:
            skips.append((site, name, '找不到模特目录「%s」' % model))
            continue
        acts.append(dict(kind='relocate', site=site,
                         src=os.path.join(site_path, name),
                         dst=os.path.join(site_path, owner, album),
                         note='%s → %s\\%s' % (name, owner, album)))

    # ---- 情况 2：第三层是「模特名（Vol. n）」 ----
    skip_src = {a['src'] for a in acts}
    for model in names:
        mp = os.path.join(site_path, model)
        if mp in skip_src or not os.path.isdir(mp):
            continue
        for sub in list_dirs(mp):
            m = _RE_VOL_TAIL.match(sub)
            if not m:
                continue
            prefix, vol = (m.group(1) or '').strip(), m.group(2)
            owner = find_model_dir(site_path, prefix) if prefix else ''
            owner_dir = os.path.join(site_path, owner) if owner and owner != model else mp
            if not os.path.isdir(owner_dir):
                owner_dir = mp
            sib = ''
            for d in list_dirs(owner_dir):
                mm = _RE_VOL_ANY.search(d)
                if mm and int(mm.group(1)) == int(vol) and d != sub:
                    sib = d
                    break
            src = os.path.join(mp, sub)
            if sib:
                acts.append(dict(kind='dedupe', site=site, src=src,
                                 dst=os.path.join(owner_dir, sib),
                                 note='%s\\%s → %s\\%s（同期号已存在）'
                                      % (model, sub, os.path.basename(owner_dir), sib)))
            else:
                series = dominant_series(owner_dir)
                newname = ('%s Vol.%s' % (series, vol)) if series else ('Vol.%s' % vol)
                acts.append(dict(kind='rename', site=site, src=src,
                                 dst=os.path.join(owner_dir, newname),
                                 note='%s\\%s → %s\\%s' % (model, sub, os.path.basename(owner_dir), newname)))

    # ---- 情况 3：三层 → 四层（<模特>\\<合集>\\<套图>） ----
    if four_layer:
        busy = {a['src'] for a in acts}
        for model in names:
            mp = os.path.join(site_path, model)
            if mp in busy or not os.path.isdir(mp):
                continue
            for sub in list_dirs(mp):
                src = os.path.join(mp, sub)
                if src in busy:
                    continue
                if list_dirs(src):          # 已经是「合集层」目录（里面还套着套图），跳过
                    continue
                series, album = sr.split_series(sub)
                if not series:
                    if re.search(r'第\s*[一二三四五六七八九十百零〇\d]{1,4}\s*[篇期章]', sub):
                        series = '街拍'
                    else:
                        continue            # 认不出合集就不动，别硬塞「未分类」
                acts.append(dict(kind='split4', site=site, src=src,
                                 dst=os.path.join(mp, series, album),
                                 note='%s\\%s → %s\\%s\\%s' % (model, sub, model, series, album)))
    return acts, skips


def main():
    ap = argparse.ArgumentParser(description='把放错层级的套图目录归位（默认只预览）')
    ap.add_argument('--root', required=True, help='保存根目录，例如 L:\\工作流\\小工具\\TU')
    ap.add_argument('--apply', action='store_true', help='真的执行（不加只打印计划）')
    ap.add_argument('--site', default='', help='只处理某个站名目录')
    ap.add_argument('--four-layer', action='store_true',
                    help='把三层 <模特>\\<合集 Vol.n> 拆成四层 <模特>\\<合集>\\<Vol.n>')
    args = ap.parse_args()

    root = os.path.abspath(args.root)
    if not os.path.isdir(root):
        print('根目录不存在: %s' % root)
        return 2

    acts, skips = [], []
    for site in list_dirs(root):
        if site.startswith('_') or site.startswith('.'):
            continue
        if args.site and site != args.site:
            continue
        a, s = plan_site(site, os.path.join(root, site), root, four_layer=args.four_layer)
        acts += a
        skips += s

    if not acts:
        print('没有发现放错层级的目录。')
        for site, name, why in skips:
            print('  跳过 %s\\%s：%s' % (site, name, why))
        return 0

    print('%s %d 项：' % ('【执行】' if args.apply else '【预览】', len(acts)))
    done = {'relocate': 0, 'rename': 0, 'dedupe': 0, 'merged': 0, 'split4': 0}
    for a in acts:
        print()
        print('  [%s] %s' % (a['kind'], a['note']))
        if not args.apply:
            cnt = count_files(a['src'])
            same = ''
            if a['kind'] == 'dedupe' and os.path.isdir(a['dst']):
                same = '，内容%s' % ('完全一致' if same_tree(a['src'], a['dst']) else '有差异')
            print('        源 %d 个文件%s' % (cnt, same))
            continue

        src, dst = a['src'], a['dst']
        site_path = os.path.join(root, a['site'])
        try:
            if a['kind'] == 'dedupe':
                if os.path.isdir(dst) and same_tree(src, dst):
                    where = move_aside(root, a['site'],
                                       os.path.relpath(src, site_path), src)
                    print('        内容一致 → 移入 %s' % where)
                    done['dedupe'] += 1
                    continue
                added = merge_missing_only(src, dst) if os.path.isdir(dst) else 0
                where = move_aside(root, a['site'],
                                   os.path.relpath(src, site_path), src)
                print('        互补 %d 个文件进目标，原目录归档到 %s' % (added, where))
                done['dedupe'] += 1
            else:
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                if os.path.isdir(dst):
                    mv, rn, _ = merge_tree(src, dst)
                    os.rmdir(src)
                    print('        目标已存在 → 合并 %d 个文件（重名 %d）' % (mv, rn))
                    done['merged'] += 1
                else:
                    shutil.move(src, dst)
                    print('        已移动')
                    done[a['kind']] += 1
                flat = flatten_single_subdir(dst)
                if flat:
                    print('        拍平多余的分类子目录（%d 个文件上提）' % flat)
        except Exception as e:
            print('        失败: %s' % str(e)[:120])

    print()
    if skips:
        print('跳过 %d 项（没动）：' % len(skips))
        for site, name, why in skips:
            print('  %s\\%s  ←  %s' % (site, name, why))
        print()
    if args.apply:
        print('完成：归位 %d 个，改名 %d 个，拆四层 %d 个，重复归档 %d 个，合并 %d 个。'
              % (done['relocate'], done['rename'], done['split4'],
                 done['dedupe'], done['merged']))
        print('被判为重复的目录放在 %s（确认无用后再手动删）'
              % os.path.join(root, '_重复待删'))
    else:
        print('以上只是预览，没有动任何文件。确认无误后加 --apply 执行。')
    return 0


if __name__ == '__main__':
    sys.exit(main())
