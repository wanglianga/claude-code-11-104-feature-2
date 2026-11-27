"""请求体模型。"""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class LoginIn(BaseModel):
    username: str
    password: str


class OrderCreateIn(BaseModel):
    msisdn: str
    reason: str
    strategy: str | None = None  # 不传则按 reason / old_card_in_hand 决定
    old_card_in_hand: bool = True
    terminal_model: str | None = None
    remark: str | None = None
    # 演练故障注入：{"stop_fault":"lose_response", "prepare_fault":"reject_incompatible"}
    fault_flags: dict[str, Any] = Field(default_factory=dict)


class IdentityIn(BaseModel):
    id_number: str
    channel: str | None = None


class AssignCardIn(BaseModel):
    card_id: int | None = None
    card_no: str | None = None
    auto: bool = False


class TickIn(BaseModel):
    minutes: int = 1


class AutoIn(BaseModel):
    enabled: bool


class PlanChangeIn(BaseModel):
    msisdn: str
    to_plan_code: str = "PLAN_5G_299"
    approve: bool = True


class LateReceiptIn(BaseModel):
    msisdn: str
    delay_min: int = 2
    duplicate: bool = True


class FaultIn(BaseModel):
    fault_flags: dict[str, Any]


class ExchangeIn(BaseModel):
    reason: str = "客户在新卡激活后申请取消"


class SettleIn(BaseModel):
    channel: str = "虚构支付-话费账户"


# ============================================================
# 临时终端借用域请求体
# ============================================================

class LoanCreateIn(BaseModel):
    msisdn: str
    device_id: int | None = None
    device_no: str | None = None
    original_terminal_model: str | None = None
    loan_days: int | None = None
    accessory_nos: list[str] = Field(default_factory=list)
    reservation_no: str | None = None
    remark: str | None = None
    fault_flags: dict[str, Any] = Field(default_factory=dict)


class RestoreIn(BaseModel):
    scope: str                       # full / minimal
    consent: bool = False            # 完整恢复必须客户明确同意


class CardNoIn(BaseModel):
    card_no: str


class AccessoryHandoutIn(BaseModel):
    accessory_nos: list[str]


class RepairUpdateIn(BaseModel):
    note: str = ""


class LongTermIn(BaseModel):
    days: int = 30


class RenewIn(BaseModel):
    days: int


class DamageIn(BaseModel):
    note: str = "客户使用中临机损坏（虚构）"


class AccessoryReturn(BaseModel):
    accessory_no: str
    state: str = "returned"          # returned / lost / damaged
    note: str | None = None


class CustomerReturnIn(BaseModel):
    sim_returned: bool               # 客户确认 SIM 已返回原机
    data_confirmed: bool             # 客户确认原机资料已拿回
    accessory_returns: list[AccessoryReturn] = Field(default_factory=list)


class ReservationIn(BaseModel):
    msisdn: str
    device_id: int | None = None
    device_no: str | None = None
    start_offset_min: int = 60       # 相对当前模拟时刻
    duration_days: int = 3
    note: str | None = None


class PowerIn(BaseModel):
    powered_on: bool


class QuarantineIn(BaseModel):
    note: str = "人工处理完成，重新进入清除流程"
