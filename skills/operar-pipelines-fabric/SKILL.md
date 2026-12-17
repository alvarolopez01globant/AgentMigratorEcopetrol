---
name: operar-pipelines-fabric
description: Opera pipelines Bronze/Silver en Microsoft Fabric (disparo, monitoreo en vivo, sincronización de colas Landing, Shortcuts y ambientes Spark .whl).
---

# Skill: Operar Pipelines y Artefactos en Microsoft Fabric

## Herramientas Disponibles
- **Disparar y monitorear pipeline:** `python tools/trigger_and_monitor_pipeline.py --workspace-id "<WS_ID>" --pipeline-id "<PL_ID>"`
- **Crear o verificar Shortcuts OneLake:** `python tools/manage_shortcuts.py --workspace-id "<WS_ID>" --lakehouse-id "<LH_ID>" --list`
- **Publicar Environment Spark (.whl):** `python tools/deploy_spark_environment.py --workspace-id "<WS_ID>" --wheel "<RUTA_WHL>"`
- **Sincronizar cola de Landing Bronze:** `python tools/sync_bronze_queue.py --workspace-id "<WS_ID>" --lakehouse-id "<LH_BRZ_ID>"`
- **Actualizar celda de notebook:** `python tools/patch_fabric_notebook.py --workspace-id "<WS_ID>" --notebook-id "<NB_ID>" --inspect`
