# 地质灾害隐患点管理系统

地质工程师、监测员和应急指挥员共同管理地质灾害隐患点巡查监测，记录变形数据和触发因素，核验预警等级后启动应急响应方案。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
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
| 隐患点登记 | `hazard_point` | 隐患点 | 隐患点编号、灾害类型、地理位置 |
| 监测设备 | `monitor_device` | 仪器档案 | 设备编号、设备类型、安装位置 |
| 位移监测 | `displacement_data` | 位移数据 | 关联设备、水平位移、垂直位移 |
| 降雨记录 | `rainfall_record` | 降雨数据 | 雨量记录编号、监测站点、关联隐患点、小时时段、小时雨量 |
| 雨量来源续办单 | `rainfall_source_order` | 续办单 | 续办单编号、关联预警、原站点/原时段/原雨量编号、状态、回传状态 |
| 巡查路线 | `patrol_route` | 巡查方案 | 路线名称、途经隐患点、巡查周期 |
| 现场检查 | `site_inspect` | 检查记录 | 检查隐患点、检查项目、检查结果 |
| 应急方案 | `emergency_plan` | 应急预案 | 方案名称、适用灾种、响应级别 |
| 疏散演练 | `evacuation_drill` | 演练记录 | 演练方案、演练区域、参与人数 |
| 预警发布 | `early_warning` | 预警信息 | 预警编号、隐患点、预警等级 |
| 避让搬迁 | `relocate_record` | 搬迁档案 | 隐患点、受威胁户数、受威胁人数 |
| 地质调查 | `geology_survey` | 调查报告 | 调查区域、地层岩性、构造特征 |
| 专家评审 | `expert_review` | 评审意见 | 评审项目、评审专家、评审意见 |
| 工程治理 | `engineering_treat` | 治理工程 | 关联隐患点、工程类型、承建单位 |
| 资金拨付 | `fund_allocate` | 资金台账 | 项目名称、资金来源、申请金额 |
| 无人机巡查 | `drone_survey` | 航拍任务 | 任务区域、飞行路线、拍摄分辨率 |
| 卫星InSAR | `satellite_insar` | 形变分析 | 分析区域、数据源、形变速率 |
| 科普宣传 | `public_education` | 宣传活动 | 活动主题、宣传形式、受众群体 |
| 值班安排 | `duty_schedule` | 值班记录 | 值班人员、值班时段、值班区域 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 预警触发雨量来源与雨量来源续办单（EW-456 场景）

根因：预警只保存易失的数字 `触发数据ID`，而降雨记录的登记字段契约缺少稳定业务编号
（`雨量记录编号`，如 RN-736）与 `关联隐患点`，来源登记/补录后关联丢失，
预警详情按数字 id 找不到真实雨量行；同时 `确认发布` 无条件把状态改成「已发布」，
证据缺失或现场路段被撤回也能发布。降雨工作台来源关联缺失与预警详情找不到雨量是同一根因。

修复后的链路与规则：

- 降雨记录字段契约包含 `雨量记录编号 / 关联隐患点 / 监测站点 / 小时时段`；
  同编号原行存在时，登记即「按原号补回」，更新原行而不是新增同号记录。
- 新增模块 `rainfall_source_order`（雨量来源续办单），状态机：
  `待受理 → 已受理 → 补核中 → 待补依据 / 已补核 → 已办结（已回传确认）`。
- 来源核验统一在 `app/services/source_verify.py`：按业务编号优先、数字 id 兜底解析，
  并用「实际触发的隐患点 + 原监测站点 + 原小时时段」三重身份校验；
  邻站补报 RN-738（双河邻站 / HP-457）不能替原站 RN-736（靠河站 / HP-456 /
  2026-12-03 15:00-16:00）恢复所欠雨量。
- 没有雨量原证时续办单登记书面缺口并保留原任务给值班，其他材料（现场检查等）
  只能支持自己核过的路段/部分，不能宣称雨量已找回。
- `EarlyWarningService` 的 `确认发布` 在服务端强制核验：雨量原行可读、身份一致、
  续办单已办结回传，且预警依赖的现场核定路段未被撤回（或已显式从覆盖范围剔除）；
  工作台持有未刷新旧状态也无法绕过。
- 现场检查 `site_inspect` 支持 `核定路段明细` 逐段撤回（`撤回核定` 动作带
  `params.segment_id`，或专用端点），撤回段留痕，其余段继续有效。
- 过去已发布的警可按原编号回查实际触发材料或当时留下的缺口。

专用接口（固定路由，注册在通用 `/{module}` 之前）：

```text
GET  /api/warning-audits                          全部预警来源核验概览（已发覆盖）
GET  /api/warning-audit/{预警编号或id}            预警完整来源链/阻断/缺口
GET  /api/announcements/{预警编号}                 旧公告按原编号回查材料与缺口
GET  /api/source-gaps                              待补依据队列（未办结续办单+历史缺口）
GET  /api/rainfall-source-orders                   续办单列表（带实时核验结论）
GET  /api/rainfall-source-orders/{id}/audit        单张续办单与关联预警核验
POST /api/rainfall-source-orders/{id}/accept       受理（也可走通用 actions：受理续办）
POST /api/rainfall-source-orders/{id}/gap          登记缺口 { gap }
POST /api/rainfall-source-orders/{id}/restore-rainfall  原号补回真实雨量（身份强校验）
POST /api/rainfall-source-orders/{id}/confirm       回传正式确认材料、办结
POST /api/site-inspect/{id}/withdraw-segment       撤回某段核定 { segment_id, reason }
```

场景种子：EW-456（HP-456 靠河路段，已研判）同次研判含 RN-736（靠河站原小时，
原证无法读取）与 SI-456（RD-456-A/B 两段已核定）；续办单 `XBD-EW456-RN736`
初始待受理；邻站 RN-738 为不可替代的旁证；旧公告 EW-25005 保留 RN-2505 历史缺口。
前端新增 `预警详情页`（`/warning/:code`，WorkbenchView 中「来源详情/回查」进入）、
续办单工作台（原号补回弹窗）与现场检查路段撤回弹窗。

端到端核验脚本覆盖完整操作顺序（受理 → 撤回 A 段 → 陈旧页面发布被拒 →
RN-738 顶替被拒 → 原号补回 RN-736 → 补核/回传 → 已发覆盖/待补依据/旧公告回查/
这次来源四项核对 → 剔除撤回段后发布闭环），共 71 项断言全部通过。
