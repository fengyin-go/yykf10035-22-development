# 航空气象情报协作台

观测站、气象中心和签派员协同采集气象观测数据、编制航线预警报告、发布航班简报并进行情报质量评估与归档。

这是一个前后端分离的管理平台：前端 Vue 3 + Vite + TypeScript，后端 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              21个业务模块配置（含证据交割）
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
| 观测站点 | `station` | 站点 | 站点名称、站点代码、经纬度 |
| 气象观测 | `observation` | 观测记录 | 观测站点、气温、气压 |
| 气象报告 | `report` | 报告单 | 报告类型、发布单位、有效时段 |
| 航线预警 | `route_alert` | 预警单 | 航线编号、预警类型、影响航段 |
| 航班简报 | `flight_briefing` | 简报 | 航班号、起降机场、计划时刻 |
| 仪器管理 | `instrument` | 仪器 | 仪器名称、型号规格、安装位置 |
| 数据校准 | `calibration` | 校准记录 | 校准对象、校准方法、原始数值 |
| 质量评估 | `quality` | 评估记录 | 评估对象、评估标准、数据完整率 |
| 情报归档 | `archive` | 归档记录 | 归档编号、情报类型、原始数据 |
| 交叉验证 | `com_audit` | 验证记录 | 验证对象、对比来源、偏差阈值 |
| 趋势分析 | `trend_analysis` | 分析报告 | 分析对象、分析时段、分析指标 |
| 特情记录 | `incident` | 特情 | 特情编号、特情类型、证据交割状态、回执编号 |
| 证据交割 | `handover` | 证据交割回执 | 回执编号、特情编号、交割状态、已收/待补交/可调阅材料 |
| 值班日志 | `shift_log` | 日志 | 值班日期、值班人员、接班人员 |
| 设备运维 | `capacity` | 设备 | 设备名称、所属站点、上次保养 |
| 数据同步 | `data_sync` | 同步记录 | 同步来源、同步对象、同步频率 |
| 预警发布 | `notification` | 发布记录 | 预警内容、发布范围、发布渠道 |
| 人员培训 | `training` | 培训记录 | 培训主题、培训对象、培训日期 |
| 手册维护 | `regulation` | 手册 | 手册名称、版本号、修订日期 |
| 系统集成 | `integration` | 集成记录 | 集成对象、对接协议、数据格式 |
| 周期复盘 | `review_cycle` | 复盘记录 | 复盘周期、覆盖范围、数据准确率 |

## 约定

- 全部模块共享 `frontend/src/views/WorkbenchView.vue` 和一套资源路由；证据交割有独立工作台 `frontend/src/views/HandoverView.vue`。
- 后端各业务模块位于 `backend/app/services/`，业务字段及动作由各服务声明。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 持久化与证据交割回执

- 数据以 JSON 快照持久化到 `backend/data/store.json`（可用环境变量 `APP_DATA_FILE` 覆盖路径）：
  写操作后原子落盘，服务重启自动从快照恢复；快照损坏时改名留档并回退种子数据。
- 特情提交复盘后在证据交割模块按特情编号幂等领取回执（`/api/handover/receipts`），
  重复提交同一份复盘只保留一张回执、一次归档交割。
- 每张材料按回执独立编号（如 `E92-EV-01`）并保留独立出处；上传响应中断只留「传输中断」
  槽位不计入已收材料，补交材料获得新编号与新出处，不覆盖原槽位。
- 情报归档按回执办理审核（`/api/handover/archive/review`）：调阅清单只含实际收到且审核通过
  的材料，未收到的照片不会显示成可调阅；审核结果回写特情后，特情才显示「证据交割办结」。
- 重启后凭原特情编号即可找回回执继续审核、补交与调阅（`/api/handover/receipts/by-code/{code}`）。

## 测试

```bash
# 领域回归（stdlib unittest，临时快照隔离，无需起服务）
cd backend && .venv/bin/python -m unittest app.tests.test_handover -v

# HTTP 端到端（含一次真实服务重启，验证快照恢复）
APP_DATA_FILE=/tmp/handover_e2e/store.json \
    .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 &
.venv/bin/python -I scripts/e2e_handover.py
```

