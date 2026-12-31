import { useState } from 'react'
import { ESTADO_OBL, diaSemana, get, patch, periodoAnterior, pesos } from '../api.js'
import { Aviso, Campo, Cargando, Chip, Periodo, usaDatos } from '../comunes.jsx'
import { ir } from '../App.jsx'
import { SelectorEstado } from './Calendario.jsx'
import Comprobantes, { EFirma } from './Comprobantes.jsx'
import Papel from './Papel.jsx'
import Banco from './Banco.jsx'
import Documentos from './Documentos.jsx'

const PESTANAS = [['resumen', 'Resumen'], ['comprobantes', 'Comprobantes'], ['papel', 'Papel de trabajo'], ['banco', 'Banco'],
  ['obligaciones', 'Obligaciones'], ['documentos', 'Documentos y portal'], ['efirma', 'e.firma y descargas'], ['datos', 'Datos']]

function Obligaciones({ cid }) {
  const [anio, setAnio] = useState(new Date().getFullYear())
  const [datos, error, recargar] = usaDatos(() => get(`/api/clientes/${cid}/obligaciones?anio=${anio}`), [cid, anio])
  if (error) return <Aviso tipo="error">{error}</Aviso>
  if (!datos) return <Cargando />
  return (
    <div className="tarjeta sin-relleno">
      <div className="botones" style={{ padding: '.8rem 1rem' }}>
        <button className="btn sec chico" onClick={() => setAnio(anio - 1)}>‹</button><b>{anio}</b>
        <button className="btn sec chico" onClick={() => setAnio(anio + 1)}>›</button>
      </div>
      <table className="tabla compacta">
        <thead><tr><th>Vence</th><th>Obligación</th><th>Periodo</th><th className="num">Monto</th><th>Estado</th></tr></thead>
        <tbody>
          {datos.map(o => (
            <tr key={o.clave + o.periodo}>
              <td>{diaSemana(o.vence)}{o.recorrida && <><br /><small>recorrida</small></>}</td>
              <td>{o.nombre}{o.nota && <><br /><small>{o.nota}</small></>}</td>
              <td>{o.periodo_texto}</td>
              <td className="num">{o.monto != null ? pesos(o.monto) : ''}</td>
              <td>{o.vencida && <Chip clase="mal">Vencida</Chip>}<SelectorEstado o={o} cid={cid} alCambiar={recargar} />
                {o.numero_operacion && <><br /><small>Operación {o.numero_operacion}</small></>}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function Datos({ cli, recargar }) {
  const [cat] = usaDatos(() => get('/api/catalogos'), [])
  const [usuarios] = usaDatos(() => get('/api/usuarios'), [])
  const [f, setF] = useState({ ...cli })
  const [msg, setMsg] = useState(null)
  const cambia = k => e => setF({ ...f, [k]: e.target.type === 'checkbox' ? e.target.checked : e.target.value })
  const alterna = clave => setF({ ...f, obligaciones: f.obligaciones.includes(clave) ? f.obligaciones.filter(x => x !== clave) : [...f.obligaciones, clave] })
  const guarda = async e => {
    e.preventDefault()
    try {
      await patch(`/api/clientes/${cli.id}`, {
        nombre: f.nombre, regimen: f.regimen, obligaciones: f.obligaciones, coeficiente_utilidad: +f.coeficiente_utilidad || 0,
        iva_resico_7: !!f.iva_resico_7, deduccion_ciega: !!f.deduccion_ciega, contacto: f.contacto, telefono: f.telefono, correo: f.correo,
        honorarios: +f.honorarios || 0, notas: f.notas, responsable_id: f.responsable_id, activo: !!f.activo,
      })
      setMsg({ t: 'ok', m: 'Guardado.' })
      recargar()
    } catch (err) { setMsg({ t: 'error', m: err.message }) }
  }
  if (!cat) return <Cargando />
  return (
    <form className="tarjeta forma" onSubmit={guarda}>
      <div className="rejilla2">
        <Campo etiqueta="Nombre o razón social"><input value={f.nombre} onChange={cambia('nombre')} /></Campo>
        <Campo etiqueta="Régimen"><select value={f.regimen} onChange={cambia('regimen')}>
          {cat.regimenes.filter(r => r.tipo.includes(cli.tipo)).map(r => <option key={r.clave} value={r.clave}>{r.clave} · {r.nombre}</option>)}</select></Campo>
      </div>
      <fieldset className="grupo"><legend>Obligaciones que lleva el despacho</legend>
        <div className="rejilla2">
          {cat.obligaciones.map(o => <label key={o.clave} className="check"><input type="checkbox" checked={f.obligaciones.includes(o.clave)}
                                                                                 onChange={() => alterna(o.clave)} />{o.nombre} <small>({o.periodicidad})</small></label>)}
        </div>
      </fieldset>
      <div className="rejilla3">
        <Campo etiqueta="Coeficiente de utilidad"><input type="number" step="0.0001" min="0" max="1" value={f.coeficiente_utilidad} onChange={cambia('coeficiente_utilidad')} /></Campo>
        <Campo etiqueta="Responsable"><select value={f.responsable_id || ''} onChange={cambia('responsable_id')}>
          {(usuarios || []).map(u => <option key={u.id} value={u.id}>{u.nombre}</option>)}</select></Campo>
        <Campo etiqueta="Honorarios al mes"><input type="number" min="0" value={f.honorarios} onChange={cambia('honorarios')} /></Campo>
      </div>
      {f.regimen === '626' && <label className="check"><input type="checkbox" checked={!!f.iva_resico_7} onChange={cambia('iva_resico_7')} />
        Ejerce la opción de IVA al 7 % sobre lo cobrado (LIF 2027, requiere aviso al SAT)</label>}
      {f.regimen === '606' && <label className="check"><input type="checkbox" checked={!!f.deduccion_ciega} onChange={cambia('deduccion_ciega')} />
        Usa la deducción opcional del 35 % (arrendamiento)</label>}
      <div className="rejilla3">
        <Campo etiqueta="Contacto"><input value={f.contacto} onChange={cambia('contacto')} /></Campo>
        <Campo etiqueta="WhatsApp"><input value={f.telefono} onChange={cambia('telefono')} /></Campo>
        <Campo etiqueta="Correo"><input type="email" value={f.correo} onChange={cambia('correo')} /></Campo>
      </div>
      <Campo etiqueta="Notas internas"><textarea rows="3" value={f.notas} onChange={cambia('notas')} /></Campo>
      <label className="check"><input type="checkbox" checked={!!f.activo} onChange={cambia('activo')} />Cliente activo</label>
      {msg && <Aviso tipo={msg.t}>{msg.m}</Aviso>}
      <div className="botones"><button className="btn">Guardar cambios</button></div>
    </form>
  )
}

function Resumen({ cli, periodo, setPestana }) {
  const [p] = usaDatos(() => get(`/api/clientes/${cli.id}/papeles/${periodo}`), [cli.id, periodo])
  const [obl, , recargar] = usaDatos(() => get(`/api/clientes/${cli.id}/obligaciones?anio=${periodo.slice(0, 4)}`), [cli.id, periodo])
  const [sol] = usaDatos(() => get(`/api/clientes/${cli.id}/solicitudes`), [cli.id])
  const delPeriodo = (obl || []).filter(o => o.periodo === periodo || o.periodo.startsWith(periodo.slice(0, 4) + '-B'))
  const tel = cli.telefono?.length === 10 ? '52' + cli.telefono : cli.telefono
  const pend = (sol || []).filter(s => s.estado === 'pendiente')
  const msg = encodeURIComponent(`Hola ${cli.contacto || ''}, para cerrar ${periodo} nos falta: ${pend.map(s => s.titulo).join('; ') || 'nada por ahora'}. ` +
    'Puedes subirlo en tu portal. ¡Gracias!')
  return (
    <div className="dos-col">
      <div>
        <div className="tarjeta">
          <h2>Impuestos estimados</h2>
          {!p ? <Cargando /> : <>
            <dl className="cifras">
              <dt>IVA</dt><dd>{pesos(p.iva.iva_a_cargo)}{p.iva.iva_a_favor > 0 && <small> (a favor {pesos(p.iva.iva_a_favor)})</small>}</dd>
              <dt>ISR</dt><dd>{pesos(p.isr.isr_a_cargo)}</dd>
              <dt>Retenciones a terceros</dt><dd>{pesos(p.retenciones.isr_retenido_a_terceros + p.retenciones.iva_retenido_a_terceros)}</dd>
              <dt className="total">Total</dt><dd className="total">{pesos(p.total_a_pagar)}</dd>
            </dl>
            <div className="botones" style={{ marginTop: '.6rem' }}>
              <Chip clase={p.estado === 'cerrado' ? 'ok' : 'info'}>{p.estado === 'cerrado' ? 'Papel cerrado' : 'Papel abierto'}</Chip>
              {p.alertas.filter(a => a.nivel !== 'info').length > 0 && <Chip clase="aviso">{p.alertas.filter(a => a.nivel !== 'info').length} puntos a revisar</Chip>}
              <button className="enlace" onClick={() => setPestana('papel')}>Ver papel de trabajo</button>
            </div>
          </>}
        </div>
        <div className="tarjeta sin-relleno">
          <h2 style={{ padding: '1rem 1.2rem 0' }}>Obligaciones de este periodo</h2>
          <table className="tabla compacta"><tbody>
            {delPeriodo.map(o => <tr key={o.clave + o.periodo}><td>{o.nombre}<br /><small>vence {diaSemana(o.vence)}</small></td>
              <td className="acciones">{o.vencida && <Chip clase="mal">Vencida</Chip>}<SelectorEstado o={o} cid={cli.id} alCambiar={recargar} /></td></tr>)}
            {obl && delPeriodo.length === 0 && <tr><td className="vacio">Sin obligaciones para este periodo.</td></tr>}
          </tbody></table>
        </div>
      </div>
      <div>
        <div className="tarjeta">
          <h2>Lo que falta del cliente</h2>
          {pend.length === 0 ? <p className="nota">No hay documentos pendientes.</p> :
            <ul className="lista">{pend.map(s => <li key={s.id}>{s.titulo}</li>)}</ul>}
          <div className="botones" style={{ marginTop: '.6rem' }}>
            <button className="btn sec chico" onClick={() => setPestana('documentos')}>Pedir documentos</button>
            {tel && <a className="btn sec chico" href={`https://wa.me/${tel}?text=${msg}`} target="_blank" rel="noreferrer">Recordar por WhatsApp</a>}
          </div>
          <p className="nota">El botón abre WhatsApp con el mensaje escrito; tú decides si lo envías.</p>
        </div>
        <div className="tarjeta">
          <h2>e.firma y descarga del SAT</h2>
          {cli.efirma ? <>
            <p className="nota">Certificado {cli.efirma.numero}, vence el {new Date(cli.efirma.vence).toLocaleDateString('es-MX')}.</p>
            {cli.descarga_auto ? <Chip clase="ok">Descarga automática diaria</Chip> : <Chip>Descarga manual</Chip>}
          </> : <p className="nota">Aún no tiene e.firma cargada.</p>}
          <div className="botones" style={{ marginTop: '.5rem' }}><button className="btn sec chico" onClick={() => setPestana('efirma')}>Administrar</button></div>
        </div>
        {cli.notas && <div className="tarjeta"><h2>Notas</h2><p style={{ whiteSpace: 'pre-wrap', margin: 0 }}>{cli.notas}</p></div>}
      </div>
    </div>
  )
}

export default function Cliente({ partes, params, yo }) {
  const cid = partes[1]
  const [pestana, setPestana] = useState(params.pestana || 'resumen')
  const [periodo, setPeriodo] = useState(params.periodo || periodoAnterior())
  const [cli, error, recargar] = usaDatos(() => get(`/api/clientes/${cid}`), [cid])
  if (error) return <Aviso tipo="error">{error}</Aviso>
  if (!cli) return <Cargando />
  const conPeriodo = ['resumen', 'comprobantes', 'papel', 'banco'].includes(pestana)
  return (
    <>
      <div className="titulo-pagina">
        <div>
          <a href="#/cartera" className="nota">← Cartera</a>
          <h1>{cli.nombre}</h1>
          <p className="sub">{cli.rfc} · {cli.tipo === 'PM' ? 'Persona moral' : 'Persona física'} · régimen {cli.regimen}</p>
        </div>
        {conPeriodo && <Periodo valor={periodo} cambia={setPeriodo} />}
      </div>
      <div className="pestanas" role="tablist">
        {PESTANAS.map(([k, t]) => <button key={k} role="tab" aria-selected={pestana === k} className={pestana === k ? 'activa' : ''}
                                          onClick={() => { setPestana(k); ir(`cliente/${cid}`, { pestana: k, periodo }) }}>{t}</button>)}
      </div>
      {pestana === 'resumen' && <Resumen cli={cli} periodo={periodo} setPestana={setPestana} />}
      {pestana === 'comprobantes' && <Comprobantes cli={cli} periodo={periodo} />}
      {pestana === 'papel' && <Papel cli={cli} periodo={periodo} yo={yo} />}
      {pestana === 'banco' && <Banco cli={cli} periodo={periodo} />}
      {pestana === 'obligaciones' && <Obligaciones cid={cid} />}
      {pestana === 'documentos' && <Documentos cli={cli} periodo={periodo} recargarCliente={recargar} />}
      {pestana === 'efirma' && <EFirma cli={cli} recargar={recargar} periodo={periodo} />}
      {pestana === 'datos' && <Datos cli={cli} recargar={recargar} />}
    </>
  )
}

export { ESTADO_OBL }
