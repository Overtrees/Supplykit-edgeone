"""结账接力任务(§15.257, 2027-01-01): 接入评估联动同款接力机制。

为什么: 单期结账 write_month 段实测 135-166 秒(10100 行), 超 Makers
120 秒请求上限 504(build 1.5s/freeze 1.7s/apply 0.9s 均秒级)。
评估联动 §15.211 同款: sync_tasks 游标 + task_lease 防双跑 +
continue_tasks/状态轮询分片续跑, 每片 budget 有界。

阶段(逐期): write(账期行分片 INSERT, 游标行号) → freeze → apply+记状态
→ 下一期。build_rows 每片重算(1.5s, 确定性同源), 不落 params
(TEXT 64KB 装不下 10100 行)。首片删同期旧行, 后续 INSERT IGNORE:
片重跑(崩在写后存游标前)不撞唯一键, 值确定性相同。
"""
import json
import time
import uuid

from db import execute, executemany, one
from core import ledger as _L

TASK_TYPE = "ledger_close"
SLICE = 500


def enqueue(channel, periods, warehouse_type="own", force=False):
    """建接力任务; 同渠道已有 running 结账任务则返回既有(防双跑)。"""
    row = one("SELECT task_id FROM sync_tasks WHERE task_type=%s AND status='running' "
              "AND channel=%s ORDER BY id DESC LIMIT 1", [TASK_TYPE, channel])
    if row:
        return str(row["task_id"]), False
    tid = "ledger-" + uuid.uuid4().hex[:16]
    params = {"channel": channel, "warehouse_type": warehouse_type,
              "periods": list(periods), "force": bool(force),
              "pi": 0, "stage": "write", "cursor": 0, "results": []}
    execute("INSERT INTO sync_tasks(task_id, task_type, status, params, result, channel) "
            "VALUES(%s,%s,'running',%s,'{}',%s)",
            [tid, TASK_TYPE, json.dumps(params, ensure_ascii=False), channel])
    return tid, True


def _save(task_id, p):
    execute("UPDATE sync_tasks SET params=%s, updated_at=NOW() WHERE task_id=%s",
            [json.dumps(p, ensure_ascii=False), task_id])


def _write_slice(p, rows):
    period = p["periods"][p["pi"]]
    ch, wt = p["channel"], p["warehouse_type"]
    cur = int(p["cursor"])
    if cur == 0:
        execute("DELETE FROM inventory_month WHERE period=%s AND channel=%s "
                "AND warehouse_type=%s", [period, ch, wt])
    part = rows[cur:cur + SLICE]
    if part:
        args = [(period, ch, wt, x["sku"], x["barcode"], x["warehouse"],
                 int(x["begin"]), int(x["in"]), int(x["out"]), int(x["end"]),
                 str(x.get("src") or "derived"),
                 _L.period_bounds(period)[1]) for x in part]
        executemany("INSERT IGNORE INTO inventory_month(period, channel, warehouse_type, "
                    "sku, barcode, warehouse, begin_qty, in_qty, out_qty, end_qty, "
                    "src, closed, as_of) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,1,%s)",
                    args)
    p["cursor"] = cur + len(part)
    if p["cursor"] >= len(rows):
        p["stage"] = "freeze"


def _advance(p):
    period = p["periods"][p["pi"]]
    ch, wt = p["channel"], p["warehouse_type"]
    if p["stage"] == "write":
        if int(p["cursor"]) == 0 and not p["force"]:
            ok, why = _L.close_check(period, ch, wt)
            if not ok:
                _L._set_state(ch, wt, period, _L.STATUS_BLOCKED,
                              _L.blocked_begin_date(_L.state_get(ch, wt)), why)
                p["results"].append({"ok": False, "period": period, "reason": why})
                p["pi"] = len(p["periods"])  # 体检不过停链, 与 reclose 同口径
                p["stage"] = "done"
                return
        data = _L.build_rows(period, ch, wt)
        p["_tot"] = {"rows": len(data["rows"]), "beg": data["beg"],
                     "in": data["in"], "out": data["out"], "end": data["end"],
                     "orphan": data["orphan"]}
        _write_slice(p, data["rows"])
        return
    if p["stage"] == "freeze":
        p["_batches"] = _L.freeze_batches(_L.shift_period(period, 1), ch, wt)
        p["stage"] = "apply"
        return
    if p["stage"] == "apply":
        data = _L.build_rows(period, ch, wt)
        _L._apply_to_inventory(data["rows"])
        nxt = _L.shift_period(period, 1)
        _L._set_state(ch, wt, period, _L.STATUS_CLOSED,
                      "%s-01" % nxt if nxt else "",
                      "强制结账" if p["force"] else "", len(data["rows"]))
        tot = p.pop("_tot", {})
        p["results"].append({"ok": True, "period": period,
                             "batches": p.pop("_batches", 0), **tot})
        p["pi"] += 1
        p["cursor"] = 0
        p["stage"] = "write" if p["pi"] < len(p["periods"]) else "done"
        return


def step(task_id, budget=40.0, driver="backend"):
    """推进至多 budget 秒; 返回进度。评估接力 step 同款契约。"""
    from core import task_lease as _lease
    row = one("SELECT status, params, result FROM sync_tasks WHERE task_id=%s", [task_id])
    if not row:
        return {"ok": True, "task_id": task_id, "status": "not_found"}
    if str(row.get("status") or "") in ("done", "error"):
        return {"ok": True, "task_id": task_id, "status": row["status"],
                "result": json.loads(row.get("result") or "{}")}
    tok, got = _lease.acquire(task_id)
    if not got:
        return {"ok": True, "task_id": task_id, "status": "running", "busy": True}
    stop = _lease.start_beat(task_id, tok)
    t0 = time.time()
    p = json.loads(row.get("params") or "{}")
    try:
        while p.get("stage") != "done" and (time.time() - t0) < budget:
            _advance(p)
            _save(task_id, p)
        if p.get("stage") == "done":
            execute("UPDATE sync_tasks SET status='done', result=%s, updated_at=NOW() "
                    "WHERE task_id=%s",
                    [json.dumps({"items": p.get("results") or []},
                                ensure_ascii=False), task_id])
            try:
                from routes.analysis_cache import invalidate as _inv
                _inv("inventory")
            except Exception:
                pass
            return {"ok": True, "task_id": task_id, "status": "done",
                    "items": p.get("results") or []}
        return {"ok": True, "task_id": task_id, "status": "running",
                "stage": p.get("stage"), "period_index": p.get("pi"),
                "cursor": p.get("cursor")}
    except Exception as e:
        try:
            execute("UPDATE sync_tasks SET status='error', result=%s, updated_at=NOW() "
                    "WHERE task_id=%s",
                    [json.dumps({"error": str(e)[:300]}, ensure_ascii=False), task_id])
        except Exception:
            pass
        return {"ok": False, "task_id": task_id, "status": "error",
                "error": str(e)[:200]}
    finally:
        stop()
        _lease.release(task_id, tok)
