"""集中定义枚举与状态集合（字符串落库，便于阅读与核对）。"""
from enum import StrEnum


class Role(StrEnum):
    CUSTOMER = "customer"
    CLERK = "clerk"          # 营业员
    NETWORK = "network"      # 网络办理员
    RECYCLER = "recycler"    # 回收员：归还检查与清除复核
    TECHNICIAN = "technician"  # 维修员：跟踪客户原机维修
    ADMIN = "admin"


class Reason(StrEnum):
    NORMAL_UPGRADE = "normal_upgrade"      # 正常换卡/升级，旧卡仍在手中
    TERMINAL_CHANGE = "terminal_change"  # 更换终端，需要兼容配置
    DAMAGED = "damaged"                   # 卡片损坏（旧卡可能不在手/不可用）
    LOST = "lost"                         # 报失：必须先挂失


class Strategy(StrEnum):
    PREPARE_FIRST = "prepare_first"  # 先备新配置再停旧：中断 T+3~T+4
    STOP_FIRST = "stop_first"        # 先停旧再备新：中断 T+1~T+4


class OrderStatus(StrEnum):
    SUBMITTED = "submitted"                       # 客户已提交，待营业受理/核验
    IDENTITY_FAILED = "identity_failed"
    PENDING_ASSIGNMENT = "pending_assignment"     # 身份通过，待分配卡
    CARD_ASSIGNED = "card_assigned"
    PREPARING = "preparing"                       # 配置制作中（2 分钟）
    PREPARE_FAILED = "prepare_failed"             # 新配置被拒/不兼容
    PREPARED = "prepared"                         # 未激活新配置就绪
    LOSS_REPORTING = "loss_reporting"
    LOSS_REPORTED = "loss_reported"               # 已挂失
    STOPPING_OLD = "stopping_old"
    STOP_OLD_UNKNOWN = "stop_old_unknown"         # 停旧指令结果未知
    OLD_STOPPED = "old_stopped"
    ENABLING_NEW = "enabling_new"
    ENABLE_REJECTED = "enable_rejected"           # 例如配置套餐版本过期
    ACTIVE_PENDING_CONFIRM = "active_pending_confirm"
    CONFIRMED = "confirmed"                       # 客户确认新卡实际可用
    SETTLED = "settled"                           # 已结清，流程完成
    CANCELLED = "cancelled"
    EXCHANGE_REQUESTED = "exchange_requested"     # 已启新后的受控退换中
    EXCHANGED = "exchanged"                       # 受控退换办结


# 仍在占用号码、不允许第二人同时办理的状态
OPEN_ORDER_STATUSES = {
    OrderStatus.SUBMITTED,
    OrderStatus.PENDING_ASSIGNMENT,
    OrderStatus.CARD_ASSIGNED,
    OrderStatus.PREPARING,
    OrderStatus.PREPARE_FAILED,
    OrderStatus.PREPARED,
    OrderStatus.LOSS_REPORTING,
    OrderStatus.LOSS_REPORTED,
    OrderStatus.STOPPING_OLD,
    OrderStatus.STOP_OLD_UNKNOWN,
    OrderStatus.OLD_STOPPED,
    OrderStatus.ENABLING_NEW,
    OrderStatus.ENABLE_REJECTED,
    OrderStatus.ACTIVE_PENDING_CONFIRM,
    OrderStatus.CONFIRMED,
    OrderStatus.EXCHANGE_REQUESTED,
}


class CardStatus(StrEnum):
    IN_STOCK = "in_stock"        # 虚构卡库可分配
    RESERVED = "reserved"        # 已分配/预留
    IN_USE = "in_use"            # 对应凭据已激活
    RETIRED = "retired"          # 换卡后旧卡已随旧凭据停用/作废
    RELEASED = "released"        # 异常后释放回库（仍可再分配）
    QUARANTINE = "quarantine"    # 问题卡隔离


class CredentialStatus(StrEnum):
    ACTIVE = "active"                    # 当前有效激活凭据（全局唯一约束）
    PREPARING = "preparing"
    PREPARED = "prepared"                # 制卡完成 = 未激活配置就绪
    PREPARE_REJECTED = "prepare_rejected"
    STOPPED = "stopped"                  # 旧凭据已停用
    LOSS_BLOCKED = "loss_blocked"        # 挂失停用
    RETURNED = "returned"                # 受控退换后停用/退回


class CommandKind(StrEnum):
    REPORT_LOSS = "report_loss"
    PREPARE_PROFILE = "prepare_profile"
    STOP_CREDENTIAL = "stop_credential"
    ENABLE_CREDENTIAL = "enable_credential"
    QUERY_COMMAND = "query_command"
    REFRESH_PROFILE = "refresh_profile"


class CommandStatus(StrEnum):
    QUEUED = "queued"          # 已创建，尚未下发
    SENT = "sent"              # 已发，等待回执
    SUCCEEDED = "succeeded"    # 成功
    REJECTED = "rejected"      # 被网络/适配器拒绝
    UNKNOWN = "unknown"        # 超时且未拿到回执，结果未知


class FaultMode(StrEnum):
    NORMAL = "normal"
    LOSE_RESPONSE = "lose_response"        # 执行成功但回执丢失 -> 未知
    REJECT_INCOMPATIBLE = "reject_incompatible"
    DELAY_RECEIPT = "delay_receipt"        # 回执晚到（按 delay_min 模拟）


class TaskStatus(StrEnum):
    OPEN = "open"
    DONE = "done"
    CANCELLED = "cancelled"


class TaskAssignee(StrEnum):
    CLERK = "clerk"
    NETWORK = "network"
    CUSTOMER = "customer"
    RECYCLER = "recycler"
    TECHNICIAN = "technician"


class SettlementStatus(StrEnum):
    PENDING = "pending"
    PAID = "paid"


class ExchangeStatus(StrEnum):
    REQUESTED = "requested"
    APPROVED = "approved"
    COMPLETED = "completed"
    REJECTED = "rejected"


# ============================================================
# 临时终端借用 / 维修 / 回收 域枚举
# ============================================================

class LoanDeviceStatus(StrEnum):
    IN_STOCK = "in_stock"          # 在库可借
    RESERVED = "reserved"          # 已被预约/借用单预留
    ON_LOAN = "on_loan"            # 借出中
    AWAITING_CLEAR = "awaiting_clear"  # 已交还，待回收清除
    CLEARING = "clearing"          # 清除作业执行中（含恢复出厂请求已发）
    QUARANTINE = "quarantine"      # 清除失败/损坏隔离，不可再借
    RETIRED = "retired"            # 报废退出库存


# 一台终端同一时刻只允许一个未终结借用单的状态集合
OPEN_LOAN_STATUSES = {
    LoanDeviceStatus.RESERVED,
    LoanDeviceStatus.ON_LOAN,
    LoanDeviceStatus.AWAITING_CLEAR,
    LoanDeviceStatus.CLEARING,
}


class AccessoryStatus(StrEnum):
    IN_STOCK = "in_stock"
    HANDED_OUT = "handed_out"   # 随借用交给客户
    RETURNED = "returned"       # 已实际归还
    LOST = "lost"               # 客户丢失，挂待办赔偿
    DAMAGED = "damaged"


class LoanStatus(StrEnum):
    DRAFT = "draft"                       # 建单，待交付设备
    READY = "ready"                       # 承接完成，设备可交付
    ACTIVE = "active"                     # 借用中（客户已签收）
    OVERDUE = "overdue"                   # 逾期未还（仍在客户处）
    RETURN_PENDING_CHECK = "return_pending_check"  # 客户已交还，待回收员检查
    CLEARING = "clearing"                 # 清除中（关机/恢复出厂请求/回执未知都停留在此）
    CLEARED = "cleared"                   # 映像复核通过，可再借
    FAILED_CLEAR = "failed_clear"         # 清除失败，隔离待办
    LONG_TERM = "long_term"               # 修机失败等转长期借用
    CLOSED = "closed"                     # 借用终结（设备已重新入库或转长期）


# 仍占用终端、第二人不能再借的状态
OPEN_LOAN_ORDER_STATUSES = {
    LoanStatus.DRAFT,
    LoanStatus.READY,
    LoanStatus.ACTIVE,
    LoanStatus.OVERDUE,
    LoanStatus.RETURN_PENDING_CHECK,
    LoanStatus.CLEARING,
    LoanStatus.FAILED_CLEAR,
    LoanStatus.LONG_TERM,
}


class RestoreScope(StrEnum):
    FULL = "full"        # 完整备份恢复：10GB / 10 模拟分钟
    MINIMAL = "minimal"  # 最小承接：通讯录+必要应用工作区 1GB / 1 模拟分钟
    DECLINED = "declined"  # 客户拒绝恢复全部备份（最终选择最小承接时记录）


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    REJECTED = "rejected"
    UNKNOWN = "unknown"  # 回执未知：不能当已清理/已完成


class RepairStatus(StrEnum):
    LOGGED = "logged"            # 维修员已接单登记原机
    IN_REPAIR = "in_repair"
    REPAIRED = "repaired"        # 原机修好（不自动结束借用）
    REPAIR_FAILED = "repair_failed"  # 修不好 -> 转长期借用待办
    RETURNED_TO_CUSTOMER = "returned_to_customer"  # 客户确认原机+资料+SIM 已拿回


class SimMoveStatus(StrEnum):
    PENDING = "pending"      # 待确认原机已取出该卡
    REMOVED_FROM_ORIGINAL = "removed_from_original"  # 已确认原机取卡
    IN_LOAN_DEVICE = "in_loan_device"  # 已装入临机（可选，客户也可不迁卡）
    RETURNED_TO_ORIGINAL = "returned_to_original"    # 已装回修好的原机


class ClearanceState(StrEnum):
    REQUESTED = "requested"    # 恢复出厂请求已发出，无回执 -> 不算已清理
    SUCCEEDED = "succeeded"    # 清除回执成功 + 映像复核通过才算
    FAILED = "failed"          # 清除失败
    UNKNOWN = "unknown"        # 清除回执未知
    VERIFIED = "verified"      # 重新读映像确认无本次客户目录/凭据残留


class ReservationStatus(StrEnum):
    CONFIRMED = "confirmed"    # 已确认预约：续期不得覆盖
    CANCELLED = "cancelled"
    FULFILLED = "fulfilled"    # 已被借用单履行
    EXPIRED = "expired"
