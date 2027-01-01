"""账期(月结)核心: 期初结转 / 结账 / 批次月初余额月末时点重建

口径(2026-11-04 用户定案, 甲方案):
  · 本月期初 = 上月期末(月末 23:59:59 的结存) —— 会计等价, 不是反推
  · 可用 = 期初 + 本月入库 − 本月出库(自有仓按计算来; 平台仓/B仓仍以导出为准)
  · 某期没结(数据没导全) → 重算窗口自动从最近已结账月末起算, 结果是真值, 不是兜底
  · 批次月初余额必须**带日期**(batch_opening), 否则上月批次退化成无日期期初批次,
    指定批次出库全部命中不了, 只能降级 FIFO
  · 自动结账: 每月 1 号; 数据不齐 → 拒绝结账并留痕, 绝不结假账

只有自有仓(own)走账期; 平台仓/B仓由后台导出即权威, 不进本模块。
"""
from db import query, one, execute, executemany

from core.clock import now_cn, month_bounds_cn

# 走账期的仓型(与 cleanse_write.SELF_WAREHOUSE_TYPES 同一语义; 这里只用于默认值, 不复制真源)
OWN_WT = "own"
STATUS_BOOTSTRAP = "bootstrap"   # 尚未结过账: 起算日为空 → 重算走全期(首次建账)
STATUS_CLOSED = "closed"         # 该账期已结, begin_date = 该期 1 号
STATUS_BLOCKED = "blocked"       # 该账期结账被体检/链条拒绝, period 记的是被拒账期, 不是已结账期
# 结账容差: 流水最后一天与账期末尾相差不超过 N 天视为"导全"(月末两天常无出入库)
CLOSE_TOLERANCE_DAYS = 2


# ── 账期字符串工具(纯函数, 便于单测) ──────────────────────────────────────

def period_of(dt=None):
    """北京时间日期 → 'YYYY-MM'"""
    return (dt or now_cn()).strftime("%Y-%m")


def shift_period(period, n):
    """账期前后平移 n 个月; 入参非法返回 ''"""
    try:
        y, m = int(period[:4]), int(period[5:7])
    except (ValueError, TypeError):
        return ""
    idx = (y * 12 + (m - 1)) + int(n)
    return "%04d-%02d" % (idx // 12, idx % 12 + 1)


def period_bounds(period):
    """'YYYY-MM' → (期初日, 期末日) 字符串; 非法返回 ('', '')"""
    import calendar
    try:
        y, m = int(period[:4]), int(period[5:7])
        last = calendar.monthrange(y, m)[1]
    except (ValueError, TypeError):
        return "", ""
    return "%s-01" % period, "%s-%02d" % (period, last)


def period_days(period):
    """该账期的自然月天数(28/29/30/31); 非法返回 0"""
    a, b = period_bounds(period)
    if not a:
        return 0
    return int(b[-2:])


def period_bounds_excl(period):
    """'YYYY-MM' → (期初日, **下月 1 日**) —— 右开区间

    流水表的时间列是 DATETIME。写 `inbound_date <= '2026-10-31'` 只会覆盖到
    10-31 00:00:00, **整天的流水被静默丢掉**: 实测 2026-10-31 当天就有
    19,405 入库 / 23,704 出库, 结账期末因此少 42,809。所以统一用
    `>= 期初日 AND < 下月 1 日`, 不依赖当日最后一秒的精度写法。
    """
    start, _ = period_bounds(period)
    nxt = shift_period(period, 1)
    if not start or not nxt:
        return "", ""
    return start, "%s-01" % nxt


def elapsed_days(period):
    """该账期**已过**的自然日数 —— 当月未满时算周转必须用它, 否则分母只有几天出库、
    分子却乘整月天数, 周转虚高数倍(11-04 用 4 天出库配 30 天, 实测虚高约 7 倍)。

    · 已过去的账期 → 整月天数
    · 当前账期 → 今天是几号
    · 未来账期 → 0
    """
    cur = period_of()
    if period < cur:
        return period_days(period)
    if period > cur:
        return 0
    return now_cn().day


def is_current(period):
    return period == period_of()


# ── 账期状态(每 渠道×仓型 一行) ────────────────────────────────────────────

def state_get(channel, warehouse_type=OWN_WT):
    """读账期状态; 无记录时返回内存默认值(不写库 —— 首次建账前不需要任何写入)

    表还没建(冷启动先于 ensure_schema)时同样返回默认值: 重算链路的入口不能因为
    一张新表没就绪就整体挂掉, 此时等价于"尚未建账", 走全期窗口, 是正确降级。
    """
    try:
        row = one("SELECT period, status, begin_date, reason, rows_count, closed_at "
                  "FROM ledger_state WHERE channel=%s AND warehouse_type=%s",
                  [channel, warehouse_type])
    except Exception:
        row = None
    if row:
        return {"period": str(row.get("period") or ""),
                "status": str(row.get("status") or STATUS_BOOTSTRAP),
                "begin_date": str(row.get("begin_date") or ""),
                "reason": str(row.get("reason") or ""),
                "rows": int(row.get("rows_count") or 0),
                "closed_at": str(row.get("closed_at") or "")}
    # period 必须是空串: 它的语义是「**已结账**的账期」, 不是「当前账期」。
    #   这里曾返回 period_of(), 后果是首次结账时链条判断看到 period=当月,
    #   误认为"已经结到当月了", 于是把上一期当成跳期拒绝 —— 建账第一步就卡死
    #   (2026-11-05 线上实证: 结 2026-10 被拒「请先结上月 2026-09」)。
    #   需要"当前账期"的调用方走 current_period(), 那里以 status==CLOSED 为准。
    return {"period": "", "status": STATUS_BOOTSTRAP, "begin_date": "",
            "reason": "", "rows": 0, "closed_at": ""}


def state_presentation(st):
    """账期状态 → 对外呈现字段(单一真源, 路由层不许再自行拼)。

    ledger_state.period 的语义随 status 变: closed 时是已结账期, blocked 时是
    被拒账期(链条判断靠它防跳期), bootstrap 时为空。closed_at 同理: _set_state
    每次写状态都刷 NOW(), blocked 时它是被拒时刻, 不是结账时刻。呈现层若无条件
    把 period 命名 closed_period 输出, 读数方会把被拒月份读成"已结到该月"
    (2026-12-29 审计实证: 11 月 blocked, status 却报 closed_period=2026-11)。
    故 closed_* 只在真结账时给值, 被拒账期单列 blocked_period, 原始状态
    state_status/state_period 一并下发供读数方自判。
    """
    st = st or {}
    status = str(st.get("status") or STATUS_BOOTSTRAP)
    period = str(st.get("period") or "")
    return {
        "state_status": status,
        "state_period": period,
        "closed_period": period if status == STATUS_CLOSED else "",
        "blocked_period": period if status == STATUS_BLOCKED else "",
        "closed_at": str(st.get("closed_at") or "") if status == STATUS_CLOSED else "",
    }


def begin_date(channel, warehouse_type=OWN_WT):
    """重算窗口下界(含)。'' = 尚未建账 → 不限日期(首次建账走全期)

    这是"可用 = 期初 + Σ流水"里 Σ 的起点: 结过账就是本月 1 号,
    没结过就是空(全期), 所以某期漏结不会让数据变错, 只会让窗口变长。
    """
    return state_get(channel, warehouse_type).get("begin_date") or ""


def current_period(channel, warehouse_type=OWN_WT):
    """当前生效账期 = 最近已结账期的下一期(未结过则是本月)"""
    st = state_get(channel, warehouse_type)
    if st.get("status") == STATUS_CLOSED and st.get("period"):
        return shift_period(st["period"], 1) or period_of()
    return period_of()


def _set_state(channel, warehouse_type, period, status, begin, reason="", rows=0):
    execute("INSERT INTO ledger_state(channel, warehouse_type, period, status, begin_date, "
            "reason, rows_count, closed_at) VALUES(%s,%s,%s,%s,%s,%s,%s,NOW()) "
            "ON DUPLICATE KEY UPDATE period=VALUES(period), status=VALUES(status), "
            "begin_date=VALUES(begin_date), reason=VALUES(reason), rows_count=VALUES(rows_count), "
            "closed_at=NOW()",
            [channel, warehouse_type, period, status, begin, str(reason or "")[:500], int(rows)])


# ── 结账前体检: 上期流水到底导全了没有 ────────────────────────────────────

def close_check(period, channel, warehouse_type=OWN_WT):
    """返回 (ok, reason)。只读, 不写库 —— 给"自动结账"和"手动结账"共用

    判据: 入库/出库流水在该账期内的**最后一天**距期末不超过容差天数。
    宁可拒绝结账, 也不结一个缺两天流水的假账(期末会偏大, 且会结转进下月期初)。
    """
    start, end_x = period_bounds_excl(period)
    end = period_bounds(period)[1]
    if not start:
        return False, "账期格式非法: %s" % period
    if period >= period_of():
        return False, "账期 %s 尚未结束, 不能结账" % period
    for table, col, label in (("inbound_records", "inbound_date", "入库"),
                              ("outbound_records", "outbound_date", "出库")):
        try:
            row = one("SELECT MAX(%s) AS mx FROM %s WHERE channel=%%s AND %s >= %%s AND %s < %%s"
                      % (col, table, col, col), [channel, start, end_x]) or {}
        except Exception as e:
            return False, "体检失败(%s): %s" % (label, e)
        mx = str(row.get("mx") or "")[:10]
        if not mx:
            return False, "%s流水在 %s 一整月都没有数据" % (label, period)
        gap = _days_between(mx, end)
        if gap > CLOSE_TOLERANCE_DAYS:
            return False, ("%s流水只到 %s, 距期末 %s 还差 %d 天 —— 请先补导再结账"
                           % (label, mx, end, gap))
    return True, ""


def _days_between(a, b):
    """两个 YYYY-MM-DD 之间的天数(b - a); 解析失败返回 9999(视为不齐)"""
    from datetime import datetime
    try:
        return (datetime.strptime(b[:10], "%Y-%m-%d") - datetime.strptime(a[:10], "%Y-%m-%d")).days
    except (ValueError, TypeError):
        return 9999


# ── 结账主体 ──────────────────────────────────────────────────────────────

def _flow_agg(table, date_col, period, channel, wh_types):
    """按 五维(sku+69码+仓+仓型) 归集某账期流水; 返回 {(sku,bc,wh,wt): qty} + 无仓型兜底键

    日期用右开区间 `< 下月 1 日`: 见 period_bounds_excl 的说明(末日整天会被 `<=` 吞掉)。
    """
    start, end_x = period_bounds_excl(period)
    ph = ",".join(["%s"] * len(wh_types))
    rows = query("SELECT sku, COALESCE(barcode,'') AS bc, warehouse, "
                 "COALESCE(warehouse_type,'') AS wt, SUM(quantity) AS q "
                 "FROM `%s` WHERE channel=%%s "
                 "AND (COALESCE(warehouse_type,'')='' OR warehouse_type IN (%s)) "
                 "AND `%s` >= %%s AND `%s` < %%s "
                 "GROUP BY sku, bc, warehouse, wt" % (table, ph, date_col, date_col),
                 [channel] + list(wh_types) + [start, end_x]) or []
    out = {}
    for r in rows:
        out[(str(r.get("sku") or ""), str(r.get("bc") or ""),
             str(r.get("warehouse") or ""), str(r.get("wt") or ""))] = int(r.get("q") or 0)
    return out


def _net_before(channel, warehouse_type, start):
    """账期起点**之前**的累计净流水(入 − 出), key = (sku, 69码, 仓)

    只给首次建账(bootstrap)用。原因: `beginning_stock` 不是"上月期末", 而是
    **流水起点之前的基线**(可用 = 基线 + 全期流水 是系统恒等式, 实测吻合)。
    直接拿它当某个月期初, 会把"基线之后、该月之前"整段流水漏掉 ——
    实测 2026-10 会因此少 79,315(8 月 +10,565 / 9 月 +68,750)。
    """
    out = {}
    for table, col, sign in (("inbound_records", "inbound_date", 1),
                             ("outbound_records", "outbound_date", -1)):
        rows = query("SELECT sku, COALESCE(barcode,'') AS bc, warehouse, SUM(quantity) AS q "
                     "FROM `%s` WHERE channel=%%s AND `%s` < %%s "
                     "AND (COALESCE(warehouse_type,'')='' OR warehouse_type=%%s) "
                     "GROUP BY sku, bc, warehouse" % (table, col),
                     [channel, start, warehouse_type]) or []
        for r in rows:
            k = (str(r.get("sku") or ""), str(r.get("bc") or ""), str(r.get("warehouse") or ""))
            out[k] = out.get(k, 0) + sign * int(r.get("q") or 0)
    return out


def _pick(agg, sku, bc, wh, wt):
    """取某库存行的流水合计: 先四维精确, 再降级"流水未标仓型"(空串)那一档"""
    v = agg.get((sku, bc, wh, wt))
    if v is not None:
        return v
    return agg.get((sku, bc, wh, ""), 0)


def decide_begin_source(prev_keys, same_keys, inv_keys):
    """期初来源整月单源判定(纯函数): 返回 (source, missing_rows)

    设计锚点(0002): 期初只有一个来源——上月期末转结。账期行部分缺失时
    不许逐行混源(有行取转结、缺行取基线+0 静默拼), 整月退到同一来源并
    显式标记: prev 部分缺失 → computed_partial_prev, same 部分缺失 →
    computed_partial_same, 两者皆无 → computed(首建现算, 显式标记不冒充转结)。
    """
    inv = set(inv_keys)
    if prev_keys:
        missing = len(inv - set(prev_keys))
        return ("carryover", 0) if missing == 0 else ("computed_partial_prev", missing)
    if same_keys:
        missing = len(inv - set(same_keys))
        return ("stored", 0) if missing == 0 else ("computed_partial_same", missing)
    return "computed", 0


def blocked_begin_date(st):
    """结账被拒时保留的 begin_date: blocked 只记被拒账期与原因, 不得抹空
    起算日——真结过账后抹空会让可用窗口退回全期、与已回写的期初双算。"""
    return str((st or {}).get("begin_date") or "")


def build_rows(period, channel, warehouse_type=OWN_WT):
    """算出该账期每一行的 期初/入/出/期末(**真只读, 不写库**), 供 dry-run 与结账共用

    期初整月单源(decide_begin_source):
      carryover  上月账期行齐全 → inventory_month 上期 end_qty 转结(会计等价)
      stored     本期账期行齐全(重结/补跑) → 本期已存 begin_qty(重跑幂等)
      computed*  无/部分账期行 → 基线现算 = beginning_stock + 账期前净流水,
                 显式标记现算来源, 不冒充转结; 部分缺失整月同源不逐行混。
    基线单源 = beginning_stock(可用重算同列): 原 ledger_base 冻结副本已退役
    (2026-12-29 §15.248: 校准/导入只改 beginning_stock、冻结列不跟随, 两轨
    基线差 480; 存量差对齐到 beginning_stock——它是可用轨真值, 校准/导入是
    事实变更, 冻结列只是过期抄本)。实盘校准(adj)仍逐行覆盖, 那是设计层。
    """
    start, _end = period_bounds(period)
    prev = shift_period(period, -1)
    ins = _flow_agg("inbound_records", "inbound_date", period, channel, [warehouse_type])
    outs = _flow_agg("outbound_records", "outbound_date", period, channel, [warehouse_type])
    prev_end = {}
    if prev:
        for r in query("SELECT sku, barcode, warehouse, end_qty FROM inventory_month "
                       "WHERE period=%s AND channel=%s AND warehouse_type=%s",
                       [prev, channel, warehouse_type]) or []:
            prev_end[(str(r.get("sku") or ""), str(r.get("barcode") or ""),
                      str(r.get("warehouse") or ""))] = int(r.get("end_qty") or 0)
    same_begin = {}
    if not prev_end:
        for r in query("SELECT sku, barcode, warehouse, begin_qty FROM inventory_month "
                       "WHERE period=%s AND channel=%s AND warehouse_type=%s",
                       [period, channel, warehouse_type]) or []:
            same_begin[(str(r.get("sku") or ""), str(r.get("barcode") or ""),
                        str(r.get("warehouse") or ""))] = int(r.get("begin_qty") or 0)
    inv_rows = query("SELECT id, sku, COALESCE(barcode,'') AS bc, warehouse, "
                     "COALESCE(beginning_stock, 0) AS base FROM inventory "
                     "WHERE channel=%s AND warehouse_type=%s "
                     "AND (deleted_at IS NULL OR deleted_at='')",
                     [channel, warehouse_type]) or []
    inv_keys = [(str(r.get("sku") or ""), str(r.get("bc") or ""),
                 str(r.get("warehouse") or "")) for r in inv_rows]
    source, missing = decide_begin_source(prev_end.keys(), same_begin.keys(), inv_keys)
    boot_net = _net_before(channel, warehouse_type, start) if source.startswith("computed") else {}
    # ⓪ 本期期初被实盘校准过 → 校准值优先(2026-11-05 用户定案: 实盘是最终量)
    try:
        from core.ledger_adj import begin_map as _begin_map
        adj_beg = _begin_map(period, channel, warehouse_type)
    except Exception:
        adj_beg = {}
    rows = []
    for r, k3 in zip(inv_rows, inv_keys):
        sku, bc, wh = k3
        if k3 in adj_beg:
            beg = adj_beg[k3]
            src = "import"
        elif source == "carryover":
            beg = prev_end[k3]
            src = "derived"
        elif source == "stored":
            beg = same_begin[k3]
            src = "derived"
        else:
            beg = int(r.get("base") or 0) + boot_net.get(k3, 0)
            src = "derived"
        mi = _pick(ins, sku, bc, wh, warehouse_type)
        mo = _pick(outs, sku, bc, wh, warehouse_type)
        rows.append({"id": r.get("id"), "sku": sku, "barcode": bc, "warehouse": wh,
                     "begin": beg, "in": mi, "out": mo, "end": beg + mi - mo,
                     "src": src})
    orphan = _orphan_count(ins, outs, rows)
    return {"period": period, "start": start, "rows": rows, "orphan": orphan,
            "begin_source": source, "begin_missing_rows": missing,
            "beg": sum(x["begin"] for x in rows), "in": sum(x["in"] for x in rows),
            "out": sum(x["out"] for x in rows), "end": sum(x["end"] for x in rows)}


def _orphan_count(ins, outs, rows):
    """流水侧存在、库存侧没有的 五维键数量(说明有流水挂在不存在的库存行上)"""
    have = {(x["sku"], x["barcode"], x["warehouse"]) for x in rows}
    keys = {k[:3] for k in list(ins.keys()) + list(outs.keys()) if k[0]}
    return len([k for k in keys if k not in have])


def _write_month(period, channel, warehouse_type, rows):
    """UPSERT 账期行(同账期重复结账 = 覆盖, 永不累加)

    src 逐行写: 期初来自实盘校准的行标 'import' —— 报表/对账要能区分
    「这期期初是结转来的」和「这期期初是盘出来的」, 而不是统统标 derived。
    """
    if not rows:
        return 0
    args = [(period, channel, warehouse_type, x["sku"], x["barcode"], x["warehouse"],
             int(x["begin"]), int(x["in"]), int(x["out"]), int(x["end"]),
             str(x.get("src") or "derived"), period_bounds(period)[1]) for x in rows]
    # 分块 500 行: pymysql executemany 把 INSERT 改写成单条多值语句,
    # 10100 行一条 = 13 万参数巨型 SQL, TiDB 解析/执行超 Makers 120 秒
    # (2027-01-01 §15.255 后重结仍 504 实证); 分块后约 20 条, 语义等价。
    for j in range(0, len(args), 500):
        executemany("INSERT INTO inventory_month(period, channel, warehouse_type, sku, barcode, "
                    "warehouse, begin_qty, in_qty, out_qty, end_qty, src, closed, as_of) "
                    "VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,1,%s) "
                    "ON DUPLICATE KEY UPDATE begin_qty=VALUES(begin_qty), in_qty=VALUES(in_qty), "
                    "out_qty=VALUES(out_qty), end_qty=VALUES(end_qty), src=VALUES(src), "
                    "closed=VALUES(closed), as_of=VALUES(as_of), updated_at=NOW()",
                    args[j:j + 500])
    return len(args)


def _apply_to_inventory(rows):
    """结账结果回写 inventory: 期末成为下期期初(beginning_stock)

    **只写 beginning_stock**:
      · 不写 available_qty —— 可用永远由重算得出(用户定案"可用按计算来"), 这里落期初,
        重算用 `beginning_stock + Σ流水(>= begin_date)` 得到可用, 避免两套数。
      · 不写 month_inbound/month_outbound —— 它们是"**当月**滚动值", 而结账写的是
        **结账月**的量。写了就让下个月页面显示上个月的入/出(2026-11-05 线上实证:
        11 月页出现 10 月的 357,637/233,985), 周转随之全错。当月量由流水现算。
    """
    args = [(int(x["end"]), x["id"]) for x in rows]
    if not args:
        return 0
    # 分块 CASE 批量: pymysql executemany 对 UPDATE 逐行往返, 10100 行在
    # TiDB 延迟下超 Makers 120 秒请求上限(2027-01-01 重结 504 实证);
    # 500 行一块一条 SQL, 往返降到约 20 次, 语义逐行等价。
    for j in range(0, len(args), 500):
        chunk = args[j:j + 500]
        case = " ".join("WHEN %s THEN %s" for _ in chunk)
        ids = ",".join("%s" for _ in chunk)
        params = []
        for end_qty, rid in chunk:
            params += [rid, end_qty]
        params += [rid for _end, rid in chunk]
        execute("UPDATE inventory SET beginning_stock=CASE id %s END "
                "WHERE id IN (%s)" % (case, ids), params)
    return len(args)


def freeze_batches(period_next, channel, warehouse_type=OWN_WT):
    """按结账期**月末时点**重建下期 batch_opening(带日期), 供下月批次池起算

    旧实现切执行时刻的 batches 当前余额(2026-12-30 §15.250 根治): 设计假设次月
    1 号准时结账, 迟结(如 11 月账 12-29 补结)时切片含下月入/出流水, 与期初的
    月末口径错位——下月流水在批次轨被算两遍(月初池含它, 重建又叠一次)。

    现按真实批次流水重建月末池, 与执行时刻无关(迟结 ≡ 准时结):
      · 池起点 = batch_opening[结账期](月初余额, 实盘校准已由 ledger_adj 同步
        调整该表, 故 Σ池起点 = 结账期期初);
      · 首建(从未结账、无月初池、无校准)无 batch_opening 可用 → beginning_stock
        无日期期初为起点, 流水窗口放宽到月末之前全期——与 build_rows 的 computed
        期初(基线 + 账期前净流水)同源, 账期前批次构成来自真实入库行, 不拿期初
        数值反推凑批次;
      · 叠加窗口 [月初, 下月初) 入库批次, 出库按既有分配机制扣减
        (routes.cleanse_write._allocate_to_batches: 精确优先 + FEFO/FIFO 降级,
        与 _rebuild_own_batches 同一机制不复制第二套), 余量聚合写入下期。
    准时结等价性: 准时结时 batches 本就是 _rebuild_own_batches(begin_date=月初)
    的产物(同池起点 + 同窗口流水 + 同分配), 本函数重算同一池, 聚合后与旧切片
    逐键相等; 迟结时旧切片多含下月流水, 本函数窗口右开到下月初, 天然排除。
    Σ余量 = 期初 + 窗口入 − 窗口出 = 结账期末, 月初批次轨与库存轨两轨相等
    (超卖/负批次等异常形态与重建同口径暴露, 不在此另行抹平)。
    来源判定整月单源: 有月初池行 / 已建账(state.period 非空, 月初池可 legit
    为空) / 本期有实盘校准 → 认 batch_opening[结账期]; 皆无才是首建基线路径。
    """
    period = shift_period(period_next, -1)
    if not period_next or not period:
        return 0
    from routes.cleanse_write import _allocate_to_batches
    start, end_x = period_bounds_excl(period)
    opening = query("SELECT sku, COALESCE(barcode,'') AS bc, warehouse, "
                    "COALESCE(prod_date,'') AS pd, COALESCE(exp_date,'') AS ed, qty "
                    "FROM batch_opening WHERE period=%s AND channel=%s AND warehouse_type=%s",
                    [period, channel, warehouse_type]) or []
    try:
        adj = one("SELECT COUNT(*) AS c FROM ledger_begin_adj "
                  "WHERE period=%s AND channel=%s AND warehouse_type=%s",
                  [period, channel, warehouse_type]) or {}
    except Exception:
        adj = {}   # 校准表未就绪等价于无校准, 与 begin_map 的降级口径一致
    use_opening = bool(opening) or bool(state_get(channel, warehouse_type).get("period")) \
        or int(adj.get("c") or 0) > 0
    # 期初基线(首建池起点) + 库存仓集合; 与 _rebuild_own_batches 同口径不滤 deleted
    beg_map = {}
    for r in query("SELECT sku, COALESCE(barcode,'') AS bc, warehouse, "
                   "COALESCE(beginning_stock,0) AS b FROM inventory "
                   "WHERE channel=%s AND warehouse_type=%s",
                   [channel, warehouse_type]) or []:
        beg_map[(str(r.get("sku") or ""), str(r.get("bc") or ""),
                 str(r.get("warehouse") or ""))] = int(r.get("b") or 0)
    # 入库批次行: 窗口右开到下月初(迟结不含下月流水); 首建放宽下界收账期前批次。
    #   仓过滤与重建同源: 只认库存表里自有仓的仓名, 流水挂在不存在仓上不进池。
    _lo_in = " AND inbound_date >= %s" if use_opening else ""
    _lo_out = " AND outbound_date >= %s" if use_opening else ""
    ins = query("SELECT sku, barcode, warehouse, prod_date, exp_date, quantity "
                "FROM inbound_records WHERE channel=%s "
                "AND (COALESCE(warehouse_type,'')='' OR warehouse_type=%s)" + _lo_in +
                " AND inbound_date < %s "
                "AND warehouse IN (SELECT DISTINCT warehouse FROM inventory "
                "WHERE channel=%s AND warehouse_type=%s) "
                "ORDER BY CASE WHEN prod_date='' THEN 1 ELSE 0 END, prod_date, id",
                [channel, warehouse_type] + ([start] if use_opening else [])
                + [end_x, channel, warehouse_type]) or []
    outs_exact, outs_noexp = {}, {}
    for r in query("SELECT sku, barcode, warehouse, prod_date, exp_date, "
                   "SUM(quantity) AS q FROM outbound_records WHERE channel=%s "
                   "AND (COALESCE(warehouse_type,'')='' OR warehouse_type=%s)" + _lo_out +
                   " AND outbound_date < %s "
                   "GROUP BY sku, barcode, warehouse, prod_date, exp_date",
                   [channel, warehouse_type] + ([start] if use_opening else [])
                   + [end_x]) or []:
        gk = (str(r.get("sku") or ""), str(r.get("barcode") or "").strip(),
              str(r.get("warehouse") or "").strip())
        pd, ed = str(r.get("prod_date") or "")[:10], str(r.get("exp_date") or "")[:10]
        if pd or ed:
            d = outs_exact.setdefault(gk, {})
            d[(pd, ed)] = d.get((pd, ed), 0) + int(r.get("q") or 0)
        else:
            outs_noexp[gk] = outs_noexp.get(gk, 0) + int(r.get("q") or 0)
    # 是否做效期管理(按渠道取, '' 渠道历史行排前、渠道行覆盖, 与重建同语义)
    em_map = {}
    for r in query("SELECT sku, COALESCE(expiry_managed,'') AS em FROM products "
                   "WHERE channel=%s OR COALESCE(channel,'')='' ORDER BY channel",
                   [channel]) or []:
        em_map[str(r.get("sku") or "")] = str(r.get("em") or "")
    open_map = {}
    for r in opening:
        open_map.setdefault((str(r.get("sku") or ""), str(r.get("bc") or ""),
                             str(r.get("warehouse") or "")), []).append(
            {"quantity": int(r.get("qty") or 0), "prod_date": str(r.get("pd") or ""),
             "exp_date": str(r.get("ed") or ""), "_opening": True})
    by_key = {}
    for r in ins:
        by_key.setdefault((str(r.get("sku") or ""),
                           str(r.get("barcode") or "").strip(),
                           str(r.get("warehouse") or "")), []).append(
            {"quantity": int(r.get("quantity") or 0),
             "prod_date": str(r.get("prod_date") or ""),
             "exp_date": str(r.get("exp_date") or "")})
    for k, b0 in beg_map.items():
        if b0 > 0:
            by_key.setdefault(k, [])
    for k in open_map:
        by_key.setdefault(k, [])
    # 余量按批次键聚合: batch_opening 以批次键为主键, 同键多行(多次入库)相加
    #   即一个批次余额, 不聚合会撞 PRIMARY(2026-11-05 线上 1062 实证)。
    agg = {}
    for (sk, bc, wh), rows in by_key.items():
        pool = []
        if use_opening:
            pool.extend(open_map.get((sk, bc, wh), []))
        elif beg_map.get((sk, bc, wh), 0) > 0:
            pool.append({"quantity": beg_map[(sk, bc, wh)], "prod_date": "",
                         "exp_date": "", "_opening": True})
        pool.extend(rows)
        exact = outs_exact.get((sk, bc, wh)) or {}
        nb = outs_noexp.get((sk, bc, wh), 0)
        if em_map.get(sk, "") == "no":
            _allocate_to_batches(pool, {}, sum(exact.values()) + nb, mode="fifo")
        else:
            _allocate_to_batches(pool, exact, nb)
        for r in pool:
            qty = int(r.get("quantity") or 0)
            if qty > 0:
                nodate = em_map.get(sk, "") == "no"
                k = (sk, bc, wh, "" if nodate else str(r.get("prod_date") or "")[:10],
                     "" if nodate else str(r.get("exp_date") or "")[:10])
                agg[k] = agg.get(k, 0) + qty
    execute("DELETE FROM batch_opening WHERE period=%s AND channel=%s AND warehouse_type=%s",
            [period_next, channel, warehouse_type])
    args = [(period_next, channel, warehouse_type, sk, bc, wh, pd, ed, q)
            for (sk, bc, wh, pd, ed), q in sorted(agg.items())]
    for j in range(0, len(args), 5000):
        executemany("INSERT INTO batch_opening(period, channel, warehouse_type, sku, "
                    "barcode, warehouse, prod_date, exp_date, qty) "
                    "VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)", args[j:j + 5000])
    return len(args)


def close_period(period, channel, warehouse_type=OWN_WT, force=False):
    """结一个账期: 体检 → 算 → 写账期 → 月末时点重建批次月初池 → 回写库存 → 记账期状态

    force=True 跳过体检(补结历史用), 但 reason 里仍写明"强制"。
    返回 dict: ok / reason / period / rows / beg / in / out / end / batches
    """
    if not force:
        ok, why = close_check(period, channel, warehouse_type)
        if not ok:
            _set_state(channel, warehouse_type, period, STATUS_BLOCKED,
                       blocked_begin_date(state_get(channel, warehouse_type)), why)
            return {"ok": False, "period": period, "reason": why}
    # 链条完整性: 除首期(bootstrap)外, 只能结"当前生效账期的下一期", 或重结当期本身。
    #   跳过中间月份去结后面那期, 期初会静默取到更早的基线 —— 数错得毫无征兆,
    #   所以宁可拒绝, 并告诉用户先补结哪一期。
    #   (status 不参与判断: blocked 也记了 period, 否则"上月被拒后照样能结下月"就漏了)
    st = state_get(channel, warehouse_type)
    prev = shift_period(period, -1)
    _p0 = st.get("period") or ""
    if _p0 and _p0 != prev and _p0 != period:
        why = "上月(%s)尚未结账, 请先结上月再结 %s" % (prev, period)
        _set_state(channel, warehouse_type, period, STATUS_BLOCKED,
                   blocked_begin_date(st), why)
        return {"ok": False, "period": period, "reason": why}
    import time as _time
    _t0 = _time.time(); _seg = {}
    data = build_rows(period, channel, warehouse_type)
    _seg["build"] = round(_time.time() - _t0, 1); _t0 = _time.time()
    rows = data["rows"]
    nxt = shift_period(period, 1)
    # 顺序有意为之(2026-11-05 线上事故后调整): 先写两张**新表**(幂等可重跑),
    #   最后才改现有 inventory。批次冻结曾因主键冲突失败, 而当时 inventory 的期初已被
    #   回写 —— 界面数字变了、账期却没结, 属于最难查的中间态。改序后同一故障只需重跑。
    n = _write_month(period, channel, warehouse_type, rows)
    _seg["write_month"] = round(_time.time() - _t0, 1); _t0 = _time.time()
    nb = freeze_batches(nxt, channel, warehouse_type)
    _seg["freeze"] = round(_time.time() - _t0, 1); _t0 = _time.time()
    _apply_to_inventory(rows)
    _seg["apply"] = round(_time.time() - _t0, 1)
    # 分段计时留痕(2027-01-01 重结超 120 秒定因): 决策行, 供接力/批量取舍
    try:
        from routes.common import log_info as _li
        _li("ledger", "close %s %s seg=%s rows=%s batches=%s"
            % (channel, period, _seg, n, nb))
    except Exception:
        pass
    _set_state(channel, warehouse_type, period, STATUS_CLOSED,
               "%s-01" % nxt if nxt else "", "强制结账" if force else "", n)
    return {"ok": True, "period": period, "rows": n, "batches": nb,
            "beg": data["beg"], "in": data["in"], "out": data["out"],
            "end": data["end"], "orphan": data["orphan"],
            "begin_date": "%s-01" % nxt if nxt else ""}


def reclose(channel, warehouse_type=OWN_WT, from_period=None):
    """补导后重结: 从 from_period 起逐月重结到**上个月**(当月不结), 期初自动级联

    这是"自动结账失败后还有救"的唯一通道 —— 没有它, 补导完流水也永远结不回来。

    边界: from_period 必须是"当前生效账期的下一期"(即正常补结刚过去的那一期);
    要重结更早的历史月份, 期初基线已被后续结账覆盖, 需要整链重建 —— 本函数不做,
    照实报错让人知道, 而不是半截级联出一串错数。
    """
    cur = period_of()
    p = from_period or (shift_period(cur, -1) or "")
    out = []
    guard = 0
    while p and p < cur and guard < 24:
        r = close_period(p, channel, warehouse_type)
        out.append(r)
        if not r.get("ok"):
            break          # 体检/链条没过就停: 跳过继续结后面的, 期初就是错的
        p = shift_period(p, 1)
        guard += 1
    return out
