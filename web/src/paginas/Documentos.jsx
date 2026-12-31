import { useState } from 'react'
import { del, fechaHora, get, patch, post, subir, tamano, textoPeriodo } from '../api.js'
import { Archivos, Aviso, Campo, Cargando, Chip, Modal, usaDatos } from '../comunes.jsx'

export const CATEGORIAS = {
  estado_cuenta: 'Estado de cuenta', acuse: 'Acuse de declaración', linea_captura: 'Línea de captura', opinion: 'Opinión de cumplimiento',
  constancia: 'Constancia de situación fiscal', papel: 'Papel de trabajo', reporte: 'Reporte mensual', contrato: 'Contrato',
  factura: 'Facturas (XML/PDF)', otro: 'Otro',
}

export function Mensajes({ cid, soyCliente }) {
  const [lista, , recargar] = usaDatos(() => get(`/api/clientes/${cid}/mensajes`), [cid])
  const [texto, setTexto] = useState('')
  const manda = async e => { e.preventDefault(); if (!texto.trim()) return; await post(`/api/clientes/${cid}/mensajes`, { texto }); setTexto(''); recargar() }
  return (
    <div className="tarjeta">
      <h2>Mensajes</h2>
      <div className="burbujas">
        {(lista || []).map(m => <div key={m.id} className={`burbuja ${!!m.de_cliente === !!soyCliente ? 'mia' : ''}`}>{m.texto}<small>{m.autor} · {fechaHora(m.creado)}</small></div>)}
        {lista && lista.length === 0 && <p className="nota">Sin mensajes todavía.</p>}
      </div>
      <form className="botones" onSubmit={manda} style={{ marginTop: '.6rem' }}>
        <input value={texto} onChange={e => setTexto(e.target.value)} placeholder="Escribe un mensaje" aria-label="Mensaje" style={{ flex: 1 }} />
        <button className="btn">Enviar</button>
      </form>
    </div>
  )
}

export function ListaDocumentos({ cid, soyCliente, recargarAlgo }) {
  const [docs, error, recargar] = usaDatos(() => get(`/api/clientes/${cid}/documentos`), [cid])
  const borra = async d => { if (confirm(`¿Borrar «${d.nombre}»?`)) { await del(`/api/clientes/${cid}/documentos/${d.id}`); recargar() } }
  if (error) return <Aviso tipo="error">{error}</Aviso>
  if (!docs) return <Cargando />
  return (
    <div className="tarjeta sin-relleno">
      <table className="tabla compacta">
        <thead><tr><th>Documento</th><th>Tipo</th><th>Periodo</th><th>Subió</th><th /></tr></thead>
        <tbody>
          {docs.map(d => (
            <tr key={d.id}>
              <td><b>{d.nombre}</b><br /><small>{tamano(d.tamano)}</small></td>
              <td>{CATEGORIAS[d.categoria] || d.categoria}{!soyCliente && !d.visible_cliente && <><br /><Chip>Solo despacho</Chip></>}</td>
              <td>{textoPeriodo(d.periodo)}</td>
              <td>{d.subido_por_cliente ? 'Cliente' : d.subido_por}<br /><small>{fechaHora(d.subido)}</small></td>
              <td className="acciones"><a className="btn sec chico" href={`/api/clientes/${cid}/documentos/${d.id}`} download>Bajar</a>
                {!soyCliente && <button className="btn sec chico" onClick={() => borra(d)}>Borrar</button>}</td>
            </tr>
          ))}
          {docs.length === 0 && <tr><td colSpan="5" className="vacio">No hay documentos.</td></tr>}
        </tbody>
      </table>
    </div>
  )
}

function SubeDocumento({ cid, periodo, alSubir, soyCliente, solicitud }) {
  const [cat, setCat] = useState(solicitud ? 'estado_cuenta' : 'otro')
  const [per, setPer] = useState(periodo)
  const [visible, setVisible] = useState(true)
  const [msg, setMsg] = useState(null)
  const [ocupado, setOcupado] = useState(false)
  const sube = async archivos => {
    setOcupado(true)
    try {
      for (const archivo of archivos) await subir(`/api/clientes/${cid}/documentos`, { archivo, categoria: cat, periodo: per, visible, solicitud_id: solicitud?.id })
      setMsg({ t: 'ok', m: `${archivos.length} archivo(s) guardado(s).` })
      alSubir?.()
    } catch (e) { setMsg({ t: 'error', m: e.message }) } finally { setOcupado(false) }
  }
  return (
    <div className="forma">
      <div className="rejilla2">
        <Campo etiqueta="Tipo de documento"><select value={cat} onChange={e => setCat(e.target.value)}>
          {Object.entries(CATEGORIAS).filter(([k]) => !soyCliente || ['estado_cuenta', 'factura', 'contrato', 'constancia', 'otro'].includes(k))
            .map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></Campo>
        <Campo etiqueta="Periodo"><input type="month" value={per} onChange={e => setPer(e.target.value)} /></Campo>
      </div>
      {!soyCliente && <label className="check"><input type="checkbox" checked={visible} onChange={e => setVisible(e.target.checked)} />El cliente lo puede ver en su portal</label>}
      <Archivos alElegir={sube} ocupado={ocupado} texto={cat === 'factura' ? 'Arrastra los XML o un ZIP; se agregan a sus comprobantes' : 'Arrastra los archivos aquí'} />
      {msg && <Aviso tipo={msg.t}>{msg.m}</Aviso>}
    </div>
  )
}

export { SubeDocumento }

function Portal({ cli, recargar }) {
  const [f, setF] = useState({ nombre: cli.contacto || '', correo: cli.correo || '' })
  const [nuevo, setNuevo] = useState(null)
  const [error, setError] = useState('')
  const da = async e => {
    e.preventDefault()
    setError('')
    try { setNuevo(await post(`/api/clientes/${cli.id}/portal`, f)); recargar() } catch (err) { setError(err.message) }
  }
  const quita = async u => { await post(`/api/clientes/${cli.id}/portal/${u.id}/desactivar`); recargar() }
  const enlace = window.location.origin
  return (
    <div className="tarjeta">
      <h2>Acceso al portal del cliente</h2>
      <p className="nota">Tu cliente entra a {enlace} con su correo: ve sus obligaciones, lo que debe pagar, sube estados de cuenta y te escribe.</p>
      {cli.portal.length > 0 && <ul className="lista">{cli.portal.map(u => <li key={u.id}>{u.nombre} · {u.correo} {u.activo ? <button className="enlace" onClick={() => quita(u)}>quitar acceso</button> : <Chip>Sin acceso</Chip>}</li>)}</ul>}
      <form className="forma" onSubmit={da} style={{ marginTop: '.6rem' }}>
        <div className="rejilla2">
          <Campo etiqueta="Nombre"><input value={f.nombre} onChange={e => setF({ ...f, nombre: e.target.value })} required /></Campo>
          <Campo etiqueta="Correo"><input type="email" value={f.correo} onChange={e => setF({ ...f, correo: e.target.value })} required /></Campo>
        </div>
        <Aviso tipo="error">{error}</Aviso>
        <div className="botones"><button className="btn sec">Dar acceso</button></div>
      </form>
      {nuevo && (
        <Modal titulo="Acceso creado" alCerrar={() => setNuevo(null)}>
          <p>Comparte estos datos con tu cliente por un medio seguro. La contraseña temporal no se vuelve a mostrar; pídele que la cambie al entrar.</p>
          <dl className="cifras"><dt>Dirección</dt><dd>{enlace}</dd><dt>Correo</dt><dd>{nuevo.correo}</dd><dt>Contraseña temporal</dt><dd className="mono">{nuevo.contrasena_temporal}</dd></dl>
          <div className="botones" style={{ marginTop: '.8rem' }}><button className="btn" onClick={() => setNuevo(null)}>Listo</button></div>
        </Modal>
      )}
    </div>
  )
}

export default function Documentos({ cli, periodo, recargarCliente }) {
  const [sols, , recargarSol] = usaDatos(() => get(`/api/clientes/${cli.id}/solicitudes`), [cli.id])
  const [titulo, setTitulo] = useState('')
  const [n, setN] = useState(0)
  const pide = async e => { e.preventDefault(); if (!titulo.trim()) return; await post(`/api/clientes/${cli.id}/solicitudes`, { titulo, periodo }); setTitulo(''); recargarSol() }
  const paquete = async () => { await post(`/api/clientes/${cli.id}/solicitudes/paquete-mensual?periodo=${periodo}`); recargarSol() }
  const cambia = async (s, estado) => { await patch(`/api/clientes/${cli.id}/solicitudes/${s.id}`, { estado }); recargarSol() }
  return (
    <>
      <div className="dos-col">
        <div>
          <div className="tarjeta">
            <h2>Documentos que le pedimos</h2>
            <table className="tabla compacta"><tbody>
              {(sols || []).map(s => (
                <tr key={s.id}><td>{s.titulo}<br /><small>{s.vence ? `para el ${s.vence}` : ''} · pidió {s.creada_por}</small></td>
                  <td className="acciones">{s.estado === 'recibida' ? <Chip clase="ok">Recibido</Chip> : <>
                    <Chip clase="aviso">Pendiente</Chip><button className="enlace" onClick={() => cambia(s, 'recibida')}>Ya llegó</button>{' '}
                    <button className="enlace" onClick={() => cambia(s, 'cancelada')}>Quitar</button></>}</td></tr>
              ))}
              {sols && sols.length === 0 && <tr><td className="vacio">No hay solicitudes.</td></tr>}
            </tbody></table>
            <form className="botones" onSubmit={pide} style={{ marginTop: '.6rem' }}>
              <input value={titulo} onChange={e => setTitulo(e.target.value)} placeholder="¿Qué documento necesitas?" style={{ flex: 1 }} aria-label="Documento a pedir" />
              <button className="btn sec">Pedir</button>
            </form>
            <button className="enlace" style={{ marginTop: '.5rem' }} onClick={paquete}>Pedir lo de cada mes ({textoPeriodo(periodo)})</button>
          </div>
          <div className="tarjeta"><h2>Guardar un documento</h2><SubeDocumento cid={cli.id} periodo={periodo} alSubir={() => setN(n + 1)} /></div>
        </div>
        <div>
          <Portal cli={cli} recargar={recargarCliente} />
          <Mensajes cid={cli.id} />
        </div>
      </div>
      <ListaDocumentos key={n} cid={cli.id} />
    </>
  )
}
