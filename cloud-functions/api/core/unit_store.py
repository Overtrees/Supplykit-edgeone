"""core/unit_store.py —— 判定结果物化读模型（2026-11-07 P1）

## 一句话
把「每个单元判成什么」算一次、存下来；请求路径只剩 `GROUP BY` 与 `LIMIT`。

## 为什么需要（线上实测）

S3 把「判定」搬进请求路径后，summary 每请求要搬 15 万行进 Python，只为算 10 个整数。
`perf_debug` 逐层埋点：`conn=0.06s  stmt=6 条/5.22s  max=2.07s`，其中
`inventory` 90,100 行 2.08~2.76s、日销切片 63,186 行 1.87~2.53s，组装 1.2s，服务端 3.8s。
物化之后，卡片 = 读 `unit_summary` 8 行（≈4 RU），列表 = 读 `unit_alert` 的异常行。

## 这不是「把判定下推 SQL」（§15.167 拒绝过后者，理由我同意）

| | 下推 SQL（被拒） | 本模块 |
|---|---|---|
| 判定公式在哪 | SQL 条件表达式 + Python `classify()` | **只在 `metrics.judge()` 一处** |
| 真源数 | 2 份（改一处必漏另一处） | **1 份** |
| SQL 里有什么 | 分档逻辑、安全线、在途口径 | 只有 `GROUP BY` / `WHERE state=...` |

本模块存的不是算法，是**算完的答案**。任何分档判断都调 `metrics.judge()`；
`local_test` 有静态守门：本文件出现 `classify(` 字面量即红。

## 四维保障

| 维 | 机制 |
|---|---|
| 一致性 | `fp`（数据域计数器 md5 + 粒度 + 模式 + **代码口径版本**）驱动，**不是 TTL**；不等即重建 |
| 时效 | 写入 bump 域计数器 → 下一次请求即重建；重建完成前走原路径（慢但**正确**） |
| 完整性 | 发布前校验（总数 / 状态分布 / 独立 `tally` 复核 / 异常行数），不通过**不切换** |
| 可回滚 | `UNIT_STATE_READ=0` 即回旧路径；`head` 是唯一切换点，失败不影响旧版本 |

**读路径永不返回"可能过期的数"**：`fp` 不等就返回 `None`，调用方退回现算（今天的行为）。
宁可慢，不可错 —— 这比"TTL 内把旧值当新值"强，也是 §15.117 否掉"拖 TTL"的同一条理由。

## 发布语义

新 `gen` 的 summary / alert 行**全部写完**之后，才 `UPDATE head.gen` 一步切换。
中途失败 → head 仍指旧 gen → 读侧不受影响（旧版本继续正确，只是不是最新）。
保留 N 与 N-1 两个 gen：列表带 `?fp=` 钉版本时还能命中上一版。
"""
import hashlib
import os
import threading
import time

from db import query, one, execute
from core import metrics as M
from routes.common import try_err

# 影响判定结果的数据域（与 analysis_cache._FAMILY_DEPS 同名）
#   orders 在列: 日销是 orders 的二阶物化(sku_sales_stats), "订单进了但日销还没重建"的窗口里
#   判定依据会变 —— 宁多重算, 不拿旧日销判。
#   schema 在列(2026-11-07): 表结构变化会让"算完的答案"缺列/语义变(如新增 code_out),
#   版本写成功时 bump 该域 → fp 变 → 自动重建, 不必依赖人工 force。
JUDGE_DOMAINS = ("orders", "inventory", "products", "rules", "config", "schema")

# 断货三级(risk_snapshot)的依赖域 = 判定域 + suppliers。
#   为什么多一个 suppliers: `_stock_risk` 用 `suppliers.score/5` 算 OTIF, 在途按置信度打折,
#   直接影响可撑天数。判定模型(judge)不看 OTIF, 所以 JUDGE_DOMAINS 里没有它 ——
#   若 risk 共用 unit 的 fp, "改了供应商评分"会**静默不生效**(卡片还是旧的可撑天数)。
#   这是 2026-11-07 上线时自查出来的缺口: 一致性靠指纹, 指纹漏了输入就是错。
RISK_DOMAINS = JUDGE_DOMAINS + ("suppliers",)

# ── 代码口径版本: fp 的第三个维度(数据域 / 粒度模式 / 代码口径)─────────────
# 为什么必须有 —— 域计数器只随**数据写入**涨, 而读模型的输出口径写死在代码里:
#   仓型映射(wh_map 的 bc 语义)、状态文案、取数范围、聚合维度、四舍五入口径……
#   这些一改, 物化里存的仍是**上一版代码算出的答案**, 而 fp 一分不变 → 读到旧值,
#   且全程没有任何信号。这不是理论风险, 是本轮线上实测抓到的:
#     2026-11-16 把看板 BC 计数收敛到 routes.alerts.wh_map(单一真源)后, 部署完成、
#     代码已生效, 线上 /dashboard/aux 仍报 aux.bc=0 而 /alerts/counts 报 554,
#     要等下一次导入撞上域计数才自愈 —— 中间这段时间看板在说假话。
#
# 唯一纪律: **凡是改变读模型输出内容的代码改动, 必须把本常量 +1 并随代码一起提交**。
#   · 改数据 → 不用动它(bump 域计数器就够)
#   · 改日志/注释/变量名/内部拆分 → 不用动它(输出没变)
#   · 改映射/公式/取数范围/字段口径 → 必须 +1
#
# 代价与安全性: +1 不新增任何查询/表/开关, 只是让所有消费方(判定读模型 + 三个看板族 +
#   补货/采购/滞销 + 自有仓, 全部经 fp_of 拿指纹)一次性失配 → 各自后台重建。旧 gen 继续
#   服务到新 gen 完整落盘, 读路径零等待(红线 6/19), 不是"在读路径触发同步失效"。
_FP_VER = 10  # 1 = 2026-11-07 初版(隐式, 不在 raw 里); 2 = 2026-11-16 纳入代码口径维
              # 3 = 2026-11-16 日销口径统一(cut 三窗口融合), 判定输出全变 → 旧指纹必须失效
              # 4 = 2026-11-16 趋势长基准(补货/采购行多出 daily_sales_56 = ds56_cut)。
              #     数据一分没动, 但**快照行里多了一个字段** —— 不 bump 的话 list_snapshot
              #     的旧行没有该键, 前端 `(x.daily_sales_56 || 0)` 得 0 → `28 > 0*1.15`
              #     恒真 → 所有行箭头朝上, 且全程零信号(正是本红线描述的病)。
              # 5 = 2026-11-16 §15.221 四项根治里改到**输出值**的三项:
              #     采购 daily_sales_14/28 由 SKU 合计改同源码行(值变了)、降级直算补削峰基线
              #     (值变了)、季节系数收敛读法(值可能变)。数据没动 + 指纹仍是 4 → 读侧会
              #     继续供旧行, 页面显示的还是"合计粒度的 14/28", 与后端新值不一致。
              # 6 = 2026-11-17 种子告警改动态安全线 + 按 SKU x 69码 x 仓粒度:
              #     告警读模型输出口径变了(低库存触发定义、告警维度含 barcode),
              #     且 dash_aux 的 fp 域不含 alerts —— 不 bump 的话看板告警卡
              #     永远读旧快照(0 条), 与 2026-11-16 事故同构。
              # 7 = 2026-11-17 suppliers 补 channel(P1-21): 唯一键改 (channel, supplier_code),
              #     OTIF 取数改按渠道(MAX(score) 跨渠道 → 本渠道)。同 code 跨渠道不同分时,
              #     旧口径会把另一渠道的分算进本渠道在途可信度 —— 断货/规则读模型输出口径变了,
              #     不 bump 则旧快照继续供数(与 2026-11-16 事故同构)。
              # 8 = 2026-11-17 sku_sales_stats ds 列精度 DECIMAL(12,3) → DECIMAL(12,6):
              #     物化 ds 值 6 位小数, rolling_predict 严格不等式不再被四舍五入推过
              #     趋势阈值(1.15/0.85) —— 6 个 SKU 的 fused/安全线/告警口径变了,
              #     不 bump 则旧快照继续供 3 位精度值(与 2026-11-16 事故同构)。
              # 9 = 2026-11-17 rolling_predict 趋势判档加 TREND_EPS=1e-4:
              #     #8 的断言("6 位精度下严格不等式不再被舍入推过阈值")被 SKU-05927-J
              #     证伪(真比值恰 0.85, 6 位舍入后 0.8499998 判"降")——任何固定精度都
              #     会让恰阈值比值随机越线, 必须在比较端留死区。阈值 ±1e-4 内一律判"平",
              #     fused/安全线/告警/补货箭头口径全变, 不 bump 则旧快照继续供无容差值。
              # 10 = 2027-01-02 §15.269 安全线动态优先、手工仅备选兜底:
              #     手工值不再覆盖动态线, 判定/告警/补货/采购输出口径全变。

_READ_ON = ("1", "true", "yes", "on")
_COOLDOWN = 30.0        # 同一 (channel, mode) 两次重建的最小间隔(秒) —— 防一次请求风暴重建N次
_STALE_BACKOFF = 600.0  # 校验失败后的退避(秒): 别让每个读请求都再烧一次 19s 重建
_CHUNK = 500            # 明细批量插入行数
_LOCK = threading.Lock()
_LAST = {}              # (channel, mode) -> (ts, fp)


def read_enabled():
    """读路径**总开关**（环境变量）。语义:
      · 未设置 → 允许尝试（真正是否命中由 `unit_state_head.enabled` 决定）
      · "0"    → 一刀关闭, 连 head 都不读 —— 紧急回滚用, 优先于库里的 enabled 列
    正常切换用库里的 enabled 列(UPDATE 一行即生效, 不必重新部署)。
    """
    _v = os.environ.get("UNIT_STATE_READ")
    if _v is None or str(_v).strip() == "":
        return True
    return str(_v).strip().lower() in _READ_ON


# ── 指纹 ────────────────────────────────────────────────────────
def _fp_of(domains, channel, mode=None):
    """域计数器 + 粒度 + 模式 + **代码口径版本** → 指纹。空串 = 不可用

    四维缺一不可: 前两维管"数据变了", 后两维管"判定对象变了/口径变了"。
    `_FP_VER` 是唯一需要人工维护的一维(改输出口径时 +1), 其余三维全自动。
    """
    _m = M.mode_of(channel, mode)
    try:
        rows = query("SELECT dom, v FROM data_version_dom WHERE dom IN ("
                     + ",".join(["%s"] * len(domains)) + ")", list(domains))
    except Exception:
        return ""
    vals = {str(r.get("dom")): int(r.get("v") or 0) for r in rows}
    try:
        _g = M.grain_of(channel, _m)
    except Exception:
        _g = ""
    raw = "|".join("%s=%d" % (d, vals.get(d, 0)) for d in domains)
    raw += "|g=%s|m=%s" % (_g, _m)
    # 第三维: 代码口径版本 —— 见 _FP_VER 的长注释。少了它, "改了映射/公式但没改数据"
    #   会让物化静默返旧值(fp 不变 = 读侧认为答案还是对的)。
    raw += "|c=%d" % _FP_VER
    return hashlib.md5(raw.encode("utf-8")).hexdigest()[:32]


def fp_of(domains, channel, mode=None):
    """公开入口（供其它读模型复用同一套域计数器 → 同一份指纹语义）"""
    return _fp_of(domains, channel, mode)


def fp_now(channel, mode=None):
    """当前数据版本指纹。空串 = 不可用（表没建 / 查询失败）→ 调用方一律走旧路径

    取的是 `data_version_dom` 的域计数器, 不是时间: 时间驱动会误判(§15.66 踩过
    "now-3天 判陈旧 → 数据停更后每次直算"), 而计数器只随**写入**变。
    粒度(grain)与模式(mode)会改变判定对象, 必须进指纹 —— 只改配置不 bump 计数时也能感知。
    """
    return _fp_of(JUDGE_DOMAINS, channel, mode)


def fp_risk_now(channel, mode=None):
    """断货快照的指纹(域 = RISK_DOMAINS, 比判定多 suppliers) —— 见 RISK_DOMAINS 的注释"""
    return _fp_of(RISK_DOMAINS, channel, mode)


# ── 读 ──────────────────────────────────────────────────────────
def head(channel, mode=None):
    _m = M.mode_of(channel, mode)
    try:
        # SELECT * 而不是点名列: 本表是**纯读的控制面**, 只有十来列;
        #   点名列会在"新列已进 DDL、存量实例还没补列"的窗口里整条查询报错 →
        #   tally_of/risk_of 全返回 None → 所有读路径退回现算(比不加列还慢)。
        r = one("SELECT * FROM unit_state_head WHERE channel=%s AND mode=%s", [channel, _m])
    except Exception as _e:
        try_err("unit_store", "head 读取降级", _e)
        return None
    return r or None


def tally_of(channel, mode=None, gen=None, allow_stale=False):
    """读回 `metrics.tally()` 的结构；`None` = 不可用。

    None 的两种含义（调用方都退回现算, 语义一致）：
      ① 从未构建过；② 上次重建校验未通过（stale=1）。
    fp 已变(源数据变了)时: 默认返回 None(宁慢不错, §15.117); 但 `allow_stale=True`
    时返回**上一版完整快照** —— 这是 2026-11-07 P0 的 SWR 一刀(与 list_store.page_of
    同一骨架): 失配窗口读侧不再退回"拉 9 万行库存 + 6 万行日销"的全量路径,
    而是立即拿到上一版完整判定 + 由调用方在响应顶层显式播报新鲜度(绝不静默)。
    allow_stale 只跳过 fp 比对, gen>0 / stale=0 / enabled 哨兵一字不减(完整性)。
    """
    _m = M.mode_of(channel, mode)
    if not read_enabled():
        return None
    h = head(channel, _m)
    if not h or not int(h.get("gen") or 0) or int(h.get("stale") or 0):
        return None
    if not int(h.get("enabled") or 0):
        return None          # 双写观察期: 有数据但不读
    if not allow_stale:
        _fp = fp_now(channel, _m)
        if not _fp or str(h.get("fp") or "") != _fp:
            return None
    try:
        rows = query("SELECT kind, wtype, total, ok, low, `out`, idle, paused, code_out "
                     "FROM unit_summary WHERE channel=%s AND mode=%s AND gen=%s",
                     [channel, _m, int(gen or h.get("gen"))])
    except Exception as _e:
        try_err("unit_store", "summary 读取降级", _e)
        return None
    if not rows:
        return None
    return {(str(r.get("kind")), str(r.get("wtype") or "")): {
        "total": int(r.get("total") or 0), "ok": int(r.get("ok") or 0),
        "low": int(r.get("low") or 0), "out": int(r.get("out") or 0),
        "idle": int(r.get("idle") or 0), "paused": int(r.get("paused") or 0),
        "code_out": int(r.get("code_out") or 0)} for r in rows}


def low_stock_counts(channel, mode=None, allow_stale=False):
    """低库存卡片的三个数 —— 与 `dashboard` 原实现**同口径**, 只是从物化读

    原实现: `counts(judge_units(units(merge_bc=(mode=="bbcc"))), (DIM_BC, DIM_WH))`
      · bbcc       → units 已把 platform/platform_b 并进 bc, 逐仓行里这两类被剔除
      · traditional → 不建 bc, 逐仓行含全部仓型
    物化表存的是 `with_bc=True, merge_bc=False` 的四种桶, 所以这里用 `roll` 还原同一集合。
    """
    t = tally_of(channel, mode, allow_stale=allow_stale)
    if not t:
        return None
    _m = M.mode_of(channel, mode)
    if _m == "bbcc":
        c = M.roll(t, kinds=(M.DIM_BC, M.DIM_WH), wt_not_in=("platform", "platform_b"))
    else:
        c = M.roll(t, kinds=(M.DIM_WH,))
    return {"c": int(c.get("low") or 0), "out": int(c.get("out") or 0),
            "total": int(c.get("total") or 0)}


def stock_overview(channel, mode=None, bc_limit=100, allow_stale=False):
    """`/dashboard/aux` 的 stockOverview 三个数 —— 与 `_block_stock_low` **同口径**，从物化读

    原来 aux 每次冷算都要 `SELECT 7 列 × 9 万行` + 日销切片 + `units` + `judge_units`,
    只为得到 out / low / total / ok / idle / code_out 六个整数 —— 与 summary 在 S3 之后
    踩的是同一个坑：**同一批判定，summary 已读物化, aux 还在现算一遍**。
    线上实测 aux 冷算 4.1~5.5s（slow_request 自报），切到本函数后只剩两次小查询。

    返回 `None` = 不可用（从未构建 / fp 已变 / 校验未过）→ 调用方退回现算。
    `allow_stale=True`: fp 已变时返回**上一版完整快照**(SWR, 见 tally_of 注释)。
    """
    t = tally_of(channel, mode, allow_stale=allow_stale)
    if not t:
        return None
    _m = M.mode_of(channel, mode)
    if _m == "bbcc":
        c = M.roll(t, kinds=(M.DIM_BC, M.DIM_WH), wt_not_in=("platform", "platform_b"))
    else:
        c = M.roll(t, kinds=(M.DIM_WH,))
    # BC 合计缺货清单(卡片只展示够用的前 N 条) —— 明细与计数同一个 gen, 不会"卡片 N 条、点开 N±1"
    bc_out = []
    try:
        h = head(channel, _m)
        _g = int((h or {}).get("gen") or 0)
        if _g:
            bc_out = query(
                "SELECT a.sku, a.warehouse, COALESCE(p.product_name, a.sku) AS product_name "
                "FROM unit_alert a LEFT JOIN products p "
                "  ON p.sku=a.sku AND p.channel=a.channel "
                # 2026-11-07 P2 修静默错误: `%s` 是**驱动占位符**, 却被 Python 当成格式化符 ——
                #   "%s ... %s ... LIMIT %d" % (n,) 这行每次执行都抛 "not enough arguments",
                #   被下面的 except 吞掉 → 健康卡 BC 缺货预览**一直是空**且没人发现。
                #   要拼接的只有 LIMIT 的数字, 其余占位必须写成 %%s。
                "WHERE a.channel=%%s AND a.mode=%%s AND a.gen=%%s AND a.state=%%s AND a.kind=%%s "
                "ORDER BY a.sku LIMIT %d" % (int(bc_limit),),
                [channel, _m, _g, M.ST_OUT, M.DIM_BC]) or []
    except Exception as _e:
        try_err("unit_store", "bc_out 明细读取降级", _e)
    return {"out": int(c.get("out") or 0), "low": int(c.get("low") or 0),
            "total": int(c.get("total") or 0), "ok": int(c.get("ok") or 0),
            "idle": int(c.get("idle") or 0), "code_out": int(c.get("code_out") or 0),
            "bc_out": [{"sku": r.get("sku"), "product_name": r.get("product_name"),
                        "warehouse_type": "bc"} for r in bc_out]}


_RISK_DIMS = (("bc", "bcItems", "BC"), ("c", "cItems", "C"), ("own", "ownItems", "OWN"))


def risk_of(channel, mode=None, full=0, limit=0, offset=0, level="", allow_stale=False):
    """濒临断货三级（stock-risk）读物化 —— 返回与 `_stock_risk` **逐字段同构**的 payload

    `None` = 不可用（从未构建 / fp 已变 / stale / 开关未开 / 查询失败）→ 调用方退回现算。
    ⚠️「真的没有断货」必须返回**合法空 payload**（全 0），不能返回 None ——
       否则每次请求都会退回那个 4.4s 的现算，物化等于白做。
    `allow_stale=True`: fp 已变时返回**上一版完整快照**(SWR, 见 tally_of 注释) ——
       双指纹(fp/risk_fp)都只在此前提下跳过, risk_rows>=0 / risk_enabled / stale 哨兵保留。
    """
    _m = M.mode_of(channel, mode)
    if not read_enabled():
        return None
    h = head(channel, _m)
    if not h or not int(h.get("gen") or 0) or int(h.get("stale") or 0):
        return None
    if not int(h.get("risk_enabled") or 0):
        return None
    # risk_rows < 0 = 本轮没算成(异常/未计算) → 必须退回现算。
    #   这一条是"完整性"的兜底: 没有它, 计算失败会让卡片显示 0 条断货 —— 用户会以为
    #   "今天没有断货风险", 比慢 4 秒严重得多。0 是合法值(真的没有断货)。
    if int(h.get("risk_rows", -1)) < 0:
        return None
    if not allow_stale:
        _rfp = fp_risk_now(channel, _m)
        if not _rfp or str(h.get("risk_fp") or "") != _rfp:
            # suppliers 等"只影响断货、不影响判定"的域变了 → 这里挡住, 退回现算(慢但新)。
            #   注意不能拿 unit 的 fp 代替: 判定不看 OTIF, 供应商评分变化时 unit fp 是不动的。
            return None
        # unit 的 fp 也要对得上: risk 行与 unit 行是同一次发布写进去的, 只对 risk_fp 不够 ——
        #   若 unit 侧因数据变更已重建、risk 还没跟上, head.gen 会指向新的 unit gen 而 risk 行是空的,
        #   读出来就是"0 条断货"。两个指纹都要一致才认。
        _fp = fp_now(channel, _m)
        if not _fp or str(h.get("fp") or "") != _fp:
            return None
    _g = int(h.get("gen"))
    # 2026-11-07 P2 真分页: 弹窗一次只要 300/500 条, 卡片只要各维度 TOP 10。
    #   原来 full=0 也要把 4656 行全查回来再 `[:10]` 切片 —— 897KB/2.2s 里绝大部分是为
    #   "不展示的行"付的钱。现在:
    #     · 计数用一条 GROUP BY(走 idx_risk_ord), 三维度 total/critical/warning 一次拿全;
    #     · 明细按 `ord` 区间扫描(ord 是重建时按 risk_sort_key 排好的展示序号,
    #       与卡面 TOP N 同一序列 → 第 1 页 + 第 2 页正好等于 TOP N, 不漏不重)。
    # 级别过滤必须在 SQL 里做: 弹窗有"紧急/预警/关注"三个 pill, 若只过滤已取回的那一页,
    #   会出现"标题 54 条、列表 3 条"这种自相矛盾的画面(第 1 页 300 条里只有 3 条是红色)。
    _lv = str(level or "")
    _lv_sql = " AND level=%s" if _lv else ""
    _cnt = {}
    # ① 优先读重建时算好的计数(head.risk_stat) —— 零查询。
    #    计数必须扫该 gen 全部 4 千多行, 实测占弹窗请求 0.6~0.9s(总 1.4s); 而它只有 9 个数,
    #    本来就不该在请求路径上算。
    #    有 risk_stat 就说明该 gen 是 v24+ 建的 → `ord` 必然已写(同一次发布), 不必再探 MAX(ord)。
    _stat_ok = False
    for _seg in str(h.get("risk_stat") or "").split(";"):
        if not _seg:
            continue
        try:
            _d, _v = _seg.split(":", 1)
            _n, _cr, _wn = [int(x) for x in _v.split("/")]
            _cnt[_d] = (_n, _cr, _wn, 1)
            _stat_ok = True
        except Exception:
            _stat_ok = False
            _cnt = {}
            break
    if not _stat_ok:
        try:
            agg = query(
                "SELECT dim, COUNT(*) AS n, "
                "SUM(level='red') AS crit, SUM(level='orange') AS warn, MAX(ord) AS mx "
                "FROM risk_snapshot WHERE channel=%s AND mode=%s AND gen=%s GROUP BY dim",
                [channel, _m, _g]) or []
        except Exception as _e:
            try_err("unit_store", "risk 计数读取降级", _e)
            return None
        for r in agg:
            _cnt[str(r.get("dim") or "")] = (int(r.get("n") or 0), int(r.get("crit") or 0),
                                             int(r.get("warn") or 0), int(r.get("mx") or 0))
    # 排序交给 `risk_sort_key`（现算/物化唯一真源）。分页读靠 ord（重建时已按它排好），
    #   只有**旧 gen 的 ord 全 0** 才退回"全量读 + Python 排序"——过渡期宁慢不错。
    try:
        from routes.dashboard_stock_risk import risk_sort_key as _rsk
    except Exception:
        _rsk = None
    _lim = max(0, int(limit or 0))
    _off = max(0, int(offset or 0))
    _cols = "SELECT dim, sku, barcode, warehouse, product_name, avail, ds, adj_dos, level, accel "
    out = {"items": [], "total": 0, "critical": 0, "warning": 0}
    for _d, _k, _t in _RISK_DIMS:
        _n, _crit, _warn, _mx = _cnt.get(_d, (0, 0, 0, 0))
        # 选了级别时, "总数"就是该级别的条数 —— 与明细的 WHERE 条件必须同一个口径,
        #   否则弹窗会出现"共 663 条"却只翻得出 54 条红色。
        if _lv == "red":
            _n, _warn = _crit, 0
        elif _lv == "orange":
            _n, _crit = _warn, 0
        elif _lv == "yellow":
            _n = max(0, _n - _crit - _warn)
        _items = []
        if _n:
            try:
                if _mx > 0:
                    # 分页/TOP N 都走区间扫描: full=1 且未给 limit 才是"全量"(兼容旧调用)
                    _take = _lim if _lim else (0 if full else 10)
                    _sql = (_cols + "FROM risk_snapshot WHERE channel=%s AND mode=%s AND gen=%s "
                            "AND dim=%s" + _lv_sql + " ORDER BY ord")
                    _p = [channel, _m, _g, _d] + ([_lv] if _lv else [])
                    if _take:
                        _sql += " LIMIT %d OFFSET %d" % (_take, _off)
                    _rows = query(_sql, _p) or []
                else:
                    # 旧 gen: ord 还没写(列默认 0) → 全量读、Python 排、再切
                    _rows = query(_cols + "FROM risk_snapshot WHERE channel=%s AND mode=%s AND gen=%s "
                                  "AND dim=%s" + _lv_sql, [channel, _m, _g, _d] + ([_lv] if _lv else [])) or []
                    _rows = sorted(_rows, key=_rsk) if _rsk else _rows
                    _take = _lim if _lim else (0 if full else 10)
                    _rows = _rows[_off:_off + _take] if _take else _rows[_off:]
            except Exception as _e:
                try_err("unit_store", "risk 明细读取降级(%s)" % _d, _e)
                return None
            for r in _rows:
                _w = str(r.get("warehouse") or "")
                _items.append({
                    "sku": str(r.get("sku") or ""), "barcode": str(r.get("barcode") or ""),
                    "product_name": str(r.get("product_name") or r.get("sku") or ""),
                    "warehouse": _w, "type": {"bc": "BC", "c": "C", "own": "OWN"}[_d],
                    "available_qty": int(r.get("avail") or 0),
                    "daily_sales": round(float(r.get("ds") or 0), 1),
                    "days_to_empty": round(float(r.get("adj_dos") or 0), 1),
                    "level": str(r.get("level") or ""),
                    "accel": True if int(r.get("accel") or 0) else None,
                })
        out[_k] = _items
        out[_d + "Total"] = _n
        out[_d + "Critical"] = _crit
        out[_d + "Warning"] = _warn
    return out


def alerts_of(channel, mode=None, state=None, limit=200, offset=0, gen=None, fp=None):
    """异常单元明细（列表用）。`fp` 传入时钉住版本 —— 卡片与列表必须同一版本

    返回 `None` = 不可用（调用方退回现算）。
    """
    _m = M.mode_of(channel, mode)
    h = head(channel, _m)
    if not h or not int(h.get("gen") or 0):
        return None
    _g = int(gen or h.get("gen"))
    if fp and str(fp) != str(h.get("fp") or ""):
        # 钉住的版本已被新一轮重建取代: 仍读旧 gen(保留 N-1), 读不到再说
        _g = int(gen or 0) or _g
    _sql = ("SELECT kind, sku, barcode, warehouse, state, avail, transit, ds, line, cover, gap, adj_dos "
            "FROM unit_alert WHERE channel=%s AND mode=%s AND gen=%s")
    _p = [channel, _m, _g]
    if state:
        _sql += " AND state=%s"
        _p.append(state)
    _sql += " ORDER BY state, sku, barcode, warehouse LIMIT %d OFFSET %d" % (int(limit), int(offset))
    try:
        return query(_sql, _p)
    except Exception as _e:
        try_err("unit_store", "alert 明细读取降级", _e)
        return None


# ── SWR(2026-11-07 P0, §15.178) —— 失配窗口读侧永不回退全量 ────────────────
# 线上实证(§15.178 排查): 判定读模型 fp 失配窗口内, summary 冷算 14~19s(_q_inventory
# 9万行 + _q_digest 6万行回退全量)、boot 24.5~29.0s/502; 而 fp 命中窗口同样代码只有 0.8~1.0s。
# 根治 = 「失配→返回 None→回退全量」改为「失配→返回上一版完整快照→仍走快路径」,
# 与 list_store(§15.177)同一套已验证骨架:
#   · allow_stale 只跳过 fp 比对, 完整性哨兵一字不减;
#   · 后台重建复用 list_store.submit_background(db.heavy 全局预算 + 同 key 单飞, 红线 2/4/5,
#     不另造队列/worker/租约);
#   · 新鲜度放响应顶层 __swr(准确: 不静默把旧值当新值); 从未构建/上一版不可用才现算(完整)。
_SWR_SERVED = {"served": 0}   # 观测: 三个 serve_* 入口实际走了 SWR 播报的次数
def swr_meta(channel, mode, h, state):
    """SWR 新鲜度播报(放响应**顶层**, 不进 data → 形状契约一字不变)。

    freshness_s 用 DB 时间算, 不用 Python 本地时钟(DB 与实例时区可能不同)。
    """
    age = -1
    try:
        _r = one("SELECT TIMESTAMPDIFF(SECOND, built_at, NOW(6)) AS age_s "
                 "FROM unit_state_head WHERE channel=%s AND mode=%s", [channel, mode])
        _v = (_r or {}).get("age_s")
        age = int(_v) if _v is not None else -1
    except Exception:
        age = -1
    return {"state": "serving_previous", "freshness_s": age,
            "built_at": str(h.get("built_at") or ""), "fp_changed": True,
            "rebuild": state, "retry_after_ms": 900}


def submit_rebuild(channel, mode):
    """fp 失配/未建时的后台补建 —— 复用 list_store 的分舱单飞(同 key 去重 + heavy 名额)"""
    try:
        from core import list_store as _LS
        _fp = fp_now(channel, mode) or "?"
        return _LS.submit_background("unit:" + str(channel), str(mode), _fp,
                                     lambda: build(channel, mode, force=False))
    except Exception as _e:
        try_err("unit_store", "后台重建调度降级(%s), 退回裸线程" % channel, _e)
        try:
            threading.Thread(target=build, args=(channel, mode), daemon=True).start()
            return "fallback_thread"
        except Exception:
            return "failed"


def _swr_prev_ok(h):
    """head 是否指向一份**完整的上一版**(gen 已切换 + 未置 stale + 读开关开)"""
    return bool(h and read_enabled() and int(h.get("gen") or 0)
                and not int(h.get("stale") or 0) and int(h.get("enabled") or 0))


def serve_tally(channel, mode=None):
    """summary 判定读模型的 SWR 入口 → (tally, swr_meta_or_None)

    fp 命中 → (tally, None); 失配但有上一版 → (上一版 tally, swr) + 后台重建;
    从未构建/上一版不可用 → (None, None) + 后台重建(调用方现算保证完整数据, first_legacy 语义)。
    """
    _m = M.mode_of(channel, mode)
    t = tally_of(channel, _m)
    if t is not None:
        return t, None
    h = head(channel, _m)
    if _swr_prev_ok(h):
        _st = submit_rebuild(channel, _m)
        t = tally_of(channel, _m, allow_stale=True)
        if t is not None:
            _SWR_SERVED["served"] += 1
            return t, swr_meta(channel, _m, h, _st)
    submit_rebuild(channel, _m)
    return None, None


def serve_overview(channel, mode=None):
    """aux stockOverview 的 SWR 入口 → (overview, swr_meta_or_None), 语义同 serve_tally"""
    _m = M.mode_of(channel, mode)
    ov = stock_overview(channel, _m)
    if ov is not None:
        return ov, None
    h = head(channel, _m)
    if _swr_prev_ok(h):
        _st = submit_rebuild(channel, _m)
        ov = stock_overview(channel, _m, allow_stale=True)
        if ov is not None:
            _SWR_SERVED["served"] += 1
            return ov, swr_meta(channel, _m, h, _st)
    submit_rebuild(channel, _m)
    return None, None


def serve_risk(channel, full=0, limit=0, offset=0, level=""):
    """stock-risk 读物化的 SWR 入口 → (payload, swr_meta_or_None), 语义同 serve_tally"""
    _m = M.mode_of(channel, None)
    p = risk_of(channel, _m, full=full, limit=limit, offset=offset, level=level)
    if p is not None:
        return p, None
    h = head(channel, _m)
    if _swr_prev_ok(h):
        _st = submit_rebuild(channel, _m)
        p = risk_of(channel, _m, full=full, limit=limit, offset=offset, level=level,
                    allow_stale=True)
        if p is not None:
            _SWR_SERVED["served"] += 1
            return p, swr_meta(channel, _m, h, _st)
    submit_rebuild(channel, _m)
    return None, None


# ── 构建 ────────────────────────────────────────────────────────
# §15.193 重建专用列集: 只取**真正被消费的 9 列**。
#   消费方只有两个, 且都在本模块内(schema 无关, 不换口径):
#     · metrics.units: sku / barcode / warehouse / warehouse_type / available_qty
#                      / in_transit_qty / safety_qty / product_name
#     · _stock_risk :   上述 + c_transit(278/313 行)
#   去掉的 3 列(safety_days / locked_qty / beginning_stock)在本模块与
#   dashboard_stock_risk 全链路**零引用**(已 grep 核对):
#     · safety_days 只被 purchase_calc 用(那边已下推聚合)
#     · locked_qty 只被规则引擎 core/rule_eval 用(走它自己的 INVENTORY_COLS, 不受影响)
#     · beginning_stock 只被 core/ledger 的 UPDATE ... SET 用(不经过本函数)
#   ⚠ 不改 routes.common.INVENTORY_COLS 本身 —— 那是共享常量, 改它会影响规则引擎
#     (inv.locked_qty 是规则字段名, 去掉会让选中保存被拒, 见 rule_fields.py:11)。
#   实测口径(线上 jd, 90,100 行): product_name 均长 11.4B 占 18%、3 个 int 列约 11%
#     —— 传输量已接近下限(大头在 §15.190 之前就压掉了), 本项只作结构性收敛。
_INV_COLS_UNIT = ("sku, COALESCE(barcode,'') AS barcode, warehouse, warehouse_type, "
                  "available_qty, in_transit_qty, c_transit, safety_qty, product_name")


def _inv_rows(channel):
    """该渠道 inventory 全量 —— **一次读取, 判定与断货共用**

    2026-11-07 P2: 原来 scan 读一遍(带 warehouse 非空过滤)、`_stock_risk` 又读一遍
    (不带过滤) —— 同一次重建把 10 万行 × 22 列从 DB 搬两趟。实测重建 16.2s 里
    risk 段 4.6s, 其中一多半是这第二趟。现在读一次全量, 空仓行由 scan 自己过滤
    (与原 SQL `warehouse!=''` 逐字等价, 不换口径)。
    """
    return query("SELECT " + _INV_COLS_UNIT + " FROM inventory WHERE channel=%s", [channel])


def scan(channel, mode=None, inv_rows=None, cfg=None, series=None):
    """跑一遍判定 → (tally, alerts)。**只调 metrics**, 不含任何新口径。"""
    _m = M.mode_of(channel, mode)
    _cfg = M.channel_cfg(channel) if cfg is None else (cfg or {})
    _ta = time.time()
    rows = _inv_rows(channel) if inv_rows is None else inv_rows
    # 空仓行不参与判定 —— 与旧 `_inv_rows` 的 `warehouse!=''` 完全等价, 只是把过滤
    #   从 SQL 挪到内存(为了与断货计算共用同一份数据, 少读一趟 10 万行)。
    rows = [r for r in rows if str(r.get("warehouse") or "").strip()]
    _t_inv = time.time() - _ta
    _tb = time.time()
    us = M.units(rows, merge_bc=False, with_bc=True,
                 grain=M.grain_of(channel, _m, _cfg),
                 drop_platform_b=(_m != "bbcc"))
    _t_units = time.time() - _tb
    _tc = time.time()
    if series is None:
        series = M.load(channel, dims=M.dims_needed(rows, channel, _m))
    _t_series = time.time() - _tc
    _td = time.time()
    p = M.periods(_cfg)
    inc = M.include_transit_default()
    summ, alerts = {}, []
    for u in us:
        dim = M.dim_of(u.get("kind"), u.get("warehouse"), u.get("warehouse_type"))
        ds = series.fused(u["sku"], u.get("barcode"), dim) if series is not None else 0.0
        v = M.judge(u, ds, p, channel, _m, include_transit=inc)
        _k = (str(u.get("kind")), str(u.get("warehouse_type") or ""))
        c = summ.get(_k)
        if c is None:
            c = summ[_k] = {"total": 0, "ok": 0, "low": 0, "out": 0, "idle": 0, "paused": 0,
                            "code_out": 0}
        c["total"] += 1
        c[v["state"]] = c.get(v["state"], 0) + 1
        # 码级复核(2026-11-07 P0): 与 dashboard._block_stock_low 的 `_code_out` 逐字同口径 ——
        #   只在"状态 ok/low"(合计看起来能卖)且多码单元里有码 <=0 时计 1。
        #   out 单元整盘都断, 码级不额外计数(否则同一件事数两遍)。
        if v["state"] in (M.ST_OK, M.ST_LOW) and M.code_risk(u)["code_out"]:
            c["code_out"] += 1
        if v["state"] in (M.ST_LOW, M.ST_OUT):
            alerts.append({"kind": _k[0], "wtype": _k[1],
                           "sku": str(u.get("sku") or ""), "barcode": str(u.get("barcode") or ""),
                           "warehouse": str(u.get("warehouse") or ""), "state": v["state"],
                           "avail": int(u.get("avail") or 0), "transit": int(u.get("transit") or 0),
                           "ds": float(v.get("ds") or 0), "line": float(v.get("line") or 0),
                           "cover": int(v.get("cover") or 0), "gap": float(v.get("gap") or 0),
                           "adj_dos": float(v.get("adj_dos") or 0)})
    return {"units": us, "tally": summ, "alerts": alerts, "series": series, "p": p, "inc": inc,
            # 分段耗时: 重建慢时先看"是读库慢、构单元慢、还是判定循环慢", 而不是只看一个总数
            "t": {"inv": _t_inv, "units": _t_units, "series": _t_series,
                  "loop": time.time() - _td}}


def _validate(channel, mode, sc):
    """发布前自校验 —— **不通过就不切换**, 而不是发布后再对账。

    对账在事后发生时, 用户已经看过那个错的数了; 而且"卡片 3823 / 点开 3822"这种
    一致地错最难发现(两边都少同一个单元, 对不上才怪)。
    """
    errs = []
    summ, alerts, us = sc["tally"], sc["alerts"], sc["units"]
    _n = sum(c["total"] for c in summ.values())
    if _n != len(us):
        errs.append("单元总数不符 %d != %d" % (_n, len(us)))
    for _k, c in summ.items():
        if c["ok"] + c["low"] + c["out"] + c["idle"] + c["paused"] != c["total"]:
            errs.append("状态分布不自洽 %s" % (_k,))
    # 独立路径复核: 同一批 units 再走一遍 metrics.tally()
    #   本模块的循环与 tally 是两段代码, 对上才说明"记账没错", 而不是同一个函数自己证明自己。
    try:
        ref = M.tally(us, sc["series"], channel, mode, metric="fused",
                      include_transit=sc["inc"], p=sc["p"])
        for _k, rc in ref.items():
            # code_out 是本模块在 tally 之外多记的"码级复核"计数, 不属于分档口径,
            #   复核时只比六个分档键(其余逐项相等才算过)。
            _mine = {kk: vv for kk, vv in (summ.get(_k) or {}).items() if kk != "code_out"}
            if rc != _mine:
                errs.append("tally 复核不一致 %s: %s != %s" % (_k, rc, _mine))
        if set(ref) != set(summ):
            errs.append("桶集合不一致 %s" % (set(ref) ^ set(summ),))
    except Exception as _e:
        errs.append("tally 复核异常 %s" % _e)
    # 异常行数: 明细表里每个桶的行数必须等于 low+out
    _cnt = {}
    for a in alerts:
        _k = (a["kind"], a["wtype"])
        _cnt[_k] = _cnt.get(_k, 0) + 1
    for _k, c in summ.items():
        if _cnt.get(_k, 0) != c["low"] + c["out"]:
            errs.append("异常行数不符 %s: %d != %d" % (_k, _cnt.get(_k, 0), c["low"] + c["out"]))
    return errs


def _mark_stale(channel, mode, note):
    """重建失败留痕 —— 只置 stale, **不改 fp**: 改了 fp 会让旧 gen 被当成新版本读出去。

    `built_at` 记的是"上次尝试时间", 与 `build()` 的 10 分钟退避配合使用:
    否则校验一直不过时, 每个读请求都会再起一次 19s 的重建线程(烧 RU 且无收益)。
    """
    try:
        execute("INSERT INTO unit_state_head(channel,mode,gen,fp,units,alerts,stale,note,built_at) "
                "VALUES(%s,%s,0,'',0,0,1,%s,NOW(6)) "
                "ON DUPLICATE KEY UPDATE stale=1, note=VALUES(note), built_at=VALUES(built_at)",
                [channel, mode, str(note or "")[:240]])
    except Exception as _e:
        try_err("unit_store", "重建失败留痕降级", _e)


def _stale_recent(channel, mode):
    """上次重建失败是否还在退避窗口内（比较由 DB 做, 避开 Python/DB 时区差）"""
    _sql = ("SELECT 1 AS x FROM unit_state_head WHERE channel=%s AND mode=%s "
            "AND stale=1 AND built_at > NOW(6) - INTERVAL %d SECOND" % int(_STALE_BACKOFF))
    try:
        return bool(one(_sql, [channel, mode]))
    except Exception:
        return False


def _risk_rows(channel, mode, inv_rows=None):
    """按 stock-risk 现有口径算一遍 → 扁平行(落 risk_snapshot)

    **不复制算法**: 直接调 `_stock_risk(legacy=True)` —— 它是唯一的计算入口。
    复制一份公式到本模块, 就是 §15.169 红线 D 说的"叠加成垃圾堆":
    以后改一处必漏另一处, 两张卡片的数会各自漂。
    重建在后台线程, 多花 4~5s 无感; 换来请求路径从"搬 21 万行"变成"读几百行"。
    """
    try:
        from routes.dashboard_stock_risk import _stock_risk
        p = _stock_risk(channel, full=1, legacy=True, inv_rows=inv_rows)
    except Exception as _e:
        try_err("unit_store", "risk 计算失败(%s/%s)" % (channel, mode), _e)
        return None
    rows = []
    for _d, _k, _t in _RISK_DIMS:
        # ord = 维度内展示序号: `_stock_risk` 已按 risk_sort_key 排好(见其 375 行), 这里
        #   只把名次落库。读侧 `ORDER BY ord LIMIT/OFFSET` 切出的第 1 页 + 第 2 页,
        #   与卡面 TOP 10 是**同一个序列** —— 不会因为 SQL collation 与 Python 码位序不同,
        #   出现"某行在两页里各一次、另一行永远翻不到"。
        for _i, it in enumerate(p.get(_k) or []):
            rows.append({
                "dim": _d, "ord": _i, "sku": str(it.get("sku") or "")[:80],
                "barcode": str(it.get("barcode") or "")[:40],
                "warehouse": str(it.get("warehouse") or "")[:80],
                "product_name": str(it.get("product_name") or "")[:255],
                "avail": int(it.get("available_qty") or 0),
                "ds": float(it.get("daily_sales") or 0),
                "adj_dos": float(it.get("days_to_empty") or 0),
                "level": str(it.get("level") or "")[:12],
                "accel": 1 if it.get("accel") else 0,
            })
    return rows


def _risk_stat(risk):
    """断货三维度计数 → "bc:663/54/24;c:0/0/0;own:12/3/4" (total/red/orange)

    计数必须与明细**同一次发布**写进去: 分开算就会出现"标题 663、翻到底 661"。
    """
    _b = {}
    for a in (risk or []):
        _d = a.get("dim")
        _s = _b.setdefault(_d, [0, 0, 0])
        _s[0] += 1
        if a.get("level") == "red":
            _s[1] += 1
        elif a.get("level") == "orange":
            _s[2] += 1
    return ";".join("%s:%d/%d/%d" % (d, _b[d][0], _b[d][1], _b[d][2])
                    for d in ("bc", "c", "own") if d in _b)


def _publish(channel, mode, fp, summ, alerts, n_units, risk=None, risk_fp="", timing=""):
    """gen+1 写入 → 校验已过 → head 一步切换 → 清 N-2 及更早"""
    _tp0 = time.time()
    h = head(channel, mode)
    gen = int((h or {}).get("gen") or 0) + 1
    execute("DELETE FROM unit_summary WHERE channel=%s AND mode=%s AND gen=%s", [channel, mode, gen])
    execute("DELETE FROM unit_alert WHERE channel=%s AND mode=%s AND gen=%s", [channel, mode, gen])
    execute("DELETE FROM risk_snapshot WHERE channel=%s AND mode=%s AND gen=%s", [channel, mode, gen])
    for (_kind, _wt), c in summ.items():
        execute("INSERT INTO unit_summary(channel,mode,gen,kind,wtype,total,ok,low,`out`,idle,paused,code_out) "
                "VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                [channel, mode, gen, _kind, _wt, c["total"], c["ok"], c["low"],
                 c["out"], c["idle"], c["paused"], c.get("code_out", 0)])
    for i in range(0, len(alerts), _CHUNK):
        part = alerts[i:i + _CHUNK]
        vals = ",".join(["(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"] * len(part))
        _p = []
        for a in part:
            # 2026-11-07 P0 修 bug: 原来列清单漏了 adj_dos(表里有、INSERT 没写),
            #   导致该列恒为默认 0 —— stock-risk 若改读这张表会拿到"可撑 0 天"。
            _p += [channel, mode, gen, a["kind"], a["sku"], a["barcode"], a["warehouse"],
                   a["state"], a["avail"], a["transit"], a["ds"], a["line"], a["cover"],
                   a["gap"], a.get("adj_dos", 0)]
        execute("INSERT INTO unit_alert(channel,mode,gen,kind,sku,barcode,warehouse,state,"
                "avail,transit,ds,line,cover,gap,adj_dos) VALUES" + vals, _p)
    # ── 断货三级(risk_snapshot): 与 unit 同一个 gen 一起发布 ──
    #   失败**只影响断货卡**(读侧 fp/gen 校验不过 → 退回现算, 正确但慢), 不阻断判定模型发布。
    #   risk=None 表示本轮没算成: 本 gen 无行 → 读侧读不到 → 现算。绝不给错数。
    try:
        if risk:
            for i in range(0, len(risk), _CHUNK):
                part = risk[i:i + _CHUNK]
                vals = ",".join(["(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"] * len(part))
                _p = []
                for a in part:
                    _p += [channel, mode, gen, a["dim"], a.get("ord", 0), a["sku"], a["barcode"],
                           a["warehouse"], a["product_name"], a["avail"], a["ds"], a["adj_dos"],
                           a["level"], a["accel"]]
                execute("INSERT INTO risk_snapshot(channel,mode,gen,dim,ord,sku,barcode,warehouse,"
                        "product_name,avail,ds,adj_dos,level,accel) VALUES" + vals, _p)
    except Exception as _e:
        try_err("unit_store", "risk 发布失败(断货卡退回现算)", _e)
    # ── 唯一切换点 ──
    #   risk_rows: -1 = 本轮断货快照没算成 → 读侧退回现算(宁慢不错)。
    _timing = "%s,publish=%.1f" % (str(timing or ""), time.time() - _tp0)
    execute("INSERT INTO unit_state_head(channel,mode,gen,fp,units,alerts,risk_rows,risk_fp,"
            "timing,risk_stat,stale,note,built_at) "
            "VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,0,'ok',NOW(6)) "
            "ON DUPLICATE KEY UPDATE gen=VALUES(gen), fp=VALUES(fp), units=VALUES(units), "
            "alerts=VALUES(alerts), risk_rows=VALUES(risk_rows), risk_fp=VALUES(risk_fp), "
            "timing=VALUES(timing), risk_stat=VALUES(risk_stat), stale=0, note='ok', "
            "built_at=VALUES(built_at)",
            [channel, mode, gen, fp, n_units, len(alerts),
             -1 if risk is None else len(risk), str(risk_fp or ""), _timing[:255],
             _risk_stat(risk) if risk else ""])
    execute("DELETE FROM unit_summary WHERE channel=%s AND mode=%s AND gen<%s",
            [channel, mode, gen - 1])
    execute("DELETE FROM risk_snapshot WHERE channel=%s AND mode=%s AND gen<%s",
            [channel, mode, gen - 1])
    execute("DELETE FROM unit_alert WHERE channel=%s AND mode=%s AND gen<%s",
            [channel, mode, gen - 1])
    return gen


def build(channel, mode=None, inv_rows=None, force=False):
    """构建并发布一个 (channel, mode) 的判定快照。幂等: 同一 fp 重复执行结果相同"""
    _m = M.mode_of(channel, mode)
    fp = fp_now(channel, _m)
    if not fp:
        return {"ok": False, "error": "fp_unavailable"}
    _rfp = fp_risk_now(channel, _m)
    h = head(channel, _m)
    # 「新鲜」要两个指纹都对上: unit(fp) 与 risk(risk_fp, 多含 suppliers)。
    #   只看 unit fp 会漏掉"供应商评分改了 → 断货卡的可撑天数该变但没变"。
    if (not force and h and str(h.get("fp") or "") == fp
            and str(h.get("risk_fp") or "") == _rfp
            and not int(h.get("stale") or 0)):
        return {"ok": True, "skipped": "fresh", "gen": int(h.get("gen") or 0)}
    # 上次失败后退避 10 分钟 —— 否则校验一直不过时, 每个读请求都会再起一次重建线程
    #   比较放在 SQL 里: `built_at` 是 DB 会话时区(NOW(6)), Python 侧 datetime 是 naive,
    #   拿 `.timestamp()` 比会按本地时区解释 → 差 8 小时 → 退避永远成立(重建永久停摆)。
    if not force and h and int(h.get("stale") or 0) and _stale_recent(channel, _m):
        return {"ok": False, "skipped": "backoff"}
    _k = (str(channel), _m)
    _now = time.time()
    with _LOCK:
        _last = _LAST.get(_k)
        if not force and _last and _last[1] == fp and _now - _last[0] < _COOLDOWN:
            return {"ok": True, "skipped": "cooldown"}
        _LAST[_k] = (_now, fp)
    _t0 = time.time()
    _t_read = 0.0
    try:
        # 一次读全量(10 万行), scan 与 risk 共用 —— 少读一趟
        _tr = time.time()
        _rows = inv_rows if inv_rows is not None else _inv_rows(channel)
        _t_read = time.time() - _tr
        sc = scan(channel, _m, inv_rows=_rows)
    except Exception as _e:
        _mark_stale(channel, _m, "scan 异常: %s" % _e)
        try_err("unit_store", "重建扫描失败(%s/%s)" % (channel, _m), _e)
        return {"ok": False, "error": "scan"}
    # scan 段不含"读库"(单列在 read): 否则细分里的 inv=0.0 会让人以为读库不要钱 ——
    #   实测这 10 万行从 TiDB 搬进 Python 是重建里最大的一块(7s 量级)。
    _t_scan = time.time() - _t0 - _t_read
    errs = _validate(channel, _m, sc)
    _t_val = time.time() - _t0 - _t_scan
    if errs:
        _mark_stale(channel, _m, "校验未通过: " + "; ".join(errs))
        try_err("unit_store", "重建校验未通过(%s/%s), 已保留旧版本" % (channel, _m),
                Exception("; ".join(errs)[:300]))
        return {"ok": False, "error": "validate", "detail": errs[:5]}
    # 断货三级快照: 放在校验通过之后 —— 校验不过要退回旧版本, 没必要为它白烧 4~5s。
    #   它是**同一次重建的副产品**, 不是第二个模型: 数据域/粒度/配置与判定同源, 天然同版本。
    _t_r0 = time.time()
    _risk = _risk_rows(channel, _m, inv_rows=_rows)
    _t_risk = time.time() - _t_r0
    try:
        # 分段耗时落 head: 重建 30s+ 却只有一个总数时, "优化"只能靠猜。
        #   scan(取数+判定) / validate(独立复核) / risk(断货快照) / publish(写库, 由 _publish 自记)
        _st = sc.get("t") or {}
        _timing = ("read=%.1f,scan=%.1f(units=%.1f,series=%.1f,loop=%.1f),validate=%.1f,"
                   "risk=%.1f,units=%d,alerts=%d") % (
            _t_read, _t_scan, _st.get("units", 0), _st.get("series", 0),
            _st.get("loop", 0), _t_val, _t_risk, len(sc["units"]), len(sc["alerts"]))
        gen = _publish(channel, _m, fp, sc["tally"], sc["alerts"], len(sc["units"]),
                       risk=_risk, risk_fp=_rfp, timing=_timing)
    except Exception as _e:
        _mark_stale(channel, _m, "发布异常: %s" % _e)
        try_err("unit_store", "重建发布失败(%s/%s)" % (channel, _m), _e)
        return {"ok": False, "error": "publish"}
    return {"ok": True, "gen": gen, "units": len(sc["units"]), "alerts": len(sc["alerts"]),
            "risk": len(_risk or []), "elapsed": round(time.time() - _t0, 2),
            "timing": _timing}


# ── 触发 ────────────────────────────────────────────────────────
def _channels():
    try:
        return [str(r.get("code")) for r in query("SELECT code FROM channels WHERE enabled=1")
                if r.get("code")]
    except Exception:
        return []


def _ensure_all(force=False):
    """只为"已开启读"的渠道重建 —— 关闭态不必付这份算力(要建就显式 build(force=True))"""
    for _ch in _channels():
        try:
            _m = M.mode_of(_ch)
            _h = head(_ch, _m)
            if not _h or not int(_h.get("enabled") or 0):
                continue
            build(_ch, _m, force=force)
        except Exception as _e:
            try_err("unit_store", "重建失败(%s)" % _ch, _e)


def _dispatch_rebuilds():
    """遍历已开启读的渠道, 逐个走分舱单飞后台补建(调用本身已在后台线程)"""
    for _ch in _channels():
        try:
            _m = M.mode_of(_ch)
            _h = head(_ch, _m)
            if not _h or not int(_h.get("enabled") or 0):
                continue
            submit_rebuild(_ch, _m)
        except Exception as _e:
            try_err("unit_store", "重建失败(%s)" % _ch, _e)


def ensure_async(force=False):
    """写操作后/读未命中时后台重建 —— 不在响应路径上等它

    2026-11-07 P0(§15.178): 默认路径改为复用 list_store 的分舱单飞
    (db.heavy 全局预算 2s 快速失败 + 同 (channel,mode) 去重, 红线 2/4/5) ——
    不再为每个渠道起裸线程直算全量(那会和读路径的重建互相抢 GIL/RU)。
    `force=True`(手动强制全量)保留原全渠道线程语义, 仅供诊断/显式重建用。
    """
    try:
        if force:
            _t = threading.Thread(target=_ensure_all, args=(True,), daemon=True)
        else:
            _t = threading.Thread(target=_dispatch_rebuilds, daemon=True)
        _t.start()
        return True
    except Exception as _e:
        try_err("unit_store", "重建线程启动降级", _e)
        return False


def _cold_stats():
    """与 list_store 共用的全局分舱单飞计数器快照(status 观测用, 不另造第二套统计)"""
    try:
        from core import list_store as _LS
        return dict(getattr(_LS, "_STATS", {}), inflight=len(getattr(_LS, "_FLIGHTS", {})),
                    unit_swr_served=_SWR_SERVED["served"])
    except Exception:
        return {"unit_swr_served": _SWR_SERVED["served"]}


def status(channel, mode=None):
    """诊断口（/dashboard/unit-state）—— 四维逐项可查, 不靠猜"""
    _m = M.mode_of(channel, mode)
    h = head(channel, _m) or {}
    _fp = fp_now(channel, _m)
    _t = tally_of(channel, _m)
    _risk_rows = 0
    try:
        if int(h.get("gen") or 0):
            _r = one("SELECT COUNT(*) AS n FROM risk_snapshot WHERE channel=%s AND mode=%s AND gen=%s",
                     [channel, _m, int(h.get("gen") or 0)])
            _risk_rows = int((_r or {}).get("n") or 0)
    except Exception:
        _risk_rows = -1
    _rfp = fp_risk_now(channel, _m)
    return {"channel": channel, "mode": _m, "read_enabled": read_enabled(),
            "enabled": int(h.get("enabled") or 0),
            "gen": int(h.get("gen") or 0), "units": int(h.get("units") or 0),
            "alerts": int(h.get("alerts") or 0), "stale": int(h.get("stale") or 0),
            "note": h.get("note") or "", "built_at": str(h.get("built_at") or ""),
            # 上一轮重建的分段耗时(scan/validate/risk/publish) —— 重建慢时先看这里, 再谈优化
            "timing": str(h.get("timing") or ""),
            # 断货三维度计数(物化) —— 空 = 该 gen 没写, 读侧会退回 GROUP BY(慢但不影响正确性)
            "risk_stat": str(h.get("risk_stat") or ""),
            "fp_head": h.get("fp") or "", "fp_now": _fp,
            "fp_match": bool(_fp) and str(h.get("fp") or "") == _fp,
            "available": _t is not None, "buckets": len(_t or {}),
            # 断货三级快照(独立开关/独立表): risk_rows 是 head 记录的本轮产出数(-1=没算成),
            #   risk_rows_actual 是表里实际行数 —— 两者不等说明发布没写完(该报警)。
            "risk_enabled": int(h.get("risk_enabled") or 0),
            "risk_rows": int(h.get("risk_rows", -1)),
            "risk_rows_actual": _risk_rows,
            "risk_fp_match": bool(_rfp) and str(h.get("risk_fp") or "") == _rfp,
            # 冷算治理观测(§15.178): 与 list_store 共用的全局分舱单飞计数器 ——
            #   started/dedup/done/failed/busy + 在途 inflight。失败/繁忙在本页可查, 不靠猜。
            "cold": _cold_stats()}
