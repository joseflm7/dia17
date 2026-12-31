import { useState } from 'react'
import { fechaHora, get, patch, post, subir } from '../api.js'
import { Archivos, Aviso, Campo, Cargando, Chip, Descarga, usaDatos } from '../comunes.jsx'

const ACCIONES = {
  crea_despacho: 'Creó el despacho', crea_usuario: 'Dio de alta a un usuario', desactiva_usuario: 'Quitó acceso a un usuario',
  crea_cliente: 'Agregó un cliente', cambia_cliente: 'Cambió datos del cliente', sube_efirma: 'Cargó la e.firma', borra_efirma: 'Quitó la e.firma',
  pide_descarga: 'Pidió descarga al SAT', descarga_sat: 'Descarga del SAT terminada', sube_cfdis: 'Subió CFDI', marca_cfdi: 'Marcó un CFDI',
  ajusta_papel: 'Ajustó un papel de trabajo', cierra_papel: 'Cerró un papel de trabajo', reabre_papel: 'Reabrió un papel de trabajo',
  marca_obligacion: 'Cambió el estado de una obligación', sube_documento: 'Subió un documento', borra_documento: 'Borró un documento',
  sube_estado_cuenta: 'Subió estado de cuenta', da_acceso_portal: 'Dio acceso al portal', actualiza_69b: 'Actualizó la lista 69-B',
}

function Usuarios({ yo }) {
  const [lista, , recargar] = usaDatos(() => get('/api/usuarios'), [])
  const [f, setF] = useState({ nombre: '', correo: '', rol: 'contador', contrasena: '' })
  const [msg, setMsg] = useState(null)
  const alta = async e => {
    e.preventDefault()
    try { await post('/api/usuarios', f); setF({ nombre: '', correo: '', rol: 'contador', contrasena: '' }); setMsg({ t: 'ok', m: 'Usuario creado.' }); recargar() }
    catch (err) { setMsg({ t: 'error', m: err.message }) }
  }
  const quita = async u => { await post(`/api/usuarios/${u.id}/desactivar`); recargar() }
  return (
    <div className="tarjeta">
      <h2>Equipo del despacho</h2>
      <table className="tabla compacta"><tbody>
        {(lista || []).map(u => <tr key={u.id} className={u.activo ? '' : 'tenue'}><td><b>{u.nombre}</b><br /><small>{u.correo}</small></td>
          <td>{u.rol}</td><td className="acciones">{u.activo && u.id !== yo.id && yo.rol === 'admin' && <button className="enlace" onClick={() => quita(u)}>Quitar acceso</button>}</td></tr>)}
      </tbody></table>
      {yo.rol === 'admin' && (
        <form className="forma" onSubmit={alta} style={{ marginTop: '.8rem' }}>
          <div className="rejilla2">
            <Campo etiqueta="Nombre"><input value={f.nombre} onChange={e => setF({ ...f, nombre: e.target.value })} required /></Campo>
            <Campo etiqueta="Correo"><input type="email" value={f.correo} onChange={e => setF({ ...f, correo: e.target.value })} required /></Campo>
            <Campo etiqueta="Rol" ayuda="Un auxiliar no puede cerrar papeles de trabajo."><select value={f.rol} onChange={e => setF({ ...f, rol: e.target.value })}>
              <option value="admin">Administración</option><option value="contador">Contador</option><option value="auxiliar">Auxiliar</option></select></Campo>
            <Campo etiqueta="Contraseña inicial"><input type="password" minLength={10} value={f.contrasena} onChange={e => setF({ ...f, contrasena: e.target.value })} required autoComplete="new-password" /></Campo>
          </div>
          {msg && <Aviso tipo={msg.t}>{msg.m}</Aviso>}
          <div className="botones"><button className="btn sec">Agregar al equipo</button></div>
        </form>
      )}
    </div>
  )
}

export default function Ajustes({ yo }) {
  const [d, error, recargar] = usaDatos(() => get('/api/despacho'), [])
  const [bit] = usaDatos(() => get('/api/bitacora'), [])
  const [f, setF] = useState(null)
  const [msg, setMsg] = useState(null)
  const [ocupado, setOcupado] = useState(false)
  if (error) return <Aviso tipo="error">{error}</Aviso>
  if (!d) return <Cargando />
  const v = f || { nombre: d.nombre, rfc: d.rfc, telefono: d.telefono, correo: d.correo, inhabiles: d.inhabiles_extra.join(', ') }
  const guarda = async e => {
    e.preventDefault()
    try {
      await patch('/api/despacho', { nombre: v.nombre, rfc: v.rfc, telefono: v.telefono, correo: v.correo,
                                     inhabiles_extra: v.inhabiles.split(/[,\s]+/).filter(Boolean) })
      setMsg({ t: 'ok', m: 'Guardado.' })
      setF(null)
      recargar()
    } catch (err) { setMsg({ t: 'error', m: err.message }) }
  }
  const efos = async ([archivo]) => {
    setOcupado(true)
    try { const r = await subir('/api/efos', { archivo }); setMsg({ t: 'ok', m: `Lista 69-B actualizada: ${r.total} contribuyentes.` }); recargar() }
    catch (e) { setMsg({ t: 'error', m: e.message }) } finally { setOcupado(false) }
  }
  return (
    <>
      <div className="titulo-pagina"><div><h1>Despacho</h1><p className="sub">Datos, equipo, listas del SAT y bitácora.</p></div>
        {yo.modo === 'local' && yo.rol === 'admin' && <Descarga href="/api/respaldo">Descargar respaldo</Descarga>}</div>
      {msg && <Aviso tipo={msg.t}>{msg.m}</Aviso>}
      <div className="dos-col">
        <div>
          <form className="tarjeta forma" onSubmit={guarda}>
            <h2>Datos del despacho</h2>
            <div className="rejilla2">
              <Campo etiqueta="Nombre"><input value={v.nombre} onChange={e => setF({ ...v, nombre: e.target.value })} disabled={yo.rol !== 'admin'} /></Campo>
              <Campo etiqueta="RFC"><input value={v.rfc} onChange={e => setF({ ...v, rfc: e.target.value })} disabled={yo.rol !== 'admin'} /></Campo>
              <Campo etiqueta="Teléfono"><input value={v.telefono} onChange={e => setF({ ...v, telefono: e.target.value })} disabled={yo.rol !== 'admin'} /></Campo>
              <Campo etiqueta="Correo"><input value={v.correo} onChange={e => setF({ ...v, correo: e.target.value })} disabled={yo.rol !== 'admin'} /></Campo>
            </div>
            <Campo etiqueta="Días inhábiles adicionales" ayuda="Fechas AAAA-MM-DD separadas por coma, por ejemplo días que el SAT declare inhábiles en la RMF.">
              <input value={v.inhabiles} onChange={e => setF({ ...v, inhabiles: e.target.value })} disabled={yo.rol !== 'admin'} /></Campo>
            {yo.rol === 'admin' && <div className="botones"><button className="btn">Guardar</button></div>}
          </form>
          <Usuarios yo={yo} />
        </div>
        <div>
          <div className="tarjeta">
            <h2>Lista de EFOS (artículo 69-B)</h2>
            <p className="nota">{d.efos.total ? `${d.efos.total.toLocaleString('es-MX')} contribuyentes cargados, actualizada ${fechaHora(d.efos.actualizado)}.` : 'Aún no se carga.'}
              {' '}Descarga el «Listado completo» en CSV del portal del SAT y súbelo aquí: Día 17 marca a los proveedores de tus clientes que aparezcan.</p>
            <Archivos alElegir={efos} ocupado={ocupado} multiple={false} acepta=".csv" texto="Subir el CSV del 69-B" />
          </div>
          <div className="tarjeta">
            <h2>Bitácora</h2>
            <p className="nota">Cada acción queda encadenada con SHA-256 y no se puede editar ni borrar.{' '}
              {d.bitacora.integra ? <Chip clase="ok">Íntegra · {d.bitacora.total} registros</Chip> : <Chip clase="mal">Alterada en el registro {d.bitacora.problema_en}</Chip>}</p>
            <table className="tabla compacta"><tbody>
              {(bit || []).slice(0, 40).map(b => <tr key={b.seq}><td><small>{fechaHora(b.momento)}</small></td><td>{ACCIONES[b.accion] || b.accion}<br /><small>{b.usuario}</small></td></tr>)}
            </tbody></table>
          </div>
        </div>
      </div>
    </>
  )
}
