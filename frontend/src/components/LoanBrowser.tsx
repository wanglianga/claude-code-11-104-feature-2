import React, { useEffect, useState } from 'react'
import { get } from '../api'
import { Badge, Empty, usePoll } from '../ui'
import { LOAN_STATUS_META, fmtFull } from '../labels'
import LoanDetail from './LoanDetail'

export default function LoanBrowser({ me, focusId }: { me: any; focusId?: number | null }) {
  const { data } = usePoll<{ items: any[] }>(() => get('/loans'), [], 2200)
  const [selected, setSelected] = useState<number | null>(null)
  const items = data?.items || []

  useEffect(() => {
    if (focusId != null) setSelected(focusId)
  }, [focusId])
  useEffect(() => {
    if (selected === null && items.length) setSelected(items[0].id)
  }, [items.length]) // eslint-disable-line

  return (
    <div className="order-layout">
      <div className="panel" style={{ margin: 0, padding: 12, maxHeight: 'calc(100vh - 120px)', overflowY: 'auto' }}>
        {items.length === 0 && <Empty text="暂无借用单" />}
        {items.map((l) => (
          <div key={l.id} className={`list-item ${selected === l.id ? 'active' : ''}`}
            onClick={() => setSelected(l.id)}>
            <div className="row1">
              <span className="no">{l.customer_brief?.name || `客户#${l.customer_id}`}</span>
              <Badge meta={LOAN_STATUS_META} code={l.status} />
            </div>
            <div className="tiny mono">{l.loan_no}</div>
            <div className="tiny">{l.device?.device_no} · 应还 {fmtFull(l.due_sim)}</div>
            {l.restore_scope && <div className="tiny">承接：{l.restore_scope === 'full' ? '完整 10GB' : '最小 1GB'}</div>}
          </div>
        ))}
      </div>
      <div style={{ minWidth: 0 }}>
        {selected ? <LoanDetail id={selected} me={me} /> : <div className="panel"><Empty text="请选择左侧借用单" /></div>}
      </div>
    </div>
  )
}
