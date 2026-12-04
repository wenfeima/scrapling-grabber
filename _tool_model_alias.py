# -*- coding: utf-8 -*-
"""把一个模特的多种叫法合成一个目录，并钉进抓取用的别名表

为什么需要它
------------
`model_core()` 只能认出「汉字主体相同、差异在英文注音」这种：
    `心上可` / `心上可Flora`   → 同一人 ✔
    `朱可儿` / `朱可儿Flora`   → 同一人 ✔
但站点会给出**汉字主体都不一样**的写法，指纹天然对不上：
    朱可儿Flora ｜ Zhu Ke Er（朱可儿Flower） ｜ 心上可Flora ｜ Barbie可儿
→ 首次见到时各登记一次，之后各建各的目录，一个人被拆成四个。

这个脚本做两件事：
  ① 磁盘：把别名目录的内容并进「标准目录」（同名文件加 _2，不覆盖），空的别名目录删掉；
  ② 注册表：把每个别名算出的指纹统统指向标准目录名，**以后新抓的自动落到同一个目录**，
     不用再手动合。

用法
----
    # 看一眼计划（不动文件）
    python _tool_model_alias.py --root "L:\\工作流\\小工具\\TU" --site 小黄书xChina ^
        --canonical 朱可儿Flora --alias "心上可Flora" "Barbie可儿" "Zhu Ke Er（朱可儿Flower）"

    # 真执行
    python _tool_model_alias.py --root "L:\\工作流\\小工具\\TU" --site 小黄书xChina ^
        --canonical 朱可儿Flora --alias "心上可Flora" "Barbie可儿" "Zhu Ke Er（朱可儿Flower）" --apply

    # 先让它猜：列出「疑似同一人」的目录组（拼音首字母 / 汉字包含 / 共享>=2 汉字）
    python _tool_model_alias.py --root "L:\\工作流\\小工具\\TU" --guess
"""
import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import site_rules as sr
from _tool_merge_models import count_files, free_name, merge_tree, list_models


def _han(s):
    return ''.join(re.findall(r'[\u4e00-\u9fff]', s or ''))


def _latin(s):
    return ''.join(re.findall(r'[A-Za-z]', s or '')).lower()


def _first_letters(s):
    """拉丁段按空格切词取首字母：Zhu Ke Er → zke"""
    parts = re.findall(r'[A-Za-z]+', s or '')
    return ''.join(p[0].lower() for p in parts) if len(parts) >= 2 else _latin(s)


def _pinyin_initials(name):
    """只对「拉丁写法」有意义：Zhu Ke Er → zke；Barbie可儿 的 Barbie 也算一段"""
    parts = re.findall(r'[A-Za-z]+', name or '')
    if len(parts) >= 2:
        return ''.join(p[0].lower() for p in parts)
    if len(parts) == 1 and len(parts[0]) >= 4:
        return parts[0].lower()
    return ''


def guess_groups(site_path):
    """粗筛「疑似同一人」，只用于提示，不做决定"""
    names = list_models(site_path)
    info = []
    for n in names:
        info.append({
            'name': n,
            'han': _han(n),
            'latin': _latin(n),
            'ini': _pinyin_initials(n),
            'files': count_files(os.path.join(site_path, n)),
        })
    pairs = []
    for i in range(len(info)):
        for j in range(i + 1, len(info)):
            a, b = info[i], info[j]
            # 双人／多人套图目录（`A&B`、`A+ B`、`A、B`）本来就该单独一层，别掺进「同一人」候选
            if any(ch in a['name'] or ch in b['name'] for ch in ('&', '+', '、')):
                continue
            why = []
            ha, hb = a['han'], b['han']
            if len(ha) >= 2 and len(hb) >= 2:
                if ha in hb or hb in ha:
                    why.append('汉字包含')
                else:
                    shared = set(ha) & set(hb)
                    if len(shared) >= 2:
                        why.append('共享汉字%s' % ''.join(sorted(shared)))
            if a['ini'] and a['ini'] == b['ini'] and len(a['ini']) >= 2:
                why.append('拼音首字母 %s' % a['ini'])
            if why:
                pairs.append((a, b, why))
    return pairs


def main():
    ap = argparse.ArgumentParser(description='把一个模特的多种叫法合成一个目录（默认只预览）')
    ap.add_argument('--root', required=True, help='保存根目录，例如 L:\\工作流\\小工具\\TU')
    ap.add_argument('--site', default='', help='站名目录，例如 小黄书xChina')
    ap.add_argument('--canonical', default='', help='标准目录名（已存在，所有别名并进它）')
    ap.add_argument('--alias', nargs='*', default=[], help='要并进来的目录名/写法，空格或逗号分隔')
    ap.add_argument('--guess', action='store_true', help='只列疑似同一人的目录组，不动文件')
    ap.add_argument('--apply', action='store_true', help='真的执行')
    args = ap.parse_args()

    root = os.path.abspath(args.root)
    if not os.path.isdir(root):
        print('根目录不存在: %s' % root)
        return 2

    # ===== 猜测模式 =====
    if args.guess:
        sites = [args.site] if args.site else [
            s for s in sorted(os.listdir(root))
            if os.path.isdir(os.path.join(root, s)) and not s.startswith(('_', '.'))]
        for site in sites:
            sp = os.path.join(root, site)
            pairs = guess_groups(sp)
            if not pairs:
                continue
            print('\n=== %s ===' % site)
            for a, b, why in pairs:
                print('  %-28s [%5d 文件]  ↔  %-28s [%5d 文件]   %s'
                      % (a['name'], a['files'], b['name'], b['files'], '/'.join(why)))
        print('\n以上只是「疑似」，确认是同一人再用 --canonical/--alias 合并。')
        return 0

    if not args.site or not args.canonical:
        print('需要 --site 和 --canonical（或用 --guess 先看看有哪些可疑组）')
        return 2

    site_path = os.path.join(root, args.site)
    canon = args.canonical.strip()
    canon_path = os.path.join(site_path, canon)
    if not os.path.isdir(site_path):
        print('站点目录不存在: %s' % site_path)
        return 2
    if not os.path.isdir(canon_path):
        print('标准目录不存在: %s' % canon_path)
        return 2

    aliases = []
    for chunk in args.alias:
        for piece in re.split(r'[,，]', chunk):
            piece = piece.strip()
            if piece and piece != canon:
                aliases.append(piece)
    # 去重、排除不存在的
    exist, missing = [], []
    for name in aliases:
        if name in exist:
            continue
        p = os.path.join(site_path, name)
        if os.path.isdir(p):
            exist.append(name)
        else:
            missing.append(name)

    print('%s  站点=%s  标准目录=%s  [%d 文件]'
          % ('【执行】' if args.apply else '【预览】', args.site, canon, count_files(canon_path)))
    if missing:
        print('  忽略（磁盘上没有这些目录）: %s' % '、'.join(missing))
    if not exist:
        print('  没有需要合并的别名目录。')
        if not missing:
            return 0

    total_mv = total_rn = removed = 0
    for name in exist:
        src = os.path.join(site_path, name)
        n_files = count_files(src)
        print('\n  并入 ← %s  [%d 文件]  指纹: %s' % (name, n_files, sr.model_core(name)))
        if not args.apply:
            continue
        mv, rn, _md = merge_tree(src, canon_path)
        total_mv += mv
        total_rn += rn
        try:
            os.rmdir(src)          # 只删已经空了的目录
            removed += 1
            st = '目录已删除'
        except OSError:
            st = '目录未删（还有残留）'
        print('       移动 %d 个文件，重名改名 %d 个，%s' % (mv, rn, st))

    fingerprints = []
    for name in [canon] + exist:
        fingerprints.append(sr.model_core(name))

    if args.apply:
        try:
            reg = sr._registry(log=None)
            for fp in fingerprints:
                if fp:
                    reg.data['%s||%s' % (args.site, fp)] = canon
            reg._dirty = True
            reg._save()
            print('\n别名表已更新（%d 个指纹 → %s）：%s' % (
                len([f for f in fingerprints if f]), canon,
                os.path.join(os.environ.get('LOCALAPPDATA', ''), 'WebGrabber', 'model_alias.json')))
            print('之后新抓到的这些写法会自动落到同一目录，不会再分家。')
        except Exception as e:
            print('\n别名表写入失败: %s' % str(e)[:120])
        print('\n完成：合并 %d 个目录，移动 %d 个文件（%d 个重名加后缀），删掉空目录 %d 个。'
              % (len(exist), total_mv, total_rn, removed))
        if total_rn:
            print('提示：重名文件（xxx_2.jpg）建议抽查是不是同一张。')
    else:
        print('\n以上只是预览，没有动任何文件。确认后加 --apply 执行。')
    return 0


if __name__ == '__main__':
    sys.exit(main())
