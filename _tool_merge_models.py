# -*- coding: utf-8 -*-
"""合并「同一个模特的不同写法」目录 —— 只处理 v4.1.x 的三层结构

背景
----
v4.1.5 及以前，xchina 的面包屑有时给带英文的名字、有时只给汉字，
于是同一个模特在站名目录下并排长了两三个文件夹，图被拆成几半：

    小黄书xChina\\Carol周妍希      +  小黄书xChina\\周妍希
    小黄书xChina\\鱼子酱           +  小黄书xChina\\鱼子酱Fish

v4.1.6 起新抓的不会再分裂（`site_rules.ModelRegistry` 会钉住首个写法），
但已经下下来的存量目录要手动合。这个脚本就是干这个的。

用法
----
    # 1) 先看计划，不动任何文件（默认就是 dry-run）
    python _tool_merge_models.py --root "L:\\工作流\\小工具\\TU"

    # 2) 确认无误后真的合并
    python _tool_merge_models.py --root "L:\\工作流\\小工具\\TU" --apply

规则
----
· 同一模特（`model_core` 指纹相同）的多个目录 → 合到「文件最多」的那个，
  并列时取名字更完整的；
· 目录名里带 `《…》`／`（Vol. xxx）`／`（18P）` 这类套图名残留的，先洗成干净名；
  洗干净后跟组里已有目录撞名，就以那个目录为目标；
· 没有任何重复、只是名字脏的单个目录也会被改名（只改目录名，不动里面文件）；
· 洗干净的名字已经被「另一个模特」的目录占用时跳过，不硬并；
· 套图子目录按名字对齐，同名文件自动加 `_2`、`_3` 后缀，绝不覆盖；
· 只删合并后变空的目录，任何还有东西的目录都不动；
· 改名/合并结果会写进 `model_alias.json`，之后抓取直接落到新名字。
"""
import argparse
import os
import re
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import site_rules as sr


def count_files(path):
    """递归数文件（图片/视频/任意文件都算）"""
    n = 0
    for dirpath, _dirnames, filenames in os.walk(path):
        n += len(filenames)
    return n


def list_models(site_path):
    try:
        return sorted(n for n in os.listdir(site_path)
                      if os.path.isdir(os.path.join(site_path, n)))
    except Exception:
        return []


def free_name(dst_dir, name):
    """目标目录里重名时，找一个不冲突的文件名：a.jpg → a_2.jpg → a_3.jpg"""
    if not os.path.exists(os.path.join(dst_dir, name)):
        return name
    stem, ext = os.path.splitext(name)
    i = 2
    while True:
        cand = '%s_%d%s' % (stem, i, ext)
        if not os.path.exists(os.path.join(dst_dir, cand)):
            return cand
        i += 1


def merge_tree(src, dst):
    """把 src 目录的内容并进 dst，返回 (移动文件数, 改名冲突数, 新建目录数)"""
    moved = renamed = made = 0
    os.makedirs(dst, exist_ok=True)
    for name in list(os.listdir(src)):
        sp = os.path.join(src, name)
        if os.path.isdir(sp):
            m, r, d = merge_tree(sp, os.path.join(dst, name))
            moved += m
            renamed += r
            made += d + 1
            try:
                os.rmdir(sp)
            except OSError:
                pass
            continue
        target = free_name(dst, name)
        if target != name:
            renamed += 1
        shutil.move(sp, os.path.join(dst, target))
        moved += 1
    return moved, renamed, made


# ===== 结构体检 =====
# 「合并工具没起作用」十次有九次不是工具坏了，而是磁盘上压根没有「同一模特多写法」，
# 只有「同一站在磁盘上留下两个不同命名的目录」（xchina.com / 小黄书xChina）。
# 所以先把目录结构如实报出来，再讲有没有可合并组。
_RE_VOL = re.compile(r'^Vol\.?\s*\d+', re.I)
_RE_MULTI = re.compile(r'[&+、]')

_LAYOUT_CN = {
    'new-cat': '新结构(模特\\分类\\Vol.x)',
    'new-flat': '分类\\散图',
    'new-vol': 'Vol 层(分类\\Vol.x)',
    'flat': '扁平(套图\\散图)',
    'empty': '空目录',
    'other': '其它',
}


def site_key_of_dir(name):
    """目录名 → 站 key。同一站可能在磁盘上留下多个目录（新旧命名不同）"""
    n = (name or '').strip()
    if not n:
        return ''
    low = n.lower()
    for k, disp in sr.SITE_DISPLAY.items():
        if low == k.lower() or low == disp.lower():
            return k
    m = re.match(r'^([a-z0-9\-]+?)(?:0*\d+)?(?:\.(?:com|org|net|me|cc|tv))?$', low)
    if m:
        head = m.group(1)
        for k in sr.SITE_DISPLAY:
            if head == k or head.startswith(k) or k.startswith(head):
                return k
    return ''


def probe_layout(p):
    """判定目录结构：new-cat(模特\\分类\\Vol) / new-vol(分类\\Vol) / flat(散图) / empty / other"""
    try:
        entries = os.listdir(p)
    except OSError:
        return 'other'
    files = [x for x in entries if os.path.isfile(os.path.join(p, x))]
    dirs = [x for x in entries if os.path.isdir(os.path.join(p, x))]
    if not files and not dirs:
        return 'empty'
    if files and not dirs:
        return 'flat'
    vol_dirs = [d for d in dirs if _RE_VOL.match(d)]
    if vol_dirs and len(vol_dirs) >= max(1, int(len(dirs) * 0.6)):
        return 'new-vol'
    for d in dirs[:3]:
        sd = os.path.join(p, d)
        try:
            sub = os.listdir(sd)
        except OSError:
            continue
        if any(_RE_VOL.match(x) and os.path.isdir(os.path.join(sd, x)) for x in sub):
            return 'new-cat'
    # 分类层下面直接散图（没有 Vol.x 层），也要单独认出来，否则会一律算「其它」
    for d in dirs[:1]:
        sd = os.path.join(p, d)
        try:
            sub = os.listdir(sd)
        except OSError:
            continue
        if any(os.path.isfile(os.path.join(sd, x)) for x in sub):
            return 'new-flat'
    return 'other'


def audit(root, only_site=''):
    """体检：每个站目录的规模/结构/同站别名目录。返回 (rows, key→[站目录])"""
    rows, by_key = [], {}
    for site in sorted(os.listdir(root)):
        sp = os.path.join(root, site)
        if not os.path.isdir(sp) or site.startswith('_') or site.startswith('.'):
            continue
        if only_site and site != only_site:
            continue
        names = list_models(sp)
        layouts, empties = {}, []
        for n in names:
            lp = probe_layout(os.path.join(sp, n))
            layouts[lp] = layouts.get(lp, 0) + 1
            if lp == 'empty':
                empties.append(n)
        files = sum(count_files(os.path.join(sp, n)) for n in names)
        key = site_key_of_dir(site)
        rows.append({'site': site, 'path': sp, 'count': len(names), 'files': files,
                     'layouts': layouts, 'empties': empties, 'key': key, 'names': names})
        if key:
            by_key.setdefault(key, []).append(site)
    return rows, by_key


def print_audit(rows, by_key):
    print('【结构体检】')
    for r in rows:
        print()
        print('  %s   站=%s   %d 个目录 / %d 个文件'
              % (r['site'], r['key'] or '未识别', r['count'], r['files']))
        lay = ' · '.join('%s ×%d' % (_LAYOUT_CN.get(k, k), v)
                         for k, v in sorted(r['layouts'].items()))
        print('     结构: %s' % (lay or '无'))
        mp = [n for n in r['names'] if _RE_MULTI.search(n)]
        if mp:
            print('     双人/多人合集: %s' % ', '.join(mp[:4]))
        if r['empties']:
            print('     空目录: %s' % ', '.join(r['empties'][:5]))
        others = [x for x in by_key.get(r['key'], []) if x != r['site']] if r['key'] else []
        if others:
            print('     ⚠ 同站另有目录: %s —— 同一站的新旧命名，内容通常是两批不同套图'
                  % '、'.join(others))
    print()


def unify_plan(rows, by_key):
    """同一站有多个目录时，把非标准名目录整体挂到标准名目录下的 _旧结构_<原名>\\"""
    plans = []
    for key, sites in by_key.items():
        if len(sites) < 2:
            continue
        canon = sr.SITE_DISPLAY.get(key) or ''
        main = canon if canon in sites else None
        if not main:
            # 没有标准名目录，就挑文件最多的那个当主目录
            main = max(sites, key=lambda s: sum(
                r['files'] for r in rows if r['site'] == s))
        for s in sites:
            if s == main:
                continue
            r = [x for x in rows if x['site'] == s][0]
            plans.append((s, r['path'], main, os.path.join(
                os.path.dirname(r['path']), main, '_旧结构_%s' % s)))
    return plans


def main():
    ap = argparse.ArgumentParser(description='合并同一模特的不同写法目录（默认只预览）')
    ap.add_argument('--root', required=True, help='保存根目录，例如 L:\\工作流\\小工具\\TU')
    ap.add_argument('--apply', action='store_true', help='真的执行合并（不加只打印计划）')
    ap.add_argument('--site', default='', help='只处理某个站名目录，例如 小黄书xChina')
    ap.add_argument('--unify-sites', action='store_true',
                    help='同一站有多个目录时（xchina.com / 小黄书xChina），把旧的挂到新的下面')
    args = ap.parse_args()

    root = os.path.abspath(args.root)
    if not os.path.isdir(root):
        print('根目录不存在: %s' % root)
        return 2

    rows, by_key = audit(root, args.site)
    if not rows:
        print('根目录下没有任何站目录: %s' % root)
        return 0
    print_audit(rows, by_key)

    if args.unify_sites:
        ups = unify_plan(rows, by_key)
        if ups:
            print('【同站归并】%d 项：' % len(ups))
            for src, sp, main, dst in ups:
                print('  %s\\  →  %s\\_旧结构_%s\\' % (src, main, src))
                if args.apply:
                    try:
                        shutil.move(sp, dst)
                        print('     已移动')
                    except Exception as e:
                        print('     移动失败: %s' % str(e)[:80])
            print()

    plan = []
    skipped = []
    for site in sorted(os.listdir(root)):
        sp = os.path.join(root, site)
        if not os.path.isdir(sp) or site.startswith('_') or site.startswith('.'):
            continue
        if args.site and site != args.site:
            continue
        groups = {}
        for name in list_models(sp):
            groups.setdefault(sr.model_core(name), []).append(name)
        for core, names in sorted(groups.items()):
            scored = sorted(((count_files(os.path.join(sp, n)), len(n), n) for n in names),
                            reverse=True)
            keep = scored[0][2]
            drops = [n for _c, _l, n in scored[1:]]
            # 目标名本身就是脏名（`金允希Yuki《私购流出》`）就先洗成干净名；
            # 洗出来的名字如果组里已经有了，直接拿那个当目标
            clean = (sr.clean_model(keep) or keep).strip() or keep
            if clean != keep:
                if clean in drops:
                    drops.remove(clean)
                    drops.append(keep)
                    keep = clean
                elif any(n.lower() == clean.lower() for n in names):
                    hit = [n for n in names if n.lower() == clean.lower()][0]
                    if hit != keep:
                        drops.append(keep)
                        keep = hit
            if len(names) < 2 and clean == keep:
                continue
            # 单目录改名：目标名已被「别的模特」占了，宁可不动，避免把两个人并一起
            if len(names) < 2 and os.path.isdir(os.path.join(sp, clean)):
                skipped.append((site, keep, clean))
                continue
            plan.append((site, sp, core, keep, drops, clean))

    if not plan:
        print('【同模特多写法】没有可合并组 —— 每个目录名的身份指纹都唯一，属正常结果。')
        multi = [k for k, v in by_key.items() if len(v) > 1]
        if multi and not args.unify_sites:
            print('提示：%s 是同一个站的两个目录，加 --unify-sites 可把旧的挂到新的下面。'
                  % '、'.join('/'.join(by_key[k]) for k in multi))
        for site, keep, clean in skipped:
            print('  跳过 %s\\%s（目标名 %s 已被别的目录占用）' % (site, keep, clean))
        return 0

    total_mv = total_rn = total_ren = total_grp = 0
    print('【同模特多写法】%s %d 项：' % ('【执行】' if args.apply else '【预览】', len(plan)))
    for site, sp, core, keep, drops, clean in plan:
        if drops:
            total_grp += 1
        print()
        print('  %s  （指纹: %s）' % (site, core))
        shown = False
        if clean != keep:
            if args.apply:
                try:
                    os.rename(os.path.join(sp, keep), os.path.join(sp, clean))
                    print('    目录改名 → %s' % clean)
                    keep = clean
                    total_ren += 1
                except Exception as e:
                    print('    改名失败（保留原名）: %s' % str(e)[:70])
                    continue
            else:
                print('    保留 → %s  [%d 个文件]（执行时改名为 %s）'
                      % (keep, count_files(os.path.join(sp, keep)), clean))
                shown = True
        if not shown:
            print('    保留 → %s  [%d 个文件]' % (keep, count_files(os.path.join(sp, keep))))
        for d in drops:
            if d == keep or not os.path.isdir(os.path.join(sp, d)):
                continue
            print('    并入 ← %s  [%d 个文件]' % (d, count_files(os.path.join(sp, d))))
            if not args.apply:
                continue
            mv, rn, _md = merge_tree(os.path.join(sp, d), os.path.join(sp, keep))
            total_mv += mv
            total_rn += rn
            try:
                os.rmdir(os.path.join(sp, d))
                removed = '目录已删除'
            except OSError:
                removed = '目录未删（还有残留）'
            print('       移动 %d 个文件，重名改名 %d 个，%s' % (mv, rn, removed))
        if args.apply:
            # 记进别名表，之后抓取直接落到保留（或改名后）的目录
            try:
                reg = sr._registry(log=None)
                reg.data['%s||%s' % (site, core)] = keep
                reg._dirty = True
                reg._save()
            except Exception:
                pass

    print()
    if skipped:
        print('以下 %d 项跳过（目标名已被别的模特目录占用，没有动）：' % len(skipped))
        for site, keep, clean in skipped:
            print('  %s\\%s  →  目标名 %s 已存在' % (site, keep, clean))
        print()
    if args.apply:
        print('完成：改名 %d 个目录，合并 %d 组；共移动 %d 个文件，其中 %d 个因重名加了后缀。'
              % (total_ren, total_grp, total_mv, total_rn))
        print('别名表已更新：%s' % os.path.join(
            os.environ.get('LOCALAPPDATA', ''), 'WebGrabber', 'model_alias.json'))
        if total_rn:
            print('提示：重名文件（img_001_2.jpg 这类）建议人工抽查一下是不是同一张。')
    else:
        print('以上只是预览，没有动任何文件。确认无误后加 --apply 执行。')
    return 0


if __name__ == '__main__':
    sys.exit(main())
