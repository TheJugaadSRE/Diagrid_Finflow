import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  Alert, AppBar, Box, Button, Card, CardContent, Chip, Container, Dialog, DialogActions, DialogContent,
  DialogTitle, Divider, Grid, LinearProgress, MenuItem, Stack, Tab, Table, TableBody, TableCell, TableHead,
  TableRow, Tabs, TextField, Toolbar, Tooltip, Typography, ToggleButton, ToggleButtonGroup,
} from '@mui/material'
import {
  CheckCircle, ErrorOutlineOutlined, HourglassEmpty, PlayCircle, Replay, Autorenew, Bolt, Shield, SmartToy, Gavel,
} from '@mui/icons-material'
import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip as RTooltip, XAxis, YAxis } from 'recharts'

const inr = (n) => (n == null ? '—' : '₹' + Number(n).toLocaleString('en-IN', { maximumFractionDigits: 0 }))
const OPERATOR_TOKEN = 'demo-operator' // demo-only; see README (OPERATOR_TOKEN)

async function api(path, opts = {}) {
  const r = await fetch('/api' + path, {
    ...opts, headers: { 'Content-Type': 'application/json', ...(opts.headers || {}) },
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  })
  const data = await r.json().catch(() => ({}))
  if (!r.ok) throw new Error(data.detail || r.statusText)
  return data
}

const STATUS_COLOR = {
  COMPLETED: 'success', SUCCESS: 'success', FAILED: 'error', REJECTED: 'error', AWAITING_APPROVAL: 'warning',
  PROCESSING: 'info', PAID: 'info', LEDGER_UPDATED: 'info', CREATED: 'default',
}
const STEP_META = {
  pending: { color: '#98a2b3', bg: '#f2f4f7', icon: <HourglassEmpty fontSize="small" />, label: 'Pending' },
  running: { color: '#2563eb', bg: '#eff6ff', icon: <Autorenew fontSize="small" className="spin" />, label: 'Running' },
  completed: { color: '#16a34a', bg: '#f0fdf4', icon: <CheckCircle fontSize="small" />, label: 'Completed' },
  failed: { color: '#dc2626', bg: '#fef2f2', icon: <ErrorOutlineOutlined fontSize="small" />, label: 'Failed' },
  recovered: { color: '#7c3aed', bg: '#f5f3ff', icon: <Replay fontSize="small" />, label: 'Recovered' },
}
const STEP_TITLES = {
  validate_customer: 'Validate customer', check_balance: 'Check balance', assess_fraud: 'Fraud / risk assessment',
  request_approval: 'Human approval', process_payment: 'Process payment', update_ledger: 'Update ledger',
  notify: 'Notify customer', generate_report: 'Generate report',
}

function Kpi({ label, value, sub, color }) {
  return (
    <Card><CardContent>
      <Typography variant="caption" color="text.secondary" sx={{ textTransform: 'uppercase', letterSpacing: 0.6 }}>{label}</Typography>
      <Typography variant="h4" fontWeight={700} sx={{ color }}>{value}</Typography>
      {sub && <Typography variant="caption" color="text.secondary">{sub}</Typography>}
    </CardContent></Card>
  )
}

function StepCard({ s }) {
  const m = STEP_META[s.status] || STEP_META.pending
  return (
    <Tooltip arrow title={<Box sx={{ fontSize: 12 }}>
      attempts: {s.attempts} · processes: {s.processes.join(', ') || '—'}
      {s.crashed_here && <div>⚡ process was killed here</div>}
      {s.error && <div>error: {s.error}</div>}
    </Box>}>
      <Box sx={{ p: 1.25, borderRadius: 2, border: `1.5px solid ${m.color}`, bgcolor: m.bg, minWidth: 150, position: 'relative' }}>
        <Stack direction="row" alignItems="center" spacing={0.75} sx={{ color: m.color }}>
          {m.icon}<Typography variant="caption" fontWeight={700}>{m.label}</Typography>
        </Stack>
        <Typography variant="body2" fontWeight={600}>{STEP_TITLES[s.name]}</Typography>
        <Typography variant="caption" color="text.secondary">
          {s.attempts ? `${s.attempts} attempt${s.attempts > 1 ? 's' : ''}` : 'not started'}{s.crashed_here ? ' · ⚡ crash' : ''}
        </Typography>
      </Box>
    </Tooltip>
  )
}

function WorkflowGraph({ steps }) {
  const by = Object.fromEntries(steps.map((s) => [s.name, s]))
  const seq = (n) => by[n] && <StepCard key={n} s={by[n]} />
  const arrow = <Box sx={{ alignSelf: 'center', color: '#98a2b3', px: 0.5 }}>→</Box>
  return (
    <Box sx={{ overflowX: 'auto', pb: 1 }}>
      <Stack direction="row" spacing={0.5} alignItems="center" sx={{ minWidth: 'max-content' }}>
        {seq('validate_customer')}{arrow}
        <Box sx={{ border: '1px dashed #c7cde0', borderRadius: 2, p: 0.75 }}>
          <Typography variant="caption" color="text.secondary">parallel (when_all)</Typography>
          <Stack spacing={0.75}>{seq('check_balance')}{seq('assess_fraud')}</Stack>
        </Box>
        {by.request_approval && <>{arrow}{seq('request_approval')}</>}
        {arrow}{seq('process_payment')}{arrow}{seq('update_ledger')}{arrow}{seq('notify')}{arrow}{seq('generate_report')}
      </Stack>
    </Box>
  )
}

export default function App() {
  const [health, setHealth] = useState(null)
  const [offline, setOffline] = useState(false)
  const [overview, setOverview] = useState(null)
  const [txns, setTxns] = useState([])
  const [sel, setSel] = useState('TXN-2026-001')
  const [wf, setWf] = useState(null)
  const [hist, setHist] = useState([])
  const [audit, setAudit] = useState([])
  const [inv, setInv] = useState(null)
  const [tab, setTab] = useState(0)
  const [stage, setStage] = useState('update_ledger')
  const [mode, setMode] = useState('crash')
  const [busy, setBusy] = useState('')
  const [msg, setMsg] = useState(null)
  const [dlg, setDlg] = useState(null)
  const downSince = useRef(null)
  const [downFor, setDownFor] = useState(0)

  const poll = useCallback(async () => {
    try {
      const [h, o, t] = await Promise.all([api('/health'), api('/overview'), api('/transactions')])
      setHealth(h); setOverview(o); setTxns(t); setOffline(false); downSince.current = null
      const [w, a, hi] = await Promise.all([api(`/transactions/${sel}/workflow`), api(`/transactions/${sel}/audit`), api(`/transactions/${sel}/history`)])
      setWf(w); setAudit(a); setHist(hi.events || [])
      api(`/transactions/${sel}/investigations`).then(setInv).catch(() => {})
    } catch {
      setOffline(true)
      if (!downSince.current) downSince.current = Date.now()
    }
  }, [sel])

  useEffect(() => { poll(); const i = setInterval(poll, 1500); return () => clearInterval(i) }, [poll])
  useEffect(() => { const i = setInterval(() => setDownFor(downSince.current ? Math.round((Date.now() - downSince.current) / 1000) : 0), 500); return () => clearInterval(i) }, [])

  const act = async (label, fn) => {
    setBusy(label); setMsg(null)
    try { const r = await fn(); setMsg({ sev: 'success', text: `${label}: ok` }); poll(); return r } catch (e) { setMsg({ sev: 'error', text: `${label}: ${e.message}` }) } finally { setBusy('') }
  }
  const t = txns.find((x) => x.id === sel)
  const chart = useMemo(() => Object.entries(overview?.by_status || {}).map(([name, value]) => ({ name, value })), [overview])
  const chartColor = { COMPLETED: '#16a34a', SUCCESS: '#16a34a', FAILED: '#dc2626', REJECTED: '#dc2626', AWAITING_APPROVAL: '#d97706', CREATED: '#98a2b3' }
  const crashed = wf?.steps?.some((s) => s.crashed_here)
  const pending = wf?.approval?.status === 'PENDING'

  return (
    <Box sx={{ minHeight: '100vh' }}>
      <style>{`.spin{animation:spin 1s linear infinite}@keyframes spin{to{transform:rotate(360deg)}}`}</style>
      <AppBar position="sticky" color="inherit" elevation={0} sx={{ borderBottom: '1px solid #e7eaf3' }}>
        <Toolbar sx={{ gap: 2, flexWrap: 'wrap' }}>
          <Shield color="primary" /><Typography variant="h6" fontWeight={700}>FinFlow</Typography>
          <Chip size="small" label="SANDBOX · synthetic data · no real money" color="warning" variant="outlined" />
          <Box sx={{ flex: 1 }} />
          {health && <Chip size="small" color={health.dapr_connected ? 'success' : 'error'} label={health.dapr_connected ? 'Dapr workflow engine connected' : 'Dapr engine NOT connected'} />}
          {health && <Chip size="small" variant="outlined" label={`worker process ${health.boot_id} · pid ${health.pid}`} />}
          {health && <Chip size="small" variant="outlined" icon={<SmartToy />} label={`agent: ${health.agent_mode === 'bedrock' ? 'Bedrock LLM' : 'MOCK (no LLM)'}`} />}
        </Toolbar>
      </AppBar>

      <Container maxWidth="xl" sx={{ py: 3 }}>
        {offline && (
          <Alert severity="error" sx={{ mb: 2 }} icon={<Bolt />}>
            <b>Backend / workflow worker is down</b> for {downFor}s — showing last known state. The workflow instance is <b>not lost</b>: its history lives in Dapr/Diagrid, not in this process.
            Restart the worker with the same command you started it with (see README → “Recovery demonstration”); it will resume the instance automatically.
          </Alert>
        )}
        {msg && <Alert severity={msg.sev} onClose={() => setMsg(null)} sx={{ mb: 2 }}>{msg.text}</Alert>}

        {/* A. Overview */}
        <Grid container spacing={2} sx={{ mb: 2 }}>
          <Grid size={{ xs: 6, md: 2.4 }}><Kpi label="Total transactions" value={overview?.total ?? '—'} /></Grid>
          <Grid size={{ xs: 6, md: 2.4 }}><Kpi label="Successful" value={overview?.successful ?? '—'} color="#16a34a" /></Grid>
          <Grid size={{ xs: 6, md: 2.4 }}><Kpi label="Failed / rejected" value={overview?.failed ?? '—'} color="#dc2626" /></Grid>
          <Grid size={{ xs: 6, md: 2.4 }}><Kpi label="Pending approvals" value={overview?.pending_approvals ?? '—'} color="#d97706" sub={`${overview?.in_flight ?? 0} in flight`} /></Grid>
          <Grid size={{ xs: 12, md: 2.4 }}><Kpi label="Volume (successful)" value={inr(overview?.volume)} /></Grid>
        </Grid>

        <Grid container spacing={2}>
          {/* B. Transactions */}
          <Grid size={{ xs: 12, lg: 7 }}>
            <Card><CardContent>
              <Stack direction="row" justifyContent="space-between" alignItems="center" sx={{ mb: 1 }}>
                <Typography variant="h6">Transactions</Typography>
                <Button size="small" onClick={() => setDlg('new')}>+ New payment</Button>
              </Stack>
              <Box sx={{ overflowX: 'auto' }}>
                <Table size="small">
                  <TableHead><TableRow>
                    {['ID', 'Customer', 'Amount', 'Status', 'Risk', 'Workflow'].map((h) => <TableCell key={h}>{h}</TableCell>)}
                  </TableRow></TableHead>
                  <TableBody>
                    {txns.map((x) => (
                      <TableRow key={x.id} hover selected={x.id === sel} onClick={() => setSel(x.id)} sx={{ cursor: 'pointer' }}>
                        <TableCell><b>{x.id}</b><Typography variant="caption" display="block" color="text.secondary">{x.description}</Typography></TableCell>
                        <TableCell>{x.customer}</TableCell>
                        <TableCell>{inr(x.amount)}</TableCell>
                        <TableCell><Chip size="small" label={x.status} color={STATUS_COLOR[x.status] || 'default'} /></TableCell>
                        <TableCell>{x.risk_score ?? '—'}</TableCell>
                        <TableCell><Typography variant="caption">{x.workflow_id || 'not started'}</Typography></TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </Box>
            </CardContent></Card>
          </Grid>
          <Grid size={{ xs: 12, lg: 5 }}>
            <Card sx={{ height: '100%' }}><CardContent>
              <Typography variant="h6">Status distribution</Typography>
              <Box sx={{ height: 190 }}>
                <ResponsiveContainer>
                  <BarChart data={chart}><CartesianGrid strokeDasharray="3 3" vertical={false} />
                    <XAxis dataKey="name" tick={{ fontSize: 10 }} /><YAxis allowDecimals={false} /><RTooltip />
                    <Bar dataKey="value" radius={[6, 6, 0, 0]}>{chart.map((c) => <Cell key={c.name} fill={chartColor[c.name] || '#4f46e5'} />)}</Bar>
                  </BarChart>
                </ResponsiveContainer>
              </Box>
            </CardContent></Card>
          </Grid>

          {/* Detail */}
          <Grid size={{ xs: 12 }}>
            <Card><CardContent>
              <Stack direction="row" spacing={2} alignItems="center" flexWrap="wrap" sx={{ mb: 1 }}>
                <Typography variant="h6">{sel}</Typography>
                {t && <Chip size="small" label={t.status} color={STATUS_COLOR[t.status] || 'default'} />}
                {wf?.engine?.runtime_status && <Chip size="small" variant="outlined" label={`engine: ${wf.engine.runtime_status}`} />}
                <Typography variant="body2" color="text.secondary">{wf?.workflow_id}</Typography>
              </Stack>
              <Tabs value={tab} onChange={(_, v) => setTab(v)} variant="scrollable" sx={{ mb: 2 }}>
                <Tab label="Workflow & failure lab" /><Tab label="AI risk analysis" /><Tab label="Audit history" /><Tab label="Engine execution history" />
              </Tabs>

              {tab === 0 && wf && (<>
                {/* C. visualisation */}
                {['PROCESSING', 'AWAITING_APPROVAL', 'PAID', 'LEDGER_UPDATED'].includes(t?.status) && <LinearProgress sx={{ mb: 1 }} />}
                <WorkflowGraph steps={wf.steps} />
                <Stack direction="row" spacing={1} sx={{ mt: 1 }} flexWrap="wrap">
                  {Object.entries(STEP_META).map(([k, m]) => <Chip key={k} size="small" label={m.label} sx={{ color: m.color, bgcolor: m.bg }} />)}
                </Stack>
                <Divider sx={{ my: 2 }} />
                <Grid container spacing={3}>
                  {/* D + E */}
                  <Grid size={{ xs: 12, md: 5 }}>
                    <Typography variant="subtitle2" gutterBottom>1 · Run & inject failure</Typography>
                    <Stack spacing={1.5}>
                      <Stack direction="row" spacing={1}>
                        <Button variant="contained" startIcon={<PlayCircle />} disabled={t?.status !== 'CREATED' || !!busy || offline}
                          onClick={() => act('Start payment', () => api(`/transactions/${sel}/start`, { method: 'POST' }))}>Start payment</Button>
                        <Button variant="outlined" disabled={!!busy || offline || t?.status === 'CREATED'}
                          onClick={() => act('Reset', () => api(`/transactions/${sel}/reset`, { method: 'POST' }))}>Reset run</Button>
                      </Stack>
                      <TextField select size="small" label="Interrupt at stage" value={stage} onChange={(e) => setStage(e.target.value)}>
                        {(health?.crash_stages || []).map((s) => (
                          <MenuItem key={s} value={s}>
                            {s === 'after_payment_commit' ? 'after payment committed, before result recorded' : `before ${s}`}
                          </MenuItem>))}
                      </TextField>
                      <ToggleButtonGroup size="small" exclusive value={mode} onChange={(_, v) => v && setMode(v)}>
                        <ToggleButton value="crash">Kill process (crash)</ToggleButton>
                        <ToggleButton value="fail">Transient error (retry)</ToggleButton>
                      </ToggleButtonGroup>
                      <Button color="error" variant="contained" startIcon={<Bolt />} disabled={!!busy || offline || !['CREATED', 'PROCESSING', 'AWAITING_APPROVAL', 'PAID'].includes(t?.status)}
                        onClick={() => act('Arm failure', () => api(`/transactions/${sel}/inject`, { method: 'POST', body: { stage, mode } }))}>
                        Arm failure
                      </Button>
                      {wf.armed_failure && <Alert severity="warning" action={<Button size="small" onClick={() => api(`/transactions/${sel}/inject`, { method: 'DELETE' }).then(poll)}>Disarm</Button>}>
                        Armed: <b>{wf.armed_failure.mode}</b> at <b>{wf.armed_failure.stage}</b>. Arm <i>before</i> starting the payment, then start it.
                      </Alert>}
                    </Stack>
                  </Grid>
                  <Grid size={{ xs: 12, md: 7 }}>
                    <Typography variant="subtitle2" gutterBottom>2 · Recovery evidence</Typography>
                    <Alert severity={wf.report?.recovered_across_restart ? 'success' : crashed || offline ? 'warning' : 'info'} sx={{ mb: 1.5 }}>
                      {wf.report?.recovered_across_restart
                        ? <>Workflow completed after surviving a process restart: activities ran in <b>{wf.report.worker_processes_involved.length} different worker processes</b> ({wf.report.worker_processes_involved.join(' → ')}).</>
                        : offline ? 'Worker is down. Restart it — the engine will redeliver the interrupted activity.'
                          : crashed ? 'A crash was injected. Waiting for the restarted worker to pick the instance up…'
                            : 'No restart recorded for this run yet.'}
                    </Alert>
                    <Table size="small">
                      <TableBody>
                        <TableRow><TableCell>Payments executed (idempotency key <code>idem-{sel}</code>)</TableCell><TableCell><b>{wf.payment_evidence.payments.length}</b> {wf.payment_evidence.payments[0] && `(${wf.payment_evidence.payments[0].provider_ref})`}</TableCell></TableRow>
                        <TableRow><TableCell>Payment attempts</TableCell><TableCell>{wf.payment_evidence.attempts.map((a) => `${a.outcome}@${a.boot_id}`).join(', ') || '—'}</TableCell></TableRow>
                        <TableRow><TableCell>Ledger entries</TableCell><TableCell>{wf.payment_evidence.ledger.length ? wf.payment_evidence.ledger.map((l) => l.entry_type).join(' + ') : 'none yet'}</TableCell></TableRow>
                        <TableRow><TableCell>Account balance</TableCell><TableCell>{inr(wf.payment_evidence.balance)}</TableCell></TableRow>
                      </TableBody>
                    </Table>
                    <Typography variant="caption" color="text.secondary">
                      Durable execution is at-least-once for activities. Duplicate payment is prevented by the idempotency key, not by the engine.
                    </Typography>
                  </Grid>
                </Grid>
                {pending && <ApprovalBox txn={sel} wf={wf} act={act} />}
              </>)}

              {tab === 1 && <RiskPanel sel={sel} wf={wf} inv={inv} act={act} setInv={setInv} busy={busy} />}

              {tab === 2 && (
                <Box sx={{ overflowX: 'auto', maxHeight: 460 }}>
                  <Table size="small" stickyHeader><TableHead><TableRow>{['Time (UTC)', 'Source', 'Event', 'Activity', 'Process', 'Detail'].map((h) => <TableCell key={h}>{h}</TableCell>)}</TableRow></TableHead>
                    <TableBody>{audit.map((a, i) => (
                      <TableRow key={i} sx={{ bgcolor: a.event === 'process_crash' ? '#fef2f2' : a.event === 'worker_connected' ? '#f5f3ff' : undefined }}>
                        <TableCell sx={{ whiteSpace: 'nowrap' }}>{a.ts.slice(11, 23)}</TableCell><TableCell>{a.source}</TableCell>
                        <TableCell><b>{a.event}</b></TableCell><TableCell>{a.activity || ''}</TableCell><TableCell><code>{a.boot_id}</code></TableCell>
                        <TableCell><Typography variant="caption" sx={{ wordBreak: 'break-all' }}>{a.detail ? JSON.stringify(a.detail) : ''}</Typography></TableCell>
                      </TableRow>))}</TableBody></Table>
                </Box>
              )}

              {tab === 3 && (
                <Box>
                  <Alert severity="info" sx={{ mb: 1 }}>Raw history read from the Dapr workflow engine via <code>DaprWorkflowClient.get_workflow_history</code> — not synthesised by this UI.</Alert>
                  <Table size="small"><TableHead><TableRow><TableCell>#</TableCell><TableCell>Event type</TableCell><TableCell>Name</TableCell><TableCell>Timestamp</TableCell></TableRow></TableHead>
                    <TableBody>{hist.map((h, i) => <TableRow key={i}><TableCell>{h.id}</TableCell><TableCell>{h.type}</TableCell><TableCell>{h.name}</TableCell><TableCell>{h.timestamp}</TableCell></TableRow>)}</TableBody></Table>
                  {!hist.length && <Typography variant="body2" color="text.secondary" sx={{ p: 2 }}>No engine history for this transaction yet.</Typography>}
                </Box>
              )}
            </CardContent></Card>
          </Grid>
        </Grid>
      </Container>
      <NewPayment open={dlg === 'new'} onClose={() => setDlg(null)} onDone={(id) => { setSel(id); setDlg(null); poll() }} />
    </Box>
  )
}

function ApprovalBox({ txn, wf, act }) {
  const [note, setNote] = useState('')
  const decide = (approved) => act(approved ? 'Approve' : 'Reject', () => api(`/approvals/${txn}/decision`, {
    method: 'POST', headers: { 'X-Operator-Token': OPERATOR_TOKEN }, body: { approved, note },
  }))
  return (
    <Alert severity="warning" icon={<Gavel />} sx={{ mt: 2 }}>
      <b>Pending human approval</b> — risk score {wf.approval.risk_score} crossed the threshold. The workflow is durably paused (waiting for external event <code>approval_decision</code>).
      <Stack direction="row" spacing={1} sx={{ mt: 1 }}>
        <TextField size="small" placeholder="Operator note (optional)" value={note} onChange={(e) => setNote(e.target.value)} />
        <Button variant="contained" color="success" onClick={() => decide(true)}>Approve</Button>
        <Button variant="contained" color="error" onClick={() => decide(false)}>Reject</Button>
      </Stack>
    </Alert>
  )
}

function RiskPanel({ sel, wf, inv, act, setInv, busy }) {
  const [sig, setSig] = useState(null)
  useEffect(() => { api(`/transactions/${sel}/risk`).then(setSig).catch(() => setSig(null)) }, [sel])
  const ap = wf?.approval
  return (
    <Grid container spacing={3}>
      <Grid size={{ xs: 12, md: 5 }}>
        <Typography variant="subtitle2">Rules-engine risk (drives the approval gate)</Typography>
        <Typography variant="h3" fontWeight={700} color={sig && sig.score >= sig.threshold ? 'error' : 'primary'}>{sig?.score ?? '—'}<Typography component="span" color="text.secondary"> / 100</Typography></Typography>
        <Typography variant="caption" color="text.secondary">approval threshold: {sig?.threshold}</Typography>
        <Stack spacing={1} sx={{ mt: 1 }}>
          {sig?.factors.map((f, i) => (
            <Box key={i} sx={{ p: 1, border: '1px solid #e7eaf3', borderRadius: 2 }}>
              <Typography variant="body2"><b>+{f.points}</b> {f.factor}</Typography>
              <Typography variant="caption" color="text.secondary">{f.evidence}</Typography>
            </Box>))}
        </Stack>
        <Divider sx={{ my: 2 }} />
        <Typography variant="subtitle2">Human approval decision</Typography>
        {ap ? <Chip label={`${ap.status}${ap.decided_by ? ' by ' + ap.decided_by : ''}`} color={ap.status === 'APPROVED' ? 'success' : ap.status === 'REJECTED' ? 'error' : 'warning'} />
          : <Typography variant="body2" color="text.secondary">Not required (score below threshold) — or workflow has not reached this step.</Typography>}
        {ap?.note && <Typography variant="caption" display="block">Note: {ap.note}</Typography>}
      </Grid>
      <Grid size={{ xs: 12, md: 7 }}>
        <Stack direction="row" alignItems="center" spacing={2}>
          <Typography variant="subtitle2">AI investigation (advisory only)</Typography>
          <Button size="small" variant="contained" startIcon={<SmartToy />} disabled={!!busy}
            onClick={() => act('Investigate', async () => setInv(await api(`/transactions/${sel}/investigate`, { method: 'POST' })))}>Investigate with agent</Button>
        </Stack>
        {inv ? (
          <Box sx={{ mt: 1.5 }}>
            <Stack direction="row" spacing={1} sx={{ mb: 1 }}>
              <Chip size="small" color={inv.llm_generated ? 'primary' : 'default'} label={inv.llm_generated ? `LLM-generated · ${inv.model}` : 'MOCK · deterministic template, no LLM'} />
              <Chip size="small" variant="outlined" label={inv.authority} />
            </Stack>
            {inv.warning && <Alert severity="warning" sx={{ mb: 1 }}>{inv.warning}</Alert>}
            <Typography variant="caption" color="text.secondary">Prompt: {inv.prompt}</Typography>
            <Box component="pre" sx={{ whiteSpace: 'pre-wrap', fontFamily: 'inherit', bgcolor: '#f8f9fc', p: 1.5, borderRadius: 2, mt: 1, fontSize: 13 }}>{inv.text}</Box>
          </Box>
        ) : <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>No investigation yet.</Typography>}
      </Grid>
    </Grid>
  )
}

function NewPayment({ open, onClose, onDone }) {
  const [f, setF] = useState({ customer_id: 'C-1001', amount: 25000, beneficiary: 'Vendor Alpha Pvt Ltd', beneficiary_known: false, international: false })
  const [err, setErr] = useState('')
  return (
    <Dialog open={open} onClose={onClose} fullWidth maxWidth="xs">
      <DialogTitle>New simulated payment</DialogTitle>
      <DialogContent><Stack spacing={2} sx={{ mt: 1 }}>
        <TextField select label="Customer" value={f.customer_id} onChange={(e) => setF({ ...f, customer_id: e.target.value })}>
          {['C-1001 Aarav Mehta', 'C-1002 Priya Nair', 'C-1003 Rohan Gupta (new)', 'C-1004 Meera Iyer (suspended)'].map((c) => <MenuItem key={c} value={c.split(' ')[0]}>{c}</MenuItem>)}
        </TextField>
        <TextField label="Amount (₹)" type="number" value={f.amount} onChange={(e) => setF({ ...f, amount: +e.target.value })} />
        <TextField label="Beneficiary" value={f.beneficiary} onChange={(e) => setF({ ...f, beneficiary: e.target.value })} />
        <TextField select label="Beneficiary previously paid?" value={f.beneficiary_known ? 'y' : 'n'} onChange={(e) => setF({ ...f, beneficiary_known: e.target.value === 'y' })}><MenuItem value="y">Yes</MenuItem><MenuItem value="n">No (new)</MenuItem></TextField>
        <TextField select label="International?" value={f.international ? 'y' : 'n'} onChange={(e) => setF({ ...f, international: e.target.value === 'y' })}><MenuItem value="n">No</MenuItem><MenuItem value="y">Yes</MenuItem></TextField>
        {err && <Alert severity="error">{err}</Alert>}
      </Stack></DialogContent>
      <DialogActions><Button onClick={onClose}>Cancel</Button>
        <Button variant="contained" onClick={async () => { try { const r = await api('/transactions', { method: 'POST', body: f }); onDone(r.id) } catch (e) { setErr(e.message) } }}>Create</Button></DialogActions>
    </Dialog>
  )
}
