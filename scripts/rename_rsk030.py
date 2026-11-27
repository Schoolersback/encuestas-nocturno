"""
Renombra ítems de RSK030 en Monday que tienen el nombre sin el sufijo (RSK030).
Afecta Por Grupo, Por Módulo y Por Encuesta del board SubvRSK.
"""
import requests, re, json, time, sys

TOKEN = re.search(r'MONDAY_TOKEN\s*=\s*"([^"]+)"',
    open('scripts/evolcampus_monday_sync_cursos.py').read()).group(1)
BOARD_ID = "5100940645"

OLD = "Ofimática práctica: hojas de cálculo, PowerBI e inteligencia artificial"
NEW = OLD + " (RSK030)"

GROUPS = {
    "Por Grupo":    "group_mm296ky1",
    "Por Módulo":   "group_mm29fvs5",
    "Por Encuesta": "group_mm291wbp",
}


def gql(query, variables=None):
    for attempt in range(4):
        try:
            r = requests.post("https://api.monday.com/v2",
                headers={"Authorization": TOKEN, "Content-Type": "application/json"},
                json={"query": query, "variables": variables or {}}, timeout=60)
            data = r.json()
            if "error_code" in data:
                print(f"  ⚠ API error: {data}", flush=True)
                time.sleep(5)
                continue
            return data
        except Exception as e:
            print(f"  ⚠ Request error (intento {attempt+1}): {e}", flush=True)
            time.sleep(3)
    return None


def needs_rename(name):
    if not name.startswith(OLD):
        return False
    rest = name[len(OLD):]
    return not rest.startswith(" (RSK030)")


def new_name(name):
    return NEW + name[len(OLD):]


def rename_item(item_id, new):
    mut = """mutation($bid:ID!,$iid:ID!,$vals:JSON!){
      change_multiple_column_values(board_id:$bid,item_id:$iid,column_values:$vals){id name}
    }"""
    vals = json.dumps({"name": new})
    result = gql(mut, {"bid": BOARD_ID, "iid": item_id, "vals": vals})
    if result and result.get("data", {}).get("change_multiple_column_values"):
        return True
    print(f"  ✗ Error renombrando item {item_id}: {result}", flush=True)
    return False


def process_group(grp_name, grp_id):
    print(f"\n── {grp_name} ──────────────────────────────", flush=True)
    cursor = None
    first = True
    renamed = 0
    skipped = 0
    errors = 0

    while True:
        if not first:
            q = """query($bid:ID!,$cur:String!){
              boards(ids:[$bid]){items_page(limit:200,cursor:$cur){cursor items{id name}}}
            }"""
            data = gql(q, {"bid": BOARD_ID, "cur": cursor})
        else:
            q = """query($bid:ID!,$gid:String!){
              boards(ids:[$bid]){
                items_page(limit:200,query_params:{rules:[{column_id:"group",compare_value:[$gid]}]}){
                  cursor items{id name}
                }
              }
            }"""
            data = gql(q, {"bid": BOARD_ID, "gid": grp_id})
            first = False

        if not data:
            print("  ✗ Sin datos, abortando página", flush=True)
            break

        page = data["data"]["boards"][0]["items_page"]
        items = page["items"]

        for it in items:
            if needs_rename(it["name"]):
                nn = new_name(it["name"])
                ok = rename_item(it["id"], nn)
                if ok:
                    renamed += 1
                    if renamed <= 3 or renamed % 20 == 0:
                        print(f"  ↻ [{renamed}] {nn[:80]}…", flush=True)
                    time.sleep(0.15)  # ~6 req/s para no saturar la API
                else:
                    errors += 1
            else:
                skipped += 1

        cursor = page.get("cursor")
        if not cursor:
            break

    print(f"  ✓ {grp_name}: {renamed} renombrados, {skipped} ya correctos, {errors} errores", flush=True)
    return renamed


total = 0
for grp_name, grp_id in GROUPS.items():
    total += process_group(grp_name, grp_id)

print(f"\n✅ Total renombrados: {total}", flush=True)
