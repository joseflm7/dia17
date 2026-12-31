import { useState } from 'react'
import { ESTADO_OBL, diaSemana, get, hoyISO, put, textoPeriodo } from '../api.js'
import { Aviso, Cargando, Chip, Periodo, usaDatos } from '../comunes.jsx'

const SEMANA = ['Lun', 'Mar', 'Mié', 'Jue', 'Vie', 'Sáb', 'Dom']

export function SelectorEstado({ o, cid, alCambiar }) {
  const [ocupado, setOcupado] = useState(false)
  const cambia = async e => {
    setOcupado(true)
    try { await put(`/api/clientes/${cid}/obligaciones/${o.clave}/${o.periodo}`, { estado: e.target.value, monto: o.monto ?? null }); alCambiar?.() }
    finally { setOcupado(false) }
  }
  return (
    <select value={o.estado} onChange={cambia} disabled={ocupado} aria-label={`Estado de ${o.nombre}`} style={{ minHeight: 34, padding: '.25rem .5rem', width: 'auto' }}>
      {Object.entries(ESTADO_OBL).map(([k, v]) => <option key={k} value={k}>{v.t}</option>)}
    </select>
  )
}

export default function Calendario() {
  const [mes, setMes] = useState(hoyISO().slice(0, 7))
  const [sel, setSel] = useState(null)
  const [soloPend, setSoloPend] = useState(false)
  const [datos, error, recargar] = usaDatos(() => get(`/api/calendario?mes=${mes}`), [mes])
  if (error) return <Aviso tipo="error">{error}</Aviso>
  if (!datos) return <Cargando />
  const [a, m] = mes.split('-').map(Number)
  const primero = new Date(a, m - 1, 1)
  const hueco = (primero.getDay() + 6) % 7
  const dias = new Date(a, m, 0).getDate()
  const porDia = {}
  for (const e of datos.eventos) (porDia[e.vence] ||= []).push(e)
  const inh = Object.fromEntries(datos.inhabiles.map(x => [x.fecha, x.motivo]))
  const celdas = [...Array(hueco).fill(null), ...Array.from({ length: dias }, (_, i) => `${mes}-${String(i + 1).padStart(2, '0')}`)]
  const hecho = e => ['presentada', 'pagada', 'no_aplica'].includes(e.estado)
  let lista = sel ? porDia[sel] || [] : datos.eventos
  if (soloPend) lista = lista.filter(e => !hecho(e))
  return (
    <>
      <div className="titulo-pagina">
        <div><h1>Calendario</h1><p className="sub">Lo que vence en {textoPeriodo(mes)} para toda la cartera. Si el plazo cae en día inhábil ya está recorrido.</p></div>
        <Periodo valor={mes} cambia={x => { setMes(x); setSel(null) }} />
      </div>
      <div className="dos-col">
        <div className="tarjeta">
          <div className="cal-mes">
            {SEMANA.map(d => <div key={d} className="cal-cab">{d}</div>)}
            {celdas.map((f, i) => {
              if (!f) return <div key={'h' + i} className="cal-dia fuera" />
              const ev = porDia[f] || []
              const pend = ev.filter(e => !hecho(e))
              const venc = ev.filter(e => e.vencida)
              const finde = [5, 6].includes((new Date(f + 'T12:00').getDay() + 6) % 7)
              return (
                <button key={f} className={`cal-dia ${inh[f] || finde ? 'inhabil' : ''} ${f === datos.hoy ? 'hoy' : ''} ${sel === f ? 'sel' : ''}`}
                        onClick={() => setSel(sel === f ? null : f)} aria-label={`${diaSemana(f)}: ${ev.length} vencimientos`}>
                  <span className="d">{+f.slice(8)}</span>
                  {inh[f] && <small>{inh[f]}</small>}
                  {ev.length > 0 && <span className={`cuenta-ev ${venc.length ? 'ev-mal' : pend.length ? 'ev-pend' : 'ev-ok'}`}>
                    {pend.length ? `${pend.length} pendiente${pend.length > 1 ? 's' : ''}` : `${ev.length} listo${ev.length > 1 ? 's' : ''}`}</span>}
                </button>
              )
            })}
          </div>
        </div>
        <div className="tarjeta sin-relleno">
          <div className="botones" style={{ padding: '.8rem 1rem', justifyContent: 'space-between' }}>
            <b>{sel ? diaSemana(sel) : `Todo ${textoPeriodo(mes)}`} · {lista.length}</b>
            <label className="check"><input type="checkbox" checked={soloPend} onChange={e => setSoloPend(e.target.checked)} />Solo pendientes</label>
          </div>
          <table className="tabla compacta">
            <tbody>
              {lista.map(e => (
                <tr key={e.cliente_id + e.clave + e.periodo}>
                  <td><a href={`#/cliente/${e.cliente_id}?pestana=obligaciones`}><b>{e.cliente}</b></a><br />
                    <small>{e.nombre} · {e.periodo_texto}</small>
                    {e.recorrida && <><br /><small>Vence {diaSemana(e.vence)} (se recorrió del {+e.vence_original.slice(8)})</small></>}</td>
                  <td className="acciones">{e.vencida && <Chip clase="mal">Vencida</Chip>}
                    <SelectorEstado o={e} cid={e.cliente_id} alCambiar={recargar} /></td>
                </tr>
              ))}
              {lista.length === 0 && <tr><td className="vacio">Nada {soloPend ? 'pendiente' : 'que vencer'} {sel ? 'este día' : 'este mes'}.</td></tr>}
            </tbody>
          </table>
        </div>
      </div>
    </>
  )
}
