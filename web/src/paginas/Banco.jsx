import { useState } from 'react'
import { fecha, get, patch, pesos, subir, textoPeriodo } from '../api.js'
import { Archivos, Aviso, Cargando, Chip, usaDatos } from '../comunes.jsx'

const ESTADOS = {
  conciliada: ['Conciliado', 'ok'], probable: ['Probable', 'info'], 'monto diferente': ['Monto diferente', 'aviso'],
  'sin factura': ['Sin CFDI', 'mal'], 'no requiere': ['No requiere CFDI', 'gris'], '': ['Sin revisar', 'gris'],
}

export default function Banco({ cli, periodo }) {
  const [datos, error, recargar] = usaDatos(() => get(`/api/clientes/${cli.id}/banco/${periodo}`), [cli.id, periodo])
  const [msg, setMsg] = useState(null)
  const [ocupado, setOcupado] = useState(false)
  const [filtro, setFiltro] = useState('')
  const sube = async ([archivo]) => {
    setOcupado(true)
    setMsg(null)
    try {
      const r = await subir(`/api/clientes/${cli.id}/banco/${periodo}`, { archivo })
      setMsg({ t: 'ok', m: `${r.movimientos} movimientos de ${textoPeriodo(periodo)}.` + (r.fuera_del_periodo ? ` ${r.fuera_del_periodo} eran de otro mes y se omitieron.` : '') })
      recargar()
    } catch (e) { setMsg({ t: 'error', m: e.message }) } finally { setOcupado(false) }
  }
  const marca = async (m, estado) => { await patch(`/api/clientes/${cli.id}/movimientos/${m.id}`, { estado, uuid: m.uuid, motivo: '' }); recargar() }
  if (error) return <Aviso tipo="error">{error}</Aviso>
  if (!datos) return <Cargando />
  const movs = datos.movimientos.filter(m => !filtro || m.estado === filtro)
  const r = datos.resumen || {}
  return (
    <>
      <div className="dos-col">
        <div className="tarjeta">
          <h2>Estado de cuenta de {textoPeriodo(periodo)}</h2>
          <Archivos alElegir={sube} ocupado={ocupado} multiple={false} acepta=".csv,.xlsx,.xls,.txt"
                    texto="Arrastra el estado de cuenta en CSV o Excel (exportado de la banca en línea)" />
          {msg && <Aviso tipo={msg.t}>{msg.m}</Aviso>}
          <p className="nota">Cruza cada cargo y abono contra las facturas PUE y los complementos de pago. Los PDF del banco se guardan en «Documentos» pero no se leen.</p>
        </div>
        <div className="tarjeta">
          <h2>Resultado</h2>
          {datos.movimientos.length === 0 ? <p className="nota">Aún no hay movimientos para este mes.</p> : (
            <div className="pestanas">
              <button className={filtro === '' ? 'activa' : ''} onClick={() => setFiltro('')}>Todos ({datos.movimientos.length})</button>
              {Object.entries(r).map(([k, n]) => <button key={k} className={filtro === k ? 'activa' : ''} onClick={() => setFiltro(k)}>{(ESTADOS[k] || [k])[0]} ({n})</button>)}
            </div>
          )}
          {datos.facturas_sin_movimiento?.length > 0 && (
            <p className="nota">{datos.facturas_sin_movimiento.length} factura(s) PUE del mes no aparecen en el banco: puede faltar otra cuenta o se pagaron en efectivo.</p>
          )}
        </div>
      </div>
      {movs.length > 0 && (
        <div className="tarjeta sin-relleno">
          <table className="tabla compacta">
            <thead><tr><th>Fecha</th><th>Descripción</th><th className="num">Cargo</th><th className="num">Abono</th><th>Resultado</th><th /></tr></thead>
            <tbody>
              {movs.map(m => {
                const [t, c] = ESTADOS[m.estado] || [m.estado, 'gris']
                return (
                  <tr key={m.id}>
                    <td>{fecha(m.fecha)}</td>
                    <td>{m.descripcion}{m.referencia && <><br /><small>{m.referencia}</small></>}</td>
                    <td className="num">{m.cargo ? pesos(m.cargo) : ''}</td><td className="num">{m.abono ? pesos(m.abono) : ''}</td>
                    <td><Chip clase={c}>{t}</Chip>{m.uuid && <><br /><span className="uuid">{m.uuid.slice(0, 8)}…</span></>}
                      {m.motivo && <><br /><small>{m.motivo}</small></>}</td>
                    <td className="acciones">
                      {m.estado === 'probable' || m.estado === 'monto diferente' ? <button className="btn sec chico" onClick={() => marca(m, 'conciliada')}>Confirmar</button> : null}
                      {m.estado === 'sin factura' && <button className="btn sec chico" onClick={() => marca(m, 'no requiere')}>No requiere</button>}
                      {m.manual ? <button className="btn sec chico" onClick={() => marca(m, '')}>Deshacer</button> : null}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}
    </>
  )
}
