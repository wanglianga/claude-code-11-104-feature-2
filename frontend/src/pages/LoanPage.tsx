import React, { useState } from 'react'
import { get, post } from '../api'
import { Badge, runAction, usePoll } from '../ui'
import {
  ACCESSORY_STATUS_META, LOAN_DEVICE_STATUS_META, LOAN_STATUS_META,
  RESERVATION_STATUS_META, fmtFull,
} from '../labels'
import LoanBrowser from '../components/LoanBrowser'

const WIPE_FAULTS = [
  { v: '', l: '正常流程' },
  { v: 'wipe_fail', l: '清除失败（设备隔离）' },
  { v: 'network_down', l: '还机时网络中断（回执未知）' },
  { v: 'powered_off', l: '临机关机（清除无法执行）' },
]

export default function LoanPage({ me }: { me: any }) {
  const { data: devData } = usePoll<{ items: any[]; counts: Record<string, number> }>(() => get('/loan-devices'), [], 3000)
  const { data: accData } = usePoll<{ items: any[] }>(() => get('/accessories'), [], 5000)
  const { data: resData } = usePoll<{ items: any[] }>(() => get('/reservations'), [], 5000)
  const { data: numsData } = usePoll<{ items: any[] }>(() => get('/customer/numbers'), [], 8000)
  const { data: meta } = usePoll<any>(() => get('/meta'), [], 60000)

  const [msisdn, setMsisdn] = useState('13900001111')
  const [deviceNo, setDeviceNo] = useState('LD-001')
  const [days, setDays] = useState(7)
  const [pickedAcc, setPickedAcc] = useState<string[]>([])
  const [wipeFault, setWipeFault] = useState('')
  const [focusId, setFocusId] = useState<number | null>(null)

  const devices = devData?.items || []
  const counts = devData?.counts || {}
  const isClerk = me.role === 'clerk' || me.role === 'admin'
  const loanConst = meta?.loan

  function toggleAcc(no: string) {
    setPickedAcc((x) => (x.includes(no) ? x.filter((v) => v !== no) : [...x, no]))
  }

  async function submit() {
    const fault_flags: any = {}
    if (wipeFault) fault_flags.wipe_fault = wipeFault
    try {
      const l = await runAction(post('/loans', {
        msisdn, device_no: deviceNo, loan_days: days,
        original_terminal_model: '客户送修原机(虚构)',
        accessory_nos: pickedAcc, fault_flags,
      }), '借用单已创建：请在下方发起资料承接')
      setFocusId(l.id)
    } catch { /* toast */ }
  }

  return (
    <div>
      <div className="grid cols-4" style={{ marginBottom: 16 }}>
        <div className="stat"><div className="v">{counts.in_stock ?? '—'}</div><div className="l">在库可借临机</div></div>
        <div className="stat"><div className="v" style={{ color: 'var(--teal)' }}>{counts.on_loan ?? 0}</div><div className="l">借出中</div></div>
        <div className="stat"><div className="v" style={{ color: 'var(--amber)' }}>{(counts.awaiting_clear ?? 0) + (counts.clearing ?? 0)}</div><div className="l">待/清除中</div></div>
        <div className="stat"><div className="v" style={{ color: 'var(--red)' }}>{counts.quarantine ?? 0}</div><div className="l">隔离不可借</div></div>
      </div>

      <div className="panel">
        <div className="panel-title">
          <h3>虚构临机库存与设备模拟端</h3>
          <span className="sub">每台设备在模拟端有真实目录与 manifest.json；点借用单可查看实时映像树</span>
        </div>
        <table className="tbl">
          <thead><tr><th>资产号</th><th>机型</th><th>SIM 外形</th><th>可用空间</th><th>状态</th><th>占用借用单</th><th>模拟端路径</th></tr></thead>
          <tbody>
            {devices.map((d) => (
              <tr key={d.id}>
                <td><b>{d.device_no}</b></td><td>{d.brand} {d.model}</td>
                <td>{d.form_factor}</td><td>{d.free_space_gb} GB</td>
                <td><Badge meta={LOAN_DEVICE_STATUS_META} code={d.status} /></td>
                <td className="mono tiny">{d.current_loan_id ? `#${d.current_loan_id}` : '—'}</td>
                <td className="mono tiny">{d.sim_path}/manifest.json</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="section-gap" />
      <div className="grid cols-2">
        <div className="panel">
          <div className="panel-title"><h3>配件库存</h3><span className="sub">借出/归还逐件留痕</span></div>
          <table className="tbl">
            <thead><tr><th>配件号</th><th>名称</th><th>规格</th><th>状态</th></tr></thead>
            <tbody>
              {(accData?.items || []).map((a) => (
                <tr key={a.id}><td className="mono tiny">{a.accessory_no}</td><td>{a.name}</td>
                  <td className="tiny">{a.spec}</td><td><Badge meta={ACCESSORY_STATUS_META} code={a.status} /></td></tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="panel">
          <div className="panel-title"><h3>已确认预约</h3><span className="sub">续期不得夺走下一客户预约</span></div>
          <table className="tbl">
            <thead><tr><th>预约号</th><th>临机</th><th>窗口（模拟时刻）</th><th>状态</th></tr></thead>
            <tbody>
              {(resData?.items || []).map((r) => (
                <tr key={r.id}><td className="mono tiny">{r.reservation_no}</td>
                  <td>{devices.find((d) => d.id === r.device_id)?.device_no}</td>
                  <td className="tiny">{fmtFull(r.start_sim)} ~ {fmtFull(r.end_sim)}</td>
                  <td><Badge meta={RESERVATION_STATUS_META} code={r.status} /></td></tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <div className="section-gap" />
      {isClerk && (
        <div className="panel">
          <div className="panel-title"><h3>受理临时终端借用</h3>
            <span className="sub">设备借用与号码凭据分别记录；借给客户不自动让其拥有号码凭据</span></div>
          <div className="form-row">
            <label className="field"><span>客户号码</span>
              <select value={msisdn} onChange={(e) => setMsisdn(e.target.value)}>
                {(numsData?.items || []).map((n) => <option key={n.id} value={n.msisdn}>{n.msisdn}</option>)}
              </select>
            </label>
            <label className="field"><span>临时终端</span>
              <select value={deviceNo} onChange={(e) => setDeviceNo(e.target.value)}>
                {devices.map((d) => <option key={d.id} value={d.device_no}
                  disabled={d.status !== 'in_stock'}>{d.device_no} {d.model}（{LOAN_DEVICE_STATUS_META[d.status]?.label}）</option>)}
              </select>
            </label>
          </div>
          <div className="form-row">
            <label className="field"><span>借用期限（模拟天）</span>
              <input type="number" min={1} value={days} onChange={(e) => setDays(Number(e.target.value))} />
            </label>
            <label className="field"><span>归还阶段故障注入（演练）</span>
              <select value={wipeFault} onChange={(e) => setWipeFault(e.target.value)}>
                {WIPE_FAULTS.map((f) => <option key={f.v} value={f.v}>{f.l}</option>)}
              </select>
            </label>
          </div>
          <label className="field"><span>随借配件（可多选）</span>
            <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
              {(accData?.items || []).filter((a) => a.status === 'in_stock').map((a) => (
                <label key={a.id} style={{ display: 'flex', alignItems: 'center', gap: 4, cursor: 'pointer' }}>
                  <input type="checkbox" style={{ width: 'auto' }} checked={pickedAcc.includes(a.accessory_no)}
                    onChange={() => toggleAcc(a.accessory_no)} />
                  {a.accessory_no} {a.name}
                </label>
              ))}
            </div>
          </label>

          <div className="grid cols-2" style={{ margin: '10px 0' }}>
            <div className="list-item" style={{ outline: '2px solid var(--teal)' }}>
              <b>方案 A · 最小承接（符合临时服务目标，推荐）</b>
              <div className="tiny">逻辑 {loanConst?.backup_minimal_gb ?? 1}GB ÷ {loanConst?.restore_gb_per_min ?? 1}GB/分 =
                约 <b>{loanConst?.minimal_wait_min ?? 1} 模拟分钟</b>即可用；只迁入通讯录 + 已列明必要应用工作区，
                清理面小；相册/短信等其他资料暂时不可访问。</div>
            </div>
            <div className="list-item">
              <b>方案 B · 完整备份恢复（需客户明确同意）</b>
              <div className="tiny">逻辑 {loanConst?.backup_full_gb ?? 10}GB ÷ {loanConst?.restore_gb_per_min ?? 1}GB/分 =
                约 <b>{loanConst?.full_wait_min ?? 10} 模拟分钟</b>；资料更齐全，但等待久、
                会把无关照片带到借机，归还清除面更大。临机可用空间 {loanConst?.device_free_gb ?? 20}GB，两种方案均放得下。</div>
            </div>
          </div>
          <button className="btn primary" style={{ padding: '10px 22px' }} onClick={submit}>创建借用单</button>
        </div>
      )}

      <div className="section-gap" />
      <div className="panel-title" style={{ margin: '2px 2px 12px' }}>
        <h2 style={{ fontSize: 18 }}>借用 / 维修 / 回收全流程跟踪</h2>
        <span className="sub">状态：<Badge meta={LOAN_STATUS_META} code="active" /> 等；详情含资料承接、SIM 移动、配件、维修、清除回执与真实映像</span>
      </div>
      <LoanBrowser me={me} focusId={focusId} />
    </div>
  )
}
