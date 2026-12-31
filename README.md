# Día 17 · Sistema para despachos contables

Día 17 reúne en un solo lugar el trabajo mensual de un despacho con muchos clientes: baja las facturas del SAT, arma los papeles de trabajo de IVA e ISR, lleva el calendario de obligaciones de toda la cartera y le da a cada cliente su propio portal.

![Cartera](docs/cartera.png)

## Qué hace

**Descarga masiva del SAT**
- Usa el servicio web de Descarga Masiva **versión 1.5** (en producción desde el 30 de mayo de 2025), con la e.firma de cada cliente.
- Pide emitidos y recibidos, en XML y en metadata. La metadata sirve para detectar cancelaciones.
- Revisa sola cada cierto tiempo hasta que el SAT prepara los paquetes, los baja y los importa sin duplicar comprobantes.
- **Descarga automática diaria** (opcional) del mes anterior y del actual.
- La llave privada se guarda **cifrada**. La llave maestra vive fuera de la base de datos.
- La contraseña solo se guarda si el despacho lo elige. Si no, vive en memoria unas horas.
- Rechaza un CSD, una e.firma vencida o la de otro RFC.

**Papeles de trabajo**, calculados desde los XML:
- **IVA en flujo de efectivo**: facturas PUE, complementos de pago 2.0 (con impuestos por documento), notas de crédito, tasas 16 %, 8 %, 0 % y exento. También la opción de RESICO al 7 %.
- **ISR**:
  - personas morales: coeficiente de utilidad sobre ingresos nominales;
  - RESICO de personas físicas y morales;
  - actividad empresarial (tarifa acumulada del art. 96);
  - arrendamiento, con deducción ciega o comprobada.
- **Retenciones a terceros** y **base para la DIOT** por proveedor.
- **Alertas antes de declarar**:
  - proveedores en la lista del **69-B**;
  - gastos en efectivo de más de $2,000;
  - PPD sin complemento;
  - PUE con forma 99;
  - uso de CFDI no deducible;
  - cancelaciones posteriores al cierre;
  - complementos de facturas que faltan.
- **Cierre con huella SHA-256**. Si después llegan comprobantes que cambian las cifras, el sistema avisa que puede hacer falta una complementaria.
- **Salidas**: Excel con fórmulas (rastreable a cada UUID) y reporte PDF para el cliente.

**Conciliación bancaria**
- Lee el estado de cuenta en CSV o Excel y lo cruza con las facturas PUE y los complementos de pago.
- Sugiere qué hacer con lo que no tiene CFDI: comisiones, impuestos, efectivo.

**Calendario de obligaciones** de toda la cartera
- Día 17, DIOT (regla 4.5.1), contabilidad electrónica, IMSS, INFONAVIT bimestral, ISN, anual y PTU.
- Recorre los plazos que caen en día inhábil: fines de semana, días de la LFT, Jueves y Viernes Santo, 12 de diciembre y los días que agregue el despacho.

**Portal del cliente**
- Ve sus obligaciones y cuánto paga cada mes.
- Sube estados de cuenta y facturas contra las solicitudes del despacho.
- Descarga reportes y líneas de captura, y manda mensajes.
- Desde la ficha del cliente, el despacho abre WhatsApp con un recordatorio ya escrito. Lo envía una persona; nada se manda solo.

**Equipo y trazabilidad**
- Roles de administración, contador y auxiliar. Un auxiliar no puede cerrar papeles.
- **Bitácora encadenada** que no se puede editar ni borrar.

| | |
|---|---|
| ![Papel de trabajo](docs/papel.png) | ![Calendario](docs/calendario.png) |
| ![Conciliación](docs/banco.png) | ![Portal del cliente](docs/portal.png) |

## Cómo se usa

**En Windows (una sola computadora o la red de la oficina)**
1. Descarga `Dia17.exe` de *Releases* y ábrelo. Se abre el navegador.
2. El resto del equipo entra con la dirección que aparece en la ventana negra.
3. Los datos quedan en `%LOCALAPPDATA%\Dia17`, con un respaldo diario.
4. Respalda también `dia17.llave`: sin él no se pueden usar las e.firmas guardadas.

**En la nube (para el portal de clientes)**
1. Usa el `Dockerfile` con un disco persistente en `/datos`.
2. Define la variable `DIA17_LLAVE_MAESTRA`.
3. En este modo pueden convivir varios despachos.

**Para desarrollar**
```bash
pip install -r requirements-dev.txt
python -m pytest -q                       # pruebas, incluida una descarga contra un SAT simulado que verifica los sellos
DIA17_DB=demo.sqlite3 python scripts/demo.py   # datos ficticios: demo@dia17.mx / demostracion-2027
cd web && npm ci && npm run build && cd ..
DIA17_DB=demo.sqlite3 uvicorn app.main:app --port 8017
```

## Notas

- Los cálculos son una **propuesta** para que el contador la revise: cada cifra se puede rastrear hasta su UUID.
- La tarifa del art. 96 es la del Anexo 8 de la RMF 2026, que sigue vigente mientras no se publique otra.
- Las tasas de RESICO corresponden a 2027.
- Todos los datos de la demostración y de las capturas son ficticios.
- La e.firma de las pruebas está autofirmada y no es del SAT.
- Ningún dato de contribuyentes reales vive en este repositorio.

Hecho por José Francisco López Macías · [joseflm7.github.io](https://joseflm7.github.io)
