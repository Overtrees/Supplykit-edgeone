"""原生 insights 路由(方案 B): 滞销识别 + 进销存 with-sales(契约与旧 backend 一致)"""
from fastapi import APIRouter

from core.clock import days_since_cn, month_bounds_cn, month_days_cn, now_cn, elapsed_days_cn
from db import query, one
from routes.common import ok, traced, try_err

router = APIRouter(tags=["insights"])


def _expiry_tier(cons, td, transit):
    """效期两层判定(2026-12-04 定案, 纯函数供 local_test 直测):
    第一层 档位 = 商品总效期的总体判断, 按已消耗比 r=cons/td 分档:
      r<0.40 → 'ok' / 0.40≤r<0.67 → 'warn' / 0.67≤r<1 → 'over'(超2/3) / r≥1 → 'expired'
    第二层 超1/3标记 = 独立于档位的细化信号(服务电商送仓等口径: 已超即不可送仓):
      cons*3>td → 'over'; 未超但 (cons+transit)*3>td → 'near'(在途天数内将越线); 否则 ''。
      expired 时留 '' —— 前端按档位派生「已过期」显示, 不在此重复表达。
    旧口径(cons≥td//3 即打 'no' 档)把第二层的线绑进第一层, 且 'no' 被前端文案
    误读成「无批次」—— 有批次的行也显示无批次, 两层就此拆开(§15.245)。
    td<=0(生产/到期日自相矛盾的脏数据)沿旧口径: cons>=td 视为 expired, 其余空档。
    返回 (status, pct, over_third)。"""
    if td > 0:
        pct = round(cons / td * 100, 0)
        r = cons / td
        if r >= 1:
            return "expired", pct, ""
        st = "over" if r >= 0.67 else "warn" if r >= 0.40 else "ok"
        if cons * 3 > td:
            ot = "over"
        elif (cons + transit) * 3 > td:
            ot = "near"
        else:
            ot = ""
        return st, pct, ot
    if cons >= td:
        return "expired", 0, ""
    return "", 0, ""


@router.get("/insights/ping")
@traced
def ping():
    """健康检查(免鉴权): 前端 checkApi/设置页连接状态用; 附带 DB 连接预热
    (SELECT 1 建立/复用 TiDB 连接——App 每 15s 轮询, 保持实例与连接热, 避免页面首次请求冷启动 10s+)"""
    try:
        from db import one
        one("SELECT 1")
    except Exception as _e:
            try_err('insights', '静默降级', _e)
    return {"ok": True}


@router.get("/insights/slow-moving")
@traced
def slow_moving(channel: str = "jd", page: int = 0, page_size: int = 0,
                search: str = "", days_threshold: int = 30):
    """滞销识别: 最后销售日距今 > threshold 且库存>0"""
    now = now_cn()   # 北京时间, 不能用 UTC(00:00–08:00 会算成昨天)
    # 2026-10-29 按 69码: 分组含 barcode; 最后销售日按码取
    # 2026-10-29 性能: 原为**相关子查询**(每个 (sku,69码) 组各扫一遍快照 —— 实测 10.5s)
    #   → 改为两个预聚合 JOIN(各扫一次快照)
    # 2026-11-01 修正 _ag(空码组)的适用范围: 原对所有行取 GREATEST(精确组, 空码组),
    #   有码行会被"空码合计组"顶高 → 末销偏晚 → days_since_last 偏小 → **漏报滞销**。
    #   补码上线后快照里已无空码组, 该分支对多数行退化为 NULL; 但历史未归码的数据仍在。
    #   现改为: 有码行只认本码组; 无码行才用空码组合计兜底。
    rows = query(
        "SELECT i.sku AS sku, COALESCE(i.barcode,'') AS barcode, MAX(i.product_name) AS product_name, "
        "MAX(i.warehouse_type) AS warehouse_type, "
        "SUM(i.available_qty) AS available_qty, MAX(i.safety_qty) AS safety_qty, "
        "MAX(CASE WHEN COALESCE(i.barcode,'')='' "
        "         THEN GREATEST(COALESCE(_ex.d,''), COALESCE(_ag.d,'')) "
        "         ELSE COALESCE(_ex.d,'') END) AS last_sale "
        "FROM inventory i "
        "LEFT JOIN (SELECT sku, channel, COALESCE(barcode,'') AS bc, "
        "           DATE_FORMAT(MAX(`date`),'%%Y-%%m-%%d') AS d FROM daily_sales_snapshot "
        "           GROUP BY sku, channel, COALESCE(barcode,'')) _ex "
        "  ON _ex.sku=i.sku AND _ex.channel=i.channel AND _ex.bc=COALESCE(i.barcode,'') "
        "LEFT JOIN (SELECT sku, channel, DATE_FORMAT(MAX(`date`),'%%Y-%%m-%%d') AS d FROM daily_sales_snapshot "
        "           WHERE COALESCE(barcode,'')='' GROUP BY sku, channel) _ag "
        "  ON _ag.sku=i.sku AND _ag.channel=i.channel "
        "WHERE i.channel=%s GROUP BY i.sku, COALESCE(i.barcode,'')",
        [channel])
    items = []
    for r in rows:
        avail = int(r.get("available_qty") or 0)
        if avail <= 0:
            continue
        last = str(r.get("last_sale") or "")[:10]
        _d = days_since_cn(last)     # 北京时间自然日差, 不看时分秒; None = 从未销售
        # 2026-11-04 去兜底: 不再用 999 冒充"999 天未销"。从未销售(None)一定算滞销,
        #   不能因为"算不出天数"反而被阈值过滤掉(漏报)。未来日期(数据错)如实为负。
        if _d is not None and _d <= days_threshold:
            continue
        items.append({
            "sku": r.get("sku"), "barcode": r.get("barcode") or "",
            "product_name": r.get("product_name") or r.get("sku"),
            "warehouse_type": r.get("warehouse_type") or "",
            "available_qty": avail, "safety_qty": int(r.get("safety_qty") or 0),
            "days_since_last": _d, "last_sale": last,   # None = 从未销售
        })
    # 从未销售(None)排最前: 内部排序哨兵, 不对外输出
    items.sort(key=lambda x: -(x["days_since_last"] if x["days_since_last"] is not None else 1e9))
    if search:
        sq = search.lower()
        items = [i for i in items if sq in str(i.get("sku", "")).lower()
                 or sq in str(i.get("product_name", "")).lower()]
    if page > 0 and page_size > 0:
        total = len(items)
        return ok({"items": items[(page - 1) * page_size: page * page_size],
                   "total": total, "page": page, "page_size": page_size})
    return ok(items)


@router.get("/insights/with-sales")
@traced
def inventory_with_sales(wh_type: str = "own", channel: str = "jd", page: int = 0,
                         page_size: int = 0, search: str = "", mode: str = "", debug: int = 0):
    """进销存台账: 库存 + 日销 + 周转 + 当月进出(wh_type=own/platform/platform_b)"""
    import time as _tm_w
    _T0 = _tm_w.time()
    _PF = {}

    def _mkW(name):
        if debug:
            _PF[name] = round((_tm_w.time() - _T0) * 1000)
    month_start, month_end = month_bounds_cn()   # 北京时间自然月
    # 2026-11-04 表头区间(用户定案): **自然月闭合** 11-01 → 11-30, 入库/出库同一区间。
    #   不用"该月最后有流水的一天": 各 SKU 覆盖天数不同(有的只到 11-01、有的到 11-05),
    #   按流水末日显示会让同一页面在不同 SKU/筛选下区间不一致, 也与周转折算的整月天数脱节。
    #   跨月后自动从新月份 1 号/月末重新起算(month_bounds_cn)。
    month_in_end = month_end
    month_out_end = month_end
    # 2026-11-05 月汇总区间补**上界**(右开): 原来只写 `日期 >= 本月1日`, 表里若有下月/未来
    #   日期(提前导入、补录、日期解析错年份)会被算进本月 —— 与账期/结账的 `< 下月1日` 口径不一致。
    #   流水表的时间列是 VARCHAR('YYYY-MM-DD'), 字典序比较对 'YYYY-MM-DD[ HH:MM:SS]' 都成立。
    from core.ledger import period_bounds_excl as _pb_ex, period_of as _per_of
    _, _next_month_start = _pb_ex(_per_of())
    where = "i.channel=%s AND i.warehouse_type=%s"
    params = [channel, wh_type]
    if search:
        where += " AND (i.sku LIKE %s OR i.product_name LIKE %s)"
        params += ["%%%s%%" % search] * 2
    # 2026-11-07: page=1 且无搜索时, 下面的全量 summary 本来就要 `COUNT(*)` —— 不再单独算一遍。
    #   线上固定往返 0.23s/条, 一条也不该白付; 其余情况(搜索/翻页)仍独立 COUNT。
    _reuse_cnt = bool(page > 0 and page_size > 0 and int(page) <= 1 and not search)
    total = 0
    if not _reuse_cnt:
        _tc = one("SELECT COUNT(*) AS c FROM inventory i WHERE %s" % where, params) or {}
        total = int(_tc.get("c") or 0)
    # 2026-11-04 补 i.id: 进销存页的批量勾选依赖行主键, 此前 SELECT 未带 id →
    #   前端 x.id 恒为 undefined → indexOf(undefined) 对每行都成立, 点一行等于全选
    #   (视觉全勾、store 里只有 1 条)。id 也是 React key 的唯一来源, 一并能消掉重复 key 警告。
    # 2026-11-05 平台仓/ B 仓不再读 inventory.month_inbound / month_outbound(用户定案: 该维度不需要当月入出)。
    #   这两列在平台仓只是导出文件里的一个快照数字, 既不参与页面(列集无此两列)、不参与导出
    #   (task_export 只对 own 输出)、也没有流水可核 —— 读进来只会出现在 API 返回里冒充"真值"。
    #   自有仓仍要 SELECT: 但下面会用**流水聚合**覆盖它(静态列在自有仓仅作对账留档)。
    _mm_sel = "i.month_inbound, i.month_outbound, " if wh_type == "own" else ""
    sel = ("SELECT i.id, i.sku, i.warehouse, i.warehouse_type, i.available_qty, i.in_transit_qty, i.c_transit, "
           "i.safety_qty, i.product_name, " + _mm_sel + "i.beginning_stock, "
           "i.turnover_days, i.barcode, i.ext_json, p.brand, p.price, "
           # 2026-11-01 批次数按四维匹配: 原只带 sku/warehouse/channel → 同 SKU 同仓多码时
           #   每个码行都数到全部批次(批次数虚高 N 倍), 且不隔离仓型。加 barcode + warehouse_type
           "(SELECT COUNT(*) FROM batches b WHERE b.sku=i.sku AND b.warehouse=i.warehouse "
           "AND b.channel=i.channel AND b.warehouse_type=i.warehouse_type "
           "AND COALESCE(b.barcode,'')=COALESCE(i.barcode,'')) AS batch_count "
           "FROM inventory i LEFT JOIN products p ON p.sku=i.sku AND p.channel=i.channel WHERE %s")
    if page > 0 and page_size > 0:
        rows = query((sel + " ORDER BY i.id ASC LIMIT %s OFFSET %s")
                     % (where, page_size, (page - 1) * page_size), params)
    else:
        rows = query((sel + " ORDER BY i.id ASC") % where, params)

    _mkW("count_rows")
    skus = [r.get("sku") for r in rows]
    # 2026-10-30 删除直算(load_daily_sales + calc_sales_multi): 日销已全部改读物化逐仓行,
    #   原直算每次都要拉 28 天快照+算三窗口, 白耗(实测进销存 0.8-2s, 其中直算占大头)
    # 2026-10-30 行级日销改**逐仓**口径(进销存本就是逐仓台账, 每行一个仓):
    #   该仓该 69码 -> 该仓合计 -> 0(不跨维); 原用全仓按码/SKU级 -> 可撑天数分母被放大
    _wh_bc_ds = {}
    _wh_ds = {}
    try:
        # 2026-11-06 审计 P0-12: 去掉 [:500] 静默截断 —— 分页 100 时不触发, 但裸调/导出
        #   (9 万行)只给前 500 行取日销, 其余行可撑天数恒为空。get_sku_sales_stats 已同步
        #   支持全长 skus(见 biz/sales.py)。
        _sk_l = [k for k in skus if k]
        if _sk_l:
            from biz.sales import get_sku_sales_stats as _gss_i, rolling_predict as _rp_i
            _SENT = ("__C__", "__ALL__", "__BC__")
            _c_ds = {}   # 全国 C 仓: sku|barcode → 融合日销(own 维度消耗速度用)
            _c_agg = {}  # 全国 C 仓: sku → 合计日销(降级)
            # 2026-11-07 P0(去重叠加): 原来分两次读 —— 先 barcode="*" 拿按码行, 再默认拿合计行。
            #   两次是同一张表的两个子集, 每次 100 SKU × 多仓多码; 合并成一次 barcode="all"
            #   (合计+按码一起回), 按行的 barcode 是否为空分流。少一趟往返, 行数不变。
            for _r2 in (_gss_i(channel, skus=_sk_l, days=28, barcode="all") or {}).values():
                _bc0 = str(_r2.get("barcode") or "")
                _w0 = str(_r2.get("warehouse") or "")
                # 2026-11-16 口径统一: 进销存台账用 cut 三列(此前 raw)
                _v2 = _rp_i(float(_r2.get("ds7_cut") or 0), float(_r2.get("ds14_cut") or 0),
                            float(_r2.get("ds28_cut") or 0))
                if _bc0:
                    if _w0 == "__C__":
                        _c_ds["%s|%s" % (_r2.get("sku"), _bc0)] = _v2
                    elif _w0 and _w0 not in _SENT:
                        _wh_bc_ds["%s|%s|%s" % (_r2.get("sku"), _bc0, _w0)] = _v2
                else:
                    if _w0 == "__C__":
                        _c_agg[str(_r2.get("sku"))] = _v2
                    elif _w0 and _w0 not in _SENT:
                        _wh_ds["%s||%s" % (_r2.get("sku"), _w0)] = _v2
    except Exception as _ewh2:
        try_err('insights', '逐仓日销(按码)加载降级', _ewh2)
    _mkW("daily_sales")
    # 批次摘要(SKU 最早过期批次 + 效期状态, 对齐 PA _get_batch_summary; 按 wh_type 主体隔离)
    batch_map = {}
    if skus:
        _ph = ",".join(["%s"] * len(skus))
        try:
            _brows = query(
                # 2026-10-29 按 69码: 批次效期按 (sku,69码) 分组(原 PARTITION BY sku → 多码共用一条效期)
                "SELECT b.sku AS sku, b.barcode AS barcode, b.prod_date AS pd, b.exp_date AS ed, cc.cnt AS cnt FROM ("
                "SELECT sku, COALESCE(barcode,'') AS barcode, prod_date, exp_date, "
                "ROW_NUMBER() OVER (PARTITION BY sku, COALESCE(barcode,'') ORDER BY exp_date ASC) AS rn "
                # 2026-11-01 空日期批次(batches.exp_date DEFAULT '')必须排除:
                #   IS NOT NULL 放不过空串 → 不做效期管理的 SKU 会取到 '' 当成"最近效期"
                # 2026-11-04 同步补 prod_date: 生产日期为空时总效期算成 0 → 与商品页同一处修复
                "FROM batches WHERE channel=%s AND warehouse_type=%s "
                "AND COALESCE(exp_date,'')<>'' AND COALESCE(prod_date,'')<>'' "
                "AND sku IN (" + _ph + ")) b "
                "JOIN (SELECT sku, COALESCE(barcode,'') AS barcode, COUNT(*) AS cnt FROM batches "
                "WHERE channel=%s AND warehouse_type=%s AND sku IN (" + _ph + ") "
                "GROUP BY sku, COALESCE(barcode,'')) cc ON b.sku=cc.sku AND b.barcode=cc.barcode WHERE b.rn=1",
                [channel, wh_type] + skus + [channel, wh_type] + skus)
            _transit = 3
            try:
                _tr = one("SELECT value FROM replenishment_config WHERE `key`='transit_days' AND channel=%s", [channel])
                if _tr and _tr.get("value"):
                    _transit = int(_tr["value"])
            except Exception as _e:
                    try_err('insights', '静默降级', _e)
            from datetime import datetime as _bdt
            from core.clock import now_cn as _now_cn
            _now = _now_cn().replace(tzinfo=None)   # 北京时间(库龄"已生产天数"按北京日期算)
            for _b in _brows:
                _sku = str(_b.get("sku") or "")
                _pd = str(_b.get("pd") or "")[:10]
                _ed = str(_b.get("ed") or "")[:10]
                _st, _pct, _td, _ot = "", 0, 0, ""
                if _pd and _ed:
                    try:
                        _pdd = _bdt.strptime(_pd, "%Y-%m-%d")
                        _edd = _bdt.strptime(_ed, "%Y-%m-%d")
                        _td = (_edd - _pdd).days
                        _cons = (_now - _pdd).days
                        _st, _pct, _ot = _expiry_tier(_cons, _td, _transit)
                    except Exception as _e:
                            try_err('insights', '静默降级', _e)
                _val = {"pd": _pd, "ed": _ed, "st": _st, "pct": _pct, "ot": _ot,
                        "days": _td if _td > 0 else 0, "cnt": int(_b.get("cnt") or 0)}
                # 按 (sku,69码) 精确存; 同时维护 SKU 级兜底(取剩余天数最小=最紧急)
                _bcb = str(_b.get("barcode") or "")
                batch_map[(_sku, _bcb)] = _val
                _prev = batch_map.get(_sku)
                if not isinstance(_prev, dict) or _val["days"] < _prev.get("days", 999):
                    batch_map[_sku] = _val
        except Exception as _e:
                try_err('insights', '静默降级', _e)
    _mkW("batch")
    # 当月进销: 记录表实时聚合(inbound_records/outbound_records), 回退 inventory 静态列
    # 2026-11-01 聚合键补 69码 + 仓型: 原 GROUP BY sku,warehouse → 同 SKU 同仓两个码时,
    #   两行库存各自拿到"两码合计", 经 SUM(month_inbound) 汇总后成倍放大; 且该值参与
    #   beginning_stock = 可用 - 月入 + 月出 的反推 → 期初/周转/明细与底部合计同时错。
    #   现在每行只取"本码 本仓"的流水; 流水仓型与库存不符时取不到 → 回退静态列(不猜)
    month_in, month_out = {}, {}
    if skus and wh_type == "own":
        _ph = ",".join(["%s"] * len(skus))
        # 2026-11-07: 入/出两条合并成一条 UNION ALL —— 单页 100 行也要付 2 次往返,
        #   Makers 每次往返 0.2s 量级, 合并纯赚; 分子查询各自走原索引, 语义不变。
        _mv = query(
            "SELECT 'in' AS k, sku, COALESCE(barcode,'') AS bc, warehouse, SUM(quantity) AS q "
            "FROM inbound_records WHERE channel=%s AND inbound_date>=%s AND inbound_date<%s "
            "AND COALESCE(warehouse_type,'')=%s AND sku IN (" + _ph + ") "
            "GROUP BY sku, COALESCE(barcode,''), warehouse "
            "UNION ALL "
            "SELECT 'out' AS k, sku, COALESCE(barcode,'') AS bc, warehouse, SUM(quantity) AS q "
            "FROM outbound_records WHERE channel=%s AND outbound_date>=%s AND outbound_date<%s "
            "AND COALESCE(warehouse_type,'')=%s AND sku IN (" + _ph + ") "
            "GROUP BY sku, COALESCE(barcode,''), warehouse",
            [channel, month_start, _next_month_start, wh_type] + skus
            + [channel, month_start, _next_month_start, wh_type] + skus)
        for _r in _mv:
            _tgt = month_in if _r.get("k") == "in" else month_out
            _tgt[(_r.get("sku"), str(_r.get("bc") or ""), _r.get("warehouse") or "")] = int(_r.get("q") or 0)
    _mkW("flows")
    items = []
    # 动态安全线周期(own→采购周期 / platform→补货周期按渠道默认模式)
    _cfg3 = {}
    try:
        _cfg3 = {r3.get("key"): r3.get("value") for r3 in
                 query("SELECT `key`, value FROM replenishment_config WHERE channel=%s OR channel=''", [channel])}
    except Exception as _e:
            try_err('insights', '进销存周期配置降级', _e)

    # 2026-11-06 S3: 周期公式收敛到 core.metrics.periods(唯一真源)
    from core import metrics as _M
    _pp = _M.periods(_cfg3)
    _bbcc_period = float(_pp["bbcc"])
    _trad_period = float(_pp["traditional"])
    # platform 维度周期跟随补货模式(mode 参数; 空=渠道默认 jd→bbcc/other→traditional)
    if not mode:
        from routes.common import ch_default_mode as _cdm
        mode = _cdm(channel)   # 2026-10-30: 渠道默认模式由 channels 表驱动(原硬编码 jd→bbcc)
    _pur_period = float(_pp["purchase"])
    # 2026-11-04 周转天数口径(用户定案):
    #   当月自然天数 × (期初 + 当月入库) / 当月出库
    #   期初取 inventory.beginning_stock 导入原值, 不做"可用-月入+月出"反推
    #   期间天数 = **当月自然月天数**(11 月 30 天 / 12 月 31 天 / 2 月 28-29 天):
    #   不能用"今天"或"出库流水最后一天" —— 流水可能还停在上月(跨月), 或只覆盖月初几天
    #   (把日均摊薄/放大), 都不是这个公式的本意
    # 2026-11-04 账期口径(用户定案): 周转的"天数"必须与分母(当月出库)**同一时间窗** ——
    #   当月未满时用**已过自然日**(11-04 = 4 天), 已结账月用整月天数(28~31)。
    #   原来一律乘整月天数: 4 天的出库量配 30 天, 周转虚高约 7 倍, 且月初尤其离谱。
    _period_days = elapsed_days_cn()      # 已过天数(完整月 = 整月天数)
    _month_days = month_days_cn()          # 整月天数(表头区间/展示用)
    _is_open = _period_days < _month_days
    for r in rows:
        sku = r.get("sku")
        _bc1 = str(r.get("barcode") or "")
        _wh1 = str(r.get("warehouse") or "")
        # 2026-10-30 特殊情况注释: 自有仓只承担调拨出库/采购入库, **不直接销售**(无销售流水) →
        #   该仓自身日销恒 0, 周转/可撑无意义。其库存的真实消耗速度 = 平台整体销售
        #   (货最终调拨到 C 仓卖出) → own 维度日销采用**全国 C 仓销量**:
        #   sku+69码 优先 → 降级 sku 合计; platform/platform_b 维持逐仓口径
        if str(r.get("warehouse_type") or "") == "own":
            ds = (_c_ds.get("%s|%s" % (sku, _bc1)) if _bc1 else 0) or _c_agg.get(sku, 0)
        else:
            ds = (_wh_bc_ds.get("%s|%s|%s" % (sku, _bc1, _wh1)) if _bc1 else 0) \
                or _wh_ds.get("%s||%s" % (sku, _wh1), 0)
        avail = int(r.get("available_qty") or 0)
        transit = int(r.get("in_transit_qty") or 0)
        _k = (sku, _bc1, _wh1)   # 2026-11-01 月进出按 四维(sku+69码+仓) 取, 不再按 sku+仓 取合计
        mi = month_in.get(_k)
        mo = month_out.get(_k)
        # 自有仓: 当月量只认流水, **缺 = 0**(该 SKU 本月没入库/没出库), 不回落静态列 ——
        #   静态列在结账时会被写进"结账月"的量, 回落就等于把上月流水当本月用(跨月串号)。
        # 平台仓/ B 仓(2026-11-05 用户定案解绑): 该维度**不需要**当月入出 ——
        #   没有期初口径、没有流水可核, 两列只是导出文件里的一个快照数,
        #   页面列集没有、导出只对自有仓输出、周转列也只存在于自有仓 → 无任何消费方。
        #   固定 0, 并让期末退回"导出即权威"的可用量(见下方 _end)。
        _is_own = str(r.get("warehouse_type") or "") == "own"
        if _is_own:
            month_inbound = mi if mi is not None else 0
            month_outbound = mo if mo is not None else 0
        else:
            month_inbound = 0
            month_outbound = 0
        _bm = batch_map.get((sku, _bc1)) or batch_map.get(sku) or {}
        _wt3 = str(r.get("warehouse_type") or "")
        _per3 = _pur_period if _wt3 == "own" else (_bbcc_period if mode == "bbcc" else _trad_period)
        _dyn_safety = _M.safety_line(ds, _per3, int(r.get("safety_qty") or 0))[0]
        # 2026-11-04 平均库存法(用户定案):
        #   期末 = 期初 + 当月入库 - 当月出库 (期初取导入原值, 不反推)
        #   平均库存 = (期初 + 期末) / 2
        #   周转天 = 平均库存 × 当月自然天数 / 当月出库
        # 期末为负 = 出库 > 期初+入库, 属于数据异常: **不兜底、不改数**, 如实算负周转,
        #   另给 stock_abnormal 让前端标「负库存异常」——负值不能当正常周转看
        # 出库为 0 的行仍把库存计入仓级平均(占用库存), 但不参与 SKU 周转(见 _end 照算)
        _beg = int(r.get("beginning_stock") or 0)
        if _is_own:
            _end = _beg + month_inbound - month_outbound
            _avg = (_beg + _end) / 2.0
        else:
            # 平台仓/ B 仓: 不反推。导出里的库存数就是当前库存, 直接当期末。
            #   以前这里走 `期初 + 0 - 0`(=期初), 平台仓没有期初列 → 恒 0,
            #   等于给"期末 0"的假值, 一旦哪天有人用上就是错的。
            _end = avail
            _avg = float(avail)
        items.append({
            # id 必须显式带出来: 本函数是**逐字段重建 dict**, SELECT 里加了 i.id 也会在这里被丢掉
            # (2026-11-04 第一次就是这么修的 —— 改了 sel 却没改 append, 线上仍然没有 id)
            "id": r.get("id"),
            "sku": sku, "product_name": r.get("product_name") or sku,
            "warehouse": r.get("warehouse", ""), "warehouse_type": r.get("warehouse_type", ""),
            "available_qty": avail, "in_transit_qty": transit, "c_transit": int(r.get("c_transit") or 0),
            "safety_qty": _dyn_safety,
            "daily_sales": round(ds, 1),
            # 2026-11-04 周转口径(用户定案): 平均库存 × 当月自然天数 / 当月出库, 保留 2 位
            #   平均库存 = (期初 + 期末)/2; 期初取导入原值, 期末按 期初+入-出 推算
            #   当月出库为 0 → 公式无解, 返回 None, 前端显示「未出库」(不再渲染 ∞)
            "turnover_days": (round(_avg * _period_days / month_outbound, 2)
                              if month_outbound > 0 else None),
            "avg_stock": round(_avg, 1),
            "end_stock": _end,
            # 期末为负 → 前端标「负库存异常」, 负周转不能当正常值用
            "stock_abnormal": _end < 0,
            "period_days": _period_days,
            "month_days": _month_days,      # 整月天数(28~31): 表头区间用
            "is_open": _is_open,            # 当月未满 → 周转按"已过天数"折算, 前端需标注
            # 2026-11-04 去兜底: 无销量(日销=0)时**如实返回 None**, 不再给 999 假天数。
            #   999 会被前端当真实值展示/排序, 用户看到"999 天"以为是能撑三年。
            "days_to_empty": round(avail / ds, 1) if ds > 0 else None,
            "month_start": month_start, "month_end": month_end,
            "month_in_end": month_in_end, "month_out_end": month_out_end,
            "month_inbound": month_inbound,
            "month_outbound": month_outbound,
            "beginning_stock_raw": int(r.get("beginning_stock") or 0),  # 真实导入期初(导出对账用)
            "barcode": r.get("barcode") or "", "brand": r.get("brand") or "",
            "price": r.get("price") or 0, "batch_count": int(r.get("batch_count") or 0),
            "batch_prod_date": _bm.get("pd", ""), "batch_exp_date": _bm.get("ed", ""),
            "batch_status": _bm.get("st", ""), "batch_pct": _bm.get("pct", 0),
            "batch_over_third": _bm.get("ot", ""),
            "batch_days": _bm.get("days", 0),
        })
    _mkW("assemble")
    if page > 0 and page_size > 0:
        # 2026-10-30 全量汇总(底部总计必须是**该维度所有 SKU**, 不是已加载行之和):
        #   仅 page<=1 且无 search 时算 + 60s 表缓存 → 翻页不重复扫。
        #   实测 SUM 5 列 ≈51 RU(与"补货拉全量 inventory"同级), 缓存后每次进页面最多一次。
        _sum = None
        if int(page or 0) <= 1 and not search:
            try:
                from routes.analysis_cache import cache_get as _cg
                def _build_sum():
                    # 期初/可用/在途始终来自 inventory; 当月入出: 自有仓按**流水**现算
                    #   (inventory.month_* 不可信 —— 结账会写入结账月的量, 下月就串号了)。
                    #   平台仓/ B 仓(2026-11-05 解绑): 该维度不需要当月入出, SQL 里连这两列都不查,
                    #   mi/mo 恒 0 → 前端仓周转在平台仓不成立(列集本就没有 turnover 列)。
                    _mm_sum = ("COALESCE(SUM(month_inbound),0) AS mi, "
                               "COALESCE(SUM(month_outbound),0) AS mo, "
                               if wh_type == "own" else "0 AS mi, 0 AS mo, ")
                    _r0 = one("SELECT COUNT(*) AS c, SUM(beginning_stock) AS beg, " + _mm_sum +
                              "SUM(available_qty) AS av, SUM(in_transit_qty) AS tr "
                              "FROM inventory WHERE channel=%s AND warehouse_type=%s",
                              [channel, wh_type]) or {}
                    _mi, _mo = int(_r0.get("mi") or 0), int(_r0.get("mo") or 0)
                    if wh_type == "own":
                        # 入/出合并一条 UNION ALL(省一次固定往返 0.23s), 分子查询各走原索引
                        _rmv = query(
                            "SELECT 'in' AS k, COALESCE(SUM(quantity),0) AS q FROM inbound_records "
                            "WHERE channel=%s AND inbound_date>=%s AND inbound_date<%s "
                            "AND COALESCE(warehouse_type,'')=%s "
                            "UNION ALL "
                            "SELECT 'out' AS k, COALESCE(SUM(quantity),0) AS q FROM outbound_records "
                            "WHERE channel=%s AND outbound_date>=%s AND outbound_date<%s "
                            "AND COALESCE(warehouse_type,'')=%s",
                            [channel, month_start, _next_month_start, wh_type]
                            + [channel, month_start, _next_month_start, wh_type])
                        _mi = _mo = 0
                        for _rx in _rmv:
                            if _rx.get("k") == "in":
                                _mi = int(_rx.get("q") or 0)
                            else:
                                _mo = int(_rx.get("q") or 0)
                    # 2026-11-04 合计与行值同口径: 先把该维度所有 SKU 的期初/月入/月出分别求和,
                    #   再除一次(期间天数 × Σ(期初+月入) / Σ月出); 不是各行天数的算术平均
                    return {"cnt": int(_r0.get("c") or 0), "beg": int(_r0.get("beg") or 0),
                            "mi": _mi, "mo": _mo,
                            "av": int(_r0.get("av") or 0), "tr": int(_r0.get("tr") or 0),
                            "pd": _period_days}
                # 缓存键带 pd: 期间天数逐日变(当月未满用已过天数), 不带就会拿昨天的天数算今天
                _sum = _cg("inv_sum|%s|%s|%s" % (channel, wh_type, _period_days), 60, _build_sum)
                if _reuse_cnt and _sum and _sum.get("cnt") is not None:
                    total = int(_sum["cnt"])   # 与 summary 同一次 COUNT, 不再单发
            except Exception as _es:
                try_err('insights', '进销存全量汇总降级', _es)
            if _reuse_cnt and not _sum:
                # summary 不可用(缓存读写失败) → 退回独立 COUNT, 不能让分页总数变 0
                try:
                    total = int((one("SELECT COUNT(*) AS c FROM inventory i WHERE %s" % where,
                                     params) or {}).get("c") or 0)
                except Exception as _et:
                    try_err('insights', '进销存总数兜底降级', _et)
        _mkW("summary")
        _out = {"items": items, "total": total, "page": page, "page_size": page_size,
                "summary": _sum, "period_days": _period_days, "month_days": _month_days,
                "is_open": _is_open,
                "month_start": month_start, "month_end": month_end,
                "month_in_end": month_in_end, "month_out_end": month_out_end}
        if debug:
            _out["_perf"] = _PF
        return ok(_out)
    if debug:
        return ok({"_perf": _PF, "items": items})
    return ok(items)
