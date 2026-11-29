# 矿山安全监察管理平台

安监员、矿长和技术专家组共同管理矿山登记、井下巡检与隐患整改，确保每一座矿山从开工到闭坑全程合规运行。

这是一个前后端分离的管理平台：前端 Vue 3 + Vite + TypeScript，后端 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 矿山登记 | `mine_register` | 矿山 | 矿山名称、开采矿种、设计产能 |
| 证照管理 | `license_mgr` | 许可证 | 证照类型、发证机关、有效期至 |
| 井巷设计 | `shaft_plan` | 巷道方案 | 巷道类型、断面尺寸、支护方式 |
| 通风系统 | `ventilation` | 通风方案 | 风量设计、风机型号、风路长度 |
| 瓦斯监测 | `gas_monitor` | 监测记录 | 监测位置、瓦斯浓度、一氧化碳 |
| 巡检计划 | `inspect_plan` | 巡检任务 | 巡检区域、巡检项目、计划日期 |
| 巡检记录 | `inspect_log` | 检查结果 | 检查点位、检查项目、检查结论 |
| 隐患整改 | `hazard_rectify` | 隐患单 | 隐患描述、风险等级、整改措施 |
| 整改验收 | `rectify_verify` | 验收记录 | 对应隐患、验收日期、验收结论 |
| 应急预案 | `emergency_plan` | 预案方案 | 预案类型、响应等级、指挥架构 |
| 演练记录 | `drill_record` | 演练活动 | 演练日期、参演人数、演练科目 |
| 设备检测 | `equip_inspect` | 检测记录 | 设备名称、检测标准、检测结果 |
| 班前会管理 | `foreman_shift` | 班前记录 | 当班班次、出勤人数、作业面 |
| 事故上报 | `accident_log` | 事故记录 | 事故类型、发生时间、伤亡人数 |
| 安全培训 | `training_safe` | 培训记录 | 培训主题、培训讲师、参训人次 |
| 环境影响 | `env_impact` | 环评记录 | 影响因子、监测频率、达标状况 |
| 闭坑审查 | `closure_audit` | 闭坑方案 | 闭坑范围、回填方案、复垦面积 |
| 物资供应 | `supply_chain` | 物资申请 | 物资名称、规格型号、申请数量 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 每个模块仍保留独立`backend/app/services/<模块>.py`；纯前端保留
  `frontend/src/domain/<模块>.ts`，负责各模块的业务逻辑。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 整改期限核定（停工扣时）

隐患整改超过原定整改期限即视为逾期，但矿长批准停工的时段应允许扣时。
核定规则集中在 `backend/app/services/rectify_layout.py`：

- 只有覆盖该隐患、状态为「获批」的停工时段参与扣时，其他隐患或未批时段不扣。
- 多个时段重叠时按合并区间计算，**重叠部分只扣一次**。
- `核定截止 = 原整改期限 + 获准停工净时长`，回执里的「逾期阈值」取核定截止。
- 验收签收（`提交确认`）时形成一份核定回执；补批/更正时段可重算**尚未办完**的核验，
  但已签收（核销）的验收固定保留当时采用的截止依据。
- 更正与验收同时提交时，回执仍是同一份：签收后签字只按这一份回执出截止与逾期结论。
- 验收确认（`确认验收`）时核销回执，逾期结论同步到逾期台账，原责任人据此提交超期说明。

相关接口（`/api/cross`）：

| 接口 | 说明 |
| --- | --- |
| `GET /hazard-stoppage/{hazard_id}` | 隐患的获批停工时段与累计扣时 |
| `GET /rectify-calibration/{verify_id}?base=` | 查看验收采用的截止依据（已签收返回当时回执） |
| `POST /rectify-verify/{verify_id}/confirm` | 确认验收，核销回执并同步逾期台账 |
| `GET /overdue-ledger?penalty=` | 逾期台账 |
| `POST /overdue-ledger/{id}/explanation` | 原责任人提交超期说明 |

停工时段通过隐患单动作 `核定停工扣时` 登记，入参放在动作请求的 `values` 中
（`停工开始`、`停工结束`）；同一起点视为更正，版本号加一。
