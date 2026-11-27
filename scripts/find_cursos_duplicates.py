#!/usr/bin/env python3
"""
Detecta duplicados en el board Encuestas: Cursos (grupo Por Encuesta).
Un duplicado es: misma combinación de Programa + Grupo + Módulo + Alumno.
"""

import requests, json, sys, collections

import os
from secrets_env import require

MONDAY_TOKEN = require("MONDAY_TOKEN")
MONDAY_API   = "https://api.monday.com/v2"
BOARD_ID     = "5094417029"
GROUP_ID     = "group_mm291wbp"  # Por Encuesta

HEADERS = {"Authorization": MONDAY_TOKEN, "Content-Type": "application/json", "API-Version": "2024-01"}

def gql(query, variables=None):
    r = requests.post(MONDAY_API, headers=HEADERS,
                      json={"query": query, "variables": variables or {}},
                      timeout=60)
    r.raise_for_status()
    data = r.json()
    if "errors" in data:
        raise RuntimeError(data["errors"])
    return data["data"]

QUERY = """
query($board: ID!, $cursor: String, $limit: Int!) {
  boards(ids: [$board]) {
    items_page(limit: $limit, cursor: $cursor) {
      cursor
      items {
        id
        group { id }
        column_values(ids: ["text_mm48ram","text_mm29712e","text_mm29djjz","text_mm29myzy","date_mm29khs4"]) {
          id
          text
        }
      }
    }
  }
}
"""

def fetch_all():
    items = []
    cursor = None
    page = 0
    while True:
        page += 1
        data = gql(QUERY, {"board": BOARD_ID, "cursor": cursor, "limit": 500})
        page_data = data["boards"][0]["items_page"]
        batch = page_data["items"]
        # Filtrar solo el grupo Por Encuesta
        batch = [i for i in batch if i["group"]["id"] == GROUP_ID]
        items.extend(batch)
        cursor = page_data.get("cursor")
        total_this = len(page_data["items"])
        print(f"  Página {page}: {total_this} ítems totales, {len(batch)} en Por Encuesta (acum: {len(items)})", flush=True)
        if not cursor:
            break
    return items

def cv(item, col_id):
    for cv in item["column_values"]:
        if cv["id"] == col_id:
            return (cv["text"] or "").strip()
    return ""

def main():
    print("Cargando ítems del board Encuestas: Cursos...")
    items = fetch_all()
    print(f"\nTotal ítems en Por Encuesta: {len(items)}")

    # Agrupar por clave
    groups = collections.defaultdict(list)
    for item in items:
        programa = cv(item, "text_mm48ram")
        grupo    = cv(item, "text_mm29712e")
        modulo   = cv(item, "text_mm29djjz")
        alumno   = cv(item, "text_mm29myzy")
        key = f"{programa}||{grupo}||{modulo}||{alumno}"
        groups[key].append(item["id"])

    duplicates = {k: v for k, v in groups.items() if len(v) > 1}

    print(f"Grupos duplicados: {len(duplicates)}")
    print(f"Ítems duplicados totales (los que sobran): {sum(len(v)-1 for v in duplicates.values())}")

    if duplicates:
        print("\nPrimeros 20 duplicados:")
        for i, (key, ids) in enumerate(list(duplicates.items())[:20]):
            parts = key.split("||")
            print(f"  [{len(ids)}x] {parts[0]} / {parts[1]} / {parts[2]} / {parts[3]}")
            print(f"       IDs: {', '.join(ids)}")

        # Guardar resultado completo
        out = {
            "total_por_encuesta": len(items),
            "duplicate_groups": len(duplicates),
            "extra_items_to_delete": sum(len(v)-1 for v in duplicates.values()),
            "duplicates": [
                {"key": k, "ids": v, "count": len(v)}
                for k, v in sorted(duplicates.items(), key=lambda x: -len(x[1]))
            ]
        }
        with open("/tmp/cursos_duplicates.json", "w") as f:
            json.dump(out, f, ensure_ascii=False, indent=2)
        print(f"\nResultado completo guardado en /tmp/cursos_duplicates.json")
    else:
        print("\nNo se encontraron duplicados.")

if __name__ == "__main__":
    main()
