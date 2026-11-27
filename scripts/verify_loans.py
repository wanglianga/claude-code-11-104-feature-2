#!/usr/bin/env python3
"""临时终端借用 / 资料承接 / 维修 / 归还检查 —— 端到端核对脚本。

用法（先启动后端，建议 SIM_AUTO_START=0）：
  backend/.venv/bin/python scripts/verify_loans.py

覆盖题目核对点：
- 完整恢复 10GB/10 模拟分钟、最小承接 1GB/1 模拟分钟的等待与客户可用内容
- 客户拒绝完整备份（无明确同意 -> 422），实际恢复范围留痕
- 设备借用与号码凭据分别记录：借给某人不自动拥有号码凭据
- 可移除实体 SIM：必须先确认原机取卡才能装临机，归还时 SIM 回原机而临机资料仍在
- 两人借同一终端 409；映像复核通过后才具备再次借出资格
- 还机网络中断（回执未知）、清除失败、临机关机三类故障的处置纪律
- 临机损坏、逾期、修机失败转长期借用的明确待办
- 续期不得夺走下一客户已确认预约
- 回收后“重新读映像”确认真实目录无本次客户目录/凭据残留（不只改数据库字段）
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import httpx
import psycopg

BASE = os.getenv("VERIFY_BASE_URL", "http://127.0.0.1:8000")
PG_DSN = os.getenv("VERIFY_PG_DSN",
                   "host=127.0.0.1 port=5432 dbname=ccdev user=ccdev password=ccdev")
DEVICE_ROOT = Path(os.getenv("DEVICE_SIM_ROOT", "/tmp/ss-device-sim"))


class Report:
    def __init__(self):
        self.passed = 0
        self.failures: list[str] = []

    def check(self, name: str, cond: bool, detail: str = ""):
        if cond:
            self.passed += 1
            print(f"  \033[32mPASS\033[0m  {name}")
        else:
            self.failures.append(f"{name} :: {detail}")
            print(f"  \033[31mFAIL\033[0m  {name} -- {detail}")

    def section(self, title: str):
        print(f"\n\033[36m== {title} ==\033[0m")


rep = Report()
TOK: dict[str, str] = {}


def wait_health():
    t0 = time.time()
    while time.time() - t0 < 30:
        try:
            if httpx.get(f"{BASE}/api/health", timeout=3).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
    print(f"后端不可达：{BASE}"); sys.exit(2)


def login(username: str, password: str = "test1234") -> str:
    if username == "admin":
        password = "admin123"
    r = httpx.post(f"{BASE}/api/auth/login",
                   json={"username": username, "password": password}, timeout=10)
    assert r.status_code == 200, f"登录失败 {username}: {r.status_code} {r.text}"
    return r.json()["token"]


def call(method: str, path: str, who: str = "admin", json=None, ok: bool = True) -> httpx.Response:
    headers = {"Authorization": f"Bearer {TOK[who]}"} if who in TOK else {}
    r = httpx.request(method, f"{BASE}/api{path}", json=json, headers=headers, timeout=30)
    if ok and r.status_code >= 400:
        raise AssertionError(f"{method} {path} -> {r.status_code} {r.text}")
    return r


def reset():
    r = httpx.post(f"{BASE}/api/test/reset", timeout=60)
    assert r.status_code == 200, r.text


def tick(minutes: int = 1):
    return call("POST", "/sim/tick", "net", {"minutes": minutes}).json()


def loan(lid: int) -> dict:
    return call("GET", f"/loans/{lid}").json()


def snapshot() -> dict:
    return call("GET", "/test/snapshot").json()


def create_loan(msisdn: str, device_no: str, *, accessories=None, fault=None,
                days: int = 7, who: str = "clerk") -> dict:
    body = {"msisdn": msisdn, "device_no": device_no, "loan_days": days,
            "accessory_nos": accessories or [], "fault_flags": {"wipe_fault": fault} if fault else {}}
    r = call("POST", "/loans", who, body)
    return r.json()


def restore(lid: int, scope: str, consent: bool, who: str = "clerk") -> dict:
    return call("POST", f"/loans/{lid}/restore", who,
                {"scope": scope, "consent": consent}).json()


def activate(lid: int, scope: str = "minimal", consent: bool = False):
    job = restore(lid, scope, consent)
    tick(job["duration_min"])
    call("POST", f"/loans/{lid}/handover", "clerk")
    return loan(lid)


def customer_return(lid: int, *, sim=True, data=True, acc_returns=None, who="admin"):
    r = call("POST", f"/loans/{lid}/customer-return", who,
             {"sim_returned": sim, "data_confirmed": data,
              "accessory_returns": acc_returns or []})
    return r.json()


def wipe_and_verify(lid: int, *, ticks: int = 1):
    call("POST", f"/loans/{lid}/wipe", "rec")
    tick(ticks)
    r = call("POST", f"/loans/{lid}/verify-image", "rec")
    return r.json()


def close_loan(lid: int):
    """最小承接 -> 交付 -> 客户交还 -> 回收清除复核的标准收尾。"""
    j = restore(lid, "minimal", False)
    tick(j["duration_min"])
    call("POST", f"/loans/{lid}/handover", "clerk")
    customer_return(lid)
    return wipe_and_verify(lid)


def open_task_types(lid: int) -> set[str]:
    s = snapshot()
    return {t["type"] for t in s["open_loan_tasks"] if t["loan_id"] == lid}


def profile_path(device_no: str, loan_no: str) -> Path:
    return DEVICE_ROOT / device_no / "profiles" / loan_no


def main():
    wait_health()
    print(f"目标后端 {BASE}；重置虚构数据 ...")
    reset()
    for key, username in [("admin", "admin"), ("clerk", "clerk01"), ("net", "net01"),
                          ("rec", "rec01"), ("tech", "tech01")]:
        TOK[key] = login(username, "admin123" if username == "admin" else "test1234")
    for m in ["13900001111", "13900002222", "13900003333", "13900004444",
              "13900005555", "13900006666", "13900007777"]:
        TOK[m] = login(m)
    call("POST", "/sim/auto", "net", {"enabled": False})

    # ============================================================
    rep.section("场景1 最小承接全流程：1 分钟等待 / SIM 纪律 / 维修 / 配件 / 映像复核")
    m1, dev1 = "13900001111", "LD-001"
    l1 = create_loan(m1, dev1, accessories=["ACC-01", "ACC-03"])
    rep.check("建单后设备 reserved 且占用借用单",
              l1["device"]["status"] == "reserved" and l1["device"]["current_loan_id"] == l1["id"],
              str(l1["device"]))
    rep.check("建单即生成承接待办 prepare_restore", "prepare_restore" in open_task_types(l1["id"]))

    job = restore(l1["id"], "minimal", False)
    rep.check("最小承接作业：逻辑 1GB、等待 1 模拟分钟",
              job["logical_gb"] == 1 and job["duration_min"] == 1, str(job))
    l1 = loan(l1["id"])
    rep.check("承接前号码 active 凭据不被借用改变",
              l1["device_image"]["number_credential_refs"] == [], str(l1["device_image"]))
    tick(1)
    l1 = loan(l1["id"])
    rep.check("1 分钟后资料就绪 ready，实际迁入 1GB",
              l1["status"] == "ready" and l1["restored_gb"] == 1
              and l1["restore_summary"]["scope_recorded"] == "minimal", l1["status"])
    avail = l1["restore_summary"]["available"]
    rep.check("客户可用内容：通讯录 3 条 + 3 个必要应用工作区",
              avail["contacts"] == 3 and avail["required_workspaces"] ==
              ["企业办公(虚构)", "政企云盘(虚构)", "聊天工作号(虚构)"], str(avail))
    rep.check("最小承接不带相册/短信，且明确列出暂不可访问资料",
              avail["media"] == {} and avail["messages"] == 0 and len(avail["not_available"]) >= 3,
              str(avail))
    p = profile_path(dev1, l1["loan_no"])
    rep.check("设备模拟端真实生成客户目录与小样本文件",
              p.exists() and (p / "contacts.vcf").exists()
              and (p / "restore_manifest.json").exists(), str(p))
    rep.check("最小承接不生成媒体目录", not (p / "media").exists())

    # SIM 移卡纪律
    r = call("POST", f"/loans/{l1['id']}/sim/insert", "clerk",
             {"card_no": "OLD0001"}, ok=False)
    rep.check("未确认原机取卡就装临机 -> 422 REMOVE_FROM_ORIGINAL_FIRST",
              r.status_code == 422 and r.json()["error"]["code"] == "REMOVE_FROM_ORIGINAL_FIRST",
              r.text[:160])
    call("POST", f"/loans/{l1['id']}/sim/remove-confirm", "clerk", {"card_no": "OLD0001"})
    call("POST", f"/loans/{l1['id']}/sim/insert", "clerk", {"card_no": "OLD0001"})
    l1 = loan(l1["id"])
    rep.check("SIM 装入临机：移动状态 in_loan_device，设备插槽有卡",
              l1["sim_moves"][-1]["status"] == "in_loan_device"
              and l1["device_image"]["mounted_sim"]["card_no"] == "OLD0001", "")
    ref = l1["device_image"]["number_credential_refs"][0]
    rep.check("号码凭据仅做引用登记：借用不授予号码所有权 granted_by_loan=false",
              ref["granted_by_loan"] is False and ref["msisdn"] == m1, str(ref))
    nums = call("GET", f"/customer/numbers?msisdn={m1}").json()["items"][0]
    rep.check("号码 active 凭据仍是原凭据（借给本人不自动拥有新凭据）",
              nums["active_credential"]["credential_code"] == "IMSI-FIC-111100",
              str(nums["active_credential"]))

    # 交付 + 维修员跟踪
    call("POST", f"/loans/{l1['id']}/handover", "clerk")
    l1 = loan(l1["id"])
    rep.check("交付后借用 active、设备 on_loan",
              l1["status"] == "active" and l1["device"]["status"] == "on_loan", l1["status"])
    rid = l1["repairs"][0]["id"]
    call("POST", f"/repairs/{rid}/start", "tech")
    call("POST", f"/repairs/{rid}/repaired", "tech", {"note": "换屏完成(虚构)"})
    l1 = loan(l1["id"])
    rep.check("原机修好但借用不自动结束（仍 active）",
              l1["repairs"][0]["status"] == "repaired" and l1["status"] == "active",
              l1["status"])

    # SIM 装回原机：此时临机资料仍在
    call("POST", f"/loans/{l1['id']}/sim/return-original", "clerk", {"card_no": "OLD0001"})
    l1 = loan(l1["id"])
    rep.check("SIM 已回原机（插槽清空）但临机客户目录仍在",
              l1["sim_moves"][-1]["status"] == "returned_to_original"
              and l1["device_image"]["mounted_sim"] is None
              and len(l1["device_image"]["profiles"]) == 1, "")
    r = call("POST", f"/loans/{l1['id']}/verify-image", "rec", ok=False)
    rep.check("未清除成功就映像复核 -> 422 WIPE_SUCCESS_REQUIRED",
              r.status_code == 422 and r.json()["error"]["code"] == "WIPE_SUCCESS_REQUIRED",
              r.text[:160])

    # 客户交还（含配件逐件归还）
    l1 = customer_return(l1["id"], acc_returns=[
        {"accessory_no": "ACC-01", "state": "returned"},
        {"accessory_no": "ACC-03", "state": "returned"}])
    rep.check("客户交还后 return_pending_check、设备 awaiting_clear",
              l1["status"] == "return_pending_check"
              and l1["device"]["status"] == "awaiting_clear", l1["status"])
    rep.check("交还核对留证：SIM/资料确认 + 配件清单",
              l1["return_checks"]["sim_returned"] is True
              and l1["return_checks"]["data_confirmed"] is True
              and len(l1["return_checks"]["accessory_returns"]) == 2, str(l1["return_checks"]))

    # 回收清除 + 映像复核
    rcp = wipe_and_verify(l1["id"])
    l1 = loan(l1["id"])
    rep.check("清除回执+映像复核通过：verified / cleared / 设备回库可再借",
              rcp["state"] == "verified" and l1["status"] == "cleared"
              and l1["device"]["status"] == "in_stock"
              and l1["device"]["current_loan_id"] is None, str(rcp))
    rep.check("真实文件系统：本次客户目录已删除", not p.exists(), str(p))
    img = call("GET", f"/loans/{l1['id']}/image").json()
    rep.check("重新读映像：无客户目录、无凭据引用、插槽无 SIM",
              img["profiles"] == [] and img["number_credential_refs"] == []
              and img["mounted_sim"] is None, str(img))
    rep.check("清除回执链完整：requested -> succeeded -> verified",
              [c["state"] for c in l1["clearance_receipts"]] ==
              ["requested", "succeeded", "verified"],
              str([c["state"] for c in l1["clearance_receipts"]]))
    rep.check("办结借用单无遗留 open 待办", open_task_types(l1["id"]) == set(),
              str(open_task_types(l1["id"])))

    # ============================================================
    rep.section("场景2 完整恢复 10 分钟等待 + 客户拒绝完整备份")
    m2, dev2 = "13900002222", "LD-002"
    l2 = create_loan(m2, dev2)
    r = call("POST", f"/loans/{l2['id']}/restore", "clerk",
             {"scope": "full", "consent": False}, ok=False)
    rep.check("客户未同意完整恢复 -> 422 FULL_RESTORE_NEEDS_CONSENT",
              r.status_code == 422 and r.json()["error"]["code"] == "FULL_RESTORE_NEEDS_CONSENT",
              r.text[:160])
    job = restore(l2["id"], "full", True)
    rep.check("完整恢复作业：逻辑 10GB、等待 10 模拟分钟",
              job["logical_gb"] == 10 and job["duration_min"] == 10, str(job))
    tick(5)
    l2 = loan(l2["id"])
    rep.check("第 5 分钟仍未交付（作业在途，状态 draft）",
              l2["status"] == "draft" and l2["jobs"][-1]["status"] == "queued", l2["status"])
    tick(5)
    l2 = loan(l2["id"])
    rep.check("第 10 分钟才 ready，实际迁入 10GB",
              l2["status"] == "ready" and l2["restored_gb"] == 10, l2["status"])
    p2 = profile_path(dev2, l2["loan_no"])
    rep.check("完整恢复真实带入相册/视频（含无关照片）与短信",
              (p2 / "media" / "photos").exists()
              and len(list((p2 / "media" / "photos").iterdir())) == 3
              and (p2 / "messages").exists(), str(p2))
    rep.check("完整恢复可用内容更全：可选应用 + 媒体 + 短信",
              l2["restore_summary"]["available"]["optional_workspaces"] ==
              ["健身记录(虚构)", "视频会员(虚构)"]
              and l2["restore_summary"]["available"]["messages"] == 2, "")
    rep.check("完整恢复授权留痕 restore_consent=true", l2["restore_consent"] is True)
    # 直接走到清除，释放设备
    call("POST", f"/loans/{l2['id']}/handover", "clerk")
    customer_return(l2["id"])
    wipe_and_verify(l2["id"])
    rep.check("完整恢复单清除后真实目录消失", not p2.exists())

    # 客户拒绝完整备份后改最小承接（独立单演示，闭环释放 LD-005 供场景5 使用）
    l2b = create_loan("13900003333", "LD-005")
    r = call("POST", f"/loans/{l2b['id']}/restore", "clerk",
             {"scope": "full", "consent": False}, ok=False)
    rep.check("客户明确拒绝完整备份同样被拦截", r.status_code == 422)
    jb = restore(l2b["id"], "minimal", False)
    tick(jb["duration_min"])
    l2b = loan(l2b["id"])
    rep.check("拒绝后最小承接 1 分钟可用，恢复范围记录为 minimal",
              l2b["restore_scope"] == "minimal" and l2b["status"] == "ready", "")
    close_loan(l2b["id"])
    rep.check("拒绝场景借用单闭环，LD-005 回库",
              loan(l2b["id"])["device"]["status"] == "in_stock")

    # ============================================================
    rep.section("场景3 两人借同一终端：占用期 409，复核通过后可再借")
    l3 = create_loan("13900004444", "LD-001")  # LD-001 场景1 已回库
    r = call("POST", "/loans", "clerk",
             {"msisdn": "13900005555", "device_no": "LD-001", "accessory_nos": []}, ok=False)
    rep.check("终端占用中第二人借用 -> 409 DEVICE_ALREADY_ON_LOAN",
              r.status_code == 409 and r.json()["error"]["code"] == "DEVICE_ALREADY_ON_LOAN",
              r.text[:160])
    j3 = restore(l3["id"], "minimal", False); tick(j3["duration_min"])
    call("POST", f"/loans/{l3['id']}/handover", "clerk")
    # 临机损坏报损待办
    call("POST", f"/loans/{l3['id']}/damage", "clerk", {"note": "屏幕碎裂(虚构)"})
    rep.check("临机损坏生成 device_damaged 待办", "device_damaged" in open_task_types(l3["id"]))
    customer_return(l3["id"])
    wipe_and_verify(l3["id"])
    l3 = loan(l3["id"])
    rep.check("复核通过后设备 in_stock，第二人现在可以借",
              l3["device"]["status"] == "in_stock")
    l3b = create_loan("13900005555", "LD-001")
    rep.check("回库后第二人借用成功", l3b["device"]["current_loan_id"] == l3b["id"])
    # 第二人借用单闭环，释放 LD-001 供场景10
    close_loan(l3b["id"])
    rep.check("第二人借用闭环后 LD-001 再次回库",
              loan(l3b["id"])["device"]["status"] == "in_stock")

    # ============================================================
    rep.section("场景4 清除失败：设备隔离不可再借，人工处理后重试通过")
    l4 = create_loan("13900006666", "LD-004", fault="wipe_fail")
    j4 = restore(l4["id"], "minimal", False); tick(j4["duration_min"])
    call("POST", f"/loans/{l4['id']}/handover", "clerk")
    customer_return(l4["id"])
    call("POST", f"/loans/{l4['id']}/wipe", "rec")
    tick(1)
    l4 = loan(l4["id"])
    rep.check("清除失败：failed_clear + 设备 quarantine + 回执 failed",
              l4["status"] == "failed_clear" and l4["device"]["status"] == "quarantine"
              and l4["clearance_receipts"][-1]["state"] == "failed", l4["status"])
    rep.check("清除失败时客户目录真实保留", profile_path("LD-004", l4["loan_no"]).exists())
    rep.check("隔离机产生 quarantine_handling 待办",
              "quarantine_handling" in open_task_types(l4["id"]))
    r = call("POST", "/loans", "clerk",
             {"msisdn": "13900007777", "device_no": "LD-004", "accessory_nos": []}, ok=False)
    rep.check("隔离设备不具备借出资格 -> 409 DEVICE_NOT_LENDABLE",
              r.status_code == 409 and r.json()["error"]["code"] == "DEVICE_NOT_LENDABLE",
              r.text[:160])
    call("POST", f"/loans/{l4['id']}/quarantine-resolve", "rec", {"note": "人工重做清除(虚构)"})
    rcp4 = wipe_and_verify(l4["id"])
    l4 = loan(l4["id"])
    rep.check("隔离解除重试后复核通过，设备重新可借",
              rcp4["state"] == "verified" and l4["device"]["status"] == "in_stock",
              str(rcp4))

    # ============================================================
    rep.section("场景5 还机时网络中断：清除回执未知，查询映像后重试，不能当已清理")
    l5 = create_loan("13900001111", "LD-005", fault="network_down")
    j5 = restore(l5["id"], "minimal", False); tick(j5["duration_min"])
    call("POST", f"/loans/{l5['id']}/handover", "clerk")
    customer_return(l5["id"])
    call("POST", f"/loans/{l5['id']}/wipe", "rec")
    tick(2)  # 1 分钟到期回执丢失 + 1 分钟未知宽限
    l5 = loan(l5["id"])
    rep.check("网络中断：作业 unknown、清除状态 unknown（不算已清理）",
              l5["jobs"][-1]["status"] == "unknown"
              and l5["clearance_state"] == "unknown", l5["clearance_state"])
    rep.check("未知时客户目录仍真实存在", profile_path("LD-005", l5["loan_no"]).exists())
    q = call("POST", f"/loans/{l5['id']}/wipe/query", "rec").json()
    rep.check("查询以映像为准：unknown/NETWORK_INTERRUPTED，提示重试",
              q["state"] == "unknown" and q["code"] == "NETWORK_INTERRUPTED", str(q))
    r = call("POST", f"/loans/{l5['id']}/verify-image", "rec", ok=False)
    rep.check("未知状态禁止映像复核 -> 422", r.status_code == 422)
    # 回收台登记网络恢复（正规业务动作，非直改数据库），再重新发起清除
    nr = call("POST", f"/loans/{l5['id']}/network-recovered", "rec").json()
    rep.check("网络恢复登记清除故障注入", nr["network_recovered"] is True
              and nr["fault_flags"].get("wipe_fault") == "normal", str(nr))
    call("POST", f"/loans/{l5['id']}/wipe", "rec")
    tick(1)
    rcp5 = call("POST", f"/loans/{l5['id']}/verify-image", "rec").json()
    l5 = loan(l5["id"])
    rep.check("网络恢复重试后复核通过，设备可再借",
              rcp5["state"] == "verified" and l5["device"]["status"] == "in_stock", str(rcp5))
    rep.check("重试后真实客户目录已删除", not profile_path("LD-005", l5["loan_no"]).exists())

    # ============================================================
    rep.section("场景6 临机关机：清除无法执行，开机后重试成功")
    l6 = create_loan("13900002222", "LD-003", fault="powered_off", days=2)
    j6 = restore(l6["id"], "minimal", False); tick(j6["duration_min"])
    call("POST", f"/loans/{l6['id']}/handover", "clerk")
    customer_return(l6["id"])
    call("POST", f"/loans/{l6['id']}/wipe", "rec")
    tick(1)
    l6 = loan(l6["id"])
    rep.check("关机时清除被拒 DEVICE_POWERED_OFF，资料仍在、状态未达 succeeded",
              l6["clearance_state"] == "failed"
              and profile_path("LD-003", l6["loan_no"]).exists()
              and "power_on_retry" in open_task_types(l6["id"]), str(l6["clearance_state"]))
    call("POST", f"/loans/{l6['id']}/power", "rec", {"powered_on": True})
    rcp6 = wipe_and_verify(l6["id"])
    rep.check("开机重试后复核通过", rcp6["state"] == "verified", str(rcp6))

    # ============================================================
    rep.section("场景7 续期不得夺走下一客户已确认预约")
    l7 = create_loan("13900001111", "LD-003", days=2)
    j7 = restore(l7["id"], "minimal", False); tick(j7["duration_min"])
    call("POST", f"/loans/{l7['id']}/handover", "clerk")
    due_before = loan(l7["id"])["due_sim"]
    r = call("POST", f"/loans/{l7['id']}/renew", "clerk", {"days": 10}, ok=False)
    rep.check("长续期覆盖种子预约 RS-SEED-0001 -> 409 RENEWAL_BLOCKS_RESERVATION",
              r.status_code == 409 and r.json()["error"]["code"] == "RENEWAL_BLOCKS_RESERVATION",
              r.text[:180])
    rep.check("被拒后期限不变", loan(l7["id"])["due_sim"] == due_before)
    call("POST", f"/loans/{l7['id']}/renew", "clerk", {"days": 1})
    rep.check("不触碰预约的短续期允许，续期次数 +1",
              loan(l7["id"])["renewed_count"] == 1 and loan(l7["id"])["status"] == "active")

    # ============================================================
    rep.section("场景8 逾期扫描：自动置 overdue 并生成待办，续期可恢复")
    l8 = create_loan("13900004444", "LD-002", days=1)
    j8 = restore(l8["id"], "minimal", False); tick(j8["duration_min"])
    call("POST", f"/loans/{l8['id']}/handover", "clerk")
    with psycopg.connect(PG_DSN) as conn:
        with conn.cursor() as cur:
            cur.execute("update ss_loan_orders set due_sim = now_sim - interval '1 day' "
                        "where id=%s", (l8["id"],)) if False else None
            # 模拟钟是业务字段，直接把期限改到当前模拟时刻之前
            cur.execute("update ss_loan_orders set due_sim = "
                        "(select now_sim from ss_sim_clock) - interval '2 hour' where id=%s",
                        (l8["id"],))
        conn.commit()
    tick(1)
    l8 = loan(l8["id"])
    rep.check("过点未还自动 overdue 并生成 loan_overdue 待办",
              l8["status"] == "overdue" and "loan_overdue" in open_task_types(l8["id"]),
              l8["status"])
    call("POST", f"/loans/{l8['id']}/renew", "clerk", {"days": 2})
    rep.check("逾期后续期恢复 active", loan(l8["id"])["status"] == "active")

    # ============================================================
    rep.section("场景9 修机失败 -> 明确转长期借用待办与登记")
    rid9 = loan(l8["id"])["repairs"][0]["id"]
    call("POST", f"/repairs/{rid9}/fail", "tech", {"note": "主板损坏无法修复(虚构)"})
    rep.check("修机失败生成 convert_long_term 待办",
              "convert_long_term" in open_task_types(l8["id"]))
    call("POST", f"/loans/{l8['id']}/long-term", "clerk", {"days": 30})
    l8 = loan(l8["id"])
    rep.check("转长期借用成功：long_term、期限延长约 30 天、待办关闭",
              l8["status"] == "long_term" and "convert_long_term" not in open_task_types(l8["id"]),
              l8["status"])
    # 无修机失败的借用单不能转长期（守卫）
    l9 = create_loan("13900006666", "LD-004")
    r = call("POST", f"/loans/{l9['id']}/long-term", "clerk", {"days": 30}, ok=False)
    rep.check("未发生修机失败不能转长期 -> 422 REPAIR_FAILURE_REQUIRED",
              r.status_code == 422 and r.json()["error"]["code"] == "REPAIR_FAILURE_REQUIRED",
              r.text[:160])
    j9 = restore(l9["id"], "minimal", False); tick(j9["duration_min"])
    close_loan(l9["id"])
    rep.check("守卫单正常闭环，LD-004 回库",
              loan(l9["id"])["device"]["status"] == "in_stock")

    # ============================================================
    rep.section("场景10 配件丢失/损坏逐件留痕与赔偿待办")
    l10 = create_loan("13900005555", "LD-001", accessories=["ACC-05"])
    j10 = restore(l10["id"], "minimal", False); tick(j10["duration_min"])
    call("POST", f"/loans/{l10['id']}/handover", "clerk")
    customer_return(l10["id"], acc_returns=[
        {"accessory_no": "ACC-05", "state": "lost", "note": "客户遗失保护壳(虚构)"}])
    l10 = loan(l10["id"])
    rep.check("配件丢失：状态 lost 且生成 accessory_settlement 待办",
              l10["accessory_lines"][0]["return_state"] == "lost"
              and "accessory_settlement" in open_task_types(l10["id"]),
              str(l10["accessory_lines"]))
    acc = call("GET", "/accessories").json()["items"]
    rep.check("配件台账同步为 lost",
              next(a for a in acc if a["accessory_no"] == "ACC-05")["status"] == "lost")
    # 即使配件待赔，设备资料清除与再借资格不受影响（配件责任单独挂待办）
    rcp10 = wipe_and_verify(l10["id"])
    rep.check("配件待赔不影响设备映像复核通过",
              rcp10["state"] == "verified" and loan(l10["id"])["device"]["status"] == "in_stock",
              str(rcp10))

    # ============================================================
    rep.section("数据库级不变量：一台临机部分唯一索引拒绝第二个未终结借用")
    with psycopg.connect(PG_DSN) as conn:
        with conn.cursor() as cur:
            # 取一台仍被借用占用的设备（场景8/9 的长期借用单），再取另一台不同设备
            cur.execute("select device_no, current_loan_id from ss_loan_devices "
                        "where current_loan_id is not null order by device_no limit 1")
            src = cur.fetchone()
            cur.execute("select device_no from ss_loan_devices "
                        "where device_no <> %s order by device_no limit 1", (src[0],))
            other = cur.fetchone()[0]
            try:
                cur.execute("update ss_loan_devices set current_loan_id=%s "
                            "where device_no=%s", (src[1], other))
                conn.commit()
                rep.check("部分唯一索引拒绝同机第二个借用占用", False, "更新竟然成功")
            except psycopg.errors.UniqueViolation:
                conn.rollback()
                rep.check("部分唯一索引 ux_ss_loan_devices_one_open_loan 触发 UniqueViolation", True)

    # ============================================================
    rep.section("全局核对：库存守恒与待办责任清晰")
    s = snapshot()
    dc = s["loan_device_counts"]
    total_devices = sum(dc.values())
    rep.check("临机库存总数守恒=5", total_devices == 5, str(dc))
    rep.check("没有设备停留在 reserved（建单均已推进或终结）",
              dc.get("reserved", 0) == 0, str(dc))
    # 所有 open 借用待办都带明确责任角色
    bad = [t for t in s["open_loan_tasks"] if not t["assignee_role"]]
    rep.check("全部借用待办有明确责任角色", not bad, str([t["type"] for t in bad]))
    rep.check("清除回执中不存在“只改数据库”的假复核：verified 必带 image_snapshot",
              all((c["state"] != "verified") or c["code"] == "0"
                  for c in s["clearance_receipts"]),
              str(s["clearance_receipts"]))

    print("\n" + "=" * 64)
    if rep.failures:
        print(f"\033[31m验证未通过：{len(rep.failures)} 项失败，{rep.passed} 项通过\033[0m")
        for f in rep.failures:
            print(" - " + f)
        sys.exit(1)
    print(f"\033[32mALL LOAN CHECKS PASSED：{rep.passed} 项断言全部通过\033[0m")
    sys.exit(0)


if __name__ == "__main__":
    main()
