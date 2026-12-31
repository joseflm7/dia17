import { useState } from 'react'
import { post } from '../api.js'
import { Aviso, Campo } from '../comunes.jsx'

export default function Acceso({ estado, alEntrar }) {
  const [modo, setModo] = useState(estado.configurado ? 'entrar' : 'registro')
  const [f, setF] = useState({ despacho: '', nombre: '', correo: '', contrasena: '' })
  const [error, setError] = useState('')
  const [ocupado, setOcupado] = useState(false)
  const cambia = k => e => setF({ ...f, [k]: e.target.value })
  const envia = async e => {
    e.preventDefault()
    setError('')
    setOcupado(true)
    try {
      if (modo === 'registro') await post('/api/registro', f)
      else await post('/api/sesion', { correo: f.correo, contrasena: f.contrasena })
      await alEntrar()
    } catch (err) { setError(err.message) } finally { setOcupado(false) }
  }
  return (
    <div className="acceso">
      <section className="acceso-lado">
        <img src="/icono.svg" alt="" width="64" height="64" />
        <h1>Día 17</h1>
        <p>Todo el despacho en un solo lugar, para que el día 17 sea un día normal.</p>
        <ul>
          <li>Descarga masiva de facturas del SAT con la e.firma de cada cliente, sola y de noche.</li>
          <li>Papeles de trabajo de IVA e ISR armados desde los XML, con alertas antes de declarar.</li>
          <li>Calendario de obligaciones de toda la cartera, con los días inhábiles ya considerados.</li>
          <li>Portal para tus clientes: suben sus estados de cuenta y ven lo que deben pagar.</li>
        </ul>
      </section>
      <section className="acceso-forma">
        <form className="tarjeta forma" onSubmit={envia}>
          <h2>{modo === 'registro' ? 'Crea la cuenta de tu despacho' : 'Entrar'}</h2>
          {modo === 'registro' && <>
            <Campo etiqueta="Nombre del despacho"><input value={f.despacho} onChange={cambia('despacho')} required autoComplete="organization" /></Campo>
            <Campo etiqueta="Tu nombre"><input value={f.nombre} onChange={cambia('nombre')} required autoComplete="name" /></Campo>
          </>}
          <Campo etiqueta="Correo"><input type="email" value={f.correo} onChange={cambia('correo')} required autoComplete="email" /></Campo>
          <Campo etiqueta="Contraseña" ayuda={modo === 'registro' ? 'Al menos 10 caracteres.' : null}>
            <input type="password" value={f.contrasena} onChange={cambia('contrasena')} required minLength={modo === 'registro' ? 10 : 1}
                   autoComplete={modo === 'registro' ? 'new-password' : 'current-password'} /></Campo>
          <Aviso tipo="error">{error}</Aviso>
          <button className="btn grande" disabled={ocupado}>{ocupado ? 'Un momento…' : modo === 'registro' ? 'Crear cuenta' : 'Entrar'}</button>
          {estado.registro_abierto && estado.configurado && (
            <button type="button" className="enlace" onClick={() => setModo(modo === 'registro' ? 'entrar' : 'registro')}>
              {modo === 'registro' ? 'Ya tengo cuenta' : 'Crear una cuenta nueva'}</button>
          )}
          <p className="nota">¿Eres cliente de un despacho? Entra con el correo y la contraseña que te dio tu contador.</p>
        </form>
      </section>
    </div>
  )
}
