# 号卡更换与激活办理平台（SIM Replacement & Activation）

一个用于演练两类业务的全栈系统：
1. **号卡更换**：“客户申请换卡 → 身份核验 → 营业分配兼容卡 → 网络准备/停旧/启新 → 客户确认可用 → 结清”；
2. **临时终端借用（本期新增）**：客户手机送修期间“借用临机 → 资料承接 → 维修员跟踪原机 → 修复交还 → 归还检查与映像复核”。

**所有客户、证件、号码、ICCID/IMSI、套餐、身份结果、网络回执、临机、配件、备份资料与设备映像均为虚构，由项目内置适配器、虚构卡库与设备模拟端生成，不接触任何真实通信账户、真实手机或外部账号。**

技术栈：React 18 + TypeScript + Vite、FastAPI + SQLAlchemy 2 + PostgreSQL 18；自带模拟时钟、网络/制卡适配器与**真实文件系统设备模拟端**。

---

## 1. 一键启动（Docker Compose）

```bash
docker compose up --build
```

- PostgreSQL 18：compose 网络内 `db:5432`，宿主映射 `127.0.0.1:5433`（避开本机 5432），库/用户/密码均为 `ccdev`
- 应用与前端：<http://localhost:8000>（FastAPI 直接托管 `frontend/dist`）
- 首次启动自动建表并写入虚构数据
- 接口文档（附加项，全栈项目不强制）：Swagger UI <http://localhost:8000/docs>，OpenAPI <http://localhost:8000/openapi.json>

> 说明：本交付工作容器内没有 `docker` 可执行文件，因此 Compose/Dockerfile 已按规范编写并通过 YAML 解析校验，但**镜像构建未在本工作区实际执行**；下列“本地验证”全部使用预装运行时真实执行通过。

---

## 2. 本地开发启动（已在交付环境真实验证）

环境已预装：Python 3.12.10、Node 22.14.0、PostgreSQL 18.1（127.0.0.1:5432，库/用户/密码 `ccdev`）。

### 2.1 启动后端

```bash
cd backend
/opt/python-3.12/bin/python3 -m venv .venv
.venv/bin/pip install -r requirements.txt \
  -i https://pypi.tuna.tsinghua.edu.cn/simple

# 默认 DATABASE_URL 已指向 postgresql+psycopg://ccdev:ccdev@127.0.0.1:5432/ccdev
# 自动化验证建议关闭“自动走钟”，改为脚本显式 tick：
SIM_AUTO_START=0 ALLOW_RESET=1 \
  .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
```

健康检查：<http://127.0.0.1:8000/api/health>

### 2.2 启动前端（二选一）

方式 A：Vite 开发服务器（热更新，`/api` 代理到 8000）

```bash
cd frontend
/opt/node-22/bin/npm install --registry=https://registry.npmmirror.com
/opt/node-22/bin/npm run dev
# 打开 http://localhost:5173
```

方式 B：构建后由后端统一托管（推荐演示，单端口）

```bash
cd frontend && /opt/node-22/bin/npm run build
# 产物在 frontend/dist，FastAPI 会自动挂载到 http://127.0.0.1:8000/
```

---

## 3. 测试账号（密码见下，均为虚构）

| 角色 | 账号 | 密码 | 能做什么 |
| --- | --- | --- | --- |
| 管理员 | `admin` | `admin123` | 全部界面与全部操作（推荐演示用） |
| 营业员（王岚） | `clerk01` | `test1234` | 受理、身份核验、分配/改分兼容卡、看卡库存；临时终端建借用单、资料承接、移卡、交付、续期 |
| 网络办理员（陈工） | `net01` | `test1234` | 挂失、准备配置、停旧、启新、查询原指令、刷新配置、推进模拟钟 |
| 回收员（周回收） | `rec01` | `test1234` | 归还检查、恢复出厂清除、查询未知回执、开机、重新读映像复核 |
| 维修员（孙维修） | `tech01` | `test1234` | 跟踪维修客户原机（登记维修/修好/修机失败），修好不自动结束借用 |
| 客户 李明 | `13900001111` | `test1234` | 仅本人号码申请、核验、确认可用、结清；确认交还临机 |

另有 7 个虚构号码 `13900001111` ~ `13900007777`，开户证件号见验证脚本 `IDCARD` 或订单详情的“填入开户证件号”提示。登录页可一键填充账号，也可“重置虚构数据”。

---

## 4. 业务模型与关键规则（如何落到代码）

- **四类身份分离**：客户 `ss_customers`、号码 `ss_phone_numbers`、实体卡 `ss_sim_cards`、激活凭据 `ss_credentials` 各有独立 ID；订单 `ss_replace_orders` 只编排它们之间的关系。
- **唯一激活约束**：`ss_credentials` 上有 PostgreSQL **部分唯一索引** `ux_ss_credentials_one_active (number_id) WHERE status='active'`；服务层再对号码行 `SELECT … FOR UPDATE` 加锁。并发建单同样用号码行锁 + 在办单部分唯一索引 `ux_ss_orders_one_open_per_number` 双保险。
- **制卡完成 ≠ 激活**：准备配置成功只把新凭据置为 `prepared`（未激活就绪），只有启用回执成功才置 `active`。
- **配置继承**：准备时把当前已确认套餐、权限、账期日写入 `profile_snapshot`；已用流量/通话/权益计数与权益流水挂在号码/订阅上，**换卡不清零、不改账期**。准备期间若套餐变更获批（`plan_version+1`），快照变 stale，启用会被 `PROFILE_PLAN_STALE` 拒绝，必须 `refresh_profile` 后再启用。
- **两条办理时序**（模拟时长：准备 2 分钟、停旧 1 分钟、启新 1 分钟，总 4 分钟）：
  - `prepare_first`（旧卡在手的正常升级）：备 0–2、停 2–3、启 3–4；**预计中断 T+3~T+4**；准备失败时旧卡仍 active、零中断。
  - `stop_first`（旧卡不在手/先撤旧）：停 0–1、备 1–3、启 3–4；**预计中断 T+1~T+4**；若准备失败，客户已在中断中，需紧急改分卡重备，实际中断会拉长。
- **报失强制先挂失**：`reason=lost` 不允许 `prepare_first`，且没有成功的 `report_loss` 指令时，停旧/准备都会被 `LOSS_FIRST_REQUIRED` 拒绝。
- **指令四态 + 预计/实际时刻**：`ss_network_commands` 记录 `sent / succeeded / rejected / unknown`，分别保存预计完成时刻、适配器真实执行时刻、平台确认时刻；页面分“预计 vs 实际”展示。
- **停旧结果未知的纪律**：回执丢失时，适配器侧已成功但平台超时置 `unknown`，此时启用、改分/另开第二张卡都返回 409；只能对**原指令**发起 `query_command`，以适配器留底为准落地结果，中断起点按网络真实执行时刻追溯。
- **迟到/重复回执**：`ss_scheduled_receipts` 可编排未来回执；对已终态指令的重复/迟到成功回执只写 `ss_command_receipts`（`applied=false` + `ignore_reason`），不会复活旧凭据或产生第二个 active。
- **已启新不可一键回滚**：对已激活订单直接取消返回 `USE_CONTROLLED_EXCHANGE`；只能创建受控退换单，网络台停退新凭据（`returned`、卡 `quarantine`），**旧凭据保持 stopped 不恢复**，并留下营业重新发卡待办。
- **仍需办理的任务**：`ss_task_items` 在每个关键状态生成/完成/作废对应角色待办，四个界面与订单详情均可见。

---

## 4B. 临时终端借用 / 维修 / 回收 模型与关键规则（本期新增）

### 身份边界（题目硬性要求）

- **五类身份分离**：客户、号码、可移除实体 SIM 卡、临时终端、号码激活凭据各自独立建表（`ss_customers` / `ss_phone_numbers` / `ss_sim_cards` / `ss_loan_devices` / `ss_credentials`）。
- **设备借用与号码凭据分别记录**：把临机借给客户，只在设备映像里登记“当前插入的 SIM 与号码凭据引用”（`granted_by_loan=false`），**不改变号码凭据归属，不产生新的 active 凭据**——借给某人不自动让其拥有该号码。
- **可移除实体 SIM 移动留痕**（`ss_sim_moves`）：移卡必须先“确认原机已取出该卡”，否则装临机返回 422 `REMOVE_FROM_ORIGINAL_FIRST`；三步为 `removed_from_original → in_loan_device → returned_to_original`，每步记录确认人与模拟时刻。

### 资料承接（两种方案，客户已明确允许）

| 方案 | 逻辑大小 | 吞吐 | 交付等待 | 客户可用内容 | 取舍 |
| --- | --- | --- | --- | --- | --- |
| 完整恢复 `full` | 10GB | 1GB/模拟分 | **10 模拟分钟** | 通讯录 + 必要应用工作区 + 其他应用 + 相册/视频（含无关照片）+ 短信 | 资料齐全但等待久、把无关照片带到借机、清除面大 |
| 最小承接 `minimal` | 1GB | 1GB/模拟分 | **1 模拟分钟** | 仅通讯录 + 已列明的 3 个必要应用工作区（企业办公/政企云盘/聊天工作号） | 较早可用、清理面小；相册/短信/其他应用暂时不可访问 |

- 完整恢复必须客户**明确同意**（`consent=true`），否则 422 `FULL_RESTORE_NEEDS_CONSENT`；客户拒绝完整备份时改用最小承接，实际恢复范围（`restore_scope` / `restored_gb` / `restore_summary`）写入借用单与设备映像。
- **小样本承载实际内容**：10GB/1GB 只是逻辑大小，用于按“逻辑大小 ÷ 吞吐”算等待；设备上真实生成的是小样本文件（vCard 通讯录、应用工作区 JSON、相册/短信样本、`restore_manifest.json`），**不生成等大占位文件**。临机可用空间 20GB，两种方案均放得下。
- 必要应用都有本地模拟资料，系统不猜测任意应用密码、不破解备份。

### 设备模拟端（真实文件系统，不是数据库标记）

- 根目录由 `DEVICE_SIM_ROOT` 指定（本地默认 `/tmp/ss-device-sim`，容器内 `/app/device-sim`），每台临机一个目录：`manifest.json`（配置清单）+ `system/`（系统区）+ `profiles/<借用单号>/`（客户资料隔离目录）。
- 承接时真实写入客户目录与 `credentials/credential.json` 引用；归还清除时**真实删除目录并重写 manifest**。
- 回收员必须调用“**重新读映像**”（真实 `rglob` 遍历目录）核对：无本次客户目录、无凭据文件/引用、插槽无 SIM，复核通过（`verified`）设备才回 `in_stock` 具备再次借出资格。**不能只把数据库的已清理字段改成真。**

### 状态纪律与责任

- **原机修好不自动结束借用**：维修员只更新 `ss_repair_orders`；必须客户确认“资料与 SIM 已返回、配件实际归还”后，才进入回收检查。
- **关机、恢复出厂请求已发出、清除回执未知，均不算已清理**：清除状态 `requested/succeeded/failed/unknown/verified` 五态；只有 `succeeded` 后再映像复核 `verified` 才算干净。
- **三类故障**（建单时 `fault_flags.wipe_fault` 注入）：
  - `wipe_fail` 清除失败 → 设备 `quarantine`、借用 `failed_clear`、挂 `quarantine_handling` 待办，隔离机不可再借，人工处理后重试。
  - `network_down` 还机网络中断 → 回执 `unknown`，查询以真实映像为准（`NETWORK_INTERRUPTED`），回收台登记“网络已恢复”后重新清除。
  - `powered_off` 关机 → 清除被拒 `DEVICE_POWERED_OFF` 且资料保留，开机后重试。
- **两人借同一终端**：设备行锁 + 部分唯一索引 `ux_ss_loan_devices_one_open_loan` 双保险，第二人 409 `DEVICE_ALREADY_ON_LOAN`；隔离/报废机返回 `DEVICE_NOT_LENDABLE`。
- **续期不得夺走下一客户已确认预约**：`ss_device_reservations` 记录预约（种子含 12-01 王芳对 LD-003 的预约 `RS-SEED-0001`），续期/建单时间窗覆盖他人已确认预约即 409。
- **异常待办**：临机损坏 `device_damaged`、逾期 `loan_overdue`（模拟钟扫描自动置 overdue）、修机失败 `convert_long_term`（确认后转 30 模拟天长期借用）、配件丢失/损坏 `accessory_settlement`（配件责任独立，不影响设备清除回库）。

---

## 5. 页面说明（对应题目界面）

顶部右侧是**模拟时钟**：可 `+1 分 / +5 分`、开关“自动走钟”（默认每 2.5 真实秒推进 1 模拟分钟，可用 `SIM_TICK_REAL_MS` 调整）。所有“2 分钟/1 分钟”均为**模拟分钟**，用手动 tick 可瞬间、确定地走完流程。

1. **① 客户申请**：选号码、换卡原因、旧卡是否在手；两张时序卡片实时说明中断窗口与失败恢复差异；可勾选“停旧回执丢失”故障注入。提交后在同页订单卡完成证件核验、运行可用性探测、确认新卡可用、结清，并能看到“失败后找谁”的联系人。
2. **② 营业办理**：卡库存状态统计、全量虚构卡库（外形/制式/profile）、营业待办、受理队列；完成身份核验、分配卡、准备被拒后改分兼容卡。
3. **③ 网络任务**：网络待办、unknown/sent 指令计数、最近指令表、快捷 tick；在订单详情中下发挂失/准备/停旧/启新/查询原指令/刷新配置。
4. **④ 激活核验**：全局凭据台账（每号 active 数、stale 配置、套餐版本）、待确认订单的探测与客户确认、已结清/退换订单。
5. **⑤ 临时终端**：虚构临机库存与设备模拟端路径、配件库存、已确认预约；受理借用（两种承接方案对比、随借配件、归还故障注入）；借用详情含资料承接作业与可用内容、可移除 SIM 三步移动、配件交接、原机维修跟踪、续期/损坏/长期借用、客户交还确认、回收清除回执链与**真实映像目录树**、各角色待办。

订单详情是核心：分钟轴（预计中断描边格 + 实际中断红色格）、预计/实际时刻对照、全部指令四态、回执流水（含忽略原因）、任务清单、卡与配置快照、结算与受控退换、场景注入按钮。

---

## 6. 自动化验证（推荐核对方式）

### 6.1 换卡域 80 项端到端断言（覆盖号卡更换的五个验证点）

先按 2.1 启动后端（建议带 `SIM_AUTO_START=0`），然后：

```bash
# 在仓库根目录，使用后端 venv（已含 httpx、psycopg）
backend/.venv/bin/python scripts/verify_scenarios.py
# 可选环境变量：
#   VERIFY_BASE_URL=http://127.0.0.1:8000
#   VERIFY_PG_DSN="host=127.0.0.1 port=5432 dbname=ccdev user=ccdev password=ccdev"
```

脚本先调 `/api/test/reset` 重建数据，可重复执行；通过 HTTP 黑盒驱动 + psycopg 直查数据库约束。结束时应输出：

```
ALL SCENARIO CHECKS PASSED：80 项断言全部通过
```

### 6.2 临时终端域 71 项端到端断言（覆盖借用/维修/回收核对点）

后端启动后另开终端：

```bash
backend/.venv/bin/python scripts/verify_loans.py
# 同样读取 VERIFY_BASE_URL / VERIFY_PG_DSN / DEVICE_SIM_ROOT
```

结束时应输出 `ALL LOAN CHECKS PASSED：71 项断言全部通过`。十个场景与题目核对点的对照：

| 场景 | 构造的情况 | 实际核对内容 |
| --- | --- | --- |
| 1 | 最小承接 + 移卡 + 维修 + 配件 + 回收全流程 | 1GB/1 分钟等待；客户可用内容（通讯录 3 条+3 必要工作区，无相册短信）；真实客户目录生成；未确认原机取卡不能装临机；号码凭据仅引用不授权、active 凭据不变；原机修好不结束借用；SIM 回原机而临机资料仍在；未清除不能复核；清除回执链 requested→succeeded→verified；重新读映像无残留 |
| 2 | 完整恢复与客户拒绝 | 无同意 422；10GB/10 分钟，第 5 分钟仍在途；真实带入 3 张相册样本/视频/短信与无关照片；授权留痕；拒绝后改最小承接 1 分钟可用 |
| 3 | 两人借同一终端 + 临机损坏 | 占用期第二人 409；`device_damaged` 待办；复核通过回库后第二人可借 |
| 4 | 清除失败 `wipe_fail` | failed_clear + 设备 quarantine + 客户目录真实保留；隔离机 409 不可借；隔离解除重试后复核通过 |
| 5 | 还机网络中断 `network_down` | 作业/清除状态 unknown 不算已清理；查询以映像为准；登记网络恢复后重试通过、目录真实删除 |
| 6 | 临机关机 `powered_off` | 清除被拒 DEVICE_POWERED_OFF 且资料保留、挂开机待办；开机重试通过 |
| 7 | 续期与预约 | 覆盖种子预约的长续期 409 且期限不变；不冲突的短续期允许 |
| 8 | 逾期 | 模拟钟过点自动 overdue + 待办；续期恢复 active |
| 9 | 修机失败 | convert_long_term 待办；转长期借用登记；无修机失败不能转长期（422） |
| 10 + DB/全局 | 配件丢失、部分唯一索引、库存守恒 | 配件逐件 lost + 赔偿待办且不影响设备回库；PG 部分唯一索引拒绝同机第二个占用；5 台临机库存守恒、待办均有责任角色、verified 必带映像快照 |

### 6.3 UI 渲染冒烟（可选）

```bash
cd frontend
/opt/node-22/bin/npm install --registry=https://registry.npmmirror.com
/opt/node-22/bin/npm install -D jsdom --cache /tmp/npm-cache  # 如尚未安装
npm run smoke:ui    # 需后端已在 :8000
```

用 jsdom 真实挂载整个 React 应用、注入 admin 登录态并切换全部五个页签，断言关键区块（含临时终端库存/受理/借用跟踪与订单详情）均渲染，输出 `UI_SMOKE_OK`。

---

## 7. 本工作区实际执行过的验证结论

以下均为本交付过程中**真实执行**的结果（非推断）：

- `backend/.venv` 按 `requirements.txt` 安装成功；`reset_and_seed()` 建表、建部分唯一索引、写入 7 客户/号码/在用凭据、20 张卡、5 台虚构临机、6 个配件、7 份备份资料与 1 条预约成功；设备模拟端在 `DEVICE_SIM_ROOT` 下为 5 台临机真实建档。
- uvicorn 多次启动成功，`GET /api/health` 200；`/docs` 200；`/openapi.json` 200（62 个路径，其中借用/维修/预约/配件/备份域 27 个）。
- `scripts/verify_scenarios.py` 对运行中的 uvicorn + 预装 PostgreSQL 18 反复执行，最终结果：**`ALL SCENARIO CHECKS PASSED：80 项断言全部通过`，退出码 0**（脚本会先 reset，可重复）。
- `scripts/verify_loans.py` 同样黑盒驱动 + psycopg 直查，最终结果：**`ALL LOAN CHECKS PASSED：71 项断言全部通过`，退出码 0**，覆盖 10/1 分钟等待、客户可用内容、归还清除清单、网络中断、SIM 已回原机而临机尚有资料、清除失败、两人借同一终端、客户拒绝完整备份、续期不抢占预约、损坏/逾期/修机失败待办与映像复核。
- 前端 `npm run build`（`tsc --noEmit && vite build`）**通过**，产物约 205 KB JS / 9.6 KB CSS；FastAPI 托管后 `GET /` 与 `/assets/*.js` 均 200。
- `npm run smoke:ui`（jsdom 挂载真实 App）**通过**：客户申请、订单详情（时间线/指令/回执/任务）、营业办理、网络任务、激活核验、**临时终端（库存/受理/借用跟踪）**全部渲染，`UI_SMOKE_OK`，未捕获致命运行时错误。
- 设备模拟端为真实文件系统：验证过程中确认承接后 `profiles/<借用单号>/` 客户目录与小样本文件真实存在、清除后真实删除，复核通过的设备 `manifest.json` 中 `profiles` 与 `number_credential_refs` 均为空。
- `docker-compose.yml` 通过 YAML 解析校验；但本容器无 docker CLI，**未实际执行镜像构建/Compose 启动**，该路径需在装有 Docker 的环境用第 1 节命令做最终确认。

---

## 8. 目录结构

```
.
├── Dockerfile                 # 多阶段：node 构建前端 -> python 运行并托管 dist
├── docker-compose.yml         # db(postgres:18) + app（含 DEVICE_SIM_ROOT 等环境变量）
├── scripts/
│   ├── verify_scenarios.py    # 换卡域 80 项端到端断言
│   └── verify_loans.py        # 临时终端域 71 项端到端断言（10 场景 + DB 约束）
├── backend/
│   ├── requirements.txt
│   └── app/
│       ├── main.py            # FastAPI、异常处理、自动 tick、静态托管
│       ├── config.py db.py models.py enums.py schemas.py seed.py
│       ├── serializers.py
│       ├── routers/api.py     # 全部 /api 路由（换卡域 + 借用域）
│       └── services/
│           ├── auth.py clock.py tasks.py commands.py
│           ├── effects.py     # 换卡回执落地的状态机副作用
│           ├── simulator.py   # 虚构适配器 + tick/unknown/迟到回执 + 借用作业驱动
│           ├── workflow.py    # 换卡：申请/核验/分卡/动作守卫/确认结清/退换
│           ├── scenarios.py   # 套餐变更、迟到回执编排
│           ├── device_sim.py  # 设备模拟端：真实目录/配置清单/映像读取与清除复核
│           └── loans.py       # 借用/资料承接/SIM移动/维修/续期/交还/回收清除工作流
└── frontend/
    ├── vite.config.ts         # dev /api -> 127.0.0.1:8000
    └── src/
        ├── App.tsx api.ts labels.ts ui.tsx styles.css
        ├── components/OrderDetail.tsx OrderBrowser.tsx
        │                LoanDetail.tsx LoanBrowser.tsx
        └── pages/Login/Customer/Clerk/Network/Activation/Loan
```
