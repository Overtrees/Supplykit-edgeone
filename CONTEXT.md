# CONTEXT.md — 新会话引导文件

> **给 AI 助手**: 用户在新对话中提到 supplykit / 供应链系统 / 看板 / 规则 / 导入等关键词时,
> **先读完本文件**, 再按需读 `docs/DEVELOPMENT.md` 对应章节。读完即可接续工作, 无需用户复述背景。

## 项目是什么

供应链管理系统(进销存 + 看板 + 规则引擎 + 数据清洗导入), 部署在 EdgeOne Makers:

- 线上地址: https://supplykit.top (登录 admin/admin123)
  · **账号不在代码里, 在 `users` 表**。空库/新集群只跑建表 → 表 0 行 → 登录恒「用户名或密码错误」、写全 403;
    补账号: `python3 scripts/bootstrap_admin.py --create`(`--check` 退出码 2 = 无账号)。
    `/auth/setup` 只在配了 `SETUP_TOKEN` 时可用, 生产默认关闭 —— 这不是密码问题（2026-11-09 §15.209）。
- 仓库: https://github.com/Overtrees/Supplykit-edgeone.git (分支 `feat/edgeone`)
- 本地路径: `/workspace/supplykit`（WBX 沙箱路径，InstaBox 机器上是 `/data/supplykit/Supplykit-edgeone`） (前端 `frontend/`, 云函数 `cloud-functions/api/`)

## 必读文档索引

| 主题 | 位置 |
|---|---|
| **一屏入口(坑位/九步闭环/失败黑名单/四条红线)** | `docs/SKILL.md` |
| UI 设计规范(小卡/大卡/弹窗/图标/数字格式) | `docs/UI_DESIGN.md` |
| **现行规范**(怎么写代码/门禁/数据流) | `docs/DEVELOPMENT.md`（规范册，约 320 行） |
| **性能基准**(按 页面→模块 查基线/机制/压测命令) | `docs/PERF.md` + `scripts/perf/run.py` |
| 根因与变更史(按日期分卷；各卷范围/节数以 `DEVELOPMENT.md` §12 当前表为准，编号自 2026-11-17 起连续唯一 §15.1~272) | `docs/history/` — `grep -rn '§15.<号>' docs/history/` 直达 |
| 平台架构与技术细节 | `docs/ARCHITECTURE.md` |
| 2026-11-01 全天 56 提交总览(18 条问题→根因→验证) | `docs/history/` §15.102 |
| 2026-11-17 全天：种子告警、审计四修、漂移根治、评估驱动、CF Worker | `docs/history/2026-11-17.md` §15.223 起 |
| 低库存卡明细丢失三层根因(最顽固 bug) | `docs/history/` §15.101 第五节 |
| 自有仓为什么不能用低库存口径 | `docs/history/` §15.99 |
| 库存导入职责边界(期初/在途 vs 批次) | `docs/history/` §15.95 |
| 69 码不猜: 补码两道闸 | `docs/history/` §15.94 |
| 定时任务(平台 schedules, 不是 GitHub Actions) | `docs/history/` §15.98 |
| 门禁转绿 + 三处「try 吞 NameError」潜伏 bug | `docs/history/` §15.103 |
| 低库存卡口径: bbcc=BC 合计 / traditional=逐仓(轮转只服务后者) | `docs/history/` §15.106 |
| S0 止血: cron 执行次数护栏 / 连接池名额 / traceback 收口 / 前端泄漏 | `docs/history/` §15.107 |
| 凭据来源 + 只能走 GitHub API 推送(附踩坑) | `docs/history/` §15.104 |
| S2-8/S2-9 启动优化(DDL 版本门禁/补列统一/迁移退役) | `docs/history/` §15.119 / §15.120 |
| 2026-11-02 午后 UI 批次(归档页二次收敛/渠道页样式上提/CI 修复) | `docs/history/` §15.121 |
| **安全: 已根治 / 平台终态 / 轮换步骤** | `docs/security.md` |
| 安全三件事能不能根治(cron 时间窗/历史扫描/认证头定案) | `docs/history/` §15.124 |

## 关键口径(不可破坏的业务约定)

1. **自有仓(集货仓)不产生销售** — 低库存/断货口径在自有仓恒不触发;
   自有仓用供给侧三口径: 调拨缺口 `own_transfer_gap` / 积压 `own_overstock` / 效期 `own_expiry_risk`
2. **补货模式**: bbcc(B→C 一盘) / traditional(C 仓); 日销取值统一走 `biz.sales.pick_ds`, 绝不拿全国合计兜底
3. **告警是「SKU × 仓」粒度** — 同一 SKU 在多仓各一条; 卡面展示需去重, 弹窗展示全量
4. **计数与列表分离** — 卡面 `(N)` 用后端独立 COUNT(`alertCounts`), 列表可能截断, 二者天然不等
5. **库存月汇总** = 仓型×SKU×69码×仓 聚合, 先清零再覆盖
6. **效期管理三态** — `expiry_managed` 是/否: 是→FEFO 精确批次, 否→到货序 FIFO。
   出入库导入文件含效期 SKU 时, 映射页批次到期日列动态必填并拦截未映射
   (csv/xlsx 同路, §15.259/§15.260); 只做映射联动, 不做行值校验
7. **期初两场景** — 窗口(上月末最后一天 ~ 当月 3 号)内**导入过库存** → 本期期初以导入实盘为准
   (台账 `ledger_begin_adj` + 用户日志 `ledger_override`), 换算 `期初 = 导入量 − 本期净流水`;
   否则用上月期末结转。已结账的期不回改, 要改走 `/ledger/reclose`
8. **趋势等级比较一律走共享常量 + TREND_EPS 死区** — `rolling_predict` 的 1.15/0.85
   及同源补货箭头, 比较时用 `TREND_UP_RATIO`/`TREND_DOWN_RATIO` + `TREND_EPS=1e-4`
   (比值落在阈值 ±1e-4 内一律判"平"); 字面量 1.15/0.85 不得出现在比较处。
   固定精度只能缩小舍入误差、换一批翻转, 根除不了。见 `DEVELOPMENT.md` §7.5 红线 23
9. **长接力任务必须有外部驱动** — EdgeOne serverless 无请求即冻结, 接力任务只靠请求驱动;
   心跳/租约只保块内租约、不推下一块。不能假设有人一直在用 App, 长任务必须配专用外部驱动
   (当前为 Cloudflare Worker 每分钟调 `/health`)。见 `DEVELOPMENT.md` §7.5 红线 24

## 工作流程铁律

- **三条代码红线(2026-11-04 用户定案, 准入条件)**: 详见 `docs/SKILL.md` §11
  - **A 非内联优先**: 新增/调整功能的逻辑落独立文件, 页面/路由只编排; 禁止继续把新逻辑堆进大文件
    (信号: `.py`>600 行 / `.tsx`>500 行 / 单函数>80 行 / 一个文件出现第二套职责)。按职责拆, 不为行数拆。
  - **C 禁用显式 any**: 源码不得出现 `any` 类型关键字; 精确 `interface` + `[k:string]:unknown`
    索引签名 + `String()`/`Number()` 边界收敛, API 动态数据用 `api.get<T>()` 显式泛型。
    门禁: `.eslintrc.cjs` 的 `no-explicit-any` 为 `error`, `npx eslint src` 必须 0 error;
    共享契约在 `frontend/src/api/types.ts`。见 `docs/SKILL.md` §12 红线 C / `history §15.38`
- **B 不硬编码中文**: 界面文案一律 `t('key')`, 新增 key 必须 zh+en 双份且键集合相等;
  后端 `error` 属诊断文本可用中文, 但不能是唯一用户提示
  - **判据: "界面的说法" vs "世界的名字"**。是界面说法 → 翻; 是世界的名字(商品名/仓库名/
    渠道名/订单状态值/规则名/告警模板) → 不翻, 翻了下游匹配就断。见 `docs/history/` §15.142
  - **词表化后必须补解析函数**: 字典存词条键时(`DOC_TYPE_NAMES`/`STATUS_LABEL`/`INV_COLS`),
    必须有 `docTypeLabel()`/`statusLabelOf()`/`colLabel()` 这类出口, 否则键没人渲染
  - **动态拼键是审计盲区**: `t('col.' + id)` 这类拼出来的键, 静态引用检查看不见。
    加列/加字段时必须同步加词条, 靠 `i18n_audit.py` 的 `scan_col_ids()` 兜住
- **i18n 的三个"静默坑"**(都不报错, 只能靠实机发现):
  - 文案漏 `{n}` → 数字被丢弃, 界面只剩单位(「万单」)
  - en 写成 `''` → `t()` 回落中文, 英文界面冒中文(「单 / 件」)
  - 英文比中文长 60% + 固定宽容器 + `overflow:hidden` → 硬裁且**不产生横向溢出**
- **码值不要 `word-break: break-all`**: SKU/条码/单号不是自然语言, 用 `nowrap`(或按 `-` 断)。
  `break-all` 会把 13 位条码逐字折行, 把行高从 58px 撑到 244px
- **`nowrap` 必须配 `overflow:hidden`**: 只写 `nowrap` 而 `overflow` 保持默认 `visible`,
  文字比格子宽时会**画到相邻列上直接叠印**(订单页 69 码事故: 订单号 164px 撞 `max-width:140px`
  的格子, 右溢 35px 压在条码字符上)。码值列宽度用 `components/hammer/codeCell.ts` 的
  `codeColWidth()` 按该页最长值算, 不要再写死 `max-width`
- **store 是店铺, warehouse 是仓库**(2026-11-04 用户定案): 两列语义不许混用。
  改列头时 `locale` 的 `col.store` 与 `components/colLabels.ts` 的回落表**两处都要改**,
  只改一处会在词条缺失时把错语义带回来
- **列表页宽屏自适应**: `Group/Row` 型页面(设置/开发者/回收/渠道)统一用 `.form-page` 容器,
  ≥1024px 自动两列; 不要再写内联 `maxWidth: 500` —— 那会让桌面端永远是竖屏窄条
- **换机先自检**: `python3 scripts/env_check.py` —— 缺 .env / EDGEONE token / push 凭据会一次性列出, 别等 push 才发现
- **先本地, 再线上**: 逻辑验证用 `python3 scripts/local_api.py`(本地直连同库), 推一次 2~3 分钟且云函数 120s 硬限
- **部署判据**: `scripts/deploy_status.py` 输出 `Commit == 本地 HEAD && Prod == yes && Status == Success` 才算部署完成;
  若本机走 `push_api.py`(见下), 本地 SHA 与远端不同 —— 改判「远端 HEAD 与本地 HEAD 逐文件一致」(脚本会自检)
- **先看数据源实际返回什么**(拦截响应看真实分布), 再决定改前端还是后端 — 不要拿前端兜底掩盖口径问题
- **本地回归**: `cd cloud-functions/api && python3 local_test.py` → 0 失败即通过（项数高频变化，以运行输出为准）
  (目录必须在 `cloud-functions/api/`, 否则 `routes/cron.py` 找不到); 前端 `cd frontend && npm test`(项数以运行输出为准)
- **多视口 UI 验证**: Playwright 实测, 参考 `scripts/ui_own_card_measure.py`; 视口 375/390/844/768/1024/1440
  - **i18n 专项快照**: `python3 scripts/ui_shot_matrix.py --serve --locale zh|en --viewport 375|390|844|1440`
    (可分批跑, report.json 自动合并)。三个必踩坑已在 `scripts/ui_preview_env.py` 里处理:
    `service_workers='block'`(dist/sw.js 会给 /api 返回 offline 假响应)、走 `vite preview` proxy
    (线上未开 CORS)、登录后补 `c_welcome_seen`(否则拍到的全是引导页且全报 ok)
  - **单元格叠印专项**: `python3 scripts/ui_overlap_check.py --serve --page all --viewport all --locale both`
    逐单元格比「文字实际宽 vs 内容区宽」, 抓的是"文字压到邻列"。
  - **只查 `scrollWidth` 不够**: ①固定宽 + `overflow:hidden` 的容器会"静默裁切", 溢出为 0 但内容没了;
    ②文字溢出到相邻单元格**不会让 table 的 scrollWidth 变大**, 只是画在别人头上(叠印事故就是这样漏掉的)。
    文案最长的语言一定要眼睛看一遍截图
- **文档同步**: 每项改动记入 `docs/history/<当天>.md` 新 §15.x(根因+实测), 同步 CONTEXT/ARCHITECTURE/UI_DESIGN/CHANGELOG 现行口径, 被取代的旧描述与已完成待办同笔删除, 不只进不出; 取代关系登记 `scripts/doc_gate.py` 旧口径词表, preflight [9/9]+CI 拦截

## 常用命令

```bash
# 环境自检(换机/新会话第一条命令)
python3 scripts/env_check.py
# 推送(github.com:443 在本沙箱不可达, 走 API; 一次一个 squash 提交)
python3 scripts/push_api.py -m "fix(xxx): ..." 
# 部署状态
python3 scripts/deploy_status.py
# 本地直连测试
python3 scripts/local_api.py GET /health
# 前端构建
cd frontend && VITE_API_BASE_URL= npx vite build   # 本地验证留空走 proxy; 部署时按 CI 注入
# i18n 门禁(残留 / 键集合 / 占位符 / 空串 / 列词条 / t 遮蔽)
python3 scripts/i18n_audit.py --gate
# 4 视口 × 双语界面快照(需先起 `cd frontend && npx vite preview --port 4173`)
python3 scripts/ui_shot_matrix.py --locale zh --viewport 375
# 本地回归(注意目录)
cd cloud-functions/api && python3 local_test.py
# git 提交(消息含特殊字符时用文件)
cat > /tmp/msg.txt <<'EOF' ... EOF && git commit -F /tmp/msg.txt
```

## 已知遗留

> 已完成遗留条目定期核销删除，根因与修复记录在 `docs/history/` 对应节。

> ⚠️ **归档切线勘误（2026-11-07 起生效）**：本节下文若出现「365 天切线 / 第 366 天 /
> `today-365`」等表述，均为 **2026-11-06 及之前的历史定案**，按「历史记录不改写」保留原文；
> 现值已由用户定案改回 **180 天**（`core/archive.py` 的 `ARCHIVE_KEEP_DAYS=180`，写侧 cron /
> 读侧 history import 同一常量，判定严格小于 `today-180` → 第 181 天才搬）。
> 当前行为一律以 `docs/ARCHITECTURE.md` / `docs/DEVELOPMENT.md` / `docs/SKILL.md` 为准。

- **后端拼装的分析文案未英文化**(只有中文): 补货备注「7天走弱 · B建议补120.0件(…)」、
  采购建议「🔴 库存告急：只够卖4天…」、任务步名「窗口 1 / 评估分片 1/1」——
  由 `routes/replenishment.py` / `purchase_calc.py` / `cleansing.py` 拼成字符串返回,
  与数字混在一起, 还进任务记录和 Excel 导出。要英文化需把 `note` 改为结构化片段数组
  (前端渲染), 属数据契约变更, 影响导出/历史/告警文本 —— 单独议题。见 `docs/history/` §15.142 五
- 大卡弹窗为全量列表(自有仓 90 条全展示), `maxHeight:70vh` 滚动承接
- **历史归档当前只有近一年可查**: 线上 `daily_stats` 0 行、订单最早 2026-09-03,
  归档侧要到 2027-09 才有第一批数据 —— 这是数据长度问题, 不是功能缺陷
- **增量重建已按「业务日期」落地(2026-11-02 S2-2)**: 数据入口是清洗页导入而非 ERP 事件流,
  一批文件可横跨任意业务日期 —— 所以重建范围只能由 `ordered_at` 决定, 不能由导入时间推导。
  机制: `agg_dirty_days` 队列(主键去重) + 连续日期合并区间(≤7 天/段) + 出队比 ts
  (重建期间的新写入不会被吃掉) + `orders.synced_at` 每日兜底扫描(应用代码可以漏标记, DB 不会)。
  见 §15.111
- **`orders` 业务键已改为四维(2026-11-02 S2-5)**: `uq_orders_biz(channel, order_no, sku, barcode)`,
  写入层同键 upsert(全列覆盖 + `deleted_at=''` 恢复), 重导幂等。与聚合规则(`agg_key3`)、查重口径
  (`dup-check`)三者终于同键。前置修正: 旧键 `uq_orders_no_sku(order_no, sku)` 一直在(此前误记
  "无唯一键"), 所以重复导入是整批 1062 而非翻倍; 真正的错是键比业务键窄 → 同单同SKU换69码时
  第二行 1062 被单行降级 → **少算**。配套三件事见 §15.113: 写前对齐码(防补码导致分叉)、
  旧业务日期并入重建队列(防换日期双计)、订单移出入口查重(否则覆盖成死代码)
- **补录 365 天前的数据当天在历史页查不到**(等下一次 archive 搬走); `/history/coverage`
  已返回 `stale_orders` 并提示。刻意不改查询逻辑 —— 会让每个历史查询多一次全量存在性检查
- **缓存已按域失效(2026-11-02 S2-1)**: 35 个写入口不再共用 `DELETE FROM analysis_cache`, 改为
  `invalidate("<域>")`, 由 `analysis_cache._FAMILY_DEPS`(缓存族 → 依赖域)反推要清哪几族。
  改供应商只清 看板summary/aux/断货风险 3 族, 采购/补货/订单/历史继续复用; 改采购单只清 1 族。
  两道兜底: 域名没登记 → 全清; 缓存族没登记 → 任何写入都清它(`local_test` 静态用例盯住)。
  失效改为**打墓碑**(`created_at=1970` + `tok` 写入令牌), 堵住"重建期间被失效 → 旧值覆盖"的
  脏满 TTL 问题。见 §15.114
- **日销三窗口(SKU 日销)恢复了增量重建(2026-11-02 S2-1 附带修)**: S2-2 删掉"写操作后全量重建
  90 天"时没补增量 → 线上 `sku_sales_stats` 比订单晚一天(补货/采购/断货/健康全读它, 等于
  "缓存很新、数据很旧")。现按脏日期反查受影响 SKU 只重算他们, 影响面 >2000 SKU 才全量
- **物化重建不再分"全量/增量"两套算法(2026-11-02 S2-1b)**: 脏日期 >80 天时原来走
  `_rebuild_day_agg(90)` 单条 upsert —— ① upsert 删不掉软删订单留下的组合 ② 完全没重建快照
  (线上实测: 删 2 单后 `daily_sales_snapshot` 残 1 行, 补货读旧日销)。现全量 = 增量 + 不设批次上限,
  共用「区间 DELETE+INSERT」: agg → 快照 → 日销三窗口。段预算用尽不算完成(余下留队列 +
  `agg_dirty` 置位 → 看板继续降级直查)。见 §15.114 第八节
- **硬删订单的日销孤儿行会清(2026-11-02 S2-1c)**: `sku_sales_stats` 是"有销量才建行", 软删能自愈,
  硬删后 SKU 既不在 orders 也不在快照 → "按受影响 SKU 重建"反查不到 → 旧日销行永久残留。
  现按 `日销表 SKU - (快照窗口 ∪ 订单窗口)` 差集清孤儿, 只在删单类原因下扫, 每日对账兜底一次
- **自有仓采购在途 = 库存导入(自有仓维度)填写的 `in_transit_qty`(2026-11-02 定案)**: 不再从
  `purchase_orders` 反推(那张表没有 qty/received_qty, 恒 0 且与导入值双计)。同日对齐组合键:
  自有仓按 `(sku, 69码, 仓)` 聚合、批次只查 own 仓并按同码同仓优先、告警行用库存行真实码。
  线上 jd 效期 51 → 31(20 条是把 B 仓/platform 仓批次当自有仓的误报)。见 §15.115
- **`cleanse_write._adjust_inventory` 键已补成四维(2026-11-02)**: `(sku, 69码, 仓, 仓型)`,
  `_cur_map` 升五维、INSERT 补 barcode、`beginning_stock` 与 available 同置(否则重算把增量抹成 0)、
  评估上下文复用同一次查询(原逐 SKU `LIMIT 1` 多码串行)。该函数**仍无调用点**(出库联动走
  `_recalc_own_inventory`), 属"启用前先补对"。见 §15.116
- **冷算慢的根因是往返次数, 不是 Python 计算(2026-11-02 S2-6)**: `_assemble` tottime 0.015s /
  cumtime 6.15s —— 组装阶段 99% 是它内部 21 条串行 SQL 的往返(线上单次 ~57ms)。本轮只合并同源查询
  (三计数合一 / 回款一条 GROUP BY / 品牌按日一次取 / 只看被消费的列 / DDL 进程内一次 / 去 800 分片),
  并让 `_assemble` 接收并行池预取值(全注入时零 SQL)。往返 22→14 / 23→16 / 10→7, 输出与旧实现逐字段一致
  (jd/other summary + aux 四组; own_health 仅并列定序差异, 已补稳定次级键)。**不加缓存、不拖 TTL**。
  线上实测冷算 1.45s → **0.57s**(查询 0.53 / 组装 0.04), 线上返回与本地同版本 0 差异。见 §15.117
- **库存删除可恢复 = 归档表快照(2026-11-02 S2-7, 用户定案)**: 先钉事实——inventory 删除原是
  **硬删**、`deleted_at` 无写入路径(软删 0 条), 此前"重算不过滤 deleted_at"待办的前提有误。
  口径「恢复删除 = 复原删除时的快照」落成 `inventory_archive` 归档表(而非软删: 60 处读路径
  零改动、唯一键不占位): DELETE 先快照后删; `POST /inventory/{iid}/restore` 原样插回, 同业务键
  已重新导入则拦截; `_recalc_own_inventory` 补 deleted_at 过滤(防御)。恢复 UI 待接(接口已备)。
  见 §15.118
- **启动 DDL 版本门禁(2026-11-02 S2-8)**: 实例冷启动原发 ~50 条幂等 DDL; 现 schema(表+索引)
  全部收敛为 schema_create.py 声明 + `SCHEMA_VERSION` 门禁 —— 热路径**一条 SELECT、零 DDL**,
  全量执行失败不写版本(下次重试)。以后加表/索引 = 改声明 + bump 版本, 不再写迁移检查。
  **改 schema 必 bump `SCHEMA_VERSION`, 否则存量实例不执行新声明**。见 §15.119
- **冗余清理 + 补列/探测统一(2026-11-02 S2-9)**: 4 个实证死代码删除; 三套补列合并为
  `_COLUMN_ADDS`(受门禁管); M0/M1/规则修复/退役四段**整体删除**(线上实证使命完成后定案),
  冷启动 7 条探测 SQL 归零; 90 天物化重建/69码补齐/规则恢复的复用做法见 §15.120 第三节
- **历史归档页信息层级已二次定案(2026-11-02 §15.121 第五节)**: 首卡片去壳走裸排版
  (`.hist-headcard`), 「含 1 年以前」删除 —— cron 是**严格小于** `today-365`, 实为第 366 天
  才搬, 写死"1 年"会差一天; 归档状态(暂无归档/已归档)在**锤子菜单底部** `.hist-arc`,
  "新订单哪天起进归档"由后端 `archive_day` 给(前端不自己算时区); 页面 `hist-meta` 只写一次
  区间, 来源行降级为"归档 N 天 · 订单 M 天"。**不要再把归档状态搬回页面卡片**。
- **CSS 死类要随手删**: 控件迁走(`.hist-row/.hist-pill/.hist-date/.hist-sub`)后留着,
  后来人会以为页面还有一套自绘控件。改 UI 时顺手 `grep` 一遍引用。
- **同页只能有一个时间口径(2026-11-02 §15.122)**: 历史页汇总跟随菜单区间, 同比原先写死
  「近 30 天」—— 选 90 天时同页并存两个口径且无任何说明。现 `history_yoy` 收 `start`,
  与汇总同窗口、同 400 天截断。**任何"卡片自带时间范围"的写法都要跟着菜单走, 不要写死**。
- **加了会改变结果的入参, 必须同步改缓存 key**: `yoy` 加 `start` 后 key 补 `_s`, 否则同 `end`
  不同起点共用结果, 且只在命中缓存时复现(线上"时好时坏", 本地难查)。
- **前端不要自己算时间窗口**: 区间一律取接口返回的 `cur.start/end` 展示。前端按预设再算一遍,
  后端一截断标题就显示假窗口 —— 与 `archive_day` 同一类"两处各算一份"的坑。
- **口径提示放标题行, 不放卡片中部**: 长句压住 KPI 与图表之间是"先看数再看解释"; 现为
  「区间汇总」标题右侧 10px 胶囊「非 GMV 口径」, 完整长句挂 `title`。
- **本地起后端的正确姿势**: `.env` 凭据 + `uvicorn`, 生产由 Makers 框架剥 `/api` 而 uvicorn
  不剥 → 套一层 ASGI 中间件改 `scope["path"]`。**dev 代理指向线上时, 线上跑的是旧代码**,
  排查"改了没生效"先直连后端验接口。验证完 `git checkout -- frontend/vite.config.js`。
- **cron 有第四道锁: 时间窗(2026-11-03 §15.124)**: 平台 schedules 注不了 header → 鉴权做不了,
  于是守"危害": `_throttle` + `_claim` + **`_off_window`** + 失败 `_unclaim`。窗口按 `Asia/Shanghai`
  显式算, 边界来自实测(平台触发稳定早 57~60 秒), 窗口外**零 SQL**。
  **加新 cron 任务必须同时接窗**(`_WINDOWS` 登记 + 端点调 `_off_window`), `local_test` 有"防漏接"断言。
  `ping` 与 `continue_tasks` 永远不要设窗 —— 后者被请求驱动直接调用, 设窗会打死续跑。
- **"只能人工复查"要先量规模(2026-11-03 §15.124)**: git 历史扫描曾被写成"受 refs 限制只能人工",
  实测 424 个 blob 扫完只要 3.4 秒。现 `audit_secrets.py` 默认扫三个面(历史 blob / commit message /
  reflog 脱分支), CI `fetch-depth: 0` + 每周一定时。**下次想写"无法自动化"时先跑一遍再下结论。**
- **安全工具的输也要脱敏**: 审计脚本初版把 `.env` 与 `.edgeone/auth.json` 的真实值打到了终端 ——
  比不扫更糟。凡是要打日志/终端的疑似密钥一律 `前4位***(位数)`; 密钥本体目录(`.env*`、`.edgeone/`)
  不参与"硬编码"判定, 它们由"是否入库"来管。
- **`X-Auth-Token` 是终态, 不再讨论回退(2026-11-03 补)**: 网关改写 `Authorization` 是平台行为,
  应用层改不了; 加 Bearer 回退会让"是否 401"变成随机现象。重估条件与 30 秒验证法见
  `docs/decisions/0001` —— **没有验证方法的"终态"就是懒惰**。
- **列名写错只有 SQL 冒烟能抓(2026-11-03 §15.127)**: mock 按 SQL **片段**匹配 —— 列名写错照样命中、
  照样返回假行、照样绿。`local_test.py --sql-smoke` 用 `EXPLAIN` 对生产库做名称解析(零副作用:
  不读行不加锁不执行)。首次运行抓到 3 个真缺陷, 其中"批次对账第④段从未跑成"和"采购在途恒 0"
  都是被 `except` 吞成降级的。**写了新 SQL 先问: 它会被冒烟收集到吗?** 未被测试触发的分支等于没验。
- 审计待办: ~~S1~~ → ~~S2-3~~ → ~~S2-4/A~~ → ~~S2-2~~ → ~~S2-5~~ → ~~S2-1~~ → ~~S2-6~~ → ~~S2-9~~ → ~~S3-4(真实 SQL 冒烟)~~ → ~~S3-1(四大页+App 拆分全部完成: Dashboard 2070→1143 / Rules 2769→840 / 清洗 2398→1005 / 建议 2192→618 / App 1471→1040, §15.136)~~ → ~~S3-2/S3-3(42 处裸 fetch 收口到 apiJson, §15.137)~~ → ~~S3-5(迁移框架，2026-11-04 d11b551)~~; S3-6(async 化)明确不做（截至 2026-11-17：第二轮审计修复 #1–#4 已做，#5/#6 未批准，见 §15.225–§15.229）
- **拆分必须连过两类门禁(2026-11-03 §15.138)**: S3-1 只验了行为等价, CI 红灯由另
  一类翻车补课——eslint 25 个残留未使用 import + local_test 四条静态断言 grep 的还是
  RulesPage.tsx 单文件。现 `_rp` 断言改扫「主页面 + rules/*.tsx 拼接」, 与拆分位置解耦。

### 2026-11-09 新增遗留（性能判据口径，均**未改**，别误当回归）

- **P6-1 storm 写入下限**：`expect_min = writers×secs/write_gap×0.5` 是理想节奏估算；
  实测 `busy_share` 0.909~1.0（写每次都在等重建）→ §15.205：S2 19/20 / S4 35/41 / S5 20/25，
  三场景 **86 次写全 200、`fail=0`、`fail_at=[]`**。**写本身没失败，只是更慢**，
  三条核心判据（0×503 / 0 不完整 / max<10s）全过。要改需按场景标定下限，且必须保住
  「防假 PASS」底线（这条判据本就是挡"压根没压到写"的）。
- **P6-2 `hot` 轮 1 = warm-up 尖峰**：`hot_single` 3 轮首轮 207/1263ms（CV 1.271 顶穿）；
  §15.205 `hot_multiconc` 5 轮同病：p95 `1437/560/606/495/507` → CV **0.643**（阈值 0.20）、
  极差 942ms（阈值 150），而**绝对阈值 5 轮全过**，轮 2~5 极差仅 111ms。
  根因是 `wait_quiet` 要求"无重建 ≥10s"才开跑 —— **等待本身在制造冷启动**（本轮只等 4.5s 就放行，
  但实例已静默 ~3 分钟）。**不要**靠放宽 CV 阈值转绿；正解是丢 warm-up 轮或按轮数分档
  （属改测量口径，需明确授权）。
- **P6-3 `cold` 无 `timing` 项被静默跳过**：`_judge_cold` 只判有 `timing` 的项，repl 150s
  轮询 timeout 不会让 cold 整体 FAIL —— 存在**假 PASS** 缺口。§15.205 复现：3 kind 里只有
  `purchase` 有 timing（1/3）→ 判 PASS；`repl` 事后 `gen 54→64 @16:45:38 total=3.0s`、
  `disposal` 驱动一次读后 **5s 自愈**（48→49，`swr=true fresh=327s`）。
  `timeout` 描述的是**排队**（heavy 单飞、3 kind 同时 stale），**不是失败**；
  根治要把「排队时长 / 重建时长」拆开（属改测量口径）。
- **503 不是"边缘层的、与应用无关"**（§15.204 更正 §15.203 的过头结论）：`srv=-1` + 无
  `X-Srv-Ms` + `Tencent` HTML 白页，只能证明**这一次响应由边缘生成**；触发它的是
  「实例冻结（S4 前静默 2573s）→ 冷启动 × 8 并发 × 4 写触发的后台重建占满执行槽」。
  证据：`hot_single` 同一静默期轮 1 `boot` 1263ms、轮 2~3 回落；S2(2 写) 0×503 / S4(4 写) 4×503；
  4 个 503 分散在 4 个不同接口各 1 次（不是某条代码路径）。**已根治并线上复验**：前端 GET 对
  502/503/504 有界退避（≤2 次/≤2s，超时与写不重试）+ 连接池排队 6s 封顶返回可重试 503
  → §15.205 三场景 `bad: []`，**S4 4×503 → 0×503**。残余 1 条是边缘 **500**（`boot` @`t=0.84s`）。
  **不要**再去代码里找"抛 503 的地方"，也**不要**用它判性能退化；要判请用 `bad[].t` 时间轴。
- **P6-4/P6-5 待办**：`hot_single` 加不计入统计的 warm-up 轮；`writes.codes`（已补，§15.205 用上，
  三场景 `{"200": n}` 直接证明写没失败）用于点名写失败状态码。
- **P6-6 边缘 500 与 503 混计**（§15.205 发现，§15.207 排查）：`storm` 只数 `503`，边缘 **500 白页**
  落进 `inc`，本轮 S2 那 1 条是 `boot` **500 @`t=0.84s`**。排查出**五个缺口**：
  **A** `app_headers=false` **不能**证明边缘生成 —— `exception_handler(Exception)` 在
  ServerErrorMiddleware（http 中间件之外），应用未捕获 500 也不带 `X-Srv-Ms`（TestClient 已复现）；
  定性必须看 body（边缘=HTML，应用=JSON 无 `data`）。
  **B** `non200` 采了但判据不用，「非 200」覆盖全靠 `complete()` 副作用。
  **C（高）** `KNOWN_EMPTY={alerts}` + `{"data":[]}` + HTTP 500 → `complete=True`
  → **三条判据全过**，真实假 PASS 路径，违反红线 8①。
  **D** 500 与空数据同桶，失败原因被读错。
  **E（中）** `pct()` 剔除 `srv<0` → 白页请求**不进 p50/p95**（成功请求的分位数，幸存者偏差）。
  **已修（§15.208）**：`hit` 的 `complete` 带 `status==200` 前置（C 已堵，非 200 一律不完整）；
  新增 `_classify()` → `edge`/`app`/`app_uncaught`/`net`，`bad[].src` + `bad_src` 直方图（D 落地）；
  `_summary.srv_failed` 显式报分母（E 可见）；注释已纠错（A）。守门：`scripts/perf/p66_selftest.py`
  **34/34**（纯打桩零 RU，含反证）。**未做**：`_judge_storm` 加 `non200==0` —— 属新增判据，
  改判定标准需单独授权。**不要**把 500 并入 `status503`。
- **P6-7 分位数分母不含失败请求**（§15.207 新增，§15.208 缓解）：`K.pct` 过滤 `srv>=0`，
  所以 p50/p95 是「成功请求的」。一次 10% 白页的故障，剩下 90% 的 p95 照样漂亮。
  引用性能数字时必须带 `n`、`srv_failed`（已落 `_summary` 与行内打印 `sfail=`）。
  彻底根治（把失败请求按超时上限计入分位数）属改测量口径，未做。

### 2026-11-16 遗留（全链路验收发现 → 同日已根治 7 项，剩 1 项定性更正）

> §15.211~§15.213 已关闭 P6-8/9/10/11/12/13 + 未登录 401。下面保留**原描述**并标注现状，
> 便于回溯"当时为什么这么判"；已关闭项不再作为待办。

- **P6-10 批次四维对账偏差（中）→ 定性更正，不动（§19.7）**：~~缺的是出库按批次扣减~~
  **是错的**。实测 `Σbatches` 与 `期初+入−出` 在 jd 自有仓 10100 行里 10097 行（99.97%）
  严格相等，且 `available_qty` 恒等于 `beginning_stock` —— 扣减链路（`_allocate_to_batches`：
  精确优先 + FEFO 降级）完整在跑，偏差来自 **seed 把库存数与流水当两套数据生成**。
  用户定案：不动。

### 2026-11-16 遗留（§15.211~§15.213 之后仍未做）

- **P7-1 8 个批量写端点不做"部分成功"反馈（中）**：`orders/batch`、`rules/batch`、
  `inventory` 批量等已有 `ids` 非空校验，但 id 里混着不存在的会被静默跳过。
  语义是"部分成功"，要先定返回结构（`{ok, updated, missing:[...]}`）再改，不能直接套单条的 `ok:false`。
- **P7-2 `rules.restore` 的评估触发粒度（低）**：现在恢复一条规则 = 全渠道浅档（接力任务，
  但仍扫全部 SKU）。精确到"该规则产出过的 alert_type"更省，需要 alert_type→规则的反查索引。
- **P7-3 前端评估进度条（低，产品决策）**：接力任务有 `progress{stage,chunks,skus}`，
  可做进度条；当前只有"重算中"横幅。
- **P7-4 并发只压到 8~19 会话**：100 万单/1 万 SKU 仍是结构预测，未做等比例实测（历史遗留，未变）。
- **P7-5 `admin123` 弱口令**：多脚本依赖，`--reset` 能力已就位，未改（历史遗留，未变）。

### 2026-11-16 遗留（§15.214 之后新增）

- **P8-1 日销口径已收敛（2026-11-16，用户定案）**：四家（补货/进销存/看板/告警）统一读
  `ds7_cut/14_cut/28_cut` + `rolling_predict`；采购保留 14/28 双窗口（设计，权重沿用原值）。
  同名不同值消失。**代价**：进销存/看板日销中位 −23.9%，告警消失 0.8~0.9%，采购建议量约 −20%；
  稀疏销售 SKU 的 `shrink` 收缩会压低日销（漏报风险，处置靠调阈值）。
  口径见 `docs/ARCHITECTURE.md` §日销口径，影响数据见 `CHANGELOG.md` 第十五批。
- **P8-5 趋势长基准的稀疏伪影（中，等产品定）**：补货第三档箭头 = 近 28 vs 近 56，两侧
  都是 cut 单窗口。但 `nnz28<3` 的 SKU 只有 28 天窗口被 `shrink`（×nnz/3），56 天窗口大概率
  不 shrink → 比值偏小。抽样 27.3% 的 SKU 属这类，其中 70.2% 判「下滑」，多半是伪影。
  后端能识别（`nnz28` 列），前端判据在 JSX 里，加 `na` 要动渲染 —— 本轮按指令未动。
  两种落法见 `docs/history/2026-11-16.md` §15.220 七。
  关联的**活性门控**（补货 `_act` 用 round 到 1 位后的 `ds14` 判「近 7/14 天有无销量」，
  原始 0.04 被 round 成 0 → 主值 ×0.5，实测 1,143 行）**用户定案不动**：0.04 这种极端稀疏
  本来就该弱化，补它是过度设计。两条一起留着，别再单独"优化"其中一条。
- **P8-6 数据新鲜度曾经完全静默（已修，2026-11-16）**：功能 2026-10-29 上线
  （`data_freshness` 表 + 标题/胶囊圆点），但两个缺陷叠在一起使它在**最常见的失效场景下
  不报警**：① 阈值一刀切 `≤7 天 = 正常`，而日更数据停 7 天恰在阈值内（实测 11-09 断更到
  11-16 正好 7 天、`level=0`，前端一个圆点都没有）；② 判据只认 `last_import_at`（操作时间），
  且记账值本身取的是"这批文件里的最大业务日期"（`order.last_biz_date=11-12`，库里真实
  `MAX(ordered_at)=11-09`，差 3 天假新鲜）。现行口径见 `docs/ARCHITECTURE.md`
  数据新鲜度节（§15.263–268）；阈值是代码常量 `_FRESH_TTL`，新增 `doc_type` 必须同时登记。
- **P8-7 采购 14/28 曾与主值混粒度（已修，2026-11-16）**：主值与 56 取 69 码行、14/28 取
  SKU 合计行 → 同一行三个值来自两个粒度。实测 97 个多码 SKU 里 120 行受影响，57 行箭头
  方向反了（如 SKU-00082-J 展示 0.7/0.2「上升」，同码真值 0.2/0.2「持平」）。现统一
  「有码读码行、无码降级合计」（与补货 `_rd()` 同法），9442 行三列 0 差异。
- **P8-8 降级直算的削峰基线恒空（已修，2026-11-16）**：`get_sales_digest` 与
  `dashboard_stock_risk` 的降级分支只取 28 天，而 `smooth_promo_spikes` 的基线取 28~60 天
  → 基线恒空 → **削峰静默失效**（不报错、不告警）。11.1% SKU 日销偏高、最大 2.06 倍。
  现两处都改「取 90 天 + `cut_series(28)`」，与物化重建同法。回归加了全仓扫描：任何消费方
  直接调 `smooth_promo_spikes` 即失败（只允许经 `cut_series`）。
- **P8-9 季节系数曾有两套读法（已修，2026-11-16）**：补货只查本渠道行（缺则 1.0，不认全局
  默认），采购把「本渠道 + `channel=''`」塞进 dict 互相覆盖（顺序由 MySQL 返回序决定）→
  只要存在全局行，本渠道配置就被盖掉。现统一 `core.metrics.season_factor`，读
  `channel_cfg`（渠道行覆盖全局），解析规则（仅 enabled 生效、多档取最高）只写一次。
  季节保存点补了 `invalidate_cfg`（否则改完 60s 内仍按旧值算）。
- **P8-10 物化加列不回填（已加自动守卫，2026-11-16）**：`_COLUMN_ADDS` 只改 DDL，
  存量行新列恒 0，读侧 `or 0` 把 0 当"真的没有" → 既不报错也不降级。实测 other 渠道
  82,264 行 `ds56_cut=0` 而 `ds28_cut>0`，趋势箭头恒判「上升」。现 `get_sku_sales_stats`
  入口有列级哨兵（`ds28_cut>0 AND ds56_cut=0`，每渠道每进程最多查一次），命中则后台
  重建一次并复核，成功置 `ok`、失败冷却 600s 重试。**残余**：守卫是进程内的，云函数多实例
  会各查各的（一条 `LIMIT 1` 索引点查，代价可忽略）；重建 187s 在后台，期间页面仍读到
  旧值 —— 属可接受窗口。
- **P8-11 采购导出 `type=purchase` 兼容别名已删（2026-11-16）**：§15.221 曾把旧值收成
  `purchase_suggestions` 别名。本轮全仓核对**零消费方**（前端导出只传 slow /
  purchase_suggestions / replen，三元末尾的 `: 'purchase'` 是死兜底），按红线删净后端
  三处 + 前端兜底。旧值改为在 `create_export` 处明确报「未知导出类型」——静默给错表
  变成显式失败。**别再加回别名**：要加先给出真实调用方。
- **P8-12 稀疏 SKU 的显示层舍入伪影（低，不修）**：接口字段 `round(1)` 会把库内
  `ds56=0.048` 显示成 `0.0`，而 `ds28=0.071` 显示成 `0.1` → 前端看到「28>0 但 56=0」，
  实测 4459 行（jd/traditional 2255）。库里原值都 >0，**真覆盖缺口 0 行**。
  验证脚本必须回库看原值（`caliber_probe.py online` 已这么做），不能用接口显示值判 0。
  渲染按用户指令不动。
- **P8-4 `replenishment_config.active_factor` 是死配置（低）**：seed 写了 `'1.0'`，但采购/补货
  实际读的是 `season_config_<mode>`，没有任何代码读这个键。要么接上要么删掉。
- **P8-2 `season` 系数已配置但全 disabled（低）**：`jd` 的 `season_config_bbcc` 有 618/1111/年货节
  三条（1.3~1.5），当前 `enabled:false` 不生效。启用前要确认补货建议量能接受 30~50% 的上浮。
- **P8-3 `rule_eval` 没有前端看守（中）**：`taskWatch._kindOf` 对未登记类型返回 `null` 不接管
  —— **安全**（不会误推、不会把别人任务写成 error），但也意味着它只靠 `continue_tasks`
  60s 一轮推进，缺前端 3s 轮询那层加速（实测 6 轮 384.7s）。要做快应**新增看守端点**
  （仿 `/api/cleansing/eval-status?driver=frontend`），**不是**放宽 `_kindOf` 的兜底 ——
  那正是 §15.215 与 `core/eval_kick.py:15` 两次事故的来源。详见 §15.215 七。
- **P7-3 已部分完成**：`rule_eval` 的**显示**已修（不再叫"数据清洗导入"），但**进度条仍未做** ——
  它的 params 是 `{chunks,rows,hits,ch,cursor}`，缺 `total/offset`。要做需先在
  `core/rule_eval_task` 落"总 SKU 数/已评数"，属独立改（见 `TaskCard.tsx` 注释）。


### 2026-12-30 遗留残留（§15.255–270 收口后未决）

- **批次偏差残差 4 行待裁定**：jd 3 / other 1，校正方式未定，告警留痕不自动修。
- **summary 约 0.95 秒**：受入口+数据库往返地板限制，毫秒级未达（§15.258/262）；
  间歇约 15.4 秒 TLS 握手挂断（EdgeOne 边缘侧）。

## 用户偏好

- 中文交流; 决策由用户拍板时, 选项要带推荐与理由
- 痛点出现时要求"彻底根治", 不接受前端兜底糊弄; 要敢报"我判断错了"并回滚
- UI 必须先完整读 `docs/UI_DESIGN.md` 再动手; 实测(浏览器量尺寸)优先于推断
- **"存词条键、渲染时 t()"必须查全消费方**: 写入方对了不够 —— riskTabs 两处渲染点漏 t(),
  中文界面弹出英文键名; 新增键值数据时 grep 它的所有消费点逐个确认
- **表头不许渲染 col.label / 字段名原文**: 一律走 colLabel(col.id) / fieldLabel(name),
  哪怕 label 当前恰好是英文 —— 那是词条键占位, 不是文案
- **触屏看不到 title/悬浮**: 需要"看全文"的信息(如备注列)必须给点击展开, 不能只靠 title
- **后端中文句子要双语, 用「新增结构化字段」而非替换**: 保留原 `note`/`name` 字符串
  (导出/历史/告警零改动), 另加 `note_segs`/`name_key+p` 供前端 t() 渲染; 中文串由
  `zh_note(segs)` 单一真源产出, 禁止两份手拼。前端必须有无 segs 时的回落路径
- **新增 log_type 必须登记 `routes.misc._LOG_SCOPE_TYPES`**: 否则该日志在质量日志页(user)/
  开发者页(dev)/导出/归档全被 IN 过滤掉 —— "写了等于没写"(本轮抓到 rule_guard、
  api_unhandled 两个 error 级)。`local_test.py` 已有静态自检, 加类型后跑一次
- **静态自检必须反证**: 临时移除一项确认会报错, 否则「全绿」可能只是正则没扫到东西
  (同 `i18n_audit.py` 探测用必然不匹配的 bogus 参数)
