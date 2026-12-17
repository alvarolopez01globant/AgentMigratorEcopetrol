---
name: migrar-subdominio-fabric
description: Genera y despliega artefactos Bronze, Silver y Gold (contratos YAML, notebooks PySpark, DDLs y Data Pipelines) para un subdominio o selección de tablas hacia Microsoft Fabric.
---

# Skill: Migrar Subdominio o Tablas a Microsoft Fabric

## Procedimiento
1. **Verificar subdominios disponibles:**
   ```bash
   python main.py --list-subdominios
   ```
2. **Generar artefactos localmente y revisar antes de desplegar:**
   ```bash
   python main.py --subdominio "<SUBDOMINIO>" --capa all
   # O solo tablas puntuales / no cargadas:
   python main.py --subdominio "<SUBDOMINIO>" --solo-no-cargadas --capa silver
   ```
3. **Validar contratos YAML generados contra el catálogo:**
   ```bash
   python tools/verify_contracts_vs_catalog.py --subdominio "<SUBDOMINIO>"
   ```
4. **Desplegar al Workspace de Fabric:**
   ```bash
   python main.py --subdominio "<SUBDOMINIO>" --capa all --deploy-workspace "<WORKSPACE_GUID>"
   ```
5. **Completar descripciones para Purview:** Ejecutar el skill `documentar-workspace-purview`.
