#!/usr/bin/env python3
"""文档过时口径门禁: 防现行文档只进不出(旧口径/编号指针/已完成待办残留)。

扫现行文档(CONTEXT/CHANGELOG/README/docs/*.md), 不扫 docs/history/(事件原文不改写)。
三查:
 1. 旧口径词表: 被取代的表述再现即红。新增取代关系时往 STALE_TERMS 加一行(词, 取代节)。
 2. 编号指针一致: §15.1~M 的 M 必须等于 history 实际最大节号; DEVELOPMENT §12
    卷表每行节数/范围与对应卷内标题实测一致, 总节数/卷数与实测一致。
 3. 待办过期: CONTEXT「已知遗留」节内以已收口/已完成为题的条目即红
    (完成记录归 history, 遗留只留未决残留)。
用法: doc_gate.py --selftest | --gate ; 退出码 0 过 / 1 红。
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CURRENT_DOCS = ["CONTEXT.md", "CHANGELOG.md", "README.md"] + sorted(
    f"docs/{p.name}" for p in (ROOT / "docs").glob("*.md"))

# (旧表述, 被哪节取代) —— 只登记已确认退役的现行口径, 不登记历史事件词
STALE_TERMS = [
    ("内容旧", "§15.266 标记全删"),
    ("业务日期差与导入时间差取更差", "§15.263 新鲜度认导入日"),
    ("other 自有仓新鲜度仍缺记账行", "§15.260/268 读侧派生"),
    ("30+ 中文列名", "§15.270 中英列名自动识别"),
    ("模板表头恒英文", "§15.270 表头随语言"),
    ("手工安全线优先", "§15.269 动态线优先、手工备选"),
    ("safety_qty 优先", "§15.269 动态线优先、手工备选"),
]

HEADING_RE = re.compile(r"^#{2,3}\s+§?15\.(\d+)(?![.\d])", re.M)
POINTER_RE = re.compile(r"§15\.1\s*[~～]\s*(\d+)")
DONE_BULLET_RE = re.compile(r"^- \*\*[^*]*(已收口|已完成)[^*]*\*\*")


def history_sections(root):
    """{文件名: [节号...]} 只认标题行, 正文交叉引用不计。"""
    out = {}
    for p in sorted((root / "docs/history").glob("*.md")):
        out[p.name] = [int(n) for n in HEADING_RE.findall(p.read_text(encoding="utf-8"))]
    return out


def check(root):
    fails = []
    docs = {}
    for rel in CURRENT_DOCS:
        p = root / rel
        if p.exists():
            docs[rel] = p.read_text(encoding="utf-8")

    # 1. 旧口径词表
    for rel, text in docs.items():
        for i, line in enumerate(text.splitlines(), 1):
            for term, by in STALE_TERMS:
                if term in line:
                    fails.append(f"{rel}:{i} 旧口径「{term}」已被{by}取代, 删除或改现行表述")

    # 2. 编号指针一致
    secs = history_sections(root)
    all_nums = [n for v in secs.values() for n in v]
    if not all_nums:
        return fails + ["history 无 §15 标题, 指针无从对账"]
    max_n, total = max(all_nums), len(all_nums)
    if sorted(all_nums) != list(range(1, max_n + 1)):
        fails.append(f"history 节号不连续/重号: 实测 {total} 节, 最大 §15.{max_n}")
    for rel, text in docs.items():
        for i, line in enumerate(text.splitlines(), 1):
            for m in POINTER_RE.findall(line):
                if int(m) != max_n:
                    fails.append(f"{rel}:{i} 指针 §15.1~{m} 过期, 实测最大 §15.{max_n}")
    dev = docs.get("docs/DEVELOPMENT.md", "")
    rows = re.findall(r"^\|[^|]+\|([^|]+)\|\s*(\d+)\s*\|\s*\[history/([^\]]+)\]", dev, re.M)
    if not rows:
        fails.append("DEVELOPMENT §12 卷表未解析到行, 指针对账失效")
    for rng, cnt, fname in rows:
        actual = secs.get(fname)
        if actual is None:
            fails.append(f"DEVELOPMENT 卷表文件不存在: history/{fname}")
            continue
        if int(cnt) != len(actual):
            fails.append(f"DEVELOPMENT 卷表 {fname} 节数 {cnt} ≠ 实测 {len(actual)}")
        claimed = {int(n) for n in re.findall(r"§15\.(\d+)", rng)}
        if actual and claimed and not (min(actual) in claimed and max(actual) in claimed):
            fails.append(f"DEVELOPMENT 卷表 {fname} 范围 {rng.strip()} ≠ 实测 §15.{min(actual)}~{max(actual)}")
    m = re.search(r"(\d+) 个日期分卷 \+ (\d+) 个专题卷，(\d+) 节", dev)
    if not m:
        fails.append("DEVELOPMENT §12 总述行未解析到, 卷数/节数无从对账")
    else:
        date_vols, topic_vols, claimed_total = (int(x) for x in m.groups())
        if date_vols != len(rows):
            fails.append(f"DEVELOPMENT 日期分卷 {date_vols} ≠ 卷表行数 {len(rows)}")
        if date_vols + topic_vols != len(secs):
            fails.append(f"DEVELOPMENT 卷数 {date_vols}+{topic_vols} ≠ history 文件数 {len(secs)}")
        if claimed_total != total:
            fails.append(f"DEVELOPMENT 总节数 {claimed_total} ≠ 实测 {total}")

    # 2b. preflight 步数表述与脚本实测一致(CHANGELOG 历史条目除外)
    pf = root / "scripts/preflight.sh"
    if pf.exists():
        steps = [int(n) for n in re.findall(r"\[(\d+)/(\d+)\]", pf.read_text(encoding="utf-8"))
                 for n in n]
        total_steps = max(steps) if steps else 0
        cn = {"八步": 8, "九步": 9, "十步": 10}
        for rel, text in docs.items():
            if rel == "CHANGELOG.md":
                continue
            for i, line in enumerate(text.splitlines(), 1):
                for word, n in cn.items():
                    if word in line and n != total_steps:
                        fails.append(f"{rel}:{i} preflight 步数表述「{word}」≠ 脚本实测 {total_steps} 步")
                for a, b in re.findall(r"\[(\d+)/(\d+)\]", line):
                    if int(b) != total_steps:
                        fails.append(f"{rel}:{i} preflight 步号 [{a}/{b}] 分母 ≠ 实测 {total_steps}")

    # 3. 待办过期: 已知遗留节内完成条目
    ctx = docs.get("CONTEXT.md", "")
    in_legacy = False
    for i, line in enumerate(ctx.splitlines(), 1):
        if line.startswith("## "):
            in_legacy = line.strip() == "## 已知遗留"
        elif in_legacy and DONE_BULLET_RE.match(line):
            fails.append(f"CONTEXT.md:{i} 已知遗留含已完成条目, 删除(记录归 history)只留未决残留")
    return fails


def selftest():
    """正负例: 构造最小仓库, 逐查验红/绿, 防正则没扫到东西的假绿。"""
    import tempfile
    cases = []

    def build(root, ctx_extra="", pointer=2, dev_cnt=2, stale=""):
        (root / "docs/history").mkdir(parents=True)
        (root / "docs/history/a.md").write_text("## §15.1 甲\n## §15.2 乙\n", encoding="utf-8")
        (root / "CONTEXT.md").write_text(
            f"编号 §15.1~{pointer}\n{stale}\n## 已知遗留\n{ctx_extra}\n## 用户偏好\n", encoding="utf-8")
        (root / "docs/DEVELOPMENT.md").write_text(
            f"1 个日期分卷 + 0 个专题卷，2 节\n| x | §15.1 ~ §15.2 | {dev_cnt} | [history/a.md](history/a.md) |\n",
            encoding="utf-8")

    def run(**kw):
        with tempfile.TemporaryDirectory() as d:
            build(Path(d), **kw)
            return check(Path(d))

    cases.append(("干净文档应绿", run() == []))
    cases.append(("旧口径词应红", any("旧口径" in f for f in run(stale="内容旧标记"))))
    cases.append(("指针过期应红", any("指针" in f for f in run(pointer=1))))
    cases.append(("卷表节数错应红", any("节数" in f for f in run(dev_cnt=1))))
    cases.append(("遗留已收口条目应红",
                  any("已完成条目" in f for f in run(ctx_extra="- **§15.2 已收口**：做完"))))
    cases.append(("遗留未决条目应绿", run(ctx_extra="- **残差 4 行待裁定**：未决") == []))
    bad = [name for name, ok in cases if not ok]
    for name, ok in cases:
        print(f"  {'✓' if ok else '✗'} 自检 {name}")
    print(f"文档门禁自检: {len(cases) - len(bad)}/{len(cases)} 通过")
    return 1 if bad else 0


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    fails = check(ROOT)
    for f in fails:
        print(f"  ✗ {f}")
    print(f"文档门禁: {'通过' if not fails else f'{len(fails)} 处过时残留'}"
          f"(现行文档 {len(CURRENT_DOCS)} 份, 旧口径词表 {len(STALE_TERMS)} 条)")
    sys.exit(1 if fails else 0)
