import { Fragment, useState } from 'react'
import { fechaHora, get, pesos, post, put, textoPeriodo } from '../api.js'
import { Aviso, Campo, Cargando, Chip, Descarga, Modal, usaDatos } from '../comunes.jsx'

const AJUSTES = [
  ['iva_saldo_favor_previo', 'Saldo a favor de IVA que se aplica', 'Remanente de meses anteriores.'],
  ['pagos_provisionales_previos', 'Pagos provisionales de ISR anteriores', 'Si lo dejas vacío se suman los papeles cerrados del año.'],
  ['isr_retenido_acumulado', 'ISR retenido de meses anteriores', 'Por ejemplo, retención de intereses bancarios.'],
  ['perdidas_por_amortizar', 'Pérdidas fiscales por amortizar', ''],
  ['ptu_pagada', 'PTU pagada en el ejercicio', ''],
  ['otros_ingresos_acumulados', 'Otros ingresos acumulados sin CFDI', 'Intereses, ganancia cambiaria, etc. (personas morales).'],
  ['deducciones_adicionales', 'Deducciones adicionales acumuladas', 'Depreciación, comisiones bancarias, nómina, etc.'],
  ['predial', 'Predial pagado (arrendamiento)', ''],
]

function Detalle({ titulo, filas, acreditable }) {
  const [abierto, setAbierto] = useState(false)
  return (
    <div className="tarjeta sin-relleno">
      <button className="enlace" style={{ padding: '.9rem 1.2rem' }} onClick={() => setAbierto(!abierto)} aria-expanded={abierto}>
        {abierto ? 'Ocultar' : 'Ver'} {titulo} ({filas.length})</button>
      {abierto && (
        <table className="tabla compacta">
          <thead><tr><th>Fecha</th><th>Origen</th><th>Contraparte</th><th className="num">Base</th><th className="num">IVA</th><th className="num">Retenciones</th>{acreditable && <th>Cuenta</th>}</tr></thead>
          <tbody>
            {filas.map((f, i) => (
              <tr key={i} className={acreditable && !f.acreditable ? 'tenue' : ''}>
                <td>{f.fecha}</td><td>{f.origen}<br /><span className="uuid">{f.uuid.slice(0, 8)}…</span></td>
                <td>{f.nombre || f.rfc}<br /><small>{f.rfc}{f.uso ? ` · ${f.uso}` : ''}{f.forma ? ` · forma ${f.forma}` : ''}</small></td>
                <td className="num">{pesos(f.base16 + f.base8 + f.base0 + f.exento)}</td>
                <td className="num">{pesos(f.iva + f.iva8)}</td>
                <td className="num">{pesos(f.iva_ret + f.isr_ret)}</td>
                {acreditable && <td>{f.acreditable ? <Chip clase="ok">Acreditable</Chip> : <Chip clase="aviso">No</Chip>}</td>}
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  )
}

function FormaAjustes({ cli, periodo, ajustes, alCerrar, alGuardar }) {
  const [v, setV] = useState(Object.fromEntries(AJUSTES.map(([k]) => [k, ajustes[k] ?? ''])))
  const [error, setError] = useState('')
  const guarda = async e => {
    e.preventDefault()
    try {
      const valores = Object.fromEntries(Object.entries(v).filter(([, x]) => x !== '' && x !== null).map(([k, x]) => [k, +x]))
      await put(`/api/clientes/${cli.id}/papeles/${periodo}/ajustes`, { valores })
      alGuardar()
    } catch (err) { setError(err.message) }
  }
  return (
    <Modal titulo="Datos que no vienen en los CFDI" alCerrar={alCerrar} ancho={640}>
      <form className="forma" onSubmit={guarda}>
        <div className="rejilla2">
          {AJUSTES.map(([k, t, a]) => <Campo key={k} etiqueta={t} ayuda={a}>
            <input type="number" step="0.01" value={v[k]} onChange={e => setV({ ...v, [k]: e.target.value })} /></Campo>)}
        </div>
        <Aviso tipo="error">{error}</Aviso>
        <div className="botones"><button className="btn">Guardar y recalcular</button><button type="button" className="btn sec" onClick={alCerrar}>Cancelar</button></div>
      </form>
    </Modal>
  )
}

export default function Papel({ cli, periodo, yo }) {
  const [p, error, recargar] = usaDatos(() => get(`/api/clientes/${cli.id}/papeles/${periodo}`), [cli.id, periodo])
  const [ajustes, setAjustes] = useState(false)
  const [msg, setMsg] = useState(null)
  if (error) return <Aviso tipo="error">{error}</Aviso>
  if (!p) return <Cargando texto="Calculando con los CFDI del periodo…" />
  const { iva, isr, retenciones: ret } = p
  const cerrado = p.estado === 'cerrado'
  const accion = async (ruta, texto) => {
    try { await post(`/api/clientes/${cli.id}/papeles/${periodo}/${ruta}`); setMsg({ t: 'ok', m: texto }); recargar() }
    catch (e) { setMsg({ t: 'error', m: e.message }) }
  }
  const malas = p.alertas.filter(a => a.nivel !== 'info')
  const base = `/api/clientes/${cli.id}/papeles/${periodo}`
  return (
    <>
      <div className="tarjeta">
        <div className="titulo-pagina" style={{ marginBottom: 0 }}>
          <div>
            <h2>Papel de trabajo de {textoPeriodo(periodo)}</h2>
            <p className="nota">{p.conteo.emitidos} emitidos y {p.conteo.recibidos} recibidos en el mes{p.conteo.cancelados ? ` (${p.conteo.cancelados} cancelados)` : ''}.
              {cerrado && ` Cerrado por ${p.cerrado_por} el ${fechaHora(p.cerrado)}.`}</p>
            {cerrado && <p className="sello">Huella SHA-256: {p.huella}</p>}
          </div>
          <div className="botones">
            {!cerrado && <button className="btn sec" onClick={() => setAjustes(true)}>Datos adicionales</button>}
            <Descarga href={`${base}/excel`}>Excel con fórmulas</Descarga>
            <Descarga href={`${base}/reporte`}>Reporte PDF</Descarga>
            {!cerrado && yo.rol !== 'auxiliar' && <button className="btn" onClick={() => accion('cerrar', 'Papel cerrado. Las cifras quedan fijas con su huella.')}>Cerrar papel</button>}
            {cerrado && <button className="btn sec" onClick={() => accion('publicar', 'El reporte quedó en el portal del cliente.')}>Publicar reporte al cliente</button>}
            {cerrado && yo.rol !== 'auxiliar' && <button className="btn sec" onClick={() => accion('reabrir', 'Papel reabierto.')}>Reabrir</button>}
          </div>
        </div>
        {msg && <Aviso tipo={msg.t}>{msg.m}</Aviso>}
        {cerrado && Object.keys(p.cambios_desde_cierre || {}).length > 0 && (
          <Aviso tipo="aviso">Después del cierre llegaron comprobantes que cambian las cifras: {Object.entries(p.cambios_desde_cierre).map(([k, [a, b]]) =>
            `${k.replaceAll('_', ' ')} pasaría de ${pesos(a)} a ${pesos(b)}`).join('; ')}. Revisa si hay que presentar una complementaria.</Aviso>
        )}
        {isr.aviso && <Aviso tipo="aviso">{isr.aviso}</Aviso>}
      </div>

      <div className="dos-col">
        <div className="tarjeta">
          <h2>IVA</h2>
          <p className="nota">{iva.esquema}</p>
          <dl className="cifras">
            <dt>Actos cobrados al 16 %</dt><dd>{pesos(iva.actos_16)}</dd>
            {iva.actos_8 !== 0 && <><dt>Actos cobrados al 8 %</dt><dd>{pesos(iva.actos_8)}</dd></>}
            <dt>Actos al 0 % y exentos</dt><dd>{pesos(iva.actos_0 + iva.actos_exentos)}</dd>
            <dt>IVA causado</dt><dd>{pesos(iva.iva_causado)}</dd>
            <dt className="resta">(−) IVA retenido por clientes</dt><dd>{pesos(iva.iva_retenido_por_clientes)}</dd>
            <dt className="resta">(−) IVA acreditable pagado</dt><dd>{pesos(iva.iva_acreditable)}</dd>
            {iva.saldo_favor_aplicado > 0 && <><dt className="resta">(−) Saldo a favor aplicado</dt><dd>{pesos(iva.saldo_favor_aplicado)}</dd></>}
            <dt className="total">{iva.iva_a_favor > 0 ? 'IVA a favor' : 'IVA a cargo'}</dt><dd className="total">{pesos(iva.iva_a_favor || iva.iva_a_cargo)}</dd>
          </dl>
          {iva.iva_no_acreditable > 0 && <p className="nota">{pesos(iva.iva_no_acreditable)} de IVA pagado no se acreditó (efectivo mayor a $2,000 o uso de CFDI no deducible).</p>}
        </div>
        <div className="tarjeta">
          <h2>ISR</h2>
          <p className="nota">{isr.metodo}</p>
          <dl className="cifras">
            {isr.renglones.map(([t, v], i) => {
              const ultimo = i === isr.renglones.length - 1
              return <Fragment key={i}><dt className={ultimo ? 'total' : ''}>{t}</dt>
                <dd className={ultimo ? 'total' : ''}>{t.includes('Tasa') ? `${v.toFixed(2)} %` : t.includes('Coeficiente') ? v.toFixed(4) : pesos(v)}</dd></Fragment>
            })}
          </dl>
        </div>
      </div>

      <div className="dos-col">
        <div className="tarjeta">
          <h2>Puntos a revisar antes de declarar</h2>
          {p.alertas.length === 0 ? <p className="nota">Sin alertas. Todo cuadra con los CFDI del periodo.</p> :
            p.alertas.map((a, i) => (
              <div key={i} className="alerta">
                <Chip clase={a.nivel === 'error' ? 'mal' : a.nivel === 'advertencia' ? 'aviso' : 'info'}>{a.nivel}</Chip>
                <span>{a.texto}{a.uuid && <><br /><span className="uuid">{a.uuid}</span></>}</span>
              </div>
            ))}
          {malas.length > 0 && <p className="nota">Si algún comprobante no debe contar, exclúyelo en «Comprobantes».</p>}
        </div>
        <div className="tarjeta">
          <h2>Retenciones y total</h2>
          <dl className="cifras">
            <dt>ISR retenido a terceros</dt><dd>{pesos(ret.isr_retenido_a_terceros)}</dd>
            <dt>IVA retenido a terceros</dt><dd>{pesos(ret.iva_retenido_a_terceros)}</dd>
            <dt>Recibos de nómina emitidos</dt><dd>{ret.recibos_nomina}</dd>
            <dt className="total">Total estimado a pagar</dt><dd className="total">{pesos(p.total_a_pagar)}</dd>
          </dl>
        </div>
      </div>

      <div className="tarjeta sin-relleno">
        <h2 style={{ padding: '1rem 1.2rem 0' }}>Base para la DIOT</h2>
        <table className="tabla compacta">
          <thead><tr><th>Proveedor</th><th>Tipo</th><th className="num">Base 16 %</th><th className="num">Base 0 % y exento</th><th className="num">IVA pagado</th><th className="num">IVA retenido</th></tr></thead>
          <tbody>
            {p.diot.map(f => (
              <tr key={f.rfc}><td><b>{f.nombre || f.rfc}</b><br /><small>{f.rfc} · {f.operaciones} operación(es)</small>{f.efos && <Chip clase="mal">69-B: {f.efos}</Chip>}</td>
                <td><small>{f.tipo_tercero}</small></td><td className="num">{pesos(f.base16 + f.base8)}</td><td className="num">{pesos(f.base0 + f.exento)}</td>
                <td className="num">{pesos(f.iva + f.iva8)}</td><td className="num">{pesos(f.iva_ret)}</td></tr>
            ))}
            {p.diot.length === 0 && <tr><td colSpan="6" className="vacio">Sin pagos a proveedores en el mes.</td></tr>}
          </tbody>
        </table>
      </div>
      <Detalle titulo="lo cobrado" filas={iva.detalle_cobrado} />
      <Detalle titulo="lo pagado" filas={iva.detalle_pagado} acreditable />
      <p className="nota">Cálculo propuesto a partir de los CFDI. Revisa y ajusta con tu criterio profesional antes de presentar.</p>
      {ajustes && <FormaAjustes cli={cli} periodo={periodo} ajustes={p.ajustes || {}} alCerrar={() => setAjustes(false)} alGuardar={() => { setAjustes(false); recargar() }} />}
    </>
  )
}
