# Matriz de permisos — perfiles de referencia

> Generado por `scripts/permission_reference_matrix.py` (SDLC-ARQ-PERM-006). No editar a mano: vuelva a generarlo con `--write`.
> Fuente de roles y concesiones: base nacida limpia (m000 + motor de migraciones).

Perfiles de **análisis** (`requisitos-arquitectura.md` §3): no se crean roles ni se conceden permisos a partir de este documento. Los permisos finales se derivan de la configuración existente y de una política aprobada.

Roles presentes: `admin`, `almacen`, `asset_administrator`, `asset_auditor`, `asset_custodian`, `asset_data_steward`, `asset_disposal_approver`, `asset_maintenance_supervisor`, `asset_manager`, `asset_operator`, `asset_physical_auditor`, `asset_technician`, `asset_viewer`, `cajero`, `gerente`, `repartidor`, `solo_lectura`, `system_owner`.

## Perfil → rol

| Perfil | Rol(es) | Nota |
|---|---|---|
| Cajero | `cajero` | Rol sembrado `cajero` («Ventas, caja y clientes»). |
| Supervisor de caja | — | Ningún rol sembrado lo representa. |
| Gerente | `gerente` | Rol sembrado `gerente`. |
| Logística | `repartidor` | Aproximado: el único rol sembrado del área es `repartidor` («Solo módulo delivery»); no hay rol de operación logística. |
| Compras | `almacen` | Aproximado: `almacen` («Inventario, compras y recepción») es el único rol sembrado con Compras; no hay rol de compras propio. |
| Almacén | `almacen` | Rol sembrado `almacen`. |
| Producción | — | Ningún rol sembrado lo representa. |
| Finanzas | — | Ningún rol sembrado lo representa. |
| Administración | `admin`, `system_owner` | Roles reservados de acceso total (`principals.FULL_ACCESS_ROLE_NAMES`): reciben el comodín `*`, sus filas no limitan nada. |

## Resumen por módulo (acciones concedidas / acciones del catálogo)

`*` = acceso total por rol reservado · `—` = sin rol que represente el perfil.

| Módulo | Cajero | Supervisor de caja | Gerente | Logística | Compras | Almacén | Producción | Finanzas | Administración |
|---|---|---|---|---|---|---|---|---|---|
| `ACTIVOS` | 0/83 | — | 0/83 | 0/83 | 0/83 | 0/83 | — | — | * |
| `CAJA` | 38/95 | — | 79/95 | 0/95 | 0/95 | 0/95 | — | — | * |
| `CALIDAD` | 0/3 | — | 2/3 | 0/3 | 1/3 | 1/3 | — | — | * |
| `CLIENTES` | 28/85 | — | 73/85 | 0/85 | 0/85 | 0/85 | — | — | * |
| `CLIENTES_CRM` | 1/5 | — | 1/5 | 0/5 | 0/5 | 0/5 | — | — | * |
| `COMPRAS` | 0/77 | — | 77/77 | 0/77 | 11/77 | 11/77 | — | — | * |
| `CONFIGURACION` | 0/57 | — | 14/57 | 0/57 | 0/57 | 0/57 | — | — | * |
| `CONFIG_HARDWARE` | 0/1 | — | 0/1 | 0/1 | 0/1 | 0/1 | — | — | * |
| `CONFIG_MODULOS` | 0/1 | — | 0/1 | 0/1 | 0/1 | 0/1 | — | — | * |
| `CONFIG_SEGURIDAD` | 0/2 | — | 0/2 | 0/2 | 0/2 | 0/2 | — | — | * |
| `COTIZACIONES` | 9/12 | — | 11/12 | 0/12 | 0/12 | 0/12 | — | — | * |
| `CRM` | 17/97 | — | 81/97 | 0/97 | 0/97 | 0/97 | — | — | * |
| `DASHBOARD` | 1/5 | — | 5/5 | 0/5 | 1/5 | 1/5 | — | — | * |
| `DELIVERY` | 1/51 | — | 3/51 | 0/51 | 0/51 | 0/51 | — | — | * |
| `DISPOSITIVOS` | 0/8 | — | 6/8 | 0/8 | 0/8 | 0/8 | — | — | * |
| `DOCUMENTOS` | 0/12 | — | 2/12 | 0/12 | 0/12 | 0/12 | — | — | * |
| `FINANZAS` | 0/53 | — | 0/53 | 0/53 | 0/53 | 0/53 | — | — | * |
| `FINANZAS_UNIFICADAS` | 0/5 | — | 5/5 | 0/5 | 0/5 | 0/5 | — | — | * |
| `GROWTH_ENGINE` | 1/63 | — | 40/63 | 0/63 | 0/63 | 0/63 | — | — | * |
| `INTELIGENCIA_BI` | 0/80 | — | 0/80 | 0/80 | 0/80 | 0/80 | — | — | * |
| `INVENTARIO` | 4/71 | — | 5/71 | 0/71 | 2/71 | 2/71 | — | — | * |
| `LOGISTICA` | 0/12 | — | 12/12 | 0/12 | 6/12 | 6/12 | — | — | * |
| `MERMA` | 3/54 | — | 28/54 | 0/54 | 5/54 | 5/54 | — | — | * |
| `PANTALLA_CLIENTE` | 0/7 | — | 3/7 | 0/7 | 0/7 | 0/7 | — | — | * |
| `POS` | 19/31 | — | 31/31 | 0/31 | 0/31 | 0/31 | — | — | * |
| `PRECIOS` | 0/23 | — | 19/23 | 0/23 | 0/23 | 0/23 | — | — | * |
| `PRODUCCION` | 0/95 | — | 94/95 | 0/95 | 43/95 | 43/95 | — | — | * |
| `PRODUCTOS` | 1/68 | — | 64/68 | 0/68 | 43/68 | 43/68 | — | — | * |
| `PROVEEDORES` | 0/21 | — | 5/21 | 0/21 | 5/21 | 5/21 | — | — | * |
| `REPORTES_BI` | 0/5 | — | 5/5 | 0/5 | 0/5 | 0/5 | — | — | * |
| `RRHH` | 0/34 | — | 34/34 | 0/34 | 0/34 | 0/34 | — | — | * |
| `TARJETAS_FIDELIDAD` | 0/27 | — | 15/27 | 0/27 | 0/27 | 0/27 | — | — | * |
| `TESORERIA` | 0/5 | — | 5/5 | 0/5 | 0/5 | 0/5 | — | — | * |
| `TRANSFERENCIAS` | 0/49 | — | 3/49 | 0/49 | 3/49 | 3/49 | — | — | * |
| `USUARIOS` | 0/5 | — | 4/5 | 0/5 | 0/5 | 0/5 | — | — | * |

## Detalle por perfil

### Cajero

- `CAJA`: `cajon.abrir`, `conteo.capturar`, `conteo.confirmar`, `conteo.iniciar`, `conteo.ver`, `corte_x.generar`, `corte_x.imprimir`, `corte_x.ver`, `corte_z.generar`, `corte_z.imprimir`, `corte_z.ver`, `diferencia.explicar`, `diferencia.ver`, `entrega.entregar`, `entrega.preparar`, `entrega.ver`, `evento_cajon.ver`, `imprimir`, `movimiento.ingreso`, `movimiento.retiro`, `movimiento.safe_drop`, `movimiento.ver`, `pago.registrar`, `pago.ver`, `reembolso.ejecutar`, `reembolso.solicitar`, `reembolso.ver`, `retiro_seguridad.crear`, `retiro_seguridad.ver`, `terminal.operar`, `turno.abrir`, `turno.cerrar`, `turno.pre_cerrar`, `turno.reanudar`, `turno.suspender`, `turno.ver`, `ver`, `ver.sucursal_propia`
- `CLIENTES`: `acceso`, `buscar`, `consentimiento.capturar`, `consentimiento.retirar`, `consentimiento.ver`, `contacto.crear`, `contacto.editar`, `contacto.marcar_principal`, `contacto.ver`, `crear`, `credito.ver_resumen`, `dashboard.ver`, `direccion.crear`, `direccion.editar`, `direccion.marcar_predeterminada`, `direccion.ver`, `editar`, `elegibilidad_comercial.verificar`, `entregas.ver`, `fidelidad.ver`, `fiscal.editar`, `fiscal.ver`, `pedidos.ver`, `preferencia_comunicacion.gestionar`, `preferencia_comunicacion.ver`, `ver`, `ver.compania`, `whatsapp.ver`
- `CLIENTES_CRM`: `ver`
- `COTIZACIONES`: `cancelar`, `convertir`, `crear`, `editar`, `enviar`, `exportar`, `registrar_respuesta`, `ver`, `ver.propia`
- `CRM`: `actividades.completar`, `actividades.crear`, `actividades.ver`, `casos.crear`, `casos.editar`, `casos.ver`, `casos.ver.propia`, `notas.crear`, `notas.editar.propia`, `notas.eliminar.propia`, `notas.ver`, `recordatorios.crear`, `sla.ver`, `tareas.completar`, `tareas.crear`, `tareas.reprogramar`, `tareas.ver`
- `DASHBOARD`: `ver`
- `DELIVERY`: `pedido.crear`
- `GROWTH_ENGINE`: `puntos.canjear`
- `INVENTARIO`: `reserva.crear`, `reserva.liberar`, `reserva.ver`, `ver`
- `MERMA`: `enviar`, `registro.ver`, `reportar`
- `POS`: `abrir`, `acceso`, `bascula.usar`, `crear`, `descuento`, `pago.efectivo`, `pago.mercado_pago`, `pago.mixto`, `pago.tarjeta`, `pago.transferencia`, `pago.vale`, `ticket.reimprimir`, `venta.completar`, `venta.linea_actualizar`, `venta.linea_agregar`, `venta.linea_eliminar`, `venta.reanudar`, `venta.suspender`, `ver`
- `PRODUCTOS`: `ver`

### Supervisor de caja

Sin rol en la configuración actual: brecha a cubrir con una política aprobada.

### Gerente

- `CAJA`: `caja.ver`, `cajon.abrir`, `cajon.abrir_sin_venta`, `cajon.ver`, `configuracion.ver`, `conteo.cancelar`, `conteo.capturar`, `conteo.confirmar`, `conteo.iniciar`, `conteo.sobrescribir`, `conteo.ver`, `conteo.ver_esperado`, `corte_x.generar`, `corte_x.imprimir`, `corte_x.reimprimir`, `corte_x.ver`, `corte_z.generar`, `corte_z.imprimir`, `corte_z.reimprimir`, `corte_z.revisar`, `corte_z.ver`, `deposito.cancelar`, `deposito.preparar`, `deposito.ver`, `diferencia.explicar`, `diferencia.resolver`, `diferencia.revisar`, `diferencia.ver`, `entrega.cancelar`, `entrega.disputar`, `entrega.entregar`, `entrega.preparar`, `entrega.recibir`, `entrega.ver`, `evento_cajon.ver`, `exportar`, `hardware.diagnosticar`, `hardware.ver`, `imprimir`, `medio_pago.ver`, `movimiento.autorizar_exceso`, `movimiento.ingreso`, `movimiento.intervenir`, `movimiento.retiro`, `movimiento.reversar`, `movimiento.safe_drop`, `movimiento.ver`, `notificacion.ver`, `pago.registrar`, `pago.reversar`, `pago.ver`, `reembolso.autorizar`, `reembolso.ejecutar`, `reembolso.sobrescribir`, `reembolso.solicitar`, `reembolso.ver`, `reimprimir`, `retiro_seguridad.autorizar`, `retiro_seguridad.crear`, `retiro_seguridad.ver`, `sync.ver`, `terminal.operar`, `terminal.ver`, `terminal_pago.conciliar_operacion`, `terminal_pago.ver`, `turno.abrir`, `turno.cerrar`, `turno.forzar_cierre`, `turno.intervenir`, `turno.pre_cerrar`, `turno.reanudar`, `turno.reasignar`, `turno.suspender`, `turno.ver`, `ver`, `ver.auditoria`, `ver.importes_sensibles`, `ver.sucursal_propia`, `ver.sucursales_asignadas`
- `CALIDAD`: `inspeccion.decidir`, `inspeccion.ver`
- `CLIENTES`: `acceso`, `activar`, `auditoria.ver`, `bloquear`, `buscar`, `buscar.global`, `calidad.resolver`, `calidad.ver`, `cerrar`, `configuracion.ver`, `consentimiento.capturar`, `consentimiento.evidencia.ver`, `consentimiento.retirar`, `consentimiento.ver`, `contacto.crear`, `contacto.editar`, `contacto.eliminar`, `contacto.marcar_principal`, `contacto.ver`, `contacto.verificar`, `crear`, `credito.aprobar`, `credito.bloquear`, `credito.cerrar`, `credito.exportar`, `credito.historial.ver`, `credito.limite.editar`, `credito.limite.sobrescribir`, `credito.reabrir`, `credito.rechazar`, `credito.revisar`, `credito.solicitar`, `credito.suspender`, `credito.ver`, `credito.ver_resumen`, `credito.ver_sensible`, `dashboard.ver`, `desactivar`, `direccion.crear`, `direccion.editar`, `direccion.eliminar`, `direccion.marcar_predeterminada`, `direccion.ver`, `duplicados.descartar`, `duplicados.fusionar`, `duplicados.revisar`, `duplicados.ver`, `editar`, `editar.sensible`, `elegibilidad_comercial.verificar`, `entregas.ver`, `exportar`, `fidelidad.ver`, `fiscal.editar`, `fiscal.validar`, `fiscal.ver`, `importar`, `importar.aprobar`, `pedidos.ver`, `preferencia_comunicacion.gestionar`, `preferencia_comunicacion.ver`, `privacidad.solicitud.crear`, `privacidad.solicitud.procesar`, `privacidad.solicitud.ver`, `reabrir`, `sensible.ver`, `suspender`, `sync_conflictos.resolver`, `sync_conflictos.ver`, `ver`, `ver.compania`, `ver.sucursal`, `whatsapp.ver`
- `CLIENTES_CRM`: `ver`
- `COMPRAS`: `anticipo.usar`, `calidad.inspeccionar`, `calidad.liberar`, `condiciones.mixtas`, `cotizacion.adjudicar`, `cotizacion.capturar`, `cotizacion.comparar`, `cotizacion.editar`, `cotizacion.sobrescribir_seleccion`, `credito_proveedor.usar`, `directa.cancelar`, `directa.confirmar`, `directa.crear`, `directa.crear_producto`, `directa.editar`, `directa.guardar_borrador`, `directa.imprimir`, `directa.proveedor_ocasional`, `directa.reversar`, `directa.sobre_recibir`, `directa.sobrescribir_costo`, `directa.sobrescribir_precio`, `directa.ver`, `exportar`, `factura.bloquear`, `factura.cancelar`, `factura.capturar`, `factura.conciliar`, `factura.editar`, `factura.liberar_diferencia`, `factura.ver`, `limite.sobrescribir`, `orden.aprobar`, `orden.cancelar`, `orden.cerrar`, `orden.confirmar`, `orden.crear`, `orden.editar`, `orden.enviar`, `orden.enviar_aprobacion`, `orden.ver`, `orden.versionar`, `pago.caja_chica`, `pago.inmediato`, `pago.tesoreria`, `pago.transferencia`, `pago.ver_referencia`, `recepcion.completar`, `recepcion.crear`, `recepcion.cuarentena`, `recepcion.devolucion`, `recepcion.directa`, `recepcion.parcial`, `recepcion.peso_manual`, `recepcion.rechazar`, `recepcion.reversar`, `recepcion.tolerancia`, `recepcion.ver`, `rfq.crear`, `rfq.enviar`, `solicitud.aprobar`, `solicitud.cancelar`, `solicitud.crear`, `solicitud.editar`, `solicitud.enviar`, `solicitud.rechazar`, `solicitud.ver`, `ver`, `ver.analitica`, `ver.auditoria`, `ver.costos`, `ver.credito_proveedor`, `ver.margenes`, `ver.pagos`, `ver.sucursal_propia`, `ver.sucursales_asignadas`, `ver.todas_sucursales`
- `CONFIGURACION`: `actualizacion.ver`, `apariencia.ver`, `auditoria.ver`, `empresa.ver`, `estacion.ver`, `flag.ver`, `integracion.ver`, `notificacion.ver`, `offline.ver`, `organizacion.ver`, `rol.ver`, `sucursal.ver`, `usuario.ver`, `ver`
- `COTIZACIONES`: `aprobar`, `cancelar`, `convertir`, `crear`, `editar`, `enviar`, `exportar`, `registrar_respuesta`, `ver`, `ver.propia`, `ver.sucursal`
- `CRM`: `actividades.cancelar`, `actividades.completar`, `actividades.crear`, `actividades.editar`, `actividades.reasignar`, `actividades.ver`, `automatizaciones.ver`, `automatizaciones.ver_ejecuciones`, `carteras.asignar`, `carteras.ver`, `casos.asignar`, `casos.cerrar`, `casos.crear`, `casos.editar`, `casos.escalar`, `casos.reabrir`, `casos.reasignar`, `casos.resolver`, `casos.ver`, `casos.ver.propia`, `casos.ver.sensible`, `casos.ver.sucursal`, `etiquetas.asignar`, `etiquetas.crear`, `etiquetas.editar`, `etiquetas.remover`, `etiquetas.ver`, `forecast.ver`, `forecast.ver.equipo`, `leads.archivar`, `leads.asignar`, `leads.calificar`, `leads.convertir`, `leads.crear`, `leads.descalificar`, `leads.editar`, `leads.exportar`, `leads.reasignar`, `leads.ver`, `leads.ver.propia`, `leads.ver.sucursal`, `notas.crear`, `notas.crear.privada`, `notas.editar.propia`, `notas.eliminar.propia`, `notas.ver`, `notas.ver.privada`, `oportunidades.asignar`, `oportunidades.cambiar_etapa`, `oportunidades.crear`, `oportunidades.editar`, `oportunidades.marcar_ganada`, `oportunidades.marcar_perdida`, `oportunidades.reabrir`, `oportunidades.reasignar`, `oportunidades.sobrescribir_etapa`, `oportunidades.ver`, `oportunidades.ver.propia`, `oportunidades.ver.sucursal`, `pipeline.ver`, `propietario.asignar`, `propietario.reasignar`, `propietario.ver`, `recordatorios.crear`, `segmentos.asignar`, `segmentos.crear`, `segmentos.editar`, `segmentos.remover`, `segmentos.ver`, `sla.sobrescribir`, `sla.ver`, `sync_conflictos.resolver`, `sync_conflictos.ver`, `tareas.asignar`, `tareas.cancelar`, `tareas.completar`, `tareas.crear`, `tareas.reasignar`, `tareas.reprogramar`, `tareas.ver`, `territorios.ver`
- `DASHBOARD`: `crear`, `editar`, `eliminar`, `exportar`, `ver`
- `DELIVERY`: `alertas.ver`, `exportar`, `pedido.crear`
- `DISPOSITIVOS`: `asignar`, `configuracion.gestionar`, `crear`, `editar`, `probar`, `ver`
- `DOCUMENTOS`: `campana.ver`, `plantilla.ver`
- `FINANZAS_UNIFICADAS`: `crear`, `editar`, `eliminar`, `exportar`, `ver`
- `GROWTH_ENGINE`: `acceso`, `antifraude.ver`, `auditoria.ver`, `campana.crear`, `campana.ver`, `configuracion.ver`, `cumpleanos.ver`, `cupon.cancelar`, `cupon.canjear`, `cupon.emitir`, `cupon.ver`, `dashboard.ver`, `lote.crear`, `lote.imprimir`, `lote.ver`, `membresia.cerrar`, `membresia.inscribir`, `membresia.suspender`, `membresia.ver`, `nivel.ver`, `programa.ver`, `puntos.acreditar`, `puntos.ajustar`, `puntos.canjear`, `puntos.reversar`, `puntos.ver`, `recompensa.canjear`, `recompensa.ver`, `referido.gestionar`, `referido.ver`, `retencion.ver`, `reto.ver`, `sorteo.boleto_imprimir`, `sorteo.boleto_reimprimir`, `sorteo.ver`, `vale.cancelar`, `vale.canjear`, `vale.emitir`, `vale.ver`, `ver`
- `INVENTARIO`: `exportar`, `reserva.crear`, `reserva.liberar`, `reserva.ver`, `ver`
- `LOGISTICA`: `contenedor.adjuntar`, `contenedor.escanear`, `contenedor.gestionar`, `contenedor.liberar`, `contenedor.mover`, `contenedor.sellar`, `embarque.crear`, `embarque.despachar`, `embarque.forzar`, `embarque.recibir`, `embarque.ver`, `etiqueta.imprimir`
- `MERMA`: `acceso`, `accion_correctiva.ver`, `alertas.ver`, `analisis.ver`, `aprobar`, `aprobar_sobre_limite`, `borrador.editar`, `caducidad_dano.ver`, `calidad.ver`, `costo.ver`, `disposicion.ver`, `enviar`, `exportar`, `inventario.aplicar`, `inventario.ver`, `investigacion.ver`, `pendientes.ver`, `produccion.ver`, `rechazar`, `recuperacion.ver`, `registro.ver`, `rendimiento.ver`, `reportar`, `resumen.ver`, `revisar`, `valorizar`, `ver`, `ver.sucursal_propia`
- `PANTALLA_CLIENTE`: `contenido.ver`, `metricas.ver`, `ver`
- `POS`: `abrir`, `acceso`, `bascula.usar`, `cajon.abrir_manual`, `cancelar`, `crear`, `descuento`, `descuento.personalizado`, `descuento.sobrescribir`, `devolucion`, `dispositivo.diagnostico_ver`, `factura.solicitar`, `pago.credito`, `pago.efectivo`, `pago.mercado_pago`, `pago.mixto`, `pago.tarjeta`, `pago.transferencia`, `pago.vale`, `precio.sobrescribir`, `reverso`, `ticket.reimprimir`, `venta.completar`, `venta.linea_actualizar`, `venta.linea_agregar`, `venta.linea_eliminar`, `venta.reanudar`, `venta.reanudar_ajena`, `venta.sin_existencia`, `venta.suspender`, `ver`
- `PRECIOS`: `acceder`, `auditoria.ver`, `costo.ver`, `exportar`, `lista.activar`, `lista.aprobar`, `lista.cliente.asignar`, `lista.crear`, `lista.desactivar`, `lista.editar`, `lista.enviar`, `lista.ver`, `margen.ver`, `precio.crear`, `precio.editar`, `precio.minimo.excepcion`, `sucursal.gestionar`, `ver`, `volumen.gestionar`
- `PRODUCCION`: `acceso`, `alerta.enviar`, `alertas.ver`, `analisis.ver`, `bascula.gestionar`, `calidad.solicitar_inspeccion`, `calidad.ver`, `configuracion.editar`, `configuracion.ver`, `consumo.capturar`, `consumo.sobrescribir`, `dashboard.ver`, `derivados.ver`, `despiece.ver`, `empaque.ejecutar`, `empaque_etiquetado.ver`, `en_proceso.ver`, `equipo.asignar`, `equipo.gestionar`, `equipo.liberar`, `equipo.mantenimiento`, `equipo.ver`, `etiqueta.imprimir`, `etiqueta.reimprimir`, `exportar`, `incidencia.reportar`, `incidencia.resolver`, `incidencias.ver`, `lotes_producidos.ver`, `material.asignar`, `material.sustituir`, `material.ver`, `merma.solicitar`, `notificacion.gestionar`, `operario.asignar`, `operario.liberar`, `orden.aprobar`, `orden.cancelar`, `orden.cerrar`, `orden.completar`, `orden.crear`, `orden.editar`, `orden.iniciar`, `orden.liberar`, `orden.pausar`, `orden.reanudar`, `orden.reversar`, `orden.ver`, `output.capturar`, `output.coproducto.capturar`, `output.derivado.capturar`, `output.merma.capturar`, `output.subproducto.capturar`, `output.ver`, `peso.capturar`, `peso.capturar_manual`, `peso.ver`, `plan.aprobar`, `plan.cancelar`, `plan.crear`, `plan.editar`, `plan.ver`, `preparacion.ver`, `recurso.gestionar`, `recurso.ver`, `rendimiento.aprobar`, `rendimiento.revisar`, `rendimiento.sobrescribir`, `rendimiento.ver`, `reproceso.aprobar`, `reproceso.cerrar`, `reproceso.crear`, `reproceso.ejecutar`, `reproceso.ver`, `sacrificio.acceso`, `sacrificio.ante_mortem.registrar`, `sacrificio.canal.clasificar`, `sacrificio.canal.crear`, `sacrificio.decomiso.registrar`, `sacrificio.ejecutar`, `sacrificio.enfriamiento.gestionar`, `sacrificio.lote_animal.gestionar`, `sacrificio.orden.aprobar`, `sacrificio.orden.crear`, `sacrificio.post_mortem.registrar`, `sacrificio.recepcion_animal`, `transformacion_directa.ejecutar`, `trazabilidad.ver`, `ver`, `ver.auditoria`, `ver.sucursal_propia`, `ver.sucursales_asignadas`, `ver.todas_sucursales`, `whatsapp.gestionar`
- `PRODUCTOS`: `acceso`, `activar`, `aprobar`, `archivar`, `atributo.gestionar`, `atributo.ver`, `bloquear`, `categoria.gestionar`, `categoria.ver`, `clasificacion_carnica.gestionar`, `clasificacion_carnica.ver`, `codigo.sobrescribir`, `codigo_alterno.gestionar`, `codigo_barras.gestionar`, `combo.gestionar`, `combo.ver`, `configuracion.ver`, `conversion.gestionar`, `corte.gestionar`, `corte.ver`, `crear`, `descontinuar`, `despiece.gestionar`, `despiece.ver`, `editar`, `eliminar`, `enviar_revision`, `especie.gestionar`, `especie.ver`, `exportar`, `externo.aprobar`, `externo.buscar`, `externo.importar`, `externo.revisar`, `imagen.gestionar`, `importacion.aprobar`, `importacion.ejecutar`, `interno.activar`, `interno.crear`, `interno.editar`, `interno.ver`, `marca.gestionar`, `marca.ver`, `receta.activar`, `receta.aprobar`, `receta.crear`, `receta.editar`, `receta.ver`, `rendimiento.activar`, `rendimiento.aprobar`, `rendimiento.crear`, `rendimiento.editar`, `rendimiento.ver`, `sucursal.gestionar`, `sucursal.ver`, `surtido.gestionar`, `unidad.gestionar`, `unidad.ver`, `variante.generar`, `ver`, `ver.auditoria`, `ver.carnico`, `ver.costo_referencia`, `ver.interno`
- `PROVEEDORES`: `crear`, `editar`, `eliminar`, `exportar`, `ver`
- `REPORTES_BI`: `crear`, `editar`, `eliminar`, `exportar`, `ver`
- `RRHH`: `asistencia.aprobar_ajuste`, `asistencia.justificar`, `asistencia.registrar_manual`, `asistencia.solicitar_ajuste`, `asistencia.ver`, `asistencia.ver_auditoria`, `checador.gestionar`, `checador.registrar`, `concepto.aprobar`, `concepto.capturar`, `configuracion.gestionar`, `empleado.baja`, `empleado.crear`, `empleado.editar`, `empleado.ver`, `nomina.autorizar`, `nomina.cancelar`, `nomina.complementaria`, `nomina.generar`, `nomina.pagar`, `nomina.recibo`, `nomina.revertir_pago`, `nomina.ver`, `permiso.ajustar_saldo`, `permiso.aprobar`, `permiso.autoaprobar`, `permiso.cancelar_aprobado`, `permiso.solicitar`, `permiso.ver`, `prestamo.otorgar`, `turno.gestionar`, `ver`, `ver.sucursales_asignadas`, `ver.todas_sucursales`
- `TARJETAS_FIDELIDAD`: `acceso`, `auditoria.ver`, `configuracion.ver`, `lote.crear`, `lote.imprimir`, `plantilla.ver`, `reimprimir`, `tarjeta.activar`, `tarjeta.asignar`, `tarjeta.bloquear`, `tarjeta.cancelar`, `tarjeta.crear`, `tarjeta.reponer`, `tarjeta.ver`, `ver`
- `TESORERIA`: `crear`, `editar`, `eliminar`, `exportar`, `ver`
- `TRANSFERENCIAS`: `crear`, `exportar`, `ver`
- `USUARIOS`: `crear`, `editar`, `exportar`, `ver`

### Logística


### Compras

- `CALIDAD`: `inspeccion.ver`
- `COMPRAS`: `directa.ver`, `exportar`, `orden.ver`, `recepcion.completar`, `recepcion.crear`, `recepcion.parcial`, `recepcion.peso_manual`, `recepcion.rechazar`, `recepcion.ver`, `ver`, `ver.sucursal_propia`
- `DASHBOARD`: `ver`
- `INVENTARIO`: `exportar`, `ver`
- `LOGISTICA`: `contenedor.escanear`, `contenedor.liberar`, `contenedor.mover`, `embarque.recibir`, `embarque.ver`, `etiqueta.imprimir`
- `MERMA`: `enviar`, `exportar`, `registro.ver`, `reportar`, `ver`
- `PRODUCCION`: `acceso`, `alertas.ver`, `calidad.ver`, `configuracion.ver`, `consumo.capturar`, `dashboard.ver`, `derivados.ver`, `despiece.ver`, `empaque.ejecutar`, `empaque_etiquetado.ver`, `en_proceso.ver`, `etiqueta.imprimir`, `exportar`, `incidencia.reportar`, `incidencias.ver`, `lotes_producidos.ver`, `material.asignar`, `material.ver`, `merma.solicitar`, `orden.cerrar`, `orden.completar`, `orden.crear`, `orden.iniciar`, `orden.liberar`, `orden.pausar`, `orden.reanudar`, `orden.ver`, `output.capturar`, `output.coproducto.capturar`, `output.derivado.capturar`, `output.merma.capturar`, `output.subproducto.capturar`, `output.ver`, `peso.capturar`, `peso.ver`, `preparacion.ver`, `rendimiento.aprobar`, `rendimiento.revisar`, `rendimiento.ver`, `transformacion_directa.ejecutar`, `trazabilidad.ver`, `ver`, `ver.sucursal_propia`
- `PRODUCTOS`: `acceso`, `atributo.gestionar`, `atributo.ver`, `categoria.gestionar`, `categoria.ver`, `clasificacion_carnica.gestionar`, `clasificacion_carnica.ver`, `codigo_alterno.gestionar`, `codigo_barras.gestionar`, `combo.gestionar`, `combo.ver`, `configuracion.ver`, `conversion.gestionar`, `corte.gestionar`, `corte.ver`, `crear`, `despiece.gestionar`, `despiece.ver`, `editar`, `enviar_revision`, `especie.ver`, `exportar`, `externo.buscar`, `imagen.gestionar`, `importacion.ejecutar`, `interno.crear`, `interno.editar`, `interno.ver`, `marca.gestionar`, `marca.ver`, `receta.crear`, `receta.editar`, `receta.ver`, `rendimiento.crear`, `rendimiento.editar`, `rendimiento.ver`, `sucursal.ver`, `unidad.gestionar`, `unidad.ver`, `variante.generar`, `ver`, `ver.carnico`, `ver.interno`
- `PROVEEDORES`: `crear`, `editar`, `eliminar`, `exportar`, `ver`
- `TRANSFERENCIAS`: `crear`, `exportar`, `ver`

### Almacén

- `CALIDAD`: `inspeccion.ver`
- `COMPRAS`: `directa.ver`, `exportar`, `orden.ver`, `recepcion.completar`, `recepcion.crear`, `recepcion.parcial`, `recepcion.peso_manual`, `recepcion.rechazar`, `recepcion.ver`, `ver`, `ver.sucursal_propia`
- `DASHBOARD`: `ver`
- `INVENTARIO`: `exportar`, `ver`
- `LOGISTICA`: `contenedor.escanear`, `contenedor.liberar`, `contenedor.mover`, `embarque.recibir`, `embarque.ver`, `etiqueta.imprimir`
- `MERMA`: `enviar`, `exportar`, `registro.ver`, `reportar`, `ver`
- `PRODUCCION`: `acceso`, `alertas.ver`, `calidad.ver`, `configuracion.ver`, `consumo.capturar`, `dashboard.ver`, `derivados.ver`, `despiece.ver`, `empaque.ejecutar`, `empaque_etiquetado.ver`, `en_proceso.ver`, `etiqueta.imprimir`, `exportar`, `incidencia.reportar`, `incidencias.ver`, `lotes_producidos.ver`, `material.asignar`, `material.ver`, `merma.solicitar`, `orden.cerrar`, `orden.completar`, `orden.crear`, `orden.iniciar`, `orden.liberar`, `orden.pausar`, `orden.reanudar`, `orden.ver`, `output.capturar`, `output.coproducto.capturar`, `output.derivado.capturar`, `output.merma.capturar`, `output.subproducto.capturar`, `output.ver`, `peso.capturar`, `peso.ver`, `preparacion.ver`, `rendimiento.aprobar`, `rendimiento.revisar`, `rendimiento.ver`, `transformacion_directa.ejecutar`, `trazabilidad.ver`, `ver`, `ver.sucursal_propia`
- `PRODUCTOS`: `acceso`, `atributo.gestionar`, `atributo.ver`, `categoria.gestionar`, `categoria.ver`, `clasificacion_carnica.gestionar`, `clasificacion_carnica.ver`, `codigo_alterno.gestionar`, `codigo_barras.gestionar`, `combo.gestionar`, `combo.ver`, `configuracion.ver`, `conversion.gestionar`, `corte.gestionar`, `corte.ver`, `crear`, `despiece.gestionar`, `despiece.ver`, `editar`, `enviar_revision`, `especie.ver`, `exportar`, `externo.buscar`, `imagen.gestionar`, `importacion.ejecutar`, `interno.crear`, `interno.editar`, `interno.ver`, `marca.gestionar`, `marca.ver`, `receta.crear`, `receta.editar`, `receta.ver`, `rendimiento.crear`, `rendimiento.editar`, `rendimiento.ver`, `sucursal.ver`, `unidad.gestionar`, `unidad.ver`, `variante.generar`, `ver`, `ver.carnico`, `ver.interno`
- `PROVEEDORES`: `crear`, `editar`, `eliminar`, `exportar`, `ver`
- `TRANSFERENCIAS`: `crear`, `exportar`, `ver`

### Producción

Sin rol en la configuración actual: brecha a cubrir con una política aprobada.

### Finanzas

Sin rol en la configuración actual: brecha a cubrir con una política aprobada.

### Administración

Acceso total (comodín `*`) por rol reservado.

## Concesiones guardadas fuera del catálogo

Filas `permitido=1` cuyo módulo/acción ya no está en el catálogo (inertes o heredadas).

- `almacen`: `COMPRAS.crear`, `COMPRAS.editar`, `COMPRAS.eliminar`, `INVENTARIO.crear`, `INVENTARIO.editar`, `INVENTARIO.eliminar`, `MERMA.crear`, `MERMA.editar`, `MERMA.eliminar`, `PRODUCCION.crear`, `PRODUCCION.editar`, `PRODUCCION.eliminar`, `TRANSFERENCIAS.editar`, `TRANSFERENCIAS.eliminar`
- `cajero`: `POS.editar`
- `gerente`: `COMPRAS.crear`, `COMPRAS.editar`, `COMPRAS.eliminar`, `CONFIGURACION.crear`, `CONFIGURACION.editar`, `CONFIGURACION.exportar`, `DELIVERY.crear`, `DELIVERY.editar`, `DELIVERY.eliminar`, `DELIVERY.ver`, `INVENTARIO.crear`, `INVENTARIO.editar`, `INVENTARIO.eliminar`, `MERMA.crear`, `MERMA.editar`, `MERMA.eliminar`, `POS.editar`, `POS.eliminar`, `POS.exportar`, `PRODUCCION.crear`, `PRODUCCION.editar`, `PRODUCCION.eliminar`, `RRHH.crear`, `RRHH.editar`, `RRHH.eliminar`, `RRHH.exportar`, `TRANSFERENCIAS.editar`, `TRANSFERENCIAS.eliminar`
- `repartidor`: `DELIVERY.editar`, `DELIVERY.ver`
- `solo_lectura`: `DELIVERY.ver`
