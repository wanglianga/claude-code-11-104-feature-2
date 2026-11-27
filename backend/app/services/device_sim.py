"""设备模拟端：在真实文件系统上为每台临机生成可检查的目录树与配置清单。

关键纪律（题目要求）：
- 演示文件使用小样本承载实际内容；10GB/1GB 只是逻辑大小，用于计算恢复等待，
  不生成等大占位文件。
- 客户资料按借用单隔离在 profiles/<loan_no>/ 下；设备借用与号码凭据分别记录，
  设备里只登记“当前插入的实体 SIM 与凭据引用”，借给某人不自动让其拥有号码凭据。
- 归还后必须“重新读出映像”（真实遍历目录）确认无本次客户目录及凭据残留，
  不能只把数据库的已清理字段改成真。
- 关机 / 恢复出厂请求已发出但回执未知 / 清除失败，都保留客户目录，不算已清理。
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from ..config import settings

# 设备区固定文件名
MANIFEST_NAME = "manifest.json"
SYSTEM_DIR = "system"
PROFILES_DIR = "profiles"
CREDENTIAL_DIR = "credentials"


class DeviceSimError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def root_dir() -> Path:
    root = Path(settings.device_sim_root)
    root.mkdir(parents=True, exist_ok=True)
    return root


def device_dir(device_no: str) -> Path:
    return root_dir() / device_no


def _manifest_path(device_no: str) -> Path:
    return device_dir(device_no) / MANIFEST_NAME


def _read_manifest(device_no: str) -> dict[str, Any]:
    p = _manifest_path(device_no)
    if not p.exists():
        raise DeviceSimError("DEVICE_NOT_PROVISIONED",
                             f"临机 {device_no} 尚未在设备模拟端建档（无 manifest.json）")
    return json.loads(p.read_text(encoding="utf-8"))


def _write_manifest(device_no: str, manifest: dict[str, Any]) -> None:
    _manifest_path(device_no).write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8",
    )


def provision_device(device, now_sim: str) -> None:
    """为一台入库临机建立空白映像：系统区 + 配置清单，无任何客户资料。"""
    d = device_dir(device.device_no)
    if d.exists():
        shutil.rmtree(d)
    (d / SYSTEM_DIR).mkdir(parents=True)
    (d / PROFILES_DIR).mkdir(parents=True)
    # 虚构系统区小样本
    (d / SYSTEM_DIR / "build.txt").write_text(
        f"fictional-os build 2026.11 / {device.model}\n", encoding="utf-8",
    )
    manifest = {
        "device_no": device.device_no,
        "model": device.model,
        "brand": device.brand,
        "form_factor": device.form_factor,
        "free_space_gb": device.free_space_gb,
        "powered_on": True,
        "mounted_sim": None,                 # 实体 SIM 插槽状态
        "number_credential_refs": [],        # 号码凭据引用（与设备借用分别记录）
        "profiles": [],                      # 客户资料目录清单
        "updated_at_sim": now_sim,
    }
    _write_manifest(device.device_no, manifest)
    device.sim_path = str(d.relative_to(root_dir()))


def reset_all() -> None:
    """重建整个模拟端目录（/api/test/reset 时调用）。"""
    root = root_dir()
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)


def set_power(device_no: str, powered_on: bool, now_sim: str) -> None:
    manifest = _read_manifest(device_no)
    manifest["powered_on"] = powered_on
    manifest["updated_at_sim"] = now_sim
    _write_manifest(device_no, manifest)


def mount_sim(device_no: str, card: dict, now_sim: str) -> None:
    """把可移除实体 SIM 装入临机：只改设备插槽登记，不改号码凭据归属。"""
    manifest = _read_manifest(device_no)
    if not manifest.get("powered_on", True):
        raise DeviceSimError("DEVICE_POWERED_OFF", "设备处于关机状态，不能装卡，请先开机")
    manifest["mounted_sim"] = {"iccid": card["iccid"], "card_no": card["card_no"]}
    manifest["updated_at_sim"] = now_sim
    _write_manifest(device_no, manifest)


def unmount_sim(device_no: str, now_sim: str) -> dict | None:
    manifest = _read_manifest(device_no)
    prev = manifest.get("mounted_sim")
    manifest["mounted_sim"] = None
    manifest["updated_at_sim"] = now_sim
    _write_manifest(device_no, manifest)
    return prev


def attach_credential_ref(device, loan, card: dict | None, *,
                          credential_code: str | None, msisdn: str | None,
                          now_sim: str) -> None:
    """资料已迁入后才装卡时，把号码凭据引用补挂到本次客户目录（不授予号码所有权）。"""
    manifest = _read_manifest(device.device_no)
    cred_ref = {
        "loan_no": loan.loan_no,
        "msisdn": msisdn,
        "credential_code": credential_code,
        "card_no": card["card_no"] if card else None,
        "granted_by_loan": False,
        "owner": "号码凭据仍归属该号码账户，设备侧仅做引用登记",
    }
    cred_path = device_dir(device.device_no) / PROFILES_DIR / loan.loan_no / CREDENTIAL_DIR / "credential.json"
    _write_text(cred_path, json.dumps(cred_ref, ensure_ascii=False, indent=2))
    manifest["number_credential_refs"] = [
        r for r in manifest.get("number_credential_refs", [])
        if r.get("loan_no") != loan.loan_no
    ]
    manifest["number_credential_refs"].append(cred_ref)
    for p in manifest.get("profiles", []):
        if p["loan_no"] == loan.loan_no:
            p["credential_ref"] = cred_ref
    manifest["updated_at_sim"] = now_sim
    _write_manifest(device.device_no, manifest)


def detach_credential_ref(device, loan, now_sim: str) -> None:
    """SIM 装回原机时，从临机摘除本次号码凭据引用。"""
    manifest = _read_manifest(device.device_no)
    cred_path = device_dir(device.device_no) / PROFILES_DIR / loan.loan_no / CREDENTIAL_DIR / "credential.json"
    if cred_path.exists():
        cred_path.unlink()
    manifest["number_credential_refs"] = [
        r for r in manifest.get("number_credential_refs", [])
        if r.get("loan_no") != loan.loan_no
    ]
    for p in manifest.get("profiles", []):
        if p["loan_no"] == loan.loan_no:
            p["credential_ref"] = None
    manifest["updated_at_sim"] = now_sim
    _write_manifest(device.device_no, manifest)


# ---------------------------------------------------------------- 资料承接

def _write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _contacts_vcf(contacts: list[dict]) -> str:
    lines = ["# 虚构通讯录小样本（vCard）"]
    for i, c in enumerate(contacts, start=1):
        lines += [
            "BEGIN:VCARD", "VERSION:3.0",
            f"FN:{c['name']}", f"TEL;TYPE=CELL:{c['phone']}",
            f"NOTE:{c.get('note', '虚构联系人')}", "END:VCARD",
        ]
    return "\n".join(lines) + "\n"


def apply_restore(device, loan, backup, *, scope: str, now_sim: str,
                  card: dict | None = None, credential_code: str | None = None,
                  msisdn: str | None = None) -> dict[str, Any]:
    """在临机映像上真实写入本次客户目录（小样本实际内容）。

    full   -> 通讯录 + 必要应用工作区 + 其他应用 + 相册/视频/短信（含无关照片），逻辑 10GB
    minimal-> 仅通讯录 + 已列明必要应用工作区，逻辑 1GB，无相册等其他资料
    """
    manifest = _read_manifest(device.device_no)
    profile_root = device_dir(device.device_no) / PROFILES_DIR / loan.loan_no
    if profile_root.exists():
        shutil.rmtree(profile_root)
    profile_root.mkdir(parents=True)

    contents: dict = backup.contents or {}
    required = list(backup.required_workspaces or [])
    optional = [a for a in (contents.get("optional_workspaces") or []) if a not in required]

    # 1) 通讯录：两种方案都迁入
    contacts = contents.get("contacts") or []
    _write_text(profile_root / "contacts.vcf", _contacts_vcf(contacts))

    # 2) 必要应用工作区：两种方案都迁入（本地模拟资料，不猜密码/不破解备份）
    ws_summary: dict[str, list[str]] = {}
    for app in required:
        sample = (contents.get("workspace_data") or {}).get(app, {"docs": ["待办清单(虚构)"]})
        _write_text(profile_root / "workspaces" / f"{app}.json",
                    json.dumps({"app": app, "local_workspace": True, "data": sample},
                               ensure_ascii=False, indent=2))
        ws_summary[app] = sorted(sample.keys()) if isinstance(sample, dict) else ["data"]

    available = {"contacts": len(contacts), "required_workspaces": list(required)}

    if scope == "full":
        # 3a) 完整恢复：其他应用工作区 + 相册（含无关照片）+ 视频 + 短信
        for app in optional:
            sample = (contents.get("workspace_data") or {}).get(app, {"docs": ["历史资料(虚构)"]})
            _write_text(profile_root / "workspaces" / f"{app}.json",
                        json.dumps({"app": app, "local_workspace": True, "data": sample},
                                   ensure_ascii=False, indent=2))
        media = contents.get("media") or {}
        for kind, items in media.items():
            for item in items:
                _write_text(profile_root / "media" / kind / f"{item['file']}",
                            f"虚构小样本 {kind}：{item.get('desc', '')}\n逻辑占位由 restore_manifest 记录，不生成等大文件。\n")
        for msg in contents.get("messages") or []:
            _write_text(profile_root / "messages" / f"{msg['id']}.txt",
                        f"[{msg['time']}] {msg['from']}: {msg['text']}\n")
        available.update({
            "optional_workspaces": optional,
            "media": {k: len(v) for k, v in media.items()},
            "messages": len(contents.get("messages") or []),
        })
        logical_gb = backup.full_logical_gb
    else:
        # 3b) 最小承接：其他资料暂时不可访问，明确不写入
        logical_gb = backup.minimal_logical_gb
        available.update({
            "optional_workspaces": [],
            "media": {},
            "messages": 0,
            "not_available": ["相册/视频", "短信记录", "非必要应用工作区", "其他历史资料"],
        })

    # 4) 号码凭据引用：与设备借用分别记录。
    #    设备上只登记“引用了哪个号码的既有凭据”，借给本人不自动拥有该号码凭据；
    #    该文件必须在归还清除时随客户目录一起删除。
    cred_ref = None
    if credential_code or msisdn:
        cred_ref = {
            "loan_no": loan.loan_no,
            "msisdn": msisdn,
            "credential_code": credential_code,
            "card_no": card["card_no"] if card else None,
            "granted_by_loan": False,   # 借用设备不授予号码所有权
            "owner": "号码凭据仍归属该号码账户，设备侧仅做引用登记",
        }
        _write_text(profile_root / CREDENTIAL_DIR / "credential.json",
                    json.dumps(cred_ref, ensure_ascii=False, indent=2))

    restore_manifest = {
        "loan_no": loan.loan_no,
        "customer_id": loan.customer_id,
        "scope": scope,
        "logical_gb": logical_gb,
        "throughput_gb_per_min": settings.restore_gb_per_min,
        "estimated_wait_min": round(logical_gb / settings.restore_gb_per_min),
        "restored_at_sim": now_sim,
        "available": available,
    }
    _write_text(profile_root / "restore_manifest.json",
                json.dumps(restore_manifest, ensure_ascii=False, indent=2))

    # 5) 更新设备配置清单
    manifest["profiles"] = [p for p in manifest.get("profiles", [])
                            if p["loan_no"] != loan.loan_no]
    manifest["profiles"].append({
        "loan_no": loan.loan_no,
        "customer_id": loan.customer_id,
        "path": f"{PROFILES_DIR}/{loan.loan_no}",
        "restore_scope": scope,
        "logical_gb": logical_gb,
        "credential_ref": cred_ref,
        "restored_at_sim": now_sim,
    })
    if cred_ref and cred_ref not in manifest["number_credential_refs"]:
        manifest["number_credential_refs"].append(cred_ref)
    manifest["updated_at_sim"] = now_sim
    _write_manifest(device.device_no, manifest)
    return restore_manifest


# ---------------------------------------------------------------- 映像读取/清除

def read_image(device_no: str) -> dict[str, Any]:
    """真实遍历设备目录读出“映像”，供交付确认与归还复核使用。"""
    d = device_dir(device_no)
    manifest = _read_manifest(device_no)
    profiles = []
    for prof in sorted((d / PROFILES_DIR).glob("*")) if (d / PROFILES_DIR).exists() else []:
        if not prof.is_dir():
            continue
        files = sorted(str(p.relative_to(d)) for p in prof.rglob("*") if p.is_file())
        profiles.append({
            "loan_no": prof.name,
            "path": f"{PROFILES_DIR}/{prof.name}",
            "file_count": len(files),
            "files": files,
            "has_credential_file": any(CREDENTIAL_DIR in f for f in files),
        })
    return {
        "device_no": device_no,
        "powered_on": manifest.get("powered_on"),
        "mounted_sim": manifest.get("mounted_sim"),
        "number_credential_refs": manifest.get("number_credential_refs", []),
        "profiles": profiles,
        "system_files": sorted(str(p.relative_to(d))
                               for p in (d / SYSTEM_DIR).rglob("*") if p.is_file())
        if (d / SYSTEM_DIR).exists() else [],
    }


def has_customer_residue(device_no: str, loan_no: str) -> dict[str, Any]:
    """重新读映像，核对本次客户目录与凭据引用是否残留。"""
    image = read_image(device_no)
    prof = next((p for p in image["profiles"] if p["loan_no"] == loan_no), None)
    refs_left = [r for r in image["number_credential_refs"]
                 if (r or {}).get("loan_no") == loan_no]
    return {
        "loan_no": loan_no,
        "profile_dir_present": prof is not None,
        "profile_file_count": prof["file_count"] if prof else 0,
        "credential_file_present": bool(prof and prof["has_credential_file"]),
        "credential_refs_left": refs_left,
        "mounted_sim": image["mounted_sim"],
        "image": image,
    }


def wipe_profile(device, loan, *, fault_mode: str, now_sim: str) -> dict[str, Any]:
    """恢复出厂（按客户目录隔离清除）。返回清除结果；失败/关机时保留目录。"""
    device_no = device.device_no
    manifest = _read_manifest(device_no)

    if fault_mode == "powered_off" or not manifest.get("powered_on", True):
        raise DeviceSimError("DEVICE_POWERED_OFF",
                             "临机处于关机状态，恢复出厂请求无法执行；开机重试，当前客户资料仍在机上")

    profile_root = device_dir(device_no) / PROFILES_DIR / loan.loan_no
    if fault_mode == "wipe_fail":
        # 模拟清除失败：目录原样保留，映像复核必然能看到残留
        raise DeviceSimError("WIPE_FAILED",
                             "恢复出厂执行失败（虚构故障注入）：客户目录未删除，设备需隔离处理")

    if profile_root.exists():
        shutil.rmtree(profile_root)

    # 重写配置清单：摘掉本次客户目录与凭据引用（系统区保留）
    manifest["profiles"] = [p for p in manifest.get("profiles", [])
                            if p["loan_no"] != loan.loan_no]
    manifest["number_credential_refs"] = [
        r for r in manifest.get("number_credential_refs", [])
        if (r or {}).get("loan_no") != loan.loan_no
    ]
    manifest["updated_at_sim"] = now_sim
    _write_manifest(device_no, manifest)

    # 真实复核：重新读映像，而不是相信调用方
    residue = has_customer_residue(device_no, loan.loan_no)
    if residue["profile_dir_present"] or residue["credential_file_present"]:
        raise DeviceSimError("WIPE_VERIFY_FAILED",
                             f"清除后映像仍有残留：{residue}")
    return residue
