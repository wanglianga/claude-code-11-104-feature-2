"""ORM -> API dict。前端直接消费这些结构。"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import (
    CommandReceipt,
    Credential,
    NetworkCommand,
    PhoneNumber,
    ReplaceOrder,
    SimCard,
    TaskItem,
)


def iso(dt: datetime | None) -> str | None:
    return dt.isoformat(sep=" ") if dt else None


def user_brief(u) -> dict:
    return {"id": u.id, "username": u.username, "display_name": u.display_name,
            "role": u.role, "contact": u.contact, "customer_id": u.customer_id}


def _customer_brief(db: Session, customer_id: int) -> dict | None:
    from .models import Customer
    c = db.get(Customer, customer_id)
    if c is None:
        return None
    return {"id": c.id, "name": c.name, "id_type": c.id_type, "id_number": c.id_number}


def plan_dict(p) -> dict:
    return {"id": p.id, "code": p.code, "name": p.name, "data_mb": p.data_mb,
            "voice_min": p.voice_min, "permissions": p.permissions or [],
            "monthly_fee": p.monthly_fee, "version": p.version}


def number_dict(n: PhoneNumber, db: Session | None = None) -> dict:
    return {
        "id": n.id, "msisdn": n.msisdn, "customer_id": n.customer_id,
        "plan_id": n.plan_id, "plan": plan_dict(n.plan) if n.plan else None,
        "plan_version": n.plan_version, "billing_cycle_day": n.billing_cycle_day,
        "service_status": n.service_status,
        "cycle_data_used_mb": n.cycle_data_used_mb,
        "cycle_voice_used_min": n.cycle_voice_used_min,
        "benefits_used_count": n.benefits_used_count,
    }


def card_dict(c: SimCard) -> dict:
    return {"id": c.id, "iccid": c.iccid, "card_no": c.card_no,
            "form_factor": c.form_factor, "network_gen": c.network_gen,
            "profile_type": c.profile_type, "status": c.status,
            "reserved_order_id": c.reserved_order_id, "stock_batch": c.stock_batch}


def credential_dict(c: Credential | None) -> dict | None:
    if c is None:
        return None
    return {
        "id": c.id, "credential_code": c.credential_code, "number_id": c.number_id,
        "card_id": c.card_id, "order_id": c.order_id, "status": c.status,
        "profile_snapshot": c.profile_snapshot or {},
        "profile_plan_version": c.profile_plan_version, "profile_stale": c.profile_stale,
        "original_enable_command_id": c.original_enable_command_id,
        "created_at_sim": iso(c.created_at_sim), "prepared_at_sim": iso(c.prepared_at_sim),
        "activated_at_sim": iso(c.activated_at_sim), "stopped_at_sim": iso(c.stopped_at_sim),
    }


def command_dict(c: NetworkCommand) -> dict:
    return {
        "id": c.id, "command_no": c.command_no, "order_id": c.order_id,
        "number_id": c.number_id, "credential_id": c.credential_id,
        "relates_to_id": c.relates_to_id, "kind": c.kind, "status": c.status,
        "request_payload": c.request_payload or {},
        "response_code": c.response_code, "response_message": c.response_message,
        "fault_mode": c.fault_mode, "duration_min": c.duration_min, "attempt": c.attempt,
        "queued_at_sim": iso(c.queued_at_sim), "sent_at_sim": iso(c.sent_at_sim),
        "estimated_complete_at_sim": iso(c.estimated_complete_at_sim),
        "due_at_sim": iso(c.due_at_sim), "unknown_at_sim": iso(c.unknown_at_sim),
        "completed_at_sim": iso(c.completed_at_sim),
        "adapter_executed_at_sim": iso(c.adapter_executed_at_sim),
        "adapter_outcome": c.adapter_outcome,
    }


def receipt_dict(r: CommandReceipt) -> dict:
    return {"id": r.id, "receipt_no": r.receipt_no, "command_no": r.command_no,
            "original_command_no": r.original_command_no, "outcome": r.outcome,
            "code": r.code, "message": r.message, "raw": r.raw or {},
            "received_at_sim": iso(r.received_at_sim), "applied": r.applied,
            "ignore_reason": r.ignore_reason}


def task_dict(t: TaskItem) -> dict:
    return {"id": t.id, "order_id": t.order_id, "loan_id": t.loan_id,
            "assignee_role": t.assignee_role,
            "type": t.type, "title": t.title, "detail": t.detail, "status": t.status,
            "action_hint": t.action_hint, "created_at_sim": iso(t.created_at_sim),
            "done_at_sim": iso(t.done_at_sim)}


def order_brief(o: ReplaceOrder, db: Session) -> dict:
    n = db.get(PhoneNumber, o.number_id)
    return {
        "id": o.id, "order_no": o.order_no, "number_id": o.number_id,
        "msisdn": n.msisdn if n else None, "customer_id": o.customer_id,
        "reason": o.reason, "strategy": o.strategy, "status": o.status,
        "old_card_in_hand": o.old_card_in_hand,
        "assigned_card_id": o.assigned_card_id,
        "created_at": o.created_at.isoformat(sep=" ") if o.created_at else None,
        "t0_sim": iso(o.t0_sim),
        "outage_start_planned_sim": iso(o.outage_start_planned_sim),
        "outage_end_planned_sim": iso(o.outage_end_planned_sim),
        "outage_start_actual_sim": iso(o.outage_start_actual_sim),
        "outage_end_actual_sim": iso(o.outage_end_actual_sim),
    }


def order_detail(o: ReplaceOrder, db: Session) -> dict:
    base = order_brief(o, db)
    number = db.get(PhoneNumber, o.number_id)
    card = db.get(SimCard, o.assigned_card_id) if o.assigned_card_id else None
    terminal = None
    if o.terminal_id:
        from .models import Terminal
        terminal = db.get(Terminal, o.terminal_id)
    old_cred = db.get(Credential, o.old_credential_id) if o.old_credential_id else None
    new_cred = db.get(Credential, o.new_credential_id) if o.new_credential_id else None
    from .models import IdentityVerification, Settlement, ExchangeCase
    identities = db.query(IdentityVerification).filter_by(order_id=o.id).all()
    commands = (db.query(NetworkCommand).filter_by(order_id=o.id)
                .order_by(NetworkCommand.id).all())
    cmd_nos = [c.command_no for c in commands]
    receipts = []
    if cmd_nos:
        receipts = (db.query(CommandReceipt)
                    .filter(CommandReceipt.command_no.in_(cmd_nos)
                            | CommandReceipt.original_command_no.in_(cmd_nos))
                    .order_by(CommandReceipt.id).all())
    tasks = db.query(TaskItem).filter_by(order_id=o.id).order_by(TaskItem.id).all()
    settlement = db.query(Settlement).filter_by(order_id=o.id).first()
    exchange = db.query(ExchangeCase).filter_by(order_id=o.id).order_by(ExchangeCase.id.desc()).first()

    base.update({
        "old_credential_id": o.old_credential_id,
        "new_credential_id": o.new_credential_id,
        "terminal_id": o.terminal_id,
        "clerk_id": o.clerk_id,
        "network_operator_id": o.network_operator_id,
        "customer_brief": _customer_brief(db, o.customer_id),
        "remark": o.remark, "fault_flags": o.fault_flags or {},
        "planned": o.planned or {}, "failure_contact": o.failure_contact,
        "activation_checks": o.activation_checks or {},
        "confirmed_at_sim": iso(o.confirmed_at_sim),
        "number": number_dict(number, db) if number else None,
        "card": card_dict(card) if card else None,
        "terminal": {"id": terminal.id, "model": terminal.model, "brand": terminal.brand,
                     "required_form_factor": terminal.required_form_factor,
                     "requires_5g": terminal.requires_5g,
                     "required_profile_type": terminal.required_profile_type} if terminal else None,
        "old_credential": credential_dict(old_cred),
        "new_credential": credential_dict(new_cred),
        "identities": [{"id": i.id, "channel": i.channel, "result": i.result,
                        "score": i.score, "raw": i.raw or {},
                        "verified_at_sim": iso(i.verified_at_sim)} for i in identities],
        "commands": [command_dict(c) for c in commands],
        "receipts": [receipt_dict(r) for r in receipts],
        "tasks": [task_dict(t) for t in tasks],
        "settlement": {"id": settlement.id, "amount": settlement.amount,
                       "currency": settlement.currency, "items": settlement.items or [],
                       "status": settlement.status,
                       "created_at_sim": iso(settlement.created_at_sim),
                       "paid_at_sim": iso(settlement.paid_at_sim)} if settlement else None,
        "exchange": {"id": exchange.id, "case_no": exchange.case_no, "reason": exchange.reason,
                     "status": exchange.status,
                     "old_credential_restorable": exchange.old_credential_restorable,
                     "note": exchange.note, "created_at_sim": iso(exchange.created_at_sim),
                     "completed_at_sim": iso(exchange.completed_at_sim)} if exchange else None,
    })
    return base


# ============================================================
# 临时终端借用域序列化
# ============================================================

def loan_device_dict(d, db: Session | None = None) -> dict:
    return {
        "id": d.id, "device_no": d.device_no, "model": d.model, "brand": d.brand,
        "form_factor": d.form_factor, "free_space_gb": d.free_space_gb,
        "status": d.status, "current_loan_id": d.current_loan_id,
        "sim_path": d.sim_path, "note": d.note,
    }


def accessory_dict(a) -> dict:
    return {"id": a.id, "accessory_no": a.accessory_no, "name": a.name, "spec": a.spec,
            "status": a.status, "current_loan_id": a.current_loan_id}


def reservation_dict(r) -> dict:
    return {"id": r.id, "reservation_no": r.reservation_no, "device_id": r.device_id,
            "customer_id": r.customer_id, "start_sim": iso(r.start_sim),
            "end_sim": iso(r.end_sim), "status": r.status, "note": r.note,
            "created_at_sim": iso(r.created_at_sim), "fulfilled_loan_id": r.fulfilled_loan_id}


def backup_dict(b) -> dict:
    return {"id": b.id, "customer_id": b.customer_id, "name": b.name,
            "full_logical_gb": b.full_logical_gb,
            "minimal_logical_gb": b.minimal_logical_gb,
            "contents": b.contents or {},
            "required_workspaces": b.required_workspaces or [],
            "created_at_sim": iso(b.created_at_sim)}


def restore_job_dict(j) -> dict:
    return {"id": j.id, "job_no": j.job_no, "loan_id": j.loan_id, "kind": j.kind,
            "scope": j.scope, "status": j.status, "logical_gb": j.logical_gb,
            "throughput_gb_per_min": j.throughput_gb_per_min,
            "duration_min": j.duration_min, "fault_mode": j.fault_mode,
            "queued_at_sim": iso(j.queued_at_sim), "started_at_sim": iso(j.started_at_sim),
            "due_at_sim": iso(j.due_at_sim), "unknown_at_sim": iso(j.unknown_at_sim),
            "completed_at_sim": iso(j.completed_at_sim),
            "adapter_executed_at_sim": iso(j.adapter_executed_at_sim),
            "response_code": j.response_code, "response_message": j.response_message,
            "adapter_outcome": j.adapter_outcome}


def sim_move_dict(m) -> dict:
    return {"id": m.id, "move_no": m.move_no, "loan_id": m.loan_id, "card_id": m.card_id,
            "number_id": m.number_id, "status": m.status,
            "removed_original_sim": iso(m.removed_original_sim),
            "inserted_loan_sim": iso(m.inserted_loan_sim),
            "returned_original_sim": iso(m.returned_original_sim),
            "confirmed_by": m.confirmed_by, "note": m.note}


def repair_dict(r) -> dict:
    return {"id": r.id, "repair_no": r.repair_no, "loan_id": r.loan_id,
            "customer_id": r.customer_id, "original_terminal_model": r.original_terminal_model,
            "fault_desc": r.fault_desc, "status": r.status, "technician": r.technician,
            "logged_sim": iso(r.logged_sim), "repaired_sim": iso(r.repaired_sim),
            "failed_sim": iso(r.failed_sim), "result_note": r.result_note,
            "customer_accepted_sim": iso(r.customer_accepted_sim)}


def clearance_dict(r) -> dict:
    return {"id": r.id, "receipt_no": r.receipt_no, "loan_id": r.loan_id,
            "device_id": r.device_id, "kind": r.kind, "state": r.state,
            "code": r.code, "message": r.message, "image_snapshot": r.image_snapshot or {},
            "received_at_sim": iso(r.received_at_sim), "handled_by": r.handled_by}


def loan_detail(loan, db: Session) -> dict:
    from .models import (
        Accessory, ClearanceReceipt, DeviceReservation, LoanAccessoryLine, LoanDevice,
        RepairOrder, RestoreJob, SimMove,
    )
    device = db.get(LoanDevice, loan.device_id)
    jobs = db.query(RestoreJob).filter_by(loan_id=loan.id).order_by(RestoreJob.id).all()
    moves = db.query(SimMove).filter_by(loan_id=loan.id).order_by(SimMove.id).all()
    repairs = db.query(RepairOrder).filter_by(loan_id=loan.id).order_by(RepairOrder.id).all()
    receipts = (db.query(ClearanceReceipt).filter_by(loan_id=loan.id)
                .order_by(ClearanceReceipt.id).all())
    lines = db.query(LoanAccessoryLine).filter_by(loan_id=loan.id).all()
    line_rows = []
    for line in lines:
        acc = db.get(Accessory, line.accessory_id)
        line_rows.append({
            "id": line.id, "accessory": accessory_dict(acc),
            "handed_out_sim": iso(line.handed_out_sim),
            "returned_sim": iso(line.returned_sim),
            "return_state": line.return_state, "note": line.note,
        })
    tasks = db.query(TaskItem).filter_by(loan_id=loan.id).order_by(TaskItem.id).all()
    reservation = db.execute(
        select(DeviceReservation).where(
            DeviceReservation.fulfilled_loan_id == loan.id)
    ).scalar_one_or_none()

    # 实时读一次设备映像（真实目录），供前端展示“可检查的目录和配置清单”
    image = None
    try:
        from .services.device_sim import read_image
        image = read_image(device.device_no)
    except Exception:  # noqa: BLE001 - 设备未建档时不阻断详情
        image = None

    return {
        "id": loan.id, "loan_no": loan.loan_no, "customer_id": loan.customer_id,
        "number_id": loan.number_id, "device_id": loan.device_id,
        "original_terminal_model": loan.original_terminal_model,
        "status": loan.status, "start_sim": iso(loan.start_sim),
        "due_sim": iso(loan.due_sim), "returned_sim": iso(loan.returned_sim),
        "renewed_count": loan.renewed_count,
        "restore_scope": loan.restore_scope, "restore_consent": loan.restore_consent,
        "restored_gb": loan.restored_gb, "restore_summary": loan.restore_summary or {},
        "handed_over_sim": iso(loan.handed_over_sim),
        "customer_return_confirmed": loan.customer_return_confirmed,
        "customer_return_confirmed_sim": iso(loan.customer_return_confirmed_sim),
        "return_checks": loan.return_checks or {},
        "clearance_state": loan.clearance_state, "cleared_sim": iso(loan.cleared_sim),
        "image_verify": loan.image_verify or {}, "fault_flags": loan.fault_flags or {},
        "remark": loan.remark, "created_at_sim": iso(loan.created_at_sim),
        "closed_at_sim": iso(loan.closed_at_sim),
        "customer_brief": _customer_brief(db, loan.customer_id),
        "device": loan_device_dict(device, db),
        "jobs": [restore_job_dict(j) for j in jobs],
        "sim_moves": [sim_move_dict(m) for m in moves],
        "repairs": [repair_dict(r) for r in repairs],
        "clearance_receipts": [clearance_dict(r) for r in receipts],
        "accessory_lines": line_rows,
        "reservation": reservation_dict(reservation) if reservation else None,
        "tasks": [task_dict(t) for t in tasks],
        "device_image": image,
    }
