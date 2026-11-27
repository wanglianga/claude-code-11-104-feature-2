"""临时终端借用 / 资料承接 / 维修 / 归还检查工作流。

身份边界（题目要求）：
- 设备借用与号码凭据分别记录；把临机借给客户不自动让其拥有号码凭据。
- 可移除实体 SIM 的每次移动都留痕，且必须先确认“原机已取出该卡”才能装入临机。
- 资料承接只在客户同意范围内进行；完整恢复 10GB/10 分钟，最小承接 1GB/1 分钟，
  实际恢复范围写入借用单与设备映像。
- 原机修好不自动结束借用；必须客户确认资料与 SIM 已返回、配件实际归还，
  再由回收员清除并“重新读映像”复核，设备才有再次借出资格。
"""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..enums import (
    AccessoryStatus,
    ClearanceState,
    JobStatus,
    LoanDeviceStatus,
    LoanStatus,
    RepairStatus,
    ReservationStatus,
    RestoreScope,
    SimMoveStatus,
)
from ..models import (
    Accessory,
    BackupProfile,
    ClearanceReceipt,
    Customer,
    DeviceReservation,
    LoanAccessoryLine,
    LoanDevice,
    LoanOrder,
    PhoneNumber,
    RepairOrder,
    RestoreJob,
    SimCard,
    SimMove,
    User,
)
from . import device_sim
from .clock import gen_no, now_sim
from .errors import BadRequestError, ConflictError, NotFoundError, UnprocessableError
from .tasks import complete_loan_tasks, open_loan_task

# 借用单终态
LOAN_TERMINAL = {LoanStatus.CLEARED, LoanStatus.CLOSED}


# ---------------------------------------------------------------- 读取辅助

def get_loan(db: Session, loan_id: int) -> LoanOrder:
    loan = db.get(LoanOrder, loan_id)
    if loan is None:
        raise NotFoundError("LOAN_NOT_FOUND", f"借用单 {loan_id} 不存在")
    return loan


def _get_device(db: Session, *, device_id: int | None = None,
                device_no: str | None = None) -> LoanDevice:
    stmt = select(LoanDevice)
    if device_id is not None:
        stmt = stmt.where(LoanDevice.id == device_id)
    elif device_no:
        stmt = stmt.where(LoanDevice.device_no == device_no)
    else:
        raise BadRequestError("DEVICE_REQUIRED", "请指定 device_id 或 device_no")
    device = db.execute(stmt.with_for_update()).scalar_one_or_none()
    if device is None:
        raise NotFoundError("LOAN_DEVICE_NOT_FOUND", "虚构临机库存中没有该终端")
    return device


def _customer_by_msisdn(db: Session, msisdn: str) -> tuple[Customer, PhoneNumber]:
    number = db.execute(
        select(PhoneNumber).where(PhoneNumber.msisdn == msisdn)
    ).scalar_one_or_none()
    if number is None:
        raise NotFoundError("NUMBER_NOT_FOUND", f"号码 {msisdn} 不存在（虚构资料）")
    customer = db.get(Customer, number.customer_id)
    return customer, number


def _backup_of(db: Session, customer_id: int) -> BackupProfile:
    backup = db.execute(
        select(BackupProfile).where(BackupProfile.customer_id == customer_id)
        .order_by(BackupProfile.id)
    ).scalar_one_or_none()
    if backup is None:
        raise NotFoundError("BACKUP_NOT_FOUND", "该客户没有虚构备份资料，无法承接")
    return backup


def _open_jobs(db: Session, loan_id: int, kind: str | None = None) -> list[RestoreJob]:
    stmt = select(RestoreJob).where(
        RestoreJob.loan_id == loan_id,
        RestoreJob.status.in_([JobStatus.QUEUED, JobStatus.RUNNING, JobStatus.UNKNOWN]),
    )
    if kind:
        stmt = stmt.where(RestoreJob.kind == kind)
    return db.execute(stmt.order_by(RestoreJob.id)).scalars().all()


# ---------------------------------------------------------------- 建借用单

def create_loan(db: Session, user: User, body) -> LoanOrder:
    now = now_sim(db)
    customer, number = _customer_by_msisdn(db, body.msisdn)
    device = _get_device(db, device_id=body.device_id, device_no=body.device_no)

    # 隔离/报废设备首先不具备借出资格（优先于占用冲突，给出准确业务原因）
    if device.status in (LoanDeviceStatus.QUARANTINE, LoanDeviceStatus.RETIRED):
        raise ConflictError("DEVICE_NOT_LENDABLE",
                            f"临机 {device.device_no} 状态 {device.status}，不具备借出资格；"
                            "隔离设备须先完成清除与映像复核回库。")
    # 两人借同一终端：行锁 + 状态检查，部分唯一索引 ux_ss_loan_devices_one_open_loan 兜底
    if device.current_loan_id is not None or device.status in (
        LoanDeviceStatus.ON_LOAN, LoanDeviceStatus.AWAITING_CLEAR,
        LoanDeviceStatus.CLEARING, LoanDeviceStatus.RESERVED,
    ):
        raise ConflictError(
            "DEVICE_ALREADY_ON_LOAN",
            f"临机 {device.device_no} 当前状态 {device.status}，已被未终结借用单占用，"
            f"不能同时借给第二个人；请换一台或等其回收复核通过。",
            {"device_no": device.device_no, "current_loan_id": device.current_loan_id},
        )

    days = body.loan_days or settings.default_loan_days
    due = now + timedelta(days=days)

    # 预约校验：已确认预约不得被新借用/续期覆盖
    reservation = None
    if body.reservation_no:
        reservation = db.execute(
            select(DeviceReservation).where(
                DeviceReservation.reservation_no == body.reservation_no)
        ).scalar_one_or_none()
        if reservation is None:
            raise NotFoundError("RESERVATION_NOT_FOUND", "预约号不存在")
        if reservation.status != ReservationStatus.CONFIRMED:
            raise ConflictError("RESERVATION_NOT_OPEN",
                                f"预约 {reservation.reservation_no} 状态 {reservation.status}，不可使用")
        if reservation.device_id != device.id or reservation.customer_id != customer.id:
            raise UnprocessableError("RESERVATION_MISMATCH", "预约与终端/客户不匹配")
    else:
        overlap = db.execute(
            select(DeviceReservation).where(
                DeviceReservation.device_id == device.id,
                DeviceReservation.status == ReservationStatus.CONFIRMED,
                DeviceReservation.start_sim <= due,
                DeviceReservation.end_sim >= now,
            )
        ).scalar_one_or_none()
        if overlap is not None and overlap.customer_id != customer.id:
            raise ConflictError(
                "RESERVATION_CONFLICT",
                f"临机 {device.device_no} 在拟借用期间已有客户 "
                f"#{overlap.customer_id} 的已确认预约 {overlap.reservation_no}，不能改借给他人。",
                {"reservation_no": overlap.reservation_no},
            )

    loan = LoanOrder(
        loan_no=gen_no(db, "LN"), customer_id=customer.id, number_id=number.id,
        device_id=device.id, original_terminal_model=body.original_terminal_model or "",
        status=LoanStatus.DRAFT, due_sim=due, fault_flags=body.fault_flags or {},
        remark=body.remark, created_at_sim=now,
    )
    db.add(loan)
    db.flush()

    device.status = LoanDeviceStatus.RESERVED
    device.current_loan_id = loan.id
    if reservation is not None:
        reservation.status = ReservationStatus.FULFILLED
        reservation.fulfilled_loan_id = loan.id

    # 随单配件登记（实际交出在 handout 时留痕）
    for no in body.accessory_nos or []:
        acc = db.execute(
            select(Accessory).where(Accessory.accessory_no == no).with_for_update()
        ).scalar_one_or_none()
        if acc is None:
            raise NotFoundError("ACCESSORY_NOT_FOUND", f"配件 {no} 不存在")
        if acc.status != AccessoryStatus.IN_STOCK:
            raise ConflictError("ACCESSORY_NOT_AVAILABLE",
                                f"配件 {no} 当前状态 {acc.status}，无法随借")
        db.add(LoanAccessoryLine(loan_id=loan.id, accessory_id=acc.id, note="建单预占"))
        acc.status = AccessoryStatus.HANDED_OUT
        acc.current_loan_id = loan.id

    open_loan_task(
        db, assignee="clerk", type_="prepare_restore", loan_id=loan.id,
        title="确认承接方案并迁入客户资料",
        detail="完整恢复需客户明确同意（10GB，约 10 模拟分钟）；最小承接仅通讯录+必要应用工作区"
               "（1GB，约 1 模拟分钟）。设备借用与号码凭据分别记录。",
        action_hint="restore",
    )
    db.flush()
    return loan


# ---------------------------------------------------------------- 配件交接

def handout_accessories(db: Session, loan: LoanOrder, accessory_nos: list[str]) -> list[LoanAccessoryLine]:
    if loan.status not in (LoanStatus.DRAFT, LoanStatus.READY):
        raise ConflictError("ACCESSORY_HANDOUT_NOT_ALLOWED",
                            f"借用单状态 {loan.status} 不允许配件出库")
    now = now_sim(db)
    lines = []
    for no in accessory_nos:
        acc = db.execute(
            select(Accessory).where(Accessory.accessory_no == no).with_for_update()
        ).scalar_one_or_none()
        if acc is None:
            raise NotFoundError("ACCESSORY_NOT_FOUND", f"配件 {no} 不存在")
        line = db.execute(
            select(LoanAccessoryLine).where(
                LoanAccessoryLine.loan_id == loan.id,
                LoanAccessoryLine.accessory_id == acc.id)
        ).scalar_one_or_none()
        if line is None:
            if acc.status != AccessoryStatus.IN_STOCK:
                raise ConflictError("ACCESSORY_NOT_AVAILABLE",
                                    f"配件 {no} 当前状态 {acc.status}，无法随借")
            line = LoanAccessoryLine(loan_id=loan.id, accessory_id=acc.id)
            db.add(line)
        line.handed_out_sim = now
        acc.status = AccessoryStatus.HANDED_OUT
        acc.current_loan_id = loan.id
        lines.append(line)
    db.flush()
    return lines


# ---------------------------------------------------------------- SIM 移动

def _get_or_create_sim_move(db: Session, loan: LoanOrder, card: SimCard) -> SimMove:
    move = db.execute(
        select(SimMove).where(SimMove.loan_id == loan.id, SimMove.card_id == card.id)
        .order_by(SimMove.id.desc())
    ).scalar_one_or_none()
    if move is None:
        number = db.get(PhoneNumber, loan.number_id) if loan.number_id else None
        move = SimMove(
            move_no=gen_no(db, "SIM"), loan_id=loan.id, card_id=card.id,
            number_id=number.id if number else card.id, status=SimMoveStatus.PENDING,
        )
        db.add(move)
        db.flush()
    return move


def _card_by_no(db: Session, card_no: str) -> SimCard:
    card = db.execute(select(SimCard).where(SimCard.card_no == card_no)).scalar_one_or_none()
    if card is None:
        raise NotFoundError("CARD_NOT_FOUND", f"实体 SIM {card_no} 不在虚构卡库")
    return card


def confirm_sim_removed(db: Session, loan: LoanOrder, card_no: str, user: User) -> SimMove:
    """移卡第一步：确认可移除实体 SIM 已从客户原机取出。"""
    if loan.status not in (LoanStatus.DRAFT, LoanStatus.READY, LoanStatus.ACTIVE):
        raise ConflictError("SIM_MOVE_NOT_ALLOWED", f"借用单状态 {loan.status} 不能办理移卡")
    card = _card_by_no(db, card_no)
    move = _get_or_create_sim_move(db, loan, card)
    if move.status != SimMoveStatus.PENDING:
        raise ConflictError("SIM_ALREADY_REMOVED",
                            f"该卡移动状态已是 {move.status}，不能重复确认取卡")
    move.status = SimMoveStatus.REMOVED_FROM_ORIGINAL
    move.removed_original_sim = now_sim(db)
    move.confirmed_by = user.display_name
    move.note = "已目视确认实体 SIM 从客户原机卡槽取出（虚构）"
    db.flush()
    return move


def insert_sim_to_loan(db: Session, loan: LoanOrder, card_no: str, user: User) -> SimMove:
    """移卡第二步：装入临机。必须先确认原机已取出该卡。"""
    card = _card_by_no(db, card_no)
    move = db.execute(
        select(SimMove).where(SimMove.loan_id == loan.id, SimMove.card_id == card.id)
        .order_by(SimMove.id.desc())
    ).scalar_one_or_none()
    if move is None or move.status != SimMoveStatus.REMOVED_FROM_ORIGINAL:
        raise UnprocessableError(
            "REMOVE_FROM_ORIGINAL_FIRST",
            "移卡纪律：必须先确认该实体 SIM 已从原机取出，才能装入临机；"
            "不能跳过原机取卡确认直接装卡。",
        )
    device = db.get(LoanDevice, loan.device_id)
    device_sim.mount_sim(device.device_no,
                         {"iccid": card.iccid, "card_no": card.card_no},
                         now_sim(db).isoformat(sep=" "))
    move.status = SimMoveStatus.IN_LOAN_DEVICE
    move.inserted_loan_sim = now_sim(db)
    move.confirmed_by = user.display_name

    # 若资料已先迁入，则把号码凭据引用补挂到本次客户目录（借用不授予号码所有权）
    existing = db.execute(
        select(RestoreJob).where(
            RestoreJob.loan_id == loan.id, RestoreJob.kind == "restore",
            RestoreJob.status == JobStatus.SUCCEEDED)
    ).scalar_one_or_none()
    if existing is not None:
        number = db.get(PhoneNumber, loan.number_id) if loan.number_id else None
        device_sim.attach_credential_ref(
            device, loan,
            {"iccid": card.iccid, "card_no": card.card_no},
            credential_code=None,
            msisdn=number.msisdn if number else None,
            now_sim=now_sim(db).isoformat(sep=" "),
        )
    db.flush()
    return move


def return_sim_to_original(db: Session, loan: LoanOrder, card_no: str, user: User) -> SimMove:
    """移卡第三步：原机修好后把 SIM 装回原机，并从临机拔出。"""
    card = _card_by_no(db, card_no)
    move = db.execute(
        select(SimMove).where(SimMove.loan_id == loan.id, SimMove.card_id == card.id)
        .order_by(SimMove.id.desc())
    ).scalar_one_or_none()
    if move is None or move.status != SimMoveStatus.IN_LOAN_DEVICE:
        raise UnprocessableError(
            "SIM_NOT_IN_LOAN_DEVICE",
            f"该卡当前移动状态 {move.status if move else '无记录'}，不能办理装回原机；"
            "只有已装入临机的卡才能装回原机。",
        )
    device = db.get(LoanDevice, loan.device_id)
    device_sim.unmount_sim(device.device_no, now_sim(db).isoformat(sep=" "))
    device_sim.detach_credential_ref(device, loan, now_sim(db).isoformat(sep=" "))
    move.status = SimMoveStatus.RETURNED_TO_ORIGINAL
    move.returned_original_sim = now_sim(db)
    move.confirmed_by = user.display_name
    move.note = "客户确认 SIM 已装回修好的原机（虚构）"
    db.flush()
    return move


# ---------------------------------------------------------------- 资料承接

def start_restore(db: Session, loan: LoanOrder, body) -> RestoreJob:
    if loan.status not in (LoanStatus.DRAFT, LoanStatus.READY):
        raise ConflictError("RESTORE_NOT_ALLOWED",
                            f"借用单状态 {loan.status} 不允许发起资料承接")
    if _open_jobs(db, loan.id, kind="restore"):
        raise ConflictError("RESTORE_IN_PROGRESS", "已有在途资料承接作业，请等待其完成")

    scope = body.scope
    if scope not in (RestoreScope.FULL, RestoreScope.MINIMAL):
        raise BadRequestError("BAD_RESTORE_SCOPE", f"未知承接方式：{scope}")
    if scope == RestoreScope.FULL and not body.consent:
        raise UnprocessableError(
            "FULL_RESTORE_NEEDS_CONSENT",
            "完整备份恢复会把无关照片等全部资料带到临机且等待约 10 分钟，"
            "必须客户明确同意；客户拒绝完整恢复时请选择最小承接。",
        )

    backup = _backup_of(db, loan.customer_id)
    logical_gb = backup.full_logical_gb if scope == RestoreScope.FULL else backup.minimal_logical_gb
    device = db.get(LoanDevice, loan.device_id)
    if logical_gb > device.free_space_gb:
        raise UnprocessableError(
            "DEVICE_SPACE_INSUFFICIENT",
            f"临机可用空间 {device.free_space_gb}GB 不足以承接 {logical_gb}GB 逻辑备份",
        )

    now = now_sim(db)
    duration = max(1, round(logical_gb / settings.restore_gb_per_min))
    job = RestoreJob(
        job_no=gen_no(db, "RST"), loan_id=loan.id, kind="restore", scope=scope,
        status=JobStatus.QUEUED, logical_gb=logical_gb,
        throughput_gb_per_min=settings.restore_gb_per_min, duration_min=duration,
        queued_at_sim=now, due_at_sim=now + timedelta(minutes=duration),
        unknown_at_sim=now + timedelta(minutes=duration + settings.job_unknown_grace_min),
    )
    db.add(job)
    loan.restore_scope = scope
    loan.restore_consent = bool(body.consent)
    loan.restore_summary = {
        "state": "restoring", "scope": scope, "logical_gb": logical_gb,
        "estimated_wait_min": duration,
        "throughput_gb_per_min": settings.restore_gb_per_min,
        "queued_at_sim": now.isoformat(sep=" "),
    }
    complete_loan_tasks(db, loan_id=loan.id, types=["prepare_restore"])
    open_loan_task(
        db, assignee="clerk", type_="wait_restore", loan_id=loan.id,
        title=f"资料承接中：{'完整恢复' if scope == 'full' else '最小承接'}，"
              f"逻辑 {logical_gb}GB ÷ {settings.restore_gb_per_min}GB/分 = 约 {duration} 模拟分钟",
        detail="用模拟钟推进到期；小样本文件在到期时真实写入设备映像，不生成等大占位文件。",
        action_hint="tick",
    )
    db.flush()
    return job


def _complete_restore(db: Session, job: RestoreJob, ts) -> None:
    loan = db.get(LoanOrder, job.loan_id)
    backup = _backup_of(db, loan.customer_id)
    device = db.get(LoanDevice, loan.device_id)
    number = db.get(PhoneNumber, loan.number_id) if loan.number_id else None
    card = None
    image = device_sim.read_image(device.device_no)
    if image.get("mounted_sim"):
        card = db.execute(
            select(SimCard).where(SimCard.card_no == image["mounted_sim"]["card_no"])
        ).scalar_one_or_none()

    summary = device_sim.apply_restore(
        device, loan, backup, scope=job.scope, now_sim=ts.isoformat(sep=" "),
        card={"iccid": card.iccid, "card_no": card.card_no} if card else None,
        credential_code=None, msisdn=number.msisdn if number else None,
    )
    job.status = JobStatus.SUCCEEDED
    job.completed_at_sim = ts
    job.adapter_executed_at_sim = ts
    job.adapter_outcome = {"outcome": "succeeded", "code": "0", **summary}
    job.response_code = "0"
    job.response_message = "资料承接完成（虚构设备模拟端）"

    loan.restored_gb = job.logical_gb
    loan.restore_summary = {
        "state": "restored", **summary,
        "completed_at_sim": ts.isoformat(sep=" "),
        "consent_full_restore": loan.restore_consent,
        "scope_recorded": job.scope,
    }
    if loan.status == LoanStatus.DRAFT:
        loan.status = LoanStatus.READY
    complete_loan_tasks(db, loan_id=loan.id, types=["wait_restore"])
    open_loan_task(
        db, assignee="clerk", type_="handover_device", loan_id=loan.id,
        title="资料已迁入临机，向客户交付能通信的设备",
        detail=f"实际恢复范围：{job.scope}，逻辑 {job.logical_gb}GB；"
               "交付前核对设备映像中的客户目录与配置清单。",
        action_hint="handover",
    )


# ---------------------------------------------------------------- 设备交付

def handover(db: Session, loan: LoanOrder, user: User) -> LoanOrder:
    if loan.status != LoanStatus.READY:
        raise ConflictError(
            "HANDOVER_NOT_ALLOWED",
            f"借用单状态 {loan.status}，资料承接未完成不能交付；请先完成恢复作业。",
        )
    now = now_sim(db)
    loan.handed_over_sim = now
    loan.start_sim = now
    loan.status = LoanStatus.ACTIVE
    device = db.get(LoanDevice, loan.device_id)
    device.status = LoanDeviceStatus.ON_LOAN

    # 维修员同步开始跟踪客户原机（原机维修独立于借用生命周期）
    repair = RepairOrder(
        repair_no=gen_no(db, "RP"), loan_id=loan.id, customer_id=loan.customer_id,
        original_terminal_model=loan.original_terminal_model or "客户原机(虚构)",
        fault_desc="客户送修，借用临机期间跟踪原机维修",
        status=RepairStatus.LOGGED, technician="维修员 孙维修(虚构)", logged_sim=now,
    )
    db.add(repair)
    open_loan_task(db, assignee="technician", type_="repair_original",
                   loan_id=loan.id, title="维修员跟踪并维修客户原机",
                   detail="原机修好不自动结束借用；维修结果只更新维修单与待办。",
                   action_hint="repair")
    open_loan_task(db, assignee="customer", type_="return_device",
                   loan_id=loan.id, title="按期归还临机（含全部配件）",
                   detail=f"借用截止 {loan.due_sim:%Y-%m-%d %H:%M}（模拟时刻）；"
                          "交还时需确认资料与 SIM 已返回、配件实际归还。")
    complete_loan_tasks(db, loan_id=loan.id, types=["handover_device"])
    db.flush()
    return loan


# ---------------------------------------------------------------- 维修

def _get_repair(db: Session, repair_id: int) -> RepairOrder:
    repair = db.get(RepairOrder, repair_id)
    if repair is None:
        raise NotFoundError("REPAIR_NOT_FOUND", "维修单不存在")
    return repair


def repair_start(db: Session, repair_id: int, user: User) -> RepairOrder:
    repair = _get_repair(db, repair_id)
    if repair.status != RepairStatus.LOGGED:
        raise ConflictError("REPAIR_NOT_STARTABLE", f"维修单状态 {repair.status}")
    repair.status = RepairStatus.IN_REPAIR
    complete_loan_tasks(db, loan_id=repair.loan_id, types=["repair_original"])
    db.flush()
    return repair


def repair_repaired(db: Session, repair_id: int, note: str, user: User) -> RepairOrder:
    repair = _get_repair(db, repair_id)
    if repair.status not in (RepairStatus.LOGGED, RepairStatus.IN_REPAIR):
        raise ConflictError("REPAIR_NOT_OPEN", f"维修单状态 {repair.status}，不能登记修好")
    now = now_sim(db)
    repair.status = RepairStatus.REPAIRED
    repair.repaired_sim = now
    repair.result_note = note
    open_loan_task(
        db, assignee="customer", type_="collect_original", loan_id=repair.loan_id,
        title="原机已修好：请预约到店取回并确认资料与 SIM",
        detail="原机修好并不自动结束借用；客户到店确认原机、资料与 SIM 已拿回，"
               "再归还临机并由回收员检查。",
        action_hint="return",
    )
    db.flush()
    return repair


def repair_fail(db: Session, repair_id: int, note: str, user: User) -> RepairOrder:
    repair = _get_repair(db, repair_id)
    if repair.status not in (RepairStatus.LOGGED, RepairStatus.IN_REPAIR):
        raise ConflictError("REPAIR_NOT_OPEN", f"维修单状态 {repair.status}，不能登记失败")
    now = now_sim(db)
    repair.status = RepairStatus.REPAIR_FAILED
    repair.failed_sim = now
    repair.result_note = note
    open_loan_task(
        db, assignee="clerk", type_="convert_long_term", loan_id=repair.loan_id,
        title="原机维修失败：与客户确认转长期借用",
        detail="修机失败不能默默延长；需明确登记长期借用、重算期限并告知客户。",
        action_hint="long_term",
    )
    db.flush()
    return repair


def convert_long_term(db: Session, loan: LoanOrder, body, user: User) -> LoanOrder:
    repair = db.execute(
        select(RepairOrder).where(RepairOrder.loan_id == loan.id)
        .order_by(RepairOrder.id.desc())
    ).scalar_one_or_none()
    if repair is None or repair.status != RepairStatus.REPAIR_FAILED:
        raise UnprocessableError(
            "REPAIR_FAILURE_REQUIRED",
            "只有原机维修失败后才能转长期借用；普通逾期请走续期或逾期待办。",
        )
    if loan.status not in (LoanStatus.ACTIVE, LoanStatus.OVERDUE):
        raise ConflictError("LONG_TERM_NOT_ALLOWED", f"借用单状态 {loan.status} 不能转长期")
    days = getattr(body, "days", None) or 30
    loan.status = LoanStatus.LONG_TERM
    loan.due_sim = now_sim(db) + timedelta(days=days)
    loan.remark = (loan.remark or "") + f"\n[长期借用] 原机维修失败，转 {days} 模拟天长期借用。"
    complete_loan_tasks(db, loan_id=loan.id, types=["convert_long_term"])
    open_loan_task(db, assignee="clerk", type_="long_term_followup", loan_id=loan.id,
                   title="长期借用客户定期回访",
                   detail="长期借用期间设备仍占用，回收复核通过前不得借给他人。")
    db.flush()
    return loan


# ---------------------------------------------------------------- 续期/逾期/损坏

def renew(db: Session, loan: LoanOrder, days: int, user: User) -> LoanOrder:
    if loan.status not in (LoanStatus.ACTIVE, LoanStatus.OVERDUE):
        raise ConflictError("RENEW_NOT_ALLOWED",
                            f"借用单状态 {loan.status}，仅借用中/逾期可续期")
    if days <= 0:
        raise BadRequestError("BAD_RENEW_DAYS", "续期天数必须为正")
    now = now_sim(db)
    new_due = (loan.due_sim or now) + timedelta(days=days)

    # 续期不得夺走下一客户已确认预约
    conflict = db.execute(
        select(DeviceReservation).where(
            DeviceReservation.device_id == loan.device_id,
            DeviceReservation.status == ReservationStatus.CONFIRMED,
            DeviceReservation.start_sim <= new_due,
            DeviceReservation.end_sim >= now,
        )
    ).scalar_one_or_none()
    if conflict is not None and conflict.customer_id != loan.customer_id:
        raise ConflictError(
            "RENEWAL_BLOCKS_RESERVATION",
            f"续期到 {new_due:%Y-%m-%d %H:%M} 会覆盖下一客户已确认预约 "
            f"{conflict.reservation_no}（{conflict.start_sim:%Y-%m-%d} 起），不能续期；"
            "请先归还临机或为预约客户另备终端。",
            {"reservation_no": conflict.reservation_no},
        )
    loan.due_sim = new_due
    loan.renewed_count += 1
    if loan.status == LoanStatus.OVERDUE:
        loan.status = LoanStatus.ACTIVE
    db.flush()
    return loan


def report_damage(db: Session, loan: LoanOrder, note: str, user: User) -> LoanOrder:
    if loan.status not in (LoanStatus.ACTIVE, LoanStatus.OVERDUE, LoanStatus.LONG_TERM):
        raise ConflictError("DAMAGE_NOT_ALLOWED", f"借用单状态 {loan.status} 不能报损")
    open_loan_task(
        db, assignee="clerk", type_="device_damaged", loan_id=loan.id,
        title="临机损坏：安排换发临机并登记责任",
        detail=f"客户/巡查报损：{note}。归还后该设备转隔离，未清除复核前不得再借。",
        action_hint="replace_device",
    )
    loan.remark = (loan.remark or "") + f"\n[临机损坏] {note}"
    db.flush()
    return loan


# ---------------------------------------------------------------- 客户交还

def customer_return(db: Session, loan: LoanOrder, body, user: User) -> LoanOrder:
    if loan.status not in (LoanStatus.ACTIVE, LoanStatus.OVERDUE, LoanStatus.LONG_TERM):
        raise ConflictError("RETURN_NOT_ALLOWED", f"借用单状态 {loan.status} 不能交还")
    now = now_sim(db)

    # 1) SIM 必须已从临机拔出并装回原机（或明确登记未迁卡）
    moves = db.execute(select(SimMove).where(SimMove.loan_id == loan.id)).scalars().all()
    sim_in_loan = [m for m in moves if m.status == SimMoveStatus.IN_LOAN_DEVICE]
    if sim_in_loan and not body.sim_returned:
        raise UnprocessableError(
            "SIM_NOT_RETURNED",
            "临机插槽中仍有客户实体 SIM，必须先装回原机并确认，才能交还设备。",
        )
    if not body.data_confirmed:
        raise UnprocessableError(
            "DATA_RETURN_NOT_CONFIRMED",
            "客户尚未确认原机资料与 SIM 已返回；不能进入回收检查。",
        )

    # 2) 配件实际归还逐件登记
    lines = db.execute(
        select(LoanAccessoryLine).where(LoanAccessoryLine.loan_id == loan.id)
    ).scalars().all()
    acc_map = {r.accessory_no: r for r in body.accessory_returns or []}
    missing = []
    for line in lines:
        acc = db.get(Accessory, line.accessory_id)
        ret = acc_map.get(acc.accessory_no)
        state = ret.state if ret else "returned"
        if state not in ("returned", "lost", "damaged"):
            raise BadRequestError("BAD_ACCESSORY_STATE", f"配件状态 {state} 非法")
        line.returned_sim = now
        line.return_state = state
        line.note = getattr(ret, "note", None)
        if state == "returned":
            acc.status = AccessoryStatus.RETURNED
            acc.current_loan_id = None
        elif state == "lost":
            acc.status = AccessoryStatus.LOST
            missing.append(acc.accessory_no)
        else:
            acc.status = AccessoryStatus.DAMAGED
            missing.append(acc.accessory_no)

    # 3) 设备映像现状留证（此时通常仍有客户目录，等待回收员清除）
    device = db.get(LoanDevice, loan.device_id)
    image_before = device_sim.has_customer_residue(device.device_no, loan.loan_no)

    loan.customer_return_confirmed = True
    loan.customer_return_confirmed_sim = now
    loan.returned_sim = now
    loan.return_checks = {
        "sim_returned": body.sim_returned,
        "data_confirmed": body.data_confirmed,
        "accessory_returns": [
            {"accessory_no": db.get(Accessory, l.accessory_id).accessory_no,
             "state": l.return_state} for l in lines],
        "image_before_clear": {
            "profile_dir_present": image_before["profile_dir_present"],
            "credential_file_present": image_before["credential_file_present"],
            "mounted_sim": image_before["mounted_sim"],
        },
        "confirmed_by": user.display_name,
    }
    loan.status = LoanStatus.RETURN_PENDING_CHECK
    device.status = LoanDeviceStatus.AWAITING_CLEAR

    complete_loan_tasks(db, loan_id=loan.id,
                        types=["return_device", "collect_original", "long_term_followup"])
    open_loan_task(
        db, assignee="recycler", type_="clear_device", loan_id=loan.id,
        title="回收检查：清除临机客户资料并重新读映像复核",
        detail="关机、恢复出厂请求已发出或清除回执未知都不算已清理；"
               "复核通过前该设备不得再次借出。",
        action_hint="wipe",
    )
    if missing:
        open_loan_task(
            db, assignee="clerk", type_="accessory_settlement", loan_id=loan.id,
            title="配件丢失/损坏待赔偿处理",
            detail=f"配件 {', '.join(missing)} 未正常归还，需向客户说明并登记赔偿。",
        )
    db.flush()
    return loan


# ---------------------------------------------------------------- 回收清除

def _wipe_fault(loan: LoanOrder) -> str:
    return (loan.fault_flags or {}).get("wipe_fault", "normal")


def request_wipe(db: Session, loan: LoanOrder, user: User) -> RestoreJob:
    if loan.status not in (LoanStatus.RETURN_PENDING_CHECK, LoanStatus.CLEARING,
                           LoanStatus.FAILED_CLEAR):
        raise ConflictError("WIPE_NOT_ALLOWED",
                            f"借用单状态 {loan.status}，需客户交还后才能申请清除")
    if _open_jobs(db, loan.id, kind="wipe"):
        raise ConflictError("WIPE_IN_PROGRESS", "已有在途清除作业（含回执未知），请先查询/处理")
    now = now_sim(db)
    device = db.get(LoanDevice, loan.device_id)
    fault = _wipe_fault(loan)
    if fault == "powered_off":
        device_sim.set_power(device.device_no, False, now.isoformat(sep=" "))

    duration = 1
    job = RestoreJob(
        job_no=gen_no(db, "WIP"), loan_id=loan.id, kind="wipe",
        status=JobStatus.QUEUED, logical_gb=0,
        throughput_gb_per_min=settings.restore_gb_per_min, duration_min=duration,
        fault_mode=fault, queued_at_sim=now,
        due_at_sim=now + timedelta(minutes=duration),
        unknown_at_sim=now + timedelta(minutes=duration + settings.job_unknown_grace_min),
    )
    db.add(job)
    loan.status = LoanStatus.CLEARING
    loan.clearance_state = ClearanceState.REQUESTED
    device.status = LoanDeviceStatus.CLEARING
    db.add(ClearanceReceipt(
        receipt_no=gen_no(db, "CLR"), loan_id=loan.id, device_id=device.id,
        kind="wipe", state=ClearanceState.REQUESTED,
        message="恢复出厂请求已发出（请求已发出不等于已清理）",
        received_at_sim=now, handled_by=user.display_name,
    ))
    db.flush()
    return job


def query_wipe(db: Session, loan: LoanOrder, user: User) -> ClearanceReceipt:
    """网络中断导致回执未知：以设备映像的真实情况为准，不猜成功。"""
    device = db.get(LoanDevice, loan.device_id)
    residue = device_sim.has_customer_residue(device.device_no, loan.loan_no)
    now = now_sim(db)
    still_dirty = residue["profile_dir_present"] or residue["credential_file_present"]
    state = ClearanceState.UNKNOWN if still_dirty else ClearanceState.SUCCEEDED

    # 把在途/未知的清除作业结案，使回收员可以重新发起清除（未知不等于已清理）
    for job in _open_jobs(db, loan.id, kind="wipe"):
        if still_dirty:
            job.status = JobStatus.REJECTED
            job.response_code = "RESULT_UNKNOWN"
            job.response_message = "查询原作业：回执未知且映像仍有客户残留，需重新清除"
            job.completed_at_sim = now
        else:
            job.status = JobStatus.SUCCEEDED
            job.completed_at_sim = now
            job.response_code = "0"
            job.response_message = "查询确认映像已无客户残留"

    receipt = ClearanceReceipt(
        receipt_no=gen_no(db, "CLR"), loan_id=loan.id, device_id=device.id,
        kind="image_verify", state=state,
        code="NETWORK_INTERRUPTED" if state == ClearanceState.UNKNOWN else "0",
        message=("还机时网络中断，清除回执未知；重新读映像发现客户资料仍在，"
                 "不得按已清理处理，请恢复网络后重试清除"
                 if state == ClearanceState.UNKNOWN
                 else "查询时映像已无客户残留"),
        image_snapshot={k: v for k, v in residue.items() if k != "image"},
        received_at_sim=now, handled_by=user.display_name,
    )
    db.add(receipt)
    if state == ClearanceState.UNKNOWN:
        loan.clearance_state = ClearanceState.UNKNOWN
        open_loan_task(db, assignee="recycler", type_="retry_wipe", loan_id=loan.id,
                       title="清除回执未知：网络恢复后重试清除",
                       detail="不能把请求已发出当作已清理；映像复核显示客户目录仍在。",
                       action_hint="wipe")
    else:
        loan.clearance_state = ClearanceState.SUCCEEDED
    db.flush()
    return receipt


def set_device_power(db: Session, loan: LoanOrder, powered_on: bool, user: User) -> dict:
    device = db.get(LoanDevice, loan.device_id)
    device_sim.set_power(device.device_no, powered_on,
                         now_sim(db).isoformat(sep=" "))
    if powered_on and (loan.fault_flags or {}).get("wipe_fault") == "powered_off":
        # 开机后解除该故障注入，允许重试
        loan.fault_flags = {**(loan.fault_flags or {}), "wipe_fault": "normal"}
    db.flush()
    return {"device_no": device.device_no, "powered_on": powered_on}


def mark_network_recovered(db: Session, loan: LoanOrder, user: User) -> dict:
    """回收台确认网络已恢复：清除 network_down 故障注入，允许重新发起清除。"""
    if (loan.fault_flags or {}).get("wipe_fault") != "network_down":
        raise ConflictError("NO_NETWORK_FAULT", "该借用单没有网络中断故障注入，无需恢复登记")
    loan.fault_flags = {**(loan.fault_flags or {}), "wipe_fault": "normal"}
    complete_loan_tasks(db, loan_id=loan.id, types=["retry_wipe"])
    open_loan_task(db, assignee="recycler", type_="clear_device", loan_id=loan.id,
                   title="网络已恢复：重新发起清除并做映像复核",
                   detail="此前回执未知不等于已清理；重新清除成功后仍须重新读映像。",
                   action_hint="wipe")
    db.flush()
    return {"loan_no": loan.loan_no, "network_recovered": True,
            "fault_flags": loan.fault_flags}


def resolve_quarantine(db: Session, loan: LoanOrder, note: str, user: User) -> LoanOrder:
    """清除失败隔离机的人工处理登记，处理后回到待清除再重试。"""
    if loan.status != LoanStatus.FAILED_CLEAR:
        raise ConflictError("NOT_IN_QUARANTINE", f"借用单状态 {loan.status}，无需隔离解除")
    device = db.get(LoanDevice, loan.device_id)
    device.status = LoanDeviceStatus.AWAITING_CLEAR
    loan.status = LoanStatus.RETURN_PENDING_CHECK
    loan.clearance_state = None
    loan.fault_flags = {**(loan.fault_flags or {}), "wipe_fault": "normal"}
    loan.remark = (loan.remark or "") + f"\n[隔离解除] {note}"
    complete_loan_tasks(db, loan_id=loan.id, types=["quarantine_handling"])
    db.flush()
    return loan


def verify_image(db: Session, loan: LoanOrder, user: User) -> ClearanceReceipt:
    """回收员重新读映像复核；通过后设备才具备再次借出资格。"""
    if loan.clearance_state != ClearanceState.SUCCEEDED:
        raise UnprocessableError(
            "WIPE_SUCCESS_REQUIRED",
            f"当前清除状态 {loan.clearance_state}：关机、请求已发出或回执未知都不算清理成功，"
            "不能做映像复核。",
        )
    device = db.get(LoanDevice, loan.device_id)
    now = now_sim(db)
    residue = device_sim.has_customer_residue(device.device_no, loan.loan_no)
    clean = (not residue["profile_dir_present"]
             and not residue["credential_file_present"]
             and not residue["credential_refs_left"]
             and residue["mounted_sim"] is None)

    receipt = ClearanceReceipt(
        receipt_no=gen_no(db, "CLR"), loan_id=loan.id, device_id=device.id,
        kind="image_verify",
        state=ClearanceState.VERIFIED if clean else ClearanceState.FAILED,
        code="0" if clean else "IMAGE_RESIDUE_FOUND",
        message=("重新读映像确认：无本次客户目录、无凭据残留、插槽无 SIM，可再次借出"
                 if clean else "映像复核发现残留，设备维持隔离，不得再借"),
        image_snapshot={k: v for k, v in residue.items() if k != "image"},
        received_at_sim=now, handled_by=user.display_name,
    )
    db.add(receipt)
    if not clean:
        device.status = LoanDeviceStatus.QUARANTINE
        loan.status = LoanStatus.FAILED_CLEAR
        loan.clearance_state = ClearanceState.FAILED
        open_loan_task(db, assignee="recycler", type_="quarantine_handling",
                       loan_id=loan.id, title="映像复核发现残留：隔离并重新清除",
                       detail=f"残留信息：{receipt.image_snapshot}", action_hint="wipe")
        db.flush()
        return receipt

    loan.clearance_state = ClearanceState.VERIFIED
    loan.cleared_sim = now
    loan.image_verify = receipt.image_snapshot
    loan.status = LoanStatus.CLEARED
    loan.closed_at_sim = now
    device.status = LoanDeviceStatus.IN_STOCK
    device.current_loan_id = None
    complete_loan_tasks(db, loan_id=loan.id,
                        types=["clear_device", "retry_wipe", "quarantine_handling",
                               "verify_image", "power_on_retry"])
    # 注意：accessory_settlement（配件丢失/损坏赔偿）是独立责任，设备清除不自动关闭
    db.flush()
    return receipt


# ---------------------------------------------------------------- 预约

def create_reservation(db: Session, body, user: User) -> DeviceReservation:
    customer, _ = _customer_by_msisdn(db, body.msisdn)
    device = _get_device(db, device_id=body.device_id, device_no=body.device_no)
    now = now_sim(db)
    start = now + timedelta(minutes=body.start_offset_min or 0)
    end = start + timedelta(days=body.duration_days or 3)

    overlap = db.execute(
        select(DeviceReservation).where(
            DeviceReservation.device_id == device.id,
            DeviceReservation.status == ReservationStatus.CONFIRMED,
            DeviceReservation.start_sim <= end,
            DeviceReservation.end_sim >= start,
        )
    ).scalar_one_or_none()
    if overlap is not None:
        raise ConflictError("RESERVATION_OVERLAP",
                            f"临机 {device.device_no} 已有时间段重叠的已确认预约 {overlap.reservation_no}")
    reservation = DeviceReservation(
        reservation_no=gen_no(db, "RS"), device_id=device.id, customer_id=customer.id,
        start_sim=start, end_sim=end, status=ReservationStatus.CONFIRMED,
        note=body.note, created_at_sim=now,
    )
    db.add(reservation)
    db.flush()
    return reservation


# ---------------------------------------------------------------- tick 驱动

def process_loan_tick(db: Session, t) -> list[dict]:
    """每分钟由 simulator.tick 调用：作业到期落地、回执未知、逾期扫描。"""
    events: list[dict] = []

    due_jobs = db.execute(
        select(RestoreJob).where(
            RestoreJob.status == JobStatus.QUEUED,
            RestoreJob.due_at_sim <= t,
        ).with_for_update(skip_locked=True)
    ).scalars().all()
    for job in due_jobs:
        loan = db.get(LoanOrder, job.loan_id)
        if job.kind == "restore":
            _complete_restore(db, job, t)
            events.append({"type": "restore_completed", "loan_no": loan.loan_no,
                           "job_no": job.job_no, "scope": job.scope})
            continue

        # wipe 作业
        device = db.get(LoanDevice, loan.device_id)
        if job.fault_mode == "network_down":
            # 请求传输中断：适配器侧没有确定结果，等 unknown 宽限判定（只记一次事件）
            if job.started_at_sim is None:
                job.started_at_sim = t
                events.append({"type": "wipe_receipt_lost", "loan_no": loan.loan_no,
                               "job_no": job.job_no})
            continue
        try:
            if job.fault_mode == "wipe_fail":
                device_sim.wipe_profile(device, loan, fault_mode="wipe_fail",
                                        now_sim=t.isoformat(sep=" "))
            else:
                residue = device_sim.wipe_profile(
                    device, loan, fault_mode=job.fault_mode,
                    now_sim=t.isoformat(sep=" "))
        except device_sim.DeviceSimError as exc:
            job.status = JobStatus.REJECTED
            job.response_code = exc.code
            job.response_message = exc.message
            job.completed_at_sim = t
            job.adapter_executed_at_sim = t
            db.add(ClearanceReceipt(
                receipt_no=gen_no(db, "CLR"), loan_id=loan.id, device_id=device.id,
                kind="wipe", state=ClearanceState.FAILED, code=exc.code,
                message=exc.message, received_at_sim=t,
                handled_by="设备模拟端",
            ))
            if exc.code == "WIPE_FAILED":
                device.status = LoanDeviceStatus.QUARANTINE
                loan.status = LoanStatus.FAILED_CLEAR
                loan.clearance_state = ClearanceState.FAILED
                open_loan_task(db, assignee="recycler", type_="quarantine_handling",
                               loan_id=loan.id,
                               title="清除失败：临机隔离，人工处理后重新清除",
                               detail=exc.message, action_hint="quarantine")
            else:
                # 关机等可恢复拒绝：停留 clearing，开机后重试
                loan.clearance_state = ClearanceState.FAILED
                open_loan_task(db, assignee="recycler", type_="power_on_retry",
                               loan_id=loan.id, title="临机关机导致清除未执行：开机后重试",
                               detail=exc.message, action_hint="power")
            events.append({"type": "wipe_rejected", "loan_no": loan.loan_no,
                           "code": exc.code})
            continue

        job.status = JobStatus.SUCCEEDED
        job.completed_at_sim = t
        job.adapter_executed_at_sim = t
        job.adapter_outcome = {"outcome": "succeeded", "code": "0", **residue}
        job.response_code = "0"
        job.response_message = "恢复出厂成功，客户目录已删除"
        loan.clearance_state = ClearanceState.SUCCEEDED
        db.add(ClearanceReceipt(
            receipt_no=gen_no(db, "CLR"), loan_id=loan.id, device_id=device.id,
            kind="wipe", state=ClearanceState.SUCCEEDED, code="0",
            message="清除回执成功；仍需回收员重新读映像复核后才算可再借",
            image_snapshot=residue, received_at_sim=t, handled_by="设备模拟端",
        ))
        complete_loan_tasks(db, loan_id=loan.id, types=["retry_wipe", "power_on_retry"])
        open_loan_task(db, assignee="recycler", type_="verify_image", loan_id=loan.id,
                       title="清除成功：重新读映像复核无残留",
                       detail="不能只把数据库已清理字段改成真；必须真实遍历设备目录核对。",
                       action_hint="verify")
        events.append({"type": "wipe_succeeded", "loan_no": loan.loan_no})

    # 超过未知宽限仍未完成 -> 结果未知（网络中断场景）
    stale = db.execute(
        select(RestoreJob).where(
            RestoreJob.status == JobStatus.QUEUED,
            RestoreJob.unknown_at_sim <= t,
        ).with_for_update(skip_locked=True)
    ).scalars().all()
    for job in stale:
        job.status = JobStatus.UNKNOWN
        job.response_code = "RESULT_UNKNOWN"
        job.response_message = "清除作业超时无回执，结果未知；不能按已清理处理"
        loan = db.get(LoanOrder, job.loan_id)
        if job.kind == "wipe":
            loan.clearance_state = ClearanceState.UNKNOWN
            db.add(ClearanceReceipt(
                receipt_no=gen_no(db, "CLR"), loan_id=loan.id,
                device_id=loan.device_id, kind="wipe", state=ClearanceState.UNKNOWN,
                code="RESULT_UNKNOWN",
                message="网络中断/回执丢失：清除结果未知，客户资料状态以重新读映像为准",
                received_at_sim=t, handled_by="系统判定",
            ))
            open_loan_task(db, assignee="recycler", type_="retry_wipe", loan_id=loan.id,
                           title="清除回执未知：查询映像并重试清除",
                           detail="关机、请求已发出或回执未知均不算已清理。",
                           action_hint="query")
            events.append({"type": "wipe_unknown", "loan_no": loan.loan_no})

    # 逾期扫描
    overdue = db.execute(
        select(LoanOrder).where(
            LoanOrder.status == LoanStatus.ACTIVE,
            LoanOrder.due_sim < t,
        )
    ).scalars().all()
    for loan in overdue:
        loan.status = LoanStatus.OVERDUE
        open_loan_task(db, assignee="clerk", type_="loan_overdue", loan_id=loan.id,
                       title="借用已逾期：联系客户还机或办理续期",
                       detail=f"应还时刻 {loan.due_sim:%Y-%m-%d %H:%M}（模拟）已过；"
                              "续期不得覆盖下一客户已确认预约。",
                       action_hint="renew")
        events.append({"type": "loan_overdue", "loan_no": loan.loan_no})

    db.flush()
    return events
