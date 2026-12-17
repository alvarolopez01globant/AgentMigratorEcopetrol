# AGENTS.md — Instrucciones para Agentes IA (`ecp-migrador-fabric-medallion`)

## Identidad del Proyecto
`ecp-migrador-fabric-medallion` es un **Motor Determinista de Ingeniería de Datos** con **Skills Operativos**. Su responsabilidad exclusiva es generar y desplegar artefactos de Microsoft Fabric (Bronze, Silver y Gold) cumpliendo la convención oficial de Ecopetrol (`referencias/convencion_ecopetrol.md`) y la guía maestra de migración a Gold (`referencias/guia_migracion_gold.md`).

## Reglas Estrictas de Operación
1. **Generación 100% Determinista:** Nunca inventes nombres de columnas, tipos de datos ni GUIDs. Usa siempre `python main.py` y el paquete `src/`, que resuelven los metadatos directamente desde `./catalogo/`.
2. **Aislamiento Total:** Este proyecto no interactúa con Azure DevOps Boards ni ejecuta pruebas de certificación QA. Solo genera, despliega y opera artefactos en Microsoft Fabric.
3. **Convenciones Obligatorias:**
   - Tablas Silver en `snake_case`, sin prefijos técnicos prohibidos (`table_`).
   - Columnas reservadas de auditoría (`fecha_creacion`, `fecha_actualizacion`, `nombre_proceso`) nunca deben colisionar con columnas fuente (se renombran a `*_fuente`).
   - Todo Lakehouse, Notebook, Pipeline y actividad debe contar con descripción en Fabric (`tools/auto_describe_workspace.py`).
4. **Seguridad:** Cero credenciales quemadas en notebooks, pipelines o scripts.

## Skills Disponibles
- `skills/migrar-subdominio-fabric/SKILL.md`: Selección de tablas y generación/despliegue Bronze/Silver/Gold.
- `skills/migrar-producto-gold/SKILL.md`: Validación pre-Gold de Bronze/Silver, Matriz Puente Sabor 2/4 y traducción VQL → T-SQL con `VQLToFabric`.
- `skills/documentar-workspace-purview/SKILL.md`: Auditoría y completado automático de descripciones en Fabric.
- `skills/operar-pipelines-fabric/SKILL.md`: Sincronización de colas, ejecución y monitoreo de pipelines.
