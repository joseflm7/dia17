import { useMemo, useState } from 'react'
import { get, pesos, post, textoPeriodo } from '../api.js'
import { Aviso, Campo, Cargando, Chip, Kpi, Modal, Periodo, usaDatos } from '../comunes.jsx'
import { ir } from '../App.jsx'

const PAPEL = { cerrado: ['Cerrado', 'ok'], abierto: ['En revisión', 'info'], sin_abrir: ['Sin abrir', 'gris'] }

export function NuevoCliente({ alCerrar, alCrear }) {
  const [cat] = usaDatos(() => get('/api/catalogos'), [])
  const [f, setF] = useState({ rfc: '', nombre: '', regimen: '601', tiene_empleados: false, coeficiente_utilidad: '', telefono: '',
                               contacto: '', correo: '', honorarios: '' })
  const [error, setError] = useState('')
  const cambia = k => e => setF({ ...f, [k]: e.target.type === 'checkbox' ? e.target.checked : e.target.value })
  const rfc = f.rfc.trim().toUpperCase()
  const tipo = rfc.length === 12 ? 'PM' : rfc.length === 13 ? 'PF' : ''
  const regimenes = (cat?.regimenes || []).filter(r => !tipo || r.tipo.includes(tipo))
  const envia = async e => {
    e.preventDefault()
    setError('')
    try {
      const r = await post('/api/clientes', { ...f, rfc, coeficiente_utilidad: +f.coeficiente_utilidad || 0, honorarios: +f.honorarios || 0 })
      alCrear(r.id)
    } catch (err) { setError(err.message) }
  }
  return (
    <Modal titulo="Nuevo cliente" alCerrar={alCerrar} ancho={620}>
      <form className="forma" onSubmit={envia}>
        <div className="rejilla2">
          <Campo etiqueta="RFC" ayuda={tipo ? (tipo === 'PM' ? 'Persona moral' : 'Persona física') : '12 caracteres moral, 13 física'}>
            <input value={f.rfc} onChange={cambia('rfc')} required maxLength={13} style={{ textTransform: 'uppercase' }} /></Campo>
          <Campo etiqueta="Régimen">
            <select value={f.regimen} onChange={cambia('regimen')}>
              {regimenes.map(r => <option key={r.clave} value={r.clave}>{r.clave} · {r.nombre}</option>)}
            </select></Campo>
        </div>
        <Campo etiqueta="Nombre o razón social"><input value={f.nombre} onChange={cambia('nombre')} required /></Campo>
        <label className="check"><input type="checkbox" checked={f.tiene_empleados} onChange={cambia('tiene_empleados')} />Tiene trabajadores (agrega IMSS, INFONAVIT, nómina y PTU)</label>
        {(f.regimen === '601' || f.regimen === '603') && (
          <Campo etiqueta="Coeficiente de utilidad" ayuda="Sale de la declaración anual del ejercicio anterior. Puedes capturarlo después.">
            <input type="number" step="0.0001" min="0" max="1" value={f.coeficiente_utilidad} onChange={cambia('coeficiente_utilidad')} /></Campo>
        )}
        <div className="rejilla3">
          <Campo etiqueta="Contacto"><input value={f.contacto} onChange={cambia('contacto')} /></Campo>
          <Campo etiqueta="WhatsApp" ayuda="10 dígitos"><input value={f.telefono} onChange={cambia('telefono')} inputMode="tel" /></Campo>
          <Campo etiqueta="Honorarios al mes"><input type="number" min="0" value={f.honorarios} onChange={cambia('honorarios')} /></Campo>
        </div>
        <p className="nota">Las obligaciones se sugieren según el régimen; las puedes ajustar en «Datos» del cliente.</p>
        <Aviso tipo="error">{error}</Aviso>
        <div className="botones"><button className="btn">Agregar cliente</button><button type="button" className="btn sec" onClick={alCerrar}>Cancelar</button></div>
      </form>
    </Modal>
  )
}

function Puntos({ obligaciones }) {
  return (
    <span className="puntos" aria-hidden="true">
      {obligaciones.map(o => <i key={o.clave + o.periodo} title={`${o.nombre}: ${o.estado}`}
                              className={['presentada', 'pagada', 'no_aplica'].includes(o.estado) ? 'p-ok' : o.vencida ? 'p-mal' : 'p-pend'} />)}
    </span>
  )
}

export default function Cartera({ params }) {
  const [periodo, setPeriodo] = useState(params.periodo || null)
  const [datos, error, recargar] = usaDatos(() => get('/api/clientes' + (periodo ? `?periodo=${periodo}` : '')), [periodo])
  const [nuevo, setNuevo] = useState(false)
  const [q, setQ] = useState('')
  const [filtro, setFiltro] = useState('todos')
  const p = periodo || datos?.periodo
  const activos = useMemo(() => (datos?.clientes || []).filter(c => c.activo), [datos])
  const lista = activos.filter(c => {
    if (q && !(c.nombre + c.rfc).toLowerCase().includes(q.toLowerCase())) return false
    if (filtro === 'vencidas') return c.estado.vencidas > 0
    if (filtro === 'abiertos') return c.estado.papel !== 'cerrado'
    if (filtro === 'docs') return c.estado.documentos_pendientes > 0
    return true
  })
  if (error) return <Aviso tipo="error">{error}</Aviso>
  if (!datos) return <Cargando />
  const tot = activos.reduce((a, c) => ({
    vencidas: a.vencidas + c.estado.vencidas, cerrados: a.cerrados + (c.estado.papel === 'cerrado' ? 1 : 0),
    hechas: a.hechas + c.estado.obligaciones_hechas, total: a.total + c.estado.obligaciones_total,
    pagar: a.pagar + (c.estado.resumen?.total_a_pagar || 0), errores: a.errores + (c.estado.resumen?.errores || 0),
    docs: a.docs + c.estado.documentos_pendientes,
  }), { vencidas: 0, cerrados: 0, hechas: 0, total: 0, pagar: 0, errores: 0, docs: 0 })
  return (
    <>
      <div className="titulo-pagina">
        <div><h1>Cartera</h1><p className="sub">Cómo va cada cliente con el cierre de {textoPeriodo(p)}.</p></div>
        <div className="botones"><Periodo valor={p} cambia={setPeriodo} /><button className="btn" onClick={() => setNuevo(true)}>Nuevo cliente</button></div>
      </div>
      {activos.length === 0 ? (
        <div className="tarjeta vacio-grande">
          <h2>Agrega tu primer cliente</h2>
          <p>Con su RFC y régimen armamos su calendario de obligaciones. Luego carga su e.firma para que Día 17 descargue sus facturas del SAT.</p>
          <button className="btn" onClick={() => setNuevo(true)}>Agregar cliente</button>
        </div>
      ) : <>
        <div className="kpis">
          <Kpi n={activos.length} texto="clientes activos" />
          <Kpi n={`${tot.hechas}/${tot.total}`} texto="obligaciones cumplidas" />
          <Kpi n={tot.vencidas} texto="obligaciones vencidas" clase={tot.vencidas ? 'kpi-mal' : ''} />
          <Kpi n={`${tot.cerrados}/${activos.length}`} texto="papeles de trabajo cerrados" />
          <Kpi n={tot.errores} texto="errores detectados en CFDI" clase={tot.errores ? 'kpi-aviso' : ''} />
          <Kpi n={pesos(tot.pagar)} texto="impuestos estimados de la cartera" />
        </div>
        <div className="filtros">
          <input type="search" placeholder="Buscar por nombre o RFC" value={q} onChange={e => setQ(e.target.value)} aria-label="Buscar cliente" />
          <div className="pestanas" style={{ margin: 0 }}>
            {[['todos', 'Todos'], ['vencidas', `Con vencidas (${activos.filter(c => c.estado.vencidas).length})`],
              ['abiertos', 'Papel sin cerrar'], ['docs', `Esperando documentos (${activos.filter(c => c.estado.documentos_pendientes).length})`]].map(([k, t]) =>
              <button key={k} className={filtro === k ? 'activa' : ''} onClick={() => setFiltro(k)}>{t}</button>)}
          </div>
        </div>
        <div className="tarjeta sin-relleno">
          <table className="tabla cartera">
            <thead><tr><th>Cliente</th><th>CFDI del mes</th><th>Obligaciones</th><th>Papel de trabajo</th><th className="num">A pagar</th><th>Pendientes</th></tr></thead>
            <tbody>
              {lista.map(c => {
                const e = c.estado
                return (
                  <tr key={c.id} className="clic" onClick={() => ir(`cliente/${c.id}`, { periodo: p })}>
                    <td><a className="cliente-celda" href={`#/cliente/${c.id}?periodo=${p}`} onClick={ev => ev.stopPropagation()}>
                      <b>{c.nombre}</b><small>{c.rfc} · {c.regimen}{c.responsable ? ` · ${c.responsable}` : ''}</small></a></td>
                    <td><small>{e.emitidos} emitidos<br />{e.recibidos} recibidos</small></td>
                    <td><div className="progreso"><Puntos obligaciones={e.obligaciones} />{e.obligaciones_hechas}/{e.obligaciones_total}</div>
                      {e.vencidas > 0 && <Chip clase="mal">{e.vencidas} vencida{e.vencidas > 1 ? 's' : ''}</Chip>}</td>
                    <td><Chip clase={PAPEL[e.papel][1]}>{PAPEL[e.papel][0]}</Chip>
                      {e.resumen?.errores > 0 && <Chip clase="mal">{e.resumen.errores} error{e.resumen.errores > 1 ? 'es' : ''}</Chip>}
                      {e.resumen?.advertencias > 0 && <Chip clase="aviso">{e.resumen.advertencias} aviso{e.resumen.advertencias > 1 ? 's' : ''}</Chip>}</td>
                    <td className="num">{e.resumen?.total_a_pagar !== undefined ? pesos(e.resumen.total_a_pagar) : '—'}</td>
                    <td>
                      {e.documentos_pendientes > 0 && <Chip clase="aviso">{e.documentos_pendientes} documento{e.documentos_pendientes > 1 ? 's' : ''}</Chip>}
                      {!e.efirma && <Chip>Sin e.firma</Chip>}
                      {e.efirma?.por_vencer && <Chip clase="mal">e.firma por vencer</Chip>}
                      {e.ultima_descarga?.estado === 'error' && <Chip clase="mal">Descarga con error</Chip>}
                    </td>
                  </tr>
                )
              })}
              {lista.length === 0 && <tr><td colSpan="6" className="vacio">Ningún cliente coincide con el filtro.</td></tr>}
            </tbody>
          </table>
        </div>
      </>}
      {nuevo && <NuevoCliente alCerrar={() => setNuevo(false)} alCrear={id => { setNuevo(false); recargar(); ir(`cliente/${id}`, { pestana: 'efirma' }) }} />}
    </>
  )
}
