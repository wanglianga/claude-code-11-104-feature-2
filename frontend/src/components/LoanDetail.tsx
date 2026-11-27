import React, { useState } from 'react'
import { get, post } from '../api'
import { Badge, Empty, runAction, usePoll } from '../ui'
import {
  ACCESSORY_STATUS_META, CLEARANCE_META, JOB_STATUS_META, LOAN_STATUS_META,
  LOAN_DEVICE_STATUS_META, REPAIR_STATUS_META, RESTORE_SCOPE_LABEL, SIM_MOVE_META,
  fmtFull,
} from '../labels'

function ActBtn({ allow, label, onClick, tone = '' }: {
  allow: boolean; label: string; onClick: () => void; tone?: string
}) {
  if (!allow) return null
  return <button className={`btn sm ${tone}`} style={{ margin: '3px 6px 3px 0' }} onClick={onClick}>{label}</button>
}

function Kv({ k, v }: { k: string; v: any }) {
  return <><dt>{k}</dt><dd>{v ?? '—'}</dd></>
}

export default function LoanDetail({ id, me }: { id: number; me: any }) {
  const { data: loan } = usePoll<any>(() => get(`/loans/${id}`), [id], 2000)
  const [renewDays, setRenewDays] = useState(3)
  const [damageNote, setDamageNote] = useState('')
  const [simReturned, setSimReturned] = useState(true)
  const [dataConfirmed, setDataConfirmed] = useState(true)

  if (!loan) return <div className="panel"><Empty text="加载中…" /></div>

  const role = me.role
  const isClerk = role === 'clerk' || role === 'admin'
  const isRecycler = role === 'recycler' || role === 'admin'
  const isTechnician = role === 'technician' || role === 'admin'
  const isCustomer = role === 'customer' || role === 'admin'
  const act = (path: string, body?: any, msg?: string) => runAction(post(path, body), msg)
  const openTasks = (loan.tasks || []).filter((t: any) => t.status === 'open')

  return (
    <div className="panel" style={{ padding: 16 }}>
      <div className="panel-title">
        <h3 style={{ margin: 0 }}>借用单 {loan.loan_no}</h3>
        <Badge meta={LOAN_STATUS_META} code={loan.status} />
        {loan.clearance_state && <Badge meta={CLEARANCE_META} code={loan.clearance_state} />}
      </div>
      <dl className="kv">
        <Kv k="客户" v={`${loan.customer_brief?.name}（#${loan.customer_id}）`} />
        <Kv k="临机" v={`${loan.device?.device_no} ${loan.device?.model}（${loan.device?.brand}）`} />
        <Kv k="设备状态" v={<Badge meta={LOAN_DEVICE_STATUS_META} code={loan.device?.status} />} />
        <Kv k="送修原机" v={loan.original_terminal_model} />
        <Kv k="借用期限" v={`${fmtFull(loan.start_sim)} ~ ${fmtFull(loan.due_sim)}（续期 ${loan.renewed_count} 次）`} />
        <Kv k="交付时刻" v={fmtFull(loan.handed_over_sim)} />
        <Kv k="交还时刻" v={fmtFull(loan.customer_return_confirmed_sim)} />
        <Kv k="清除完成" v={fmtFull(loan.cleared_sim)} />
      </dl>

      {/* ---------------- 资料承接 ---------------- */}
      <h4 className="sec-h">① 资料承接（设备借用与号码凭据分别记录）</h4>
      <dl className="kv">
        <Kv k="承接方式" v={RESTORE_SCOPE_LABEL[loan.restore_scope] || '尚未承接'} />
        <Kv k="完整恢复授权" v={loan.restore_consent ? '客户已明确同意' : '未同意（不可直接完整恢复）'} />
        <Kv k="实际迁入逻辑大小" v={loan.restored_gb != null ? `${loan.restored_gb} GB（小样本真实文件，不生成等大占位）` : '—'} />
      </dl>
      {loan.restore_summary?.available && (
        <div className="tiny" style={{ background: '#f7faff', padding: 8, borderRadius: 8, margin: '6px 0' }}>
          <b>客户在临机可用内容：</b>
          <div>通讯录 {loan.restore_summary.available.contacts} 条；
            必要应用工作区：{(loan.restore_summary.available.required_workspaces || []).join('、') || '无'}</div>
          {loan.restore_scope === 'full' && (
            <div>其他应用：{(loan.restore_summary.available.optional_workspaces || []).join('、')}；
              相册/视频 {JSON.stringify(loan.restore_summary.available.media)}；
              短信 {loan.restore_summary.available.messages} 条（含无关照片，随完整恢复带入）</div>
          )}
          {loan.restore_scope === 'minimal' && (
            <div className="muted">暂不可访问：{(loan.restore_summary.available.not_available || []).join('、')}</div>
          )}
        </div>
      )}
      <div>
        <ActBtn allow={isClerk && ['draft', 'ready'].includes(loan.status)}
          label="发起最小承接（1GB / 1 模拟分钟）" tone="primary"
          onClick={() => act(`/loans/${loan.id}/restore`, { scope: 'minimal', consent: false }, '最小承接已排队，推进模拟钟 1 分钟')} />
        <ActBtn allow={isClerk && ['draft', 'ready'].includes(loan.status)}
          label="发起完整恢复（10GB / 10 模拟分钟，需客户同意）"
          onClick={() => act(`/loans/${loan.id}/restore`, { scope: 'full', consent: true }, '完整恢复已排队，推进模拟钟 10 分钟')} />
      </div>
      <table className="tbl">
        <thead><tr><th>作业号</th><th>类型</th><th>范围</th><th>逻辑GB</th><th>等待(分)</th><th>状态</th><th>响应</th></tr></thead>
        <tbody>
          {(loan.jobs || []).map((j: any) => (
            <tr key={j.id}>
              <td className="mono tiny">{j.job_no}</td><td>{j.kind}</td><td>{j.scope || '—'}</td>
              <td>{j.logical_gb}</td><td>{j.duration_min}</td>
              <td><Badge meta={JOB_STATUS_META} code={j.status} /></td>
              <td className="tiny">{j.response_code} {j.response_message ? '· ' + j.response_message.slice(0, 30) : ''}</td>
            </tr>
          ))}
        </tbody>
      </table>

      {/* ---------------- 可移除实体 SIM 移动 ---------------- */}
      <h4 className="sec-h">② 可移除实体 SIM 移动（移卡必须先确认原机已取出）</h4>
      <table className="tbl">
        <thead><tr><th>移动单号</th><th>状态</th><th>原机取出</th><th>装入临机</th><th>装回原机</th><th>确认人</th></tr></thead>
        <tbody>
          {(loan.sim_moves || []).length === 0 && <tr><td colSpan={6} className="tiny">暂无移卡记录（客户可不迁卡，借用设备不自动授予号码凭据）</td></tr>}
          {(loan.sim_moves || []).map((m: any) => (
            <tr key={m.id}>
              <td className="mono tiny">{m.move_no}</td>
              <td><Badge meta={SIM_MOVE_META} code={m.status} /></td>
              <td className="tiny">{fmtFull(m.removed_original_sim)}</td>
              <td className="tiny">{fmtFull(m.inserted_loan_sim)}</td>
              <td className="tiny">{fmtFull(m.returned_original_sim)}</td>
              <td className="tiny">{m.confirmed_by}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <div>
        <ActBtn allow={isClerk && ['draft', 'ready', 'active'].includes(loan.status)}
          label="确认 SIM 已从原机取出"
          onClick={() => act(`/loans/${loan.id}/sim/remove-confirm`, { card_no: 'OLD' + String(loan.customer_id).padStart(4, '0') }, '已确认原机取卡')} />
        <ActBtn allow={isClerk && ['draft', 'ready', 'active'].includes(loan.status)}
          label="装入临机（须先取卡）"
          onClick={() => act(`/loans/${loan.id}/sim/insert`, { card_no: 'OLD' + String(loan.customer_id).padStart(4, '0') }, 'SIM 已装入临机')} />
        <ActBtn allow={(isClerk || isCustomer) && ['active', 'overdue', 'long_term'].includes(loan.status)}
          label="SIM 装回修好的原机" tone="green"
          onClick={() => act(`/loans/${loan.id}/sim/return-original`, { card_no: 'OLD' + String(loan.customer_id).padStart(4, '0') }, 'SIM 已装回原机')} />
      </div>

      {/* ---------------- 配件 ---------------- */}
      <h4 className="sec-h">③ 配件实际交接</h4>
      <table className="tbl">
        <thead><tr><th>配件号</th><th>名称</th><th>出库</th><th>归还</th><th>归还状态</th></tr></thead>
        <tbody>
          {(loan.accessory_lines || []).map((l: any) => (
            <tr key={l.id}>
              <td className="mono tiny">{l.accessory.accessory_no}</td><td>{l.accessory.name}</td>
              <td className="tiny">{fmtFull(l.handed_out_sim)}</td>
              <td className="tiny">{fmtFull(l.returned_sim)}</td>
              <td>{l.return_state ? <Badge meta={ACCESSORY_STATUS_META} code={l.return_state === 'returned' ? 'returned' : l.return_state} /> : '—'}</td>
            </tr>
          ))}
          {(loan.accessory_lines || []).length === 0 && <tr><td colSpan={5} className="tiny">本单无配件</td></tr>}
        </tbody>
      </table>

      {/* ---------------- 维修跟踪 ---------------- */}
      <h4 className="sec-h">④ 原机维修跟踪（修好不自动结束借用）</h4>
      {(loan.repairs || []).map((r: any) => (
        <div key={r.id} className="list-item" style={{ marginBottom: 6 }}>
          <div className="row1">
            <span className="mono tiny">{r.repair_no}</span>
            <Badge meta={REPAIR_STATUS_META} code={r.status} />
            <span className="tiny" style={{ marginLeft: 'auto' }}>{r.technician}</span>
          </div>
          <div className="tiny">{r.original_terminal_model}：{r.fault_desc} {r.result_note ? '｜' + r.result_note : ''}</div>
          <ActBtn allow={isTechnician && r.status === 'logged'} label="开始维修"
            onClick={() => act(`/repairs/${r.id}/start`)} />
          <ActBtn allow={isTechnician && ['logged', 'in_repair'].includes(r.status)} label="登记修好" tone="green"
            onClick={() => act(`/repairs/${r.id}/repaired`, { note: '维修完成，质检通过（虚构）' }, '原机已修好，等待客户取回')} />
          <ActBtn allow={isTechnician && ['logged', 'in_repair'].includes(r.status)} label="登记修机失败" tone="red"
            onClick={() => act(`/repairs/${r.id}/fail`, { note: '主板损坏无法修复（虚构）' }, '已登记修机失败，需转长期借用')} />
        </div>
      ))}

      {/* ---------------- 借用期操作 ---------------- */}
      <h4 className="sec-h">⑤ 借用期管理</h4>
      <ActBtn allow={isClerk && loan.status === 'ready'} label="向客户交付能通信的临机" tone="primary"
        onClick={() => act(`/loans/${loan.id}/handover`, undefined, '设备已交付，借用开始')} />
      {['active', 'overdue'].includes(loan.status) && isClerk && (
        <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6, margin: '3px 6px 3px 0' }}>
          <input type="number" min={1} value={renewDays} style={{ width: 70 }}
            onChange={(e) => setRenewDays(Number(e.target.value))} />
          <button className="btn sm" onClick={() => act(`/loans/${loan.id}/renew`, { days: renewDays }, '已续期（不得覆盖已确认预约）')}>续期（天）</button>
        </span>
      )}
      <ActBtn allow={isClerk && ['active', 'overdue', 'long_term'].includes(loan.status)} label="临机损坏报损" tone="red"
        onClick={() => act(`/loans/${loan.id}/damage`, { note: damageNote || '客户使用中损坏（虚构）' }, '已登记损坏待办')} />
      <ActBtn allow={isClerk && ['active', 'overdue'].includes(loan.status)} label="修机失败→转长期借用"
        onClick={() => act(`/loans/${loan.id}/long-term`, { days: 30 }, '已转 30 模拟天长期借用')} />

      {/* ---------------- 客户交还 ---------------- */}
      {['active', 'overdue', 'long_term'].includes(loan.status) && (
        <div className="alert amber">
          <b>客户交还确认</b>（原机修好不自动结束借用）：
          <label style={{ display: 'block', margin: '4px 0' }}>
            <input type="checkbox" style={{ width: 'auto' }} checked={simReturned} onChange={(e) => setSimReturned(e.target.checked)} />
            客户确认 SIM 已装回原机、临机插槽无卡
          </label>
          <label style={{ display: 'block', margin: '4px 0' }}>
            <input type="checkbox" style={{ width: 'auto' }} checked={dataConfirmed} onChange={(e) => setDataConfirmed(e.target.checked)} />
            客户确认原机资料与 SIM 已拿回
          </label>
          <button className="btn sm primary" disabled={!(isCustomer || isClerk)}
            onClick={() => act(`/loans/${loan.id}/customer-return`, {
              sim_returned: simReturned, data_confirmed: dataConfirmed,
              accessory_returns: (loan.accessory_lines || []).map((l: any) => ({
                accessory_no: l.accessory.accessory_no, state: 'returned',
              })),
            }, '已交还，等待回收员检查')}>
            确认交还并送回收检查
          </button>
        </div>
      )}

      {/* ---------------- 回收清除 ---------------- */}
      <h4 className="sec-h">⑥ 回收检查与映像复核（关机/请求已发/回执未知均不算已清理）</h4>
      <ActBtn allow={isRecycler && ['return_pending_check', 'clearing', 'failed_clear'].includes(loan.status)}
        label="发起恢复出厂清除" tone="red"
        onClick={() => act(`/loans/${loan.id}/wipe`, undefined, '清除请求已发出，推进模拟钟等回执')} />
      <ActBtn allow={isRecycler && ['clearing', 'failed_clear'].includes(loan.status)}
        label="网络中断：查询映像（不猜成功）"
        onClick={() => act(`/loans/${loan.id}/wipe/query`, undefined, '已重新读映像核对')} />
      <ActBtn allow={isRecycler && ['clearing', 'failed_clear', 'return_pending_check'].includes(loan.status)}
        label="开机"
        onClick={() => act(`/loans/${loan.id}/power`, { powered_on: true }, '已开机')} />
      <ActBtn allow={isRecycler && loan.clearance_state === 'succeeded'} label="重新读映像复核" tone="green"
        onClick={() => act(`/loans/${loan.id}/verify-image`, undefined, '映像复核完成')} />
      <ActBtn allow={isRecycler && loan.status === 'failed_clear'} label="隔离解除后重走清除"
        onClick={() => act(`/loans/${loan.id}/quarantine-resolve`, { note: '人工处理完成' }, '设备已回到待清除')} />
      <table className="tbl">
        <thead><tr><th>回执号</th><th>类型</th><th>状态</th><th>码</th><th>时刻</th><th>说明</th></tr></thead>
        <tbody>
          {(loan.clearance_receipts || []).map((r: any) => (
            <tr key={r.id}>
              <td className="mono tiny">{r.receipt_no}</td><td>{r.kind}</td>
              <td><Badge meta={CLEARANCE_META} code={r.state} /></td>
              <td className="tiny">{r.code}</td><td className="tiny">{fmtFull(r.received_at_sim)}</td>
              <td className="tiny">{r.message}</td>
            </tr>
          ))}
          {(loan.clearance_receipts || []).length === 0 && <tr><td colSpan={6} className="tiny">暂无清除回执</td></tr>}
        </tbody>
      </table>
      {loan.image_verify && Object.keys(loan.image_verify).length > 0 && (
        <div className="tiny" style={{ background: '#eefaf0', padding: 8, borderRadius: 8 }}>
          <b>最终映像复核：</b>客户目录存在={String(loan.image_verify.profile_dir_present)}，
          凭据文件残留={String(loan.image_verify.credential_file_present)}，
          凭据引用残留={loan.image_verify.credential_refs_left?.length ?? 0}，
          插槽 SIM={loan.image_verify.mounted_sim ? '有' : '无'}
        </div>
      )}

      {/* ---------------- 设备映像（真实目录） ---------------- */}
      <h4 className="sec-h">⑦ 设备模拟端映像（真实目录与配置清单，可随时检查）</h4>
      <div className="tiny mono" style={{ background: '#10233b', color: '#d7e6ff', padding: 10, borderRadius: 8, maxHeight: 260, overflowY: 'auto' }}>
        {loan.device_image ? (
          <>
            <div>device: {loan.device_image.device_no} · powered_on={String(loan.device_image.powered_on)} · mounted_sim={JSON.stringify(loan.device_image.mounted_sim)}</div>
            <div>number_credential_refs: {JSON.stringify(loan.device_image.number_credential_refs)}</div>
            {(loan.device_image.profiles || []).map((p: any) => (
              <div key={p.loan_no} style={{ marginTop: 6 }}>
                <div>▼ {p.path}/（{p.file_count} 个文件，凭据文件={String(p.has_credential_file)}）</div>
                {p.files.map((f: string) => <div key={f} style={{ paddingLeft: 14 }}>└ {f}</div>)}
              </div>
            ))}
            {(loan.device_image.profiles || []).length === 0 && <div>（无任何客户目录 —— 干净映像）</div>}
          </>
        ) : '设备映像不可用'}
      </div>

      {/* ---------------- 待办 ---------------- */}
      <h4 className="sec-h">仍需办理的任务</h4>
      {openTasks.length === 0 && <div className="tiny">本单无遗留待办</div>}
      {openTasks.map((t: any) => (
        <div key={t.id} className="alert amber" style={{ margin: '4px 0' }}>
          <b>[{t.assignee_role}]</b> {t.title}
          <div className="tiny">{t.detail}</div>
        </div>
      ))}
    </div>
  )
}
