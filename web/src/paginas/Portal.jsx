import { useState } from 'react'
import { ESTADO_OBL, del, diaSemana, get, pesos, post, textoPeriodo } from '../api.js'
import { Aviso, Campo, Cargando, Chip, Modal, usaDatos } from '../comunes.jsx'
import { ListaDocumentos, Mensajes, SubeDocumento } from './Documentos.jsx'

function CambiaContrasena({ alCerrar }) {
  const [f, setF] = useState({ actual: '', nueva: '' })
  const [msg, setMsg] = useState(null)
  const envia = async e => {
    e.preventDefault()
    try { await post('/api/yo/contrasena', f); setMsg({ t: 'ok', m: 'Contraseña cambiada.' }) } catch (err) { setMsg({ t: 'error', m: err.message }) }
  }
  return (
    <Modal titulo="Cambiar contraseña" alCerrar={alCerrar}>
      <form className="forma" onSubmit={envia}>
        <Campo etiqueta="Contraseña actual"><input type="password" value={f.actual} onChange={e => setF({ ...f, actual: e.target.value })} required autoComplete="current-password" /></Campo>
        <Campo etiqueta="Nueva contraseña" ayuda="Al menos 10 caracteres."><input type="password" minLength={10} value={f.nueva} onChange={e => setF({ ...f, nueva: e.target.value })} required autoComplete="new-password" /></Campo>
        {msg && <Aviso tipo={msg.t}>{msg.m}</Aviso>}
        <div className="botones"><button className="btn">Guardar</button><button type="button" className="btn sec" onClick={alCerrar}>Cerrar</button></div>
      </form>
    </Modal>
  )
}

export default function Portal({ yo, recargar }) {
  const [datos, error, recargarDatos] = usaDatos(() => get('/api/portal/resumen'), [])
  const [pestana, setPestana] = useState('inicio')
  const [subirPara, setSubirPara] = useState(null)
  const [clave, setClave] = useState(false)
  const [n, setN] = useState(0)
  const salir = async () => { await del('/api/sesion'); recargar() }
  if (error) return <div className="portal"><Aviso tipo="error">{error}</Aviso></div>
  if (!datos) return <div className="portal"><Cargando /></div>
  const cid = datos.cliente.id
  const ultimo = datos.periodos_cerrados[0]
  const pendientes = datos.obligaciones.filter(o => !['presentada', 'pagada', 'no_aplica'].includes(o.estado))
  const hoy = new Date().toISOString().slice(0, 7)
  return (
    <div className="portal">
      <header className="portal-cabeza">
        <div className="marca-portal" style={{ margin: 0 }}><img src="/icono.svg" alt="" width="40" height="40" />
          <div><b>{datos.cliente.nombre}</b><br /><small>{datos.cliente.rfc} · Tu contador: {datos.despacho.nombre}</small></div></div>
        <div className="botones"><button className="btn sec chico" onClick={() => setClave(true)}>Contraseña</button><button className="btn sec chico" onClick={salir}>Salir</button></div>
      </header>
      <div className="pestanas" role="tablist">
        {[['inicio', 'Inicio'], ['documentos', 'Mis documentos'], ['mensajes', `Mensajes${datos.mensajes_nuevos ? ` (${datos.mensajes_nuevos})` : ''}`]].map(([k, t]) =>
          <button key={k} role="tab" aria-selected={pestana === k} className={pestana === k ? 'activa' : ''} onClick={() => setPestana(k)}>{t}</button>)}
      </div>
      {pestana === 'inicio' && <>
        <div className="dos-col">
          <div className="tarjeta">
            <h2>{ultimo ? `Impuestos de ${textoPeriodo(ultimo.periodo)}` : 'Impuestos del mes'}</h2>
            {ultimo ? <>
              <p className="total-grande">{pesos(ultimo.resumen.total_a_pagar)}</p>
              <dl className="cifras">
                <dt>IVA</dt><dd>{pesos(ultimo.resumen.iva_a_cargo)}</dd><dt>ISR</dt><dd>{pesos(ultimo.resumen.isr_a_cargo)}</dd>
              </dl>
              <p className="nota">Tu contador te mandará la línea de captura; aparecerá en «Mis documentos».</p>
            </> : <p className="nota">Tu contador aún no cierra el cálculo de este mes.</p>}
          </div>
          <div className="tarjeta">
            <h2>Lo que nos falta de ti</h2>
            {datos.solicitudes.length === 0 ? <p className="nota">Nada pendiente. ¡Gracias!</p> : (
              <table className="tabla compacta"><tbody>
                {datos.solicitudes.map(s => <tr key={s.id}><td>{s.titulo}{s.vence && <><br /><small>de preferencia antes del {diaSemana(s.vence)}</small></>}</td>
                  <td className="acciones"><button className="btn chico" onClick={() => setSubirPara(s)}>Subir</button></td></tr>)}
              </tbody></table>
            )}
          </div>
        </div>
        <div className="tarjeta sin-relleno">
          <h2 style={{ padding: '1rem 1.2rem 0' }}>Tus obligaciones</h2>
          <table className="tabla compacta"><tbody>
            {datos.obligaciones.map(o => (
              <tr key={o.clave + o.periodo}><td>{o.nombre}<br /><small>{o.periodo_texto}</small></td><td>vence {diaSemana(o.vence)}</td>
                <td><Chip clase={ESTADO_OBL[o.estado].c}>{ESTADO_OBL[o.estado].t}</Chip></td></tr>
            ))}
          </tbody></table>
          {pendientes.length === 0 && <p className="nota" style={{ padding: '0 1.2rem 1rem' }}>Todo al corriente.</p>}
        </div>
        {datos.periodos_cerrados.length > 1 && (
          <div className="tarjeta sin-relleno">
            <h2 style={{ padding: '1rem 1.2rem 0' }}>Meses anteriores</h2>
            <table className="tabla compacta"><tbody>
              {datos.periodos_cerrados.map(p => <tr key={p.periodo}><td style={{ textTransform: 'capitalize' }}>{textoPeriodo(p.periodo)}</td>
                <td className="num">IVA {pesos(p.resumen.iva_a_cargo)}</td><td className="num">ISR {pesos(p.resumen.isr_a_cargo)}</td>
                <td className="num"><b>{pesos(p.resumen.total_a_pagar)}</b></td></tr>)}
            </tbody></table>
          </div>
        )}
      </>}
      {pestana === 'documentos' && <>
        <div className="tarjeta"><h2>Subir documentos</h2><SubeDocumento cid={cid} periodo={hoy} soyCliente alSubir={() => { setN(n + 1); recargarDatos() }} /></div>
        <ListaDocumentos key={n} cid={cid} soyCliente />
      </>}
      {pestana === 'mensajes' && <Mensajes cid={cid} soyCliente />}
      {subirPara && (
        <Modal titulo={subirPara.titulo} alCerrar={() => setSubirPara(null)}>
          <SubeDocumento cid={cid} periodo={subirPara.periodo || hoy} soyCliente solicitud={subirPara}
                         alSubir={() => { setSubirPara(null); recargarDatos() }} />
        </Modal>
      )}
      {clave && <CambiaContrasena alCerrar={() => setClave(false)} />}
    </div>
  )
}
