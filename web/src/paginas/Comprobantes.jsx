import { useEffect, useState } from 'react'
import { ESTADO_DESCARGA, TIPO_CFDI, del, fecha, fechaHora, get, patch, pesos, post, subir, textoPeriodo } from '../api.js'
import { Archivos, Aviso, Campo, Cargando, Chip, Descarga, usaDatos } from '../comunes.jsx'

export default function Comprobantes({ cli, periodo }) {
  const [dir, setDir] = useState('')
  const [tipo, setTipo] = useState('')
  const [q, setQ] = useState('')
  const [buscar, setBuscar] = useState('')
  const [pagina, setPagina] = useState(1)
  const [msg, setMsg] = useState(null)
  const [ocupado, setOcupado] = useState(false)
  const url = `/api/clientes/${cli.id}/cfdis?periodo=${periodo}&pagina=${pagina}` + (dir ? `&direccion=${dir}` : '') + (tipo ? `&tipo=${tipo}` : '') +
    (buscar ? `&q=${encodeURIComponent(buscar)}` : '')
  const [datos, error, recargar] = usaDatos(() => get(url), [url])
  useEffect(() => { const t = setTimeout(() => { setBuscar(q); setPagina(1) }, 350); return () => clearTimeout(t) }, [q])
  const sube = async archivos => {
    setOcupado(true)
    setMsg(null)
    try {
      const r = await subir(`/api/clientes/${cli.id}/cfdis`, { archivos })
      setMsg({ t: r.total_errores ? 'aviso' : 'ok', m: `${r.nuevos} nuevos, ${r.actualizados} actualizados.` + (r.total_errores ? ` ${r.total_errores} con problemas: ${r.errores.slice(0, 3).join(' · ')}` : '') })
      recargar()
    } catch (e) { setMsg({ t: 'error', m: e.message }) } finally { setOcupado(false) }
  }
  const excluir = async f => { await patch(`/api/clientes/${cli.id}/cfdis/${f.uuid}`, { excluir: !f.excluir }); recargar() }
  return (
    <>
      <div className="dos-col">
        <div className="tarjeta">
          <h2>Subir XML</h2>
          <Archivos alElegir={sube} ocupado={ocupado} acepta=".xml,.zip" texto="Arrastra XML o ZIP (también los que descargaste del portal del SAT)" />
          {msg && <Aviso tipo={msg.t}>{msg.m}</Aviso>}
        </div>
        <div className="tarjeta">
          <h2>{textoPeriodo(periodo)}</h2>
          <p className="nota">{datos ? `${datos.total} comprobantes con estos filtros.` : ''} Los marcados como excluidos no entran al papel de trabajo.</p>
          <div className="botones">
            <Descarga href={`/api/clientes/${cli.id}/cfdis-zip/${periodo}`}>Bajar XML del mes (ZIP)</Descarga>
          </div>
        </div>
      </div>
      <div className="filtros">
        <input type="search" placeholder="UUID, RFC, nombre o folio" value={q} onChange={e => setQ(e.target.value)} aria-label="Buscar comprobante" />
        <select value={dir} onChange={e => { setDir(e.target.value); setPagina(1) }} style={{ width: 'auto' }} aria-label="Emitidos o recibidos">
          <option value="">Emitidos y recibidos</option><option value="emitido">Emitidos</option><option value="recibido">Recibidos</option></select>
        <select value={tipo} onChange={e => { setTipo(e.target.value); setPagina(1) }} style={{ width: 'auto' }} aria-label="Tipo">
          <option value="">Todos los tipos</option>{Object.entries(TIPO_CFDI).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          <option value="cancelados">Solo cancelados</option></select>
      </div>
      {error && <Aviso tipo="error">{error}</Aviso>}
      {!datos ? <Cargando /> : (
        <div className="tarjeta sin-relleno">
          <table className="tabla compacta">
            <thead><tr><th>Fecha</th><th>Tipo</th><th>Contraparte</th><th>Método</th><th className="num">IVA</th><th className="num">Total</th><th>Estado</th><th /></tr></thead>
            <tbody>
              {datos.filas.map(f => {
                const emitido = f.direccion === 'emitido'
                return (
                  <tr key={f.uuid} className={f.excluir ? 'tenue' : ''}>
                    <td>{fecha(f.fecha)}<br /><span className="uuid">{f.uuid.slice(0, 8)}…</span></td>
                    <td>{emitido ? 'Emitido' : 'Recibido'}<br /><small>{TIPO_CFDI[f.tipo] || '—'}{f.serie || f.folio ? ` ${f.serie}${f.folio}` : ''}</small></td>
                    <td><b>{emitido ? f.receptor_nombre : f.emisor_nombre}</b><br /><small>{emitido ? f.receptor_rfc : f.emisor_rfc}{f.uso_cfdi ? ` · uso ${f.uso_cfdi}` : ''}</small></td>
                    <td>{f.metodo_pago}{f.forma_pago ? <small> · {f.forma_pago}</small> : ''}</td>
                    <td className="num">{pesos(f.iva)}</td>
                    <td className="num">{pesos(f.total)}{f.moneda && !['MXN', 'XXX'].includes(f.moneda) && <small> {f.moneda}</small>}</td>
                    <td>{f.vigente ? <Chip clase="ok">Vigente</Chip> : <Chip clase="mal">Cancelado</Chip>}
                      {!f.tiene_xml && <Chip>Solo metadata</Chip>}{f.excluir ? <Chip clase="aviso">Excluido</Chip> : null}</td>
                    <td className="acciones">
                      {f.tiene_xml ? <a className="btn sec chico" href={`/api/clientes/${cli.id}/cfdis/${f.uuid}/xml`} download>XML</a> : null}
                      <button className="btn sec chico" onClick={() => excluir(f)}>{f.excluir ? 'Incluir' : 'Excluir'}</button>
                    </td>
                  </tr>
                )
              })}
              {datos.filas.length === 0 && <tr><td colSpan="8" className="vacio">No hay comprobantes. Súbelos o descárgalos del SAT en «e.firma y descargas».</td></tr>}
            </tbody>
          </table>
          {datos.total > 100 && (
            <div className="botones" style={{ padding: '.8rem 1rem' }}>
              <button className="btn sec chico" disabled={pagina === 1} onClick={() => setPagina(pagina - 1)}>Anteriores</button>
              <span>Página {pagina} de {Math.ceil(datos.total / 100)}</span>
              <button className="btn sec chico" disabled={pagina * 100 >= datos.total} onClick={() => setPagina(pagina + 1)}>Siguientes</button>
            </div>
          )}
        </div>
      )}
    </>
  )
}

function CargaEFirma({ cli, alListo }) {
  const [cer, setCer] = useState(null)
  const [key, setKey] = useState(null)
  const [contrasena, setContrasena] = useState('')
  const [recordar, setRecordar] = useState(false)
  const [error, setError] = useState('')
  const [ocupado, setOcupado] = useState(false)
  const envia = async e => {
    e.preventDefault()
    setError('')
    setOcupado(true)
    try {
      await subir(`/api/clientes/${cli.id}/efirma`, { cer, key, contrasena, recordar })
      setContrasena('')
      alListo()
    } catch (err) { setError(err.message) } finally { setOcupado(false) }
  }
  return (
    <form className="forma" onSubmit={envia}>
      <div className="rejilla2">
        <Campo etiqueta="Certificado (.cer)"><input type="file" accept=".cer" onChange={e => setCer(e.target.files[0])} required /></Campo>
        <Campo etiqueta="Llave privada (.key)"><input type="file" accept=".key" onChange={e => setKey(e.target.files[0])} required /></Campo>
      </div>
      <Campo etiqueta="Contraseña de la llave privada" ayuda="La escribe el cliente o tú frente a él. No se muestra nunca.">
        <input type="password" value={contrasena} onChange={e => setContrasena(e.target.value)} required autoComplete="off" /></Campo>
      <label className="check"><input type="checkbox" checked={recordar} onChange={e => setRecordar(e.target.checked)} />
        Recordar la contraseña cifrada en este equipo para la descarga automática nocturna</label>
      <p className="nota">La llave privada se guarda cifrada. Si no eliges recordar la contraseña, solo vive en memoria unas horas y te la pediremos para cada descarga.
        Usa la e.firma, no el sello digital (CSD).</p>
      <Aviso tipo="error">{error}</Aviso>
      <div className="botones"><button className="btn" disabled={ocupado}>{ocupado ? 'Verificando…' : 'Guardar e.firma'}</button></div>
    </form>
  )
}

export function EFirma({ cli, recargar, periodo }) {
  const [cambiar, setCambiar] = useState(false)
  const [desc, error, recargarDesc] = usaDatos(() => get(`/api/clientes/${cli.id}/descargas`), [cli.id])
  const [contrasena, setContrasena] = useState('')
  const [msg, setMsg] = useState(null)
  const [rango, setRango] = useState({ periodo, emitidos: true, recibidos: true, metadata: true })
  const activas = (desc || []).some(d => ['pendiente', 'aceptada', 'en_proceso', 'terminada'].includes(d.estado))
  useEffect(() => { if (!activas) return; const t = setInterval(recargarDesc, 8000); return () => clearInterval(t) }, [activas]) // eslint-disable-line
  const ef = cli.efirma
  const pide = async () => {
    setMsg(null)
    try {
      const r = await post(`/api/clientes/${cli.id}/descargas`, rango)
      setMsg({ t: 'ok', m: r.contrasena_lista ? `Se mandaron ${r.ids.length} solicitudes al SAT. El SAT tarda de minutos a horas en preparar los paquetes; puedes cerrar esta pantalla.`
        : 'Solicitudes creadas. Escribe la contraseña de la e.firma para enviarlas al SAT.' })
      recargarDesc()
    } catch (e) { setMsg({ t: 'error', m: e.message }) }
  }
  const desbloquea = async e => {
    e.preventDefault()
    try { const r = await post(`/api/clientes/${cli.id}/efirma/desbloquear`, { contrasena }); setContrasena(''); setMsg({ t: 'ok', m: `Listo. La contraseña queda en memoria ${r.horas} horas.` }); recargar(); recargarDesc() }
    catch (err) { setMsg({ t: 'error', m: err.message }) }
  }
  const auto = async v => { await patch(`/api/clientes/${cli.id}`, { descarga_auto: v }); recargar() }
  const avanza = async d => { await post(`/api/descargas/${d.id}/avanzar`); recargarDesc() }
  const reintenta = async d => { await post(`/api/descargas/${d.id}/reintentar`); recargarDesc() }
  const quita = async () => { if (confirm('¿Quitar la e.firma de este cliente? Se borra la llave cifrada de este equipo.')) { await del(`/api/clientes/${cli.id}/efirma`); recargar() } }
  return (
    <div className="dos-col">
      <div>
        <div className="tarjeta">
          <h2>e.firma</h2>
          {ef && !cambiar ? <>
            <dl className="cifras">
              <dt>RFC</dt><dd>{ef.rfc}</dd><dt>Certificado</dt><dd className="mono">{ef.numero}</dd>
              <dt>Vence</dt><dd>{fecha(ef.vence)}</dd><dt>Contraseña</dt>
              <dd>{ef.recordada ? 'Recordada (cifrada)' : ef.en_memoria ? 'En memoria por unas horas' : 'Se pide en cada descarga'}</dd>
            </dl>
            <label className="check" style={{ marginTop: '.7rem' }}><input type="checkbox" checked={!!cli.descarga_auto} disabled={!ef.recordada}
                                                                       onChange={e => auto(e.target.checked)} />
              Descargar automáticamente cada día lo del mes anterior y el actual</label>
            {!ef.recordada && <p className="nota">Para la descarga automática hay que recordar la contraseña (vuelve a cargar la e.firma y marca la casilla).</p>}
            {!ef.recordada && !ef.en_memoria && (
              <form className="botones" onSubmit={desbloquea} style={{ marginTop: '.6rem' }}>
                <input type="password" placeholder="Contraseña de la e.firma" value={contrasena} onChange={e => setContrasena(e.target.value)}
                       autoComplete="off" style={{ maxWidth: 260 }} aria-label="Contraseña de la e.firma" />
                <button className="btn sec">Usar para descargar</button>
              </form>
            )}
            <div className="botones" style={{ marginTop: '.7rem' }}>
              <button className="btn sec chico" onClick={() => setCambiar(true)}>Reemplazar</button>
              <button className="btn sec chico" onClick={quita}>Quitar</button>
            </div>
          </> : <CargaEFirma cli={cli} alListo={() => { setCambiar(false); recargar() }} />}
        </div>
      </div>
      <div>
        <div className="tarjeta">
          <h2>Descargar del SAT</h2>
          <div className="forma">
            <Campo etiqueta="Mes"><input type="month" value={rango.periodo} onChange={e => setRango({ ...rango, periodo: e.target.value })} /></Campo>
            <div className="botones">
              <label className="check"><input type="checkbox" checked={rango.emitidos} onChange={e => setRango({ ...rango, emitidos: e.target.checked })} />Emitidos</label>
              <label className="check"><input type="checkbox" checked={rango.recibidos} onChange={e => setRango({ ...rango, recibidos: e.target.checked })} />Recibidos</label>
              <label className="check"><input type="checkbox" checked={rango.metadata} onChange={e => setRango({ ...rango, metadata: e.target.checked })} />Metadata (detecta cancelados)</label>
            </div>
            <div className="botones"><button className="btn" onClick={pide} disabled={!ef}>Pedir al SAT</button></div>
            {!ef && <p className="nota">Primero carga la e.firma.</p>}
          </div>
          {msg && <Aviso tipo={msg.t}>{msg.m}</Aviso>}
        </div>
        <div className="tarjeta sin-relleno">
          <div className="botones" style={{ padding: '.8rem 1rem', justifyContent: 'space-between' }}>
            <b>Solicitudes recientes</b><button className="btn sec chico" onClick={recargarDesc}>Actualizar</button></div>
          {error && <Aviso tipo="error">{error}</Aviso>}
          <table className="tabla compacta"><tbody>
            {(desc || []).map(d => {
              const [t, c] = ESTADO_DESCARGA[d.estado] || [d.estado, 'gris']
              return (
                <tr key={d.id}>
                  <td><b>{d.tipo === 'emitidos' ? 'Emitidos' : 'Recibidos'} · {d.paquete}</b><br />
                    <small>{d.desde.slice(0, 10)} a {d.hasta.slice(0, 10)} · {fechaHora(d.creada)}</small>
                    {d.mensaje && <><br /><small>{d.mensaje}</small></>}</td>
                  <td className="acciones"><Chip clase={c}>{t}</Chip><br />
                    {['aceptada', 'en_proceso', 'terminada', 'pendiente'].includes(d.estado) && <button className="enlace" onClick={() => avanza(d)}>Revisar ahora</button>}
                    {['error', 'vencida', 'rechazada'].includes(d.estado) && <button className="enlace" onClick={() => reintenta(d)}>Reintentar</button>}</td>
                </tr>
              )
            })}
            {desc && desc.length === 0 && <tr><td className="vacio">Aún no hay solicitudes.</td></tr>}
          </tbody></table>
        </div>
      </div>
    </div>
  )
}
