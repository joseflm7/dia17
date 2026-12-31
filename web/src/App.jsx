import { useCallback, useEffect, useState } from 'react'
import { del, get } from './api.js'
import { Cargando } from './comunes.jsx'
import Acceso from './paginas/Acceso.jsx'
import Cartera from './paginas/Cartera.jsx'
import Calendario from './paginas/Calendario.jsx'
import Cliente from './paginas/Cliente.jsx'
import Ajustes from './paginas/Ajustes.jsx'
import Portal from './paginas/Portal.jsx'

const PAGINAS = [
  { ruta: 'cartera', texto: 'Cartera', C: Cartera, icono: 'M3 7h18v13H3zM8 7V4h8v3M3 12h18' },
  { ruta: 'calendario', texto: 'Calendario', C: Calendario, icono: 'M4 6h16v15H4zM4 10h16M9 3v5M15 3v5' },
  { ruta: 'ajustes', texto: 'Despacho', C: Ajustes, icono: 'M12 15a3 3 0 1 0 0-6a3 3 0 0 0 0 6M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-2.9 1.2V21a2 2 0 1 1-4 0v-.1A1.7 1.7 0 0 0 7 19.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1A1.7 1.7 0 0 0 3 13.6H3a2 2 0 1 1 0-4h.1A1.7 1.7 0 0 0 4.7 7l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1A1.7 1.7 0 0 0 10.4 3V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 2.9 1.2l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0 1.5 2.9H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1' },
]

function ruta() {
  const [r, q = ''] = window.location.hash.replace(/^#\/?/, '').split('?')
  const partes = r.split('/')
  return { partes, pagina: partes[0] || 'cartera', params: Object.fromEntries(new URLSearchParams(q)) }
}

export function ir(pagina, params) {
  window.location.hash = '/' + pagina + (params ? '?' + new URLSearchParams(params) : '')
}

export function Icono({ d, tam = 20 }) {
  return <svg width={tam} height={tam} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"
              strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={d} /></svg>
}

const ROLES = { admin: 'Administración', contador: 'Contador', auxiliar: 'Auxiliar' }

function Panel({ yo, recargar }) {
  const [loc, setLoc] = useState(ruta)
  const [menu, setMenu] = useState(false)
  useEffect(() => {
    const f = () => { setLoc(ruta()); setMenu(false); window.scrollTo(0, 0) }
    window.addEventListener('hashchange', f)
    return () => window.removeEventListener('hashchange', f)
  }, [])
  const esCliente = loc.pagina === 'cliente'
  const pag = esCliente ? { C: Cliente, ruta: 'cartera' } : PAGINAS.find(p => p.ruta === loc.pagina) || PAGINAS[0]
  const C = pag.C
  const salir = async () => { await del('/api/sesion'); recargar() }
  return (
    <div className="marco">
      <header className="barra-movil">
        <button className="btn sec chico" onClick={() => setMenu(!menu)} aria-expanded={menu}>Menú</button>
        <span className="marca-chica"><img src="/icono.svg" alt="" width="24" height="24" />Día 17</span>
      </header>
      <nav className={`lateral ${menu ? 'abierto' : ''}`} aria-label="Secciones">
        <div className="marca"><img src="/icono.svg" alt="" width="36" height="36" />
          <div><strong>Día 17</strong><small>{yo.despacho?.nombre}</small></div></div>
        {PAGINAS.map(p => (
          <a key={p.ruta} href={`#/${p.ruta}`} className={p.ruta === pag.ruta ? 'activo' : ''} aria-current={p.ruta === pag.ruta ? 'page' : undefined}>
            <Icono d={p.icono} />{p.texto}
          </a>
        ))}
        <div className="pie-lateral">
          <span>{yo.nombre} · {ROLES[yo.rol]}</span>
          <button className="enlace claro" onClick={salir}>Cerrar sesión</button>
          <small>Versión {yo.version}</small>
        </div>
      </nav>
      <main className="contenido">
        <C key={loc.pagina + loc.partes.join('/') + JSON.stringify(loc.params)} yo={yo} partes={loc.partes} params={loc.params} recargarYo={recargar} />
      </main>
    </div>
  )
}

export default function App() {
  const [estado, setEstado] = useState(null)
  const [yo, setYo] = useState(undefined)
  const recargar = useCallback(async () => {
    const e = await get('/api/estado')
    setEstado(e)
    try { setYo(await get('/api/yo')) } catch { setYo(null) }
  }, [])
  useEffect(() => { recargar().catch(() => setEstado({ error: true })) }, [recargar])

  if (estado?.error) return <div className="centrado"><p>No se pudo conectar con el sistema. Revisa que el programa esté abierto.</p></div>
  if (!estado || yo === undefined) return <div className="centrado"><Cargando /></div>
  if (!yo) return <Acceso estado={estado} alEntrar={recargar} />
  if (yo.rol === 'cliente') return <Portal yo={yo} recargar={recargar} />
  return <Panel yo={yo} recargar={recargar} />
}
