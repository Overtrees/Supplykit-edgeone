"""账期(月结)路由: 状态查询 / 结账 / 补结 / dry-run 预演

- GET  /ledger/status   当前账期状态 + 上期体检结果(前端顶部账期标识读它)
- GET  /ledger/preview  某账期 dry-run: 只算不写, 输出期初/入/出/期末与差异
- POST /ledger/close    结某账期(默认上个月); 体检不过 → 拒绝并留痕, 不结假账
- POST /ledger/reclose  补导后重结: 从某期逐月补结到上个月(期初自动级联)

口径见 core/ledger.py 顶部说明; 这里只做参数校验与结果整形。
"""
from fastapi import APIRouter

from db import query
from routes.common import ok, fail, traced, try_err
from core.ledger import (period_of, shift_period, period_bounds, period_days,
                         elapsed_days, state_get, state_presentation, close_check,
                         close_period, reclose, build_rows, current_period)

router = APIRouter(tags=["ledger"])

# 只有自有仓走账期; 平台仓/B仓以后台导出为准, 不参与结账
LEDGER_WAREHOUSES = ("own",)


def _p(params):
    """取账期入参, 缺省 = 上个月(自动结账的默认目标)"""
    v = str(params.get("period") or "").strip()
    if not v:
        return shift_period(period_of(), -1)
    return v if len(v) == 7 and v[4] == "-" else ""


@router.get("/ledger/status")
@traced
def ledger_status(channel: str = "jd"):
    """当前账期 + 上期可结账性。数据不齐时 ok=False + reason, 前端直接展示原因"""
    out = []
    for wt in LEDGER_WAREHOUSES:
        st = state_get(channel, wt)
        cur = current_period(channel, wt)
        target = shift_period(period_of(), -1)
        ready, why = (False, "") if not target else close_check(target, channel, wt)
        # 期初来源: carryover(上月结转) / import(窗口内实盘校准过) —— 前端顶部挂徽标,
        #   用户要能一眼看出"这期期初是算出来的还是盘出来的"(2026-11-05 期初双场景)。
        from core.ledger_adj import summary as _adj_sum
        _adj = _adj_sum(cur, channel, wt)
        out.append({
            "warehouse_type": wt, "period": cur,
            # status 描述的是 **cur 这个账期**: 只有当已结到 cur 时才是 closed,
            #   否则是进行中(open)。原样返回 st.status 会出现「period=2026-11 + closed」——
            #   那个 closed 指的是 2026-10, 读的人会以为 11 月已结(2026-11-05 实测踩到)。
            "status": (st.get("status") if st.get("period") == cur else "open"),
            "begin_date": st.get("begin_date"),
            # closed_period/closed_at 只在真结账时给值, blocked 的 period 是被拒账期
            #   不是已结账期 —— 呈现口径单源在 core.ledger.state_presentation,
            #   这里不许再把 st.period 直接命名 closed_* 输出(2026-12-29 审计)。
            **state_presentation(st),
            "reason": st.get("reason"),
            "days": elapsed_days(cur), "month_days": period_days(cur),
            "is_open": cur == period_of(),
            "target_period": target, "target_ready": ready, "target_reason": why,
            "begin_source": _adj.get("begin_source"), "begin_adj_rows": _adj.get("adj_rows"),
            "begin_adj_delta": _adj.get("adj_delta"), "begin_window": _adj.get("window"),
        })
    return ok({"channel": channel, "items": out})


@router.get("/ledger/preview")
@traced
def ledger_preview(channel: str = "jd", period: str = "", warehouse_type: str = "own"):
    """dry-run: 只算不写。结账前先看"结出来是多少、跟当前可用差多少" """
    p = period or shift_period(period_of(), -1)
    a, b = period_bounds(p)
    if not a:
        return fail("账期格式应为 YYYY-MM")
    try:
        data = build_rows(p, channel, warehouse_type)
    except Exception as e:
        try_err('ledger', '账期预演失败', e)
        return fail("预演失败: %s" % e)
    cur = query("SELECT COALESCE(SUM(available_qty),0) AS av FROM inventory "
                "WHERE channel=%s AND warehouse_type=%s "
                "AND (deleted_at IS NULL OR deleted_at='')",
                [channel, warehouse_type]) or [{}]
    avail = int((cur[0] or {}).get("av") or 0)
    return ok({"period": p, "start": a, "end": b, "rows": len(data["rows"]),
               "begin": data["beg"], "in": data["in"], "out": data["out"], "end": data["end"],
               "orphan": data["orphan"], "available_now": avail,
               # 期初来源整月单源显式标记: carryover 转结 / stored 本期已存 /
               #   computed* 现算(不冒充转结), missing 为部分缺失行数
               "begin_source": data.get("begin_source"),
               "begin_missing_rows": data.get("begin_missing_rows"),
               "diff": data["end"] - avail, "days": period_days(p)})


@router.post("/ledger/close")
@traced
def ledger_close(params: dict = None):
    """结账(幂等: 同期重复结 = 覆盖, 永不累加)。force=1 跳过体检, 仅补结历史时使用"""
    params = params or {}
    p = _p(params)
    if not p:
        return fail("账期格式应为 YYYY-MM")
    wt = str(params.get("warehouse_type") or "own")
    if wt not in LEDGER_WAREHOUSES:
        return fail("只有自有仓走账期; 平台仓/B仓以后台导出为准")
    # §15.257 接力: write_month 单段 135-166s 超 120s 上限, 同步单请求必 504;
    # 入队后本请求推一片(budget 40s), 余下 continue_tasks/状态轮询续跑。
    try:
        from core import ledger_task as _lt
        tid, _new = _lt.enqueue(str(params.get("channel") or "jd"), [p], wt,
                                force=bool(params.get("force")))
        r = _lt.step(tid, budget=40.0, driver="api")
    except Exception as e:
        try_err('ledger', '结账失败', e)
        return fail("结账失败: %s" % e)
    if r.get("status") == "error":
        return fail("结账失败: %s" % r.get("error"))
    if r.get("status") == "done":
        items = r.get("items") or []
        if items and not items[0].get("ok"):
            return fail(items[0].get("reason") or "结账被拒绝")
        r = {**(items[0] if items else {}), "task_id": tid, "status": "done"}
    # 2026-11-06 P2-7: 结账会回写 inventory.beginning_stock(见 core.ledger._apply_to_inventory),
    #   batch_opening 也随之变化 —— 但原来这里不失效, 进销存/周转/期初要等缓存自然过期才更新
    #   (inv_sum 60s, purchase/repl 300s)。用户结完账回头看看板还是旧期初, 会以为没结成功。
    #   "inventory" 域覆盖 dash_summary / dash_aux / stock_risk / purchase / repl 五个族。
    try:
        from routes.analysis_cache import invalidate as _inv
        _inv("inventory")
    except Exception as _ie:
        try_err('ledger', '结账后缓存失效降级', _ie)
    return ok(r)


@router.post("/ledger/reclose")
@traced
def ledger_reclose(params: dict = None):
    """补导后重结: 从 period 起逐月补结到上个月(当月不结), 期初自动级联"""
    params = params or {}
    p = _p(params)
    if not p:
        return fail("账期格式应为 YYYY-MM")
    # §15.257 接力: 逐月入队同一任务级联, 本请求推一片, 余下续跑。
    try:
        from core import ledger_task as _lt
        periods, q = [], p
        while q and q < period_of() and len(periods) < 24:
            periods.append(q)
            q = shift_period(q, 1)
        tid, _new = _lt.enqueue(str(params.get("channel") or "jd"), periods,
                                str(params.get("warehouse_type") or "own"),
                                force=bool(params.get("force")))
        r = _lt.step(tid, budget=40.0, driver="api")
        out = r.get("items") or []
    except Exception as e:
        try_err('ledger', '补结失败', e)
        return fail("补结失败: %s" % e)
    # 2026-11-06 P2-7: 同结账 —— 补结会连续改写多个期的期初, 不失效的话看板/进销存
    #   最长会陈旧 300s。逐期失效没必要(同一个域), 末尾一次即可。
    try:
        from routes.analysis_cache import invalidate as _inv
        _inv("inventory")
    except Exception as _ie:
        try_err('ledger', '补结后缓存失效降级', _ie)
    return ok({"items": out, "ok_count": len([x for x in out if x.get("ok")]),
               "task_id": tid, "status": r.get("status")})


@router.get("/ledger/close-status")
@traced
def ledger_close_status(task_id: str = ""):
    """结账接力进度; 轮询即推进一片(与导入 status 续跑同款)。"""
    from core import ledger_task as _lt
    return ok(_lt.step(task_id, budget=40.0, driver="api"))
