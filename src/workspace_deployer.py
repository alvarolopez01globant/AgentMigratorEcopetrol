"""
Workspace Deployer:
Módulo de despliegue automático y organización de gobernanza para Microsoft Fabric.
Garantiza:
1. Estructura oficial de carpetas de Ecopetrol:
   - Ingesta/Lakehouse, Ingesta/{Modulo}/Notebooks, Ingesta/{Modulo}/Pipelines
   - Preparacion/Lakehouse, Preparacion/{Modulo}/Notebooks, Preparacion/{Modulo}/Pipelines
   - Librerias, Shared/Notebooks
2. Inyección dinámica de IDs reales del Workspace (Lakehouses, Notebooks, Conexiones)
   eliminando cualquier ID quemado de plantillas.
3. Subida de archivos YAML de control en Bronze y contratos YAML en Silver en sus rutas
   canónicas de OneLake (Files/Ecopetrol/{Modulo}/ArchivosConfiguracion/).
"""
import os
import sys
import json
import base64
import requests
from typing import Dict, Any, Optional

try:
    from fabric_cli.core.fab_auth import FabAuth
except ImportError:
    venv_sp = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".venv", "Lib", "site-packages"))
    if os.path.exists(venv_sp) and venv_sp not in sys.path:
        sys.path.append(venv_sp)
    from fabric_cli.core.fab_auth import FabAuth


class WorkspaceDeployer:
    def __init__(self, workspace_id: str):
        self.workspace_id = workspace_id
        self.auth = FabAuth()
        self.fabric_token = self.auth.get_access_token(['https://api.fabric.microsoft.com/.default'])
        self.onelake_token = self.auth.get_access_token(['https://storage.azure.com/.default'])
        self.fabric_headers = {
            'Authorization': f'Bearer {self.fabric_token}',
            'Content-Type': 'application/json'
        }
        self.onelake_headers = {
            'Authorization': f'Bearer {self.onelake_token}'
        }
        self.folders_cache = {}

    def resolve_connection_id(self, connection_name: Optional[str]) -> Optional[str]:
        """Busca en vivo en la API de Fabric el GUID real de una conexión por su displayName."""
        if not connection_name:
            return None
        res = requests.get("https://api.fabric.microsoft.com/v1/connections", headers=self.fabric_headers)
        if res.status_code == 200:
            for c in res.json().get("value", []):
                if c.get("displayName", "").lower() == connection_name.lower():
                    return c.get("id")
        return None

    def get_existing_folders(self) -> Dict[str, Any]:
        url = f"https://api.fabric.microsoft.com/v1/workspaces/{self.workspace_id}/folders"
        res = requests.get(url, headers=self.fabric_headers)
        if res.status_code == 200:
            for f in res.json().get('value', []):
                key = (f['displayName'], f.get('parentFolderId'))
                self.folders_cache[key] = f['id']
        return self.folders_cache

    def get_or_create_folder(self, display_name: str, parent_folder_id: Optional[str] = None) -> str:
        key = (display_name, parent_folder_id)
        if key in self.folders_cache:
            return self.folders_cache[key]

        payload = {"displayName": display_name}
        if parent_folder_id:
            payload["parentFolderId"] = parent_folder_id

        url = f"https://api.fabric.microsoft.com/v1/workspaces/{self.workspace_id}/folders"
        res = requests.post(url, headers=self.fabric_headers, json=payload)
        if res.status_code == 201:
            fid = res.json()['id']
            self.folders_cache[key] = fid
            return fid
        elif res.status_code in [400, 409]:
            self.get_existing_folders()
            return self.folders_cache.get(key)
        else:
            raise RuntimeError(f"Error creando carpeta {display_name}: {res.status_code} {res.text}")

    def setup_ecopetrol_folder_hierarchy(self, module_name: str) -> Dict[str, str]:
        self.get_existing_folders()

        f_ingesta = self.get_or_create_folder("Ingesta")
        f_preparacion = self.get_or_create_folder("Preparacion")
        f_librerias = self.get_or_create_folder("Librerias")
        f_shared = self.get_or_create_folder("Shared")

        f_ingesta_lh = self.get_or_create_folder("Lakehouse", parent_folder_id=f_ingesta)
        f_ingesta_mod = self.get_or_create_folder(module_name, parent_folder_id=f_ingesta)
        f_ingesta_nb = self.get_or_create_folder("Notebooks", parent_folder_id=f_ingesta_mod)
        f_ingesta_pipe = self.get_or_create_folder("Pipelines", parent_folder_id=f_ingesta_mod)

        f_prep_lh = self.get_or_create_folder("Lakehouse", parent_folder_id=f_preparacion)
        f_prep_mod = self.get_or_create_folder(module_name, parent_folder_id=f_preparacion)
        f_prep_nb = self.get_or_create_folder("Notebooks", parent_folder_id=f_prep_mod)
        f_prep_pipe = self.get_or_create_folder("Pipelines", parent_folder_id=f_prep_mod)

        f_shared_nb = self.get_or_create_folder("Notebooks", parent_folder_id=f_shared)

        return {
            "ingesta_lakehouse": f_ingesta_lh,
            "ingesta_pipelines": f_ingesta_pipe,
            "ingesta_notebooks": f_ingesta_nb,
            "preparacion_lakehouse": f_prep_lh,
            "preparacion_pipelines": f_prep_pipe,
            "preparacion_notebooks": f_prep_nb,
            "librerias": f_librerias,
            "shared_notebooks": f_shared_nb
        }

    def move_item(self, item_id: str, target_folder_id: str):
        url = f"https://api.fabric.microsoft.com/v1/workspaces/{self.workspace_id}/items/{item_id}/move"
        res = requests.post(url, headers=self.fabric_headers, json={"targetFolderId": target_folder_id})
        return res.status_code in [200, 201]

    def create_lakehouse(self, display_name: str, target_folder_id: Optional[str] = None) -> str:
        items_url = f"https://api.fabric.microsoft.com/v1/workspaces/{self.workspace_id}/items"
        lh_url = f"https://api.fabric.microsoft.com/v1/workspaces/{self.workspace_id}/lakehouses"
        res_items = requests.get(items_url, headers=self.fabric_headers)
        for it in res_items.json().get('value', []):
            if it.get('displayName') == display_name and it.get('type') == 'Lakehouse':
                lh_id = it.get('id')
                if target_folder_id and it.get('folderId') != target_folder_id:
                    self.move_item(lh_id, target_folder_id)
                return lh_id

        payload = {
            "displayName": display_name,
            "creationPayload": {"enableSchemas": True}
        }
        res = requests.post(lh_url, headers=self.fabric_headers, json=payload)
        if res.status_code in [200, 201]:
            lh_id = res.json()['id']
            if target_folder_id:
                self.move_item(lh_id, target_folder_id)
            return lh_id
        raise RuntimeError(f"Error creando Lakehouse {display_name}: {res.status_code} {res.text}")

    def deploy_notebook(
        self,
        nb_name: str,
        nb_folder_path: str,
        target_folder_id: Optional[str] = None,
        default_lakehouse_id: Optional[str] = None,
        default_lakehouse_name: Optional[str] = None
    ) -> str:
        """
        Despliega o actualiza un Notebook inyectando dinámicamente el default_lakehouse
        del workspace destino para que nunca tenga dependencias quemadas ni falle al ejecutarse.
        """
        ipynb_path = os.path.join(nb_folder_path, "notebook-content.ipynb")
        if os.path.exists(ipynb_path) and default_lakehouse_id and default_lakehouse_name:
            with open(ipynb_path, "r", encoding="utf-8") as f:
                nb_json = json.load(f)
            if "metadata" not in nb_json:
                nb_json["metadata"] = {}
            nb_json["metadata"]["dependencies"] = {
                "lakehouse": {
                    "known_lakehouses": [{"id": default_lakehouse_id}],
                    "default_lakehouse": default_lakehouse_id,
                    "default_lakehouse_name": default_lakehouse_name,
                    "default_lakehouse_workspace_id": self.workspace_id
                }
            }
            with open(ipynb_path, "w", encoding="utf-8") as f:
                json.dump(nb_json, f, indent=2, ensure_ascii=False)

        parts = []
        for fname in os.listdir(nb_folder_path):
            fpath = os.path.join(nb_folder_path, fname)
            if os.path.isfile(fpath):
                with open(fpath, 'rb') as f:
                    content = f.read()
                parts.append({
                    "path": fname,
                    "payload": base64.b64encode(content).decode('utf-8'),
                    "payloadType": "InlineBase64"
                })

        url = f"https://api.fabric.microsoft.com/v1/workspaces/{self.workspace_id}/items"
        payload = {
            "displayName": nb_name,
            "type": "Notebook",
            "definition": {"format": "ipynb", "parts": parts}
        }
        res = requests.post(url, headers=self.fabric_headers, json=payload)
        if res.status_code in [200, 201, 202]:
            import time
            nb_id = (res.json() or {}).get('id') if res.content and res.text.strip() != "null" else None
            for _ in range(6):
                if nb_id:
                    break
                time.sleep(2)
                res_items = requests.get(url, headers=self.fabric_headers)
                for it in res_items.json().get('value', []):
                    if it.get('displayName') == nb_name and it.get('type') == 'Notebook':
                        nb_id = it.get('id')
                        break
            if nb_id and target_folder_id:
                self.move_item(nb_id, target_folder_id)
            return nb_id
        elif res.status_code in [400, 409]:
            res_items = requests.get(url, headers=self.fabric_headers)
            for it in res_items.json().get('value', []):
                if it.get('displayName') == nb_name and it.get('type') == 'Notebook':
                    nb_id = it.get('id')
                    # Actualizar definición con el Lakehouse inyectado
                    requests.post(
                        f"{url}/{nb_id}/updateDefinition",
                        headers=self.fabric_headers,
                        json={"definition": {"format": "ipynb", "parts": parts}}
                    )
                    if target_folder_id and it.get('folderId') != target_folder_id:
                        self.move_item(nb_id, target_folder_id)
                    return nb_id
        raise RuntimeError(f"Error desplegando Notebook {nb_name}: {res.status_code} {res.text}")

    def deploy_pipeline(
        self,
        pipe_name: str,
        pipe_folder_path: str,
        target_folder_id: Optional[str] = None,
        replacements: Optional[Dict[str, str]] = None
    ) -> str:
        """
        Despliega o actualiza un DataPipeline reemplazando dinámicamente los IDs de plantilla
        (workspaceId, artifactId, notebookId, connectionId) por los reales del workspace.
        """
        content_path = os.path.join(pipe_folder_path, "pipeline-content.json")
        if os.path.exists(content_path) and replacements:
            with open(content_path, "r", encoding="utf-8") as f:
                raw_text = f.read()
            for old_val, new_val in replacements.items():
                if old_val and new_val:
                    raw_text = raw_text.replace(old_val, new_val)
            with open(content_path, "w", encoding="utf-8") as f:
                f.write(raw_text)

        parts = []
        for fname in os.listdir(pipe_folder_path):
            fpath = os.path.join(pipe_folder_path, fname)
            if os.path.isfile(fpath):
                with open(fpath, 'rb') as f:
                    content = f.read()
                parts.append({
                    "path": fname,
                    "payload": base64.b64encode(content).decode('utf-8'),
                    "payloadType": "InlineBase64"
                })

        url = f"https://api.fabric.microsoft.com/v1/workspaces/{self.workspace_id}/items"
        payload = {
            "displayName": pipe_name,
            "type": "DataPipeline",
            "definition": {"parts": parts}
        }
        res = requests.post(url, headers=self.fabric_headers, json=payload)
        if res.status_code in [200, 201, 202]:
            import time
            pipe_id = (res.json() or {}).get('id') if res.content and res.text.strip() != "null" else None
            for _ in range(6):
                if pipe_id:
                    break
                time.sleep(2)
                res_items = requests.get(url, headers=self.fabric_headers)
                for it in res_items.json().get('value', []):
                    if it.get('displayName') == pipe_name and it.get('type') == 'DataPipeline':
                        pipe_id = it.get('id')
                        break
            if pipe_id and target_folder_id:
                self.move_item(pipe_id, target_folder_id)
            return pipe_id
        elif res.status_code in [400, 409]:
            res_items = requests.get(url, headers=self.fabric_headers)
            for it in res_items.json().get('value', []):
                if it.get('displayName') == pipe_name and it.get('type') == 'DataPipeline':
                    pipe_id = it.get('id')
                    requests.post(
                        f"{url}/{pipe_id}/updateDefinition",
                        headers=self.fabric_headers,
                        json={"definition": {"parts": parts}}
                    )
                    if target_folder_id and it.get('folderId') != target_folder_id:
                        self.move_item(pipe_id, target_folder_id)
                    return pipe_id
        raise RuntimeError(f"Error desplegando DataPipeline {pipe_name}: {res.status_code} {res.text}")

    def upload_file_to_onelake(self, lakehouse_id: str, remote_rel_path: str, local_file_path: str):
        with open(local_file_path, 'rb') as f:
            data = f.read()
        url = f"https://onelake.dfs.fabric.microsoft.com/{self.workspace_id}/{lakehouse_id}/{remote_rel_path.lstrip('/')}"
        requests.put(f"{url}?resource=file", headers=self.onelake_headers)
        requests.patch(f"{url}?action=append&position=0", headers=self.onelake_headers, data=data)
        requests.patch(f"{url}?action=flush&position={len(data)}", headers=self.onelake_headers)

    def upload_contracts_to_lakehouse(self, lakehouse_id: str, contracts_dir: str, module_name: str):
        files = [f for f in os.listdir(contracts_dir) if f.endswith('.yml')]
        for fname in files:
            fpath = os.path.join(contracts_dir, fname)
            remote_path = f"Files/Ecopetrol/{module_name}/ArchivosConfiguracion/{fname}"
            self.upload_file_to_onelake(lakehouse_id, remote_path, fpath)
