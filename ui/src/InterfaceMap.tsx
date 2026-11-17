import { useEffect, useRef, useState } from 'react'
import './vendor/charts.js'
import { Pill } from './components'
import { label, interfaceKey, number } from './derive'
import type { MapResult } from './derive'
import type { PackageRecord } from './types'

function FaultBar({ result, limit }: { result: number; limit: number }) {
  // The 90% line is Interlock's screening margin, not a standard requirement.
  const ref = useRef<HTMLDivElement>(null)
  const max = Math.max(result, limit) * 1.18
  useEffect(() => {
    if (ref.current) window.Charts.bullet(ref.current, [{ label: 'Screened current', value: result, target: limit, tolerance: Infinity }], { max, format: number })
  }, [result, limit, max])
  return <div className="fault-bar"><div ref={ref} /><span className="pass-marker" style={{ left: `${limit * .9 / max * 100}%` }} /></div>
}
/** Directed topology, with a separate selectable lane for each screening rule. */
export default function InterfaceMap({ rows, records, selected, select }: { rows: MapResult[]; records: PackageRecord[]; selected?: string; select: (key: string) => void }) {
  const [phone, setPhone] = useState(() => matchMedia('(max-width:640px)').matches)
  useEffect(() => { const mq = matchMedia('(max-width:640px)'); const change = () => setPhone(mq.matches); mq.addEventListener('change', change); return () => mq.removeEventListener('change', change) }, [])
  const packageType = (name: string) => {
    const type = records.find(record => record.package === name)?.type
    return type === 'ats' ? label(type) : type
  }
  if (phone) {
    const connections = [...new Set(rows.map(row => `${row.from_package}->${row.to_package}`))]
    return <div className="map-list">{connections.map(connection => {
      const rules = rows.filter(row => `${row.from_package}->${row.to_package}` === connection)
      const first = rules[0]
      const name = (packageName: string) => `${packageName} ${packageType(packageName) ?? ''}`.trim()
      return <section className="stack" key={connection}><h3>{name(first.from_package)} → {name(first.to_package)}</h3>{rules.map(row => <button className="edge-button map-list-row" key={interfaceKey(row)} aria-pressed={selected === interfaceKey(row)} onClick={() => select(interfaceKey(row))}><span className="inline spread"><span>{label(row.rule)}</span><Pill value={row.state} /></span><span className="muted small">{row.result == null ? 'See calculation and inputs' : `${number(row.result)} / ${number(row.limit)}${['fault_duty', 'generator_ats'].includes(row.rule) ? ' kA' : ''}`}{row.revision && ` · ${row.revision}`}</span></button>)}</section>
    })}<p className="muted small">Screening only · a person decides</p></div>
  }
  const names = [...new Set(rows.flatMap(row => [row.from_package, row.to_package]))]
  const rank = new Map(names.map(name => [name, 0]))
  const incoming = new Map(names.map(name => [name, new Set(rows.filter(row => row.to_package === name).map(row => row.from_package)).size]))
  const queue = names.filter(name => incoming.get(name) === 0)
  for (let i = 0; i < queue.length; i++) for (const target of new Set(rows.filter(row => row.from_package === queue[i]).map(row => row.to_package))) {
    rank.set(target, Math.max(rank.get(target) ?? 0, (rank.get(queue[i]) ?? 0) + 1))
    incoming.set(target, (incoming.get(target) ?? 1) - 1)
    if (incoming.get(target) === 0) queue.push(target)
  }
  const columns = Math.max(...rank.values(), 1) + 1
  const nodeWidth = 160
  const spacing = 490
  const width = (columns - 1) * spacing + nodeWidth + 32
  const height = Math.max(300, rows.length * 112 + 20, names.length * 44)
  const position = (name: string) => {
    const peers = names.filter(item => rank.get(item) === rank.get(name))
    return { x: 16 + (rank.get(name) ?? 0) * spacing, y: height / (peers.length + 1) * (peers.indexOf(name) + 1) - 28 }
  }
  return <>
    <div className="map-frame"><svg className="interface-map" viewBox={`0 0 ${width} ${height}`} aria-label="Package connections and latest interface screening" role="group">
      {rows.map((row, index) => {
        const start = position(row.from_package), end = position(row.to_package)
        const x = (start.x + nodeWidth + end.x) / 2
        const y = 50 + index * 112
        const key = interfaceKey(row)
        const pillWidth = row.state === 'PASS' ? 46 : row.state === 'INVESTIGATE' ? 96 : 116
        return <g key={key}>
          <path className="map-edge" d={`M${start.x + nodeWidth},${start.y + 28} H${x - 90} V${y} H${x + 90} V${end.y + 28} H${end.x}`} />
          <g className="edge-button" role="button" tabIndex={0} aria-label={`${label(row.rule)}: ${row.from_package} to ${row.to_package}, ${row.state}, ${row.result == null ? 'no numeric result' : `${row.result} against ${row.limit}`}`} aria-pressed={selected === key} onClick={() => select(key)} onKeyDown={event => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); select(key) } }}>
            <rect className="edge-hit" x={x - 136} y={y - 34} width={272} height={100} rx={6} />
            <text className="map-label" x={x - 124} y={y - 15}>{label(row.rule)}</text>
            <g className={`map-pill ${row.state}`} transform={`translate(${x + 124 - pillWidth},${y - 30})`}><rect width={pillWidth} height={20} rx={4} /><text x={pillWidth / 2} y={14} textAnchor="middle">{row.state}</text></g>
            {['fault_duty', 'generator_ats'].includes(row.rule) && row.result != null && row.limit != null && row.limit > 0 ? <>
              <foreignObject x={x - 124} y={y + 3} width={120} height={24}><FaultBar result={row.result} limit={row.limit} /></foreignObject>
              <text className="map-label" x={x + 12} y={y + 17}>{number(row.result)} / {number(row.limit)} kA</text>
            </> : <text className="map-label" x={x - 124} y={y + 17}>{row.result == null ? 'See calculation and inputs' : `${number(row.result)} / ${number(row.limit)}`}</text>}
            <foreignObject x={x - 124} y={y + 28} width={248} height={40}><p className="map-revision">{row.revision}</p></foreignObject>
            <title>{row.revision}</title>
          </g>
        </g>
      })}
      {names.map(name => { const { x, y } = position(name); return <g key={name}><rect className="map-node" x={x} y={y} width={nodeWidth} height={56} rx={8} /><text className="map-title" x={x + 12} y={y + 23}>{name.length > 18 ? `${name.slice(0, 16)}…` : name}</text><text className="map-type" x={x + 12} y={y + 42}>{packageType(name) ?? 'Type not supplied'}</text><title>{name}</title></g> })}
    </svg></div>
    <div className="map-key"><span><i className="key-tick" />Rating</span><span><i className="key-tick key-pass" />90% PASS line</span><span>Screening only · a person decides</span></div>
  </>
}
