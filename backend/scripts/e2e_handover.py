"""证据交割回执端到端脚本（HTTP 级，含一次真实服务重启）。

前置：
  1. 后端已在 127.0.0.1:8000 运行，且 APP_DATA_FILE 指向一个独立快照文件；
  2. 本脚本默认管理该后端进程：中途会重启一次以验证快照恢复（--no-restart 可跳过）。

运行（在 backend/ 目录下）：
  APP_DATA_FILE=/tmp/handover_e2e/store.json \\
      .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 &
  .venv/bin/python -I scripts/e2e_handover.py

全程仅依赖标准库；覆盖 E92「首张接收、第二张中断、补第三张、在途补证冲突、
重复送审只保留一次交割、按回执审核、重启后凭原号继续」完整链路。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE = os.getenv("APP_BASE_URL", "http://127.0.0.1:8000")
BACKEND_DIR = Path(__file__).resolve().parent.parent
# 重启子进程必须沿用同一快照：脚本自身未继承 APP_DATA_FILE 时给出明确默认值，
# 与启动后端时建议的快照路径保持一致，避免回退到 backend/data/store.json。
DEFAULT_DATA_FILE = "/tmp/handover_e2e/store.json"
failures: list[str] = []


def call(method: str, path: str, payload: dict | None = None) -> dict:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        BASE + path, data=data, method=method,
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return {"ok": False, "http_error": exc.code, "detail": exc.read().decode("utf-8")}


def check(label: str, condition: bool, extra: object = "") -> None:
    mark = "PASS" if condition else "FAIL"
    print(f"[{mark}] {label}" + (f" -> {extra}" if extra and not condition else ""))
    if not condition:
        failures.append(label)


def restart_server() -> None:
    """用同一快照文件重启后端，验证服务重启后可凭原号恢复交割进度。"""
    subprocess.run(["pkill", "-f", "[u]vicorn app.main:app"], check=False)
    time.sleep(1.5)
    log = open("/tmp/handover_e2e_server2.log", "w")
    env = dict(os.environ)
    env.setdefault("APP_DATA_FILE", DEFAULT_DATA_FILE)
    subprocess.Popen(
        [".venv/bin/uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000"],
        stdout=log, stderr=log, cwd=str(BACKEND_DIR), env=env,
    )
    for _ in range(30):
        try:
            if call("GET", "/api/health").get("ok"):
                print("--- 服务已重启，快照恢复成功 ---")
                return
        except Exception:
            pass
        time.sleep(0.5)
    raise RuntimeError("重启后健康检查失败")


def main(allow_restart: bool) -> None:
    r1 = call("POST", "/api/handover/receipts", {"incident_code": "E92"})
    check("首次提交复盘生成回执", r1["ok"] and r1["receipt"]["回执编号"] == "EHR-E92-01", r1)
    receipt_id = r1["receipt"]["id"]

    r2 = call("POST", "/api/handover/receipts", {"incident_code": "E92"})
    check("重复提交复盘幂等沿用原回执",
          r2["ok"] and r2["receipt"]["id"] == receipt_id and "沿用原回执" in r2["message"], r2)

    call("POST", "/api/handover/evidence",
         {"incident_code": "E92", "material_name": "现场照片1-跑道积水", "source": "特情员G执法记录仪"})
    e2 = call("POST", "/api/handover/evidence",
              {"incident_code": "E92", "material_name": "现场照片2-设备告警屏",
               "source": "特情员G手机拍摄", "interrupted": True})
    check("第二张照片中断不签收，保留中断槽位 E92-EV-02",
          e2["receipt"]["evidence"][-1]["材料编号"] == "E92-EV-02"
          and e2["receipt"]["evidence"][-1]["材料状态"] == "传输中断", e2)
    e3 = call("POST", "/api/handover/evidence",
              {"incident_code": "E92", "material_name": "现场照片3-备用链路状态", "source": "特情员G补交-值班台截屏"})
    check("补交第三张照片独立编号 E92-EV-03 且出处独立",
          e3["receipt"]["evidence"][-1]["材料编号"] == "E92-EV-03"
          and "补交" in e3["receipt"]["evidence"][-1]["出处"], e3)

    detail = call("GET", "/api/handover/receipts/by-code/E92")["receipt"]
    check("实际收到2份、待补交1份、可调阅0份",
          detail["已收材料数"] == 2 and detail["待补交数"] == 1 and detail["可调阅数"] == 0, detail)

    s1 = call("POST", "/api/handover/archive/submit", {"incident_code": "E92"})
    archive_id = s1["receipt"]["archive_id"]
    catalog_nos = {x["材料编号"] for x in s1["receipt"]["归档记录"]["调阅清单"]}
    check("送审归档清单仅含已签收材料且不含中断照片",
          catalog_nos == {"E92-EV-01", "E92-EV-03"}, catalog_nos)

    e4 = call("POST", "/api/handover/evidence",
              {"incident_code": "E92", "material_name": "补证照片4-事后检修单",
               "source": "维修班组补交扫描件", "round_name": "第2轮补交"})
    check("在途审核期间补证保留独立轮次出处并产生冲突提示",
          e4["receipt"]["evidence"][-1]["来源轮次"] == "第2轮补交" and e4["receipt"]["冲突提示"], e4)

    s2 = call("POST", "/api/handover/archive/submit", {"incident_code": "E92"})
    refreshed = {x["材料编号"] for x in s2["receipt"]["归档记录"]["调阅清单"]}
    check("重复送审不新增交割并刷新为3份实收材料",
          s2["receipt"]["archive_id"] == archive_id
          and refreshed == {"E92-EV-01", "E92-EV-03", "E92-EV-04"}, refreshed)

    blocked = call("POST", f"/api/archive/{archive_id}/actions", {"action": "审核归档"})
    check("通用归档动作被回执规则拦截", blocked.get("ok") is False, blocked)

    ap = call("POST", "/api/handover/archive/review",
              {"incident_code": "E92", "approve": True, "review_note": "材料齐全，同意归档"})
    check("按回执审核通过后交割办结且3份材料开放调阅",
          ap["receipt"]["交割状态"] == "交割办结" and ap["receipt"]["可调阅数"] == 3, ap["receipt"])
    incident = next(x for x in call("GET", "/api/incident")["items"] if x["特情编号"] == "E92")
    check("特情接收审核结果后才显示证据交割办结",
          incident["证据交割状态"] == "证据交割办结" and incident["回执编号"] == "EHR-E92-01", incident)

    if allow_restart:
        restart_server()
        after = call("GET", "/api/handover/receipts/by-code/E92")["receipt"]
        check("重启后凭原号找回回执且材料编号完整",
              [x["材料编号"] for x in after["evidence"]]
              == ["E92-EV-01", "E92-EV-02", "E92-EV-03", "E92-EV-04"], after)
        check("重启后已收材料可核对原编号与出处",
              len(after["实际收到材料"]) == 3
              and all(x["出处"] for x in after["实际收到材料"]), after["实际收到材料"])
        check("重启后仍可查待补交内容与可调阅材料",
              [x["材料编号"] for x in after["待补交清单"]] == ["E92-EV-02"]
              and [x["材料编号"] for x in after["调阅清单"]]
              == ["E92-EV-01", "E92-EV-03", "E92-EV-04"], after)

    print(f"\n==== 结果：{len(failures)} 项失败 ====")
    if failures:
        print("\n".join("- " + f for f in failures))
        sys.exit(1)


if __name__ == "__main__":
    main("--no-restart" not in sys.argv)
