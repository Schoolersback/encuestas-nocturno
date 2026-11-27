#!/usr/bin/env python3
"""
Elimina duplicados del board Encuestas: Cursos (grupo Por Encuesta).
Conserva el ítem con ID más alto (más reciente) y borra el resto.
Usar primero sin --delete para ver qué se borraría (dry-run).
"""

import requests, json, sys, time, collections

import os
from secrets_env import require

MONDAY_TOKEN = require("MONDAY_TOKEN")
MONDAY_API   = "https://api.monday.com/v2"
BOARD_ID     = "5094417029"
GROUP_ID     = "group_mm291wbp"  # Por Encuesta

DELETE_MODE  = "--delete" in sys.argv

HEADERS = {"Authorization": MONDAY_TOKEN, "Content-Type": "application/json", "API-Version": "2024-01"}

def gql(query, variables=None, retries=3):
    for attempt in range(retries):
        try:
            r = requests.post(MONDAY_API, headers=HEADERS,
                              json={"query": query, "variables": variables or {}},
                              timeout=60)
            r.raise_for_status()
            data = r.json()
            if "errors" in data:
                raise RuntimeError(data["errors"])
            return data["data"]
        except Exception as e:
            if attempt < retries - 1:
                time.sleep(2 ** attempt)
            else:
                raise

FETCH_QUERY = """
query($board: ID!, $cursor: String, $limit: Int!) {
  boards(ids: [$board]) {
    items_page(limit: $limit, cursor: $cursor) {
      cursor
      items {
        id
        group { id }
        column_values(ids: ["text_mm48ram","text_mm29712e","text_mm29djjz","text_mm29myzy"]) {
          id
          text
        }
      }
    }
  }
}
"""

DELETE_QUERY = """
mutation($id: ID!) {
  delete_item(item_id: $id) { id }
}
"""

def fetch_all():
    items = []
    cursor = None
    page = 0
    while True:
        page += 1
        data = gql(FETCH_QUERY, {"board": BOARD_ID, "cursor": cursor, "limit": 500})
        page_data = data["boards"][0]["items_page"]
        batch = [i for i in page_data["items"] if i["group"]["id"] == GROUP_ID]
        items.extend(batch)
        cursor = page_data.get("cursor")
        print(f"  Página {page}: {len(items)} ítems cargados", end="\r", flush=True)
        if not cursor:
            break
    print()
    return items

def cv(item, col_id):
    for c in item["column_values"]:
        if c["id"] == col_id:
            return (c["text"] or "").strip()
    return ""

def main():
    mode = "BORRADO REAL" if DELETE_MODE else "DRY-RUN (sin borrar)"
    print(f"Modo: {mode}")
    print("Cargando ítems...")
    items = fetch_all()
    print(f"Total ítems en Por Encuesta: {len(items)}")

    groups = collections.defaultdict(list)
    for item in items:
        key = "||".join([
            cv(item, "text_mm48ram"),
            cv(item, "text_mm29712e"),
            cv(item, "text_mm29djjz"),
            cv(item, "text_mm29myzy"),
        ])
        groups[key].append(int(item["id"]))

    duplicates = {k: sorted(v) for k, v in groups.items() if len(v) > 1}
    to_delete = [str(iid) for ids in duplicates.values() for iid in ids[:-1]]  # conservar el más alto

    print(f"Grupos duplicados: {len(duplicates)}")
    print(f"Ítems a borrar: {len(to_delete)}")

    if not to_delete:
        print("Nada que borrar.")
        return

    if not DELETE_MODE:
        print("\nEjecuta con --delete para borrar realmente.")
        return

    print(f"\nBorrando {len(to_delete)} ítems...")
    deleted = 0
    errors = 0
    for i, item_id in enumerate(to_delete):
        try:
            gql(DELETE_QUERY, {"id": item_id})
            deleted += 1
            print(f"  [{deleted}/{len(to_delete)}] Borrado {item_id}", flush=True)
            time.sleep(0.3)  # respetar rate limit
        except Exception as e:
            errors += 1
            print(f"  ERROR borrando {item_id}: {e}", flush=True)

    print(f"\nListo. Borrados: {deleted}, Errores: {errors}")

if __name__ == "__main__":
    main()
