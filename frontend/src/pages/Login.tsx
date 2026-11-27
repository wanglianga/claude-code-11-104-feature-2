import React, { useState } from 'react'
import { post, setToken } from '../api'
import { runAction } from '../ui'

const ACCOUNTS = [
  { username: 'admin', password: 'admin123', title: '系统管理员（全角色权限，推荐演示）', who: 'admin' },
  { username: 'clerk01', password: 'test1234', title: '营业员 王岚', who: '营业受理 / 分卡 / 临时终端借用与承接' },
  { username: 'net01', password: 'test1234', title: '网络办理员 陈工', who: '准备 / 停旧 / 启新 / 查询 / 模拟钟' },
  { username: 'rec01', password: 'test1234', title: '回收员 周回收', who: '归还检查 / 恢复出厂 / 重新读映像复核' },
  { username: 'tech01', password: 'test1234', title: '维修员 孙维修', who: '跟踪维修客户原机（修好不自动结束借用）' },
  { username: '13900001111', password: 'test1234', title: '客户 李明（13900001111）', who: '提交申请 / 确认 / 借用交还' },
]

export default function Login({ onLogin }: { onLogin: (u: any) => void }) {
  const [username, setUsername] = useState('admin')
  const [password, setPassword] = useState('admin123')
  const [loading, setLoading] = useState(false)

  async function submit(e?: React.FormEvent) {
    e?.preventDefault()
    setLoading(true)
    try {
      const r = await post<{ token: string; user: any }>('/auth/login', { username, password })
      setToken(r.token)
      onLogin(r.user)
    } catch (err: any) {
      alert(err.message)
    } finally {
      setLoading(false)
    }
  }

  async function resetDemo() {
    if (!confirm('将清空当前数据并重建虚构演示数据，确定？')) return
    await runAction(post('/test/reset'), '演示数据已重建')
  }

  return (
    <div className="login-wrap">
      <div className="login-card">
        <h1>号卡更换与激活办理平台</h1>
        <div className="tiny">客户申请 · 营业办理 · 网络任务 · 激活核验 · 临时终端借用/维修/回收 ｜ 全套资料均为虚构，不接触真实手机或外部账号</div>

        <div className="acct-grid">
          {ACCOUNTS.map((a) => (
            <button key={a.username} type="button" className="acct"
              onClick={() => { setUsername(a.username); setPassword(a.password) }}>
              <b>{a.title}</b>
              <span className="tiny">{a.who} · 账号 {a.username} / {a.password}</span>
            </button>
          ))}
        </div>

        <form onSubmit={submit}>
          <label className="field"><span>账号</span>
            <input value={username} onChange={(e) => setUsername(e.target.value)} /></label>
          <label className="field"><span>密码</span>
            <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} /></label>
          <button className="btn primary" style={{ width: '100%', padding: 10 }} disabled={loading}>
            {loading ? '登录中…' : '登 录'}
          </button>
        </form>
        <div style={{ display: 'flex', justifyContent: 'space-between', marginTop: 12 }}>
          <span className="tiny">验证脚本：verify_scenarios.py（换卡 80 项）/ verify_loans.py（临时终端场景）</span>
          <button className="btn sm" onClick={resetDemo}>重置虚构数据</button>
        </div>
      </div>
    </div>
  )
}
