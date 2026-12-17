---
name: documentar-workspace-purview
description: Audita e inyecta automáticamente descripciones normativas en todos los Lakehouses, Notebooks, Pipelines y actividades anidadas de un Workspace de Microsoft Fabric.
---

# Skill: Documentar Workspace Fabric para Purview (`TC-GOB-08-S`)

## Procedimiento
1. **Escanear artefactos sin descripción (modo solo lectura):**
   ```bash
   python tools/auto_describe_workspace.py --workspace-id "<WORKSPACE_GUID>" --dry-run
   ```
2. **Aplicar descripciones normativas Ecopetrol:**
   ```bash
   python tools/auto_describe_workspace.py --workspace-id "<WORKSPACE_GUID>"
   ```
