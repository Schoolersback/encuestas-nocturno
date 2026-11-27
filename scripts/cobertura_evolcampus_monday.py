"""
Genera tabla de cobertura: todos los grupos de EvolCampus vs Monday.
Columnas: Nombre programa, Nombre grupo, Nº alumnos, Nº respuestas encuestas, Sincronizado en Monday

Uso:
    python3 scripts/cobertura_evolcampus_monday.py
    python3 scripts/cobertura_evolcampus_monday.py --output tabla_cobertura.html
"""

import json
import sys
import os
import re
import requests
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed

# ── Credenciales ───────────────────────────────────────────────────
EVOLCAMPUS_CLIENT_ID = os.environ.get("EVOLCAMPUS_CLIENT_ID") or "21675"
from secrets_env import require

EVOLCAMPUS_KEY       = require("EVOLCAMPUS_KEY")
EVOLCAMPUS_API       = "https://api.evolcampus.com/api/v1"

_evol_token = None
_token_lock = threading.Lock()

def evol_token():
    global _evol_token
    with _token_lock:
        if not _evol_token:
            resp = requests.post(f"{EVOLCAMPUS_API}/token",
                                 json={"clientid": EVOLCAMPUS_CLIENT_ID, "key": EVOLCAMPUS_KEY},
                                 timeout=15)
            resp.raise_for_status()
            data = resp.json()
            _evol_token = data.get("token") or data.get("access_token") or data.get("Token")
            if not _evol_token:
                raise ValueError(f"Token no encontrado: {data}")
    return _evol_token

# ── Fetch surveys por grupo ────────────────────────────────────────
def fetch_group_surveys(group_id):
    """Devuelve (n_alumnos, n_respuestas) para un grupo.
    n_alumnos = estudiantes únicos con respuesta.
    n_respuestas = total respuestas individuales de actividad.
    """
    try:
        headers = {"Authorization": f"Bearer {evol_token()}"}
        resp = requests.post(f"{EVOLCAMPUS_API}/getSurveysByGroup",
                             headers=headers,
                             json={"groupid": int(group_id), "activities": True},
                             timeout=30)
        if resp.status_code == 400:
            return 0, 0
        resp.raise_for_status()
        data = resp.json()
        grp = data.get("group", data) if isinstance(data, dict) else {}
        surveys = grp.get("surveys", [])
        students = set()
        total_resp = 0
        for survey in surveys:
            stype = (survey.get("type") or "").lower()
            if stype in ("fundae", "program"):
                continue
            for rec in survey.get("records", []):
                total_resp += 1
                sid = rec.get("studentid") or rec.get("student_id") or rec.get("userid")
                if sid:
                    students.add(str(sid))
        return len(students), total_resp
    except Exception:
        return None, None  # error = mostrar como "?"

# ── Monday sync check ─────────────────────────────────────────────
def extract_apellido(name):
    """Extrae contenido entre paréntesis al final: 'Curso (ESG)' → 'ESG', 'Curso_(81.x)' → '81.x'."""
    m = re.search(r'_?\(([^)]+)\)\s*$', name or "")
    return m.group(1).strip() if m else ""

def base_name(name):
    """Nombre sin apellido y sin guión bajo residual."""
    return re.sub(r'_?\([^)]*\)\s*$', '', name or "").rstrip('_').strip()

def load_monday_groups():
    """Devuelve (set de (curso_norm, grupo_norm), dict (curso_norm, grupo_norm) → apellido_monday)."""
    script_dir = os.path.dirname(os.path.abspath(__file__))
    dashboard_path = os.path.join(script_dir, "..", "datos_dashboard.json")
    if not os.path.exists(dashboard_path):
        print("⚠ datos_dashboard.json no encontrado — columna Monday estará vacía")
        return set(), {}
    with open(dashboard_path, encoding="utf-8") as f:
        data = json.load(f)
    monday_set = set(); monday_apellidos = {}
    for cname, groups in data.get("courses", {}).items():
        ap = extract_apellido(cname)
        base_m = base_name(cname)
        for gname in groups:
            for k in [(_norm(cname), _norm(gname)), (_norm(base_m), _norm(gname))]:
                monday_set.add(k)
                if ap:
                    monday_apellidos[k] = ap
    return monday_set, monday_apellidos

def _norm(s):
    return (s or "").strip().lower()

def extract_year(group_name):
    """Extrae el año del nombre del grupo (ej. '... - 2026' → '2026')."""
    m = re.search(r'\b(20\d{2})\b', group_name or "")
    return m.group(1) if m else "-"

# ── HTML output ───────────────────────────────────────────────────
HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8">
<title>Cobertura EvolCampus → Monday</title>
<style>
  body {{ font-family: system-ui, sans-serif; font-size: 13px; padding: 24px; color: #333; }}
  h1 {{ font-size: 18px; margin-bottom: 4px; }}
  .meta {{ color: #888; font-size: 12px; margin-bottom: 16px; }}
  table {{ border-collapse: collapse; width: 100%; }}
  th {{ background: #f5f3ef; text-align: left; padding: 8px 12px; border-bottom: 2px solid #ddd; position: sticky; top: 0; cursor: pointer; user-select: none; white-space: nowrap; }}
  th:hover {{ background: #ede8e0; }}
  th .sort-icon {{ margin-left: 5px; color: #bbb; font-size: 11px; }}
  th.sort-asc .sort-icon::after {{ content: '↑'; color: #555; }}
  th.sort-desc .sort-icon::after {{ content: '↓'; color: #555; }}
  th:not(.sort-asc):not(.sort-desc) .sort-icon::after {{ content: '↕'; }}
  td {{ padding: 6px 12px; border-bottom: 1px solid #eee; vertical-align: middle; }}
  tr:hover {{ background: #fafaf8; }}
  .num {{ text-align: right; }}
  .filter-bar {{ margin-bottom: 12px; display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }}
  input, select {{ padding: 5px 10px; border: 1px solid #ddd; border-radius: 6px; font-size: 12px; }}
  .badge {{ display:inline-block; padding:2px 8px; border-radius:12px; font-size:11px; font-weight:700; }}
  .badge-yes {{ background:#e8f5e9; color:#2e7d32; }}
  .badge-no {{ background:#ffebee; color:#c62828; }}
  .kpi {{ display:flex; gap:20px; margin-bottom:18px; flex-wrap:wrap; }}
  .kpi-card {{ background:#f5f3ef; border-radius:10px; padding:12px 20px; min-width:140px; }}
  .kpi-num {{ font-size:22px; font-weight:800; color:#23282d; }}
  .kpi-label {{ font-size:11px; color:#888; margin-top:2px; }}
  .year-cell {{ color:#666; font-weight:600; }}
  .variant {{ display:inline-block; margin-left:6px; padding:1px 7px; border-radius:10px; font-size:11px; font-weight:600; background:#eef2ff; color:#3730a3; white-space:nowrap; }}
</style>
</head>
<body>
<h1>Cobertura EvolCampus → Monday</h1>
<p class="meta">Generado: {generated}</p>

<div class="kpi">
  <div class="kpi-card"><div class="kpi-num">{total_grupos}</div><div class="kpi-label">Grupos totales</div></div>
  <div class="kpi-card"><div class="kpi-num" style="color:#2e7d32">{sync_yes}</div><div class="kpi-label">Sincronizados</div></div>
  <div class="kpi-card"><div class="kpi-num" style="color:#c62828">{sync_no}</div><div class="kpi-label">No sincronizados</div></div>
  <div class="kpi-card"><div class="kpi-num">{total_resp}</div><div class="kpi-label">Respuestas totales</div></div>
</div>

<div class="filter-bar">
  <input id="search" placeholder="Buscar programa o grupo…" oninput="filterTable()" style="width:260px">
  <select id="year-filter" onchange="filterTable()">
    <option value="">Todos los años</option>
    {year_options}
  </select>
  <select id="sync-filter" onchange="filterTable()">
    <option value="">Todos</option>
    <option value="Sí">Solo sincronizados</option>
    <option value="No">Solo no sincronizados</option>
  </select>
  <span id="count" style="color:#888;font-size:12px"></span>
</div>

<table id="tbl">
<thead>
<tr>
  <th data-col="0" onclick="sortTable(0)">Año<span class="sort-icon"></span></th>
  <th data-col="1" onclick="sortTable(1)">Programa<span class="sort-icon"></span></th>
  <th data-col="2" onclick="sortTable(2)">Grupo<span class="sort-icon"></span></th>
  <th data-col="3" class="num" onclick="sortTable(3)">Alumnos matriculados<span class="sort-icon"></span></th>
  <th data-col="4" class="num" onclick="sortTable(4)">Encuestas respondidas<span class="sort-icon"></span></th>
  <th data-col="5" onclick="sortTable(5)">Sincronizado en Monday<span class="sort-icon"></span></th>
</tr>
</thead>
<tbody>
{rows}
</tbody>
</table>

<script>
let _sortCol = -1, _sortAsc = true;

function cellVal(tr, col) {{
  const td = tr.querySelectorAll('td')[col];
  if (!td) return '';
  const txt = td.textContent.trim();
  if (txt === '?') return -1;
  const n = parseFloat(txt);
  return isNaN(n) ? txt.toLowerCase() : n;
}}

function sortTable(col) {{
  const ths = document.querySelectorAll('#tbl thead th');
  if (_sortCol === col) _sortAsc = !_sortAsc;
  else {{ _sortCol = col; _sortAsc = true; }}
  ths.forEach((th, i) => {{
    th.classList.remove('sort-asc', 'sort-desc');
    if (i === col) th.classList.add(_sortAsc ? 'sort-asc' : 'sort-desc');
  }});
  const tbody = document.querySelector('#tbl tbody');
  const rows = Array.from(tbody.querySelectorAll('tr'));
  rows.sort((a, b) => {{
    const va = cellVal(a, col), vb = cellVal(b, col);
    if (va < vb) return _sortAsc ? -1 : 1;
    if (va > vb) return _sortAsc ? 1 : -1;
    return 0;
  }});
  rows.forEach(r => tbody.appendChild(r));
  filterTable();
}}

function filterTable() {{
  const q  = document.getElementById('search').value.toLowerCase();
  const yf = document.getElementById('year-filter').value;
  const sf = document.getElementById('sync-filter').value;
  let visible = 0;
  for (const tr of document.querySelectorAll('#tbl tbody tr')) {{
    const text = tr.textContent.toLowerCase();
    const sync = tr.dataset.sync;
    const year = tr.dataset.year;
    const show = text.includes(q) && (!sf || sync === sf) && (!yf || year === yf);
    tr.style.display = show ? '' : 'none';
    if (show) visible++;
  }}
  document.getElementById('count').textContent = visible + ' grupos';
}}
filterTable();
</script>
</body>
</html>"""

def main():
    output_file = "Tabla cursos>grupos/tabla_cobertura.html"
    for arg in sys.argv[1:]:
        if arg.startswith("--output"):
            parts = arg.split("=", 1)
            if len(parts) == 2:
                output_file = parts[1]

    script_dir = os.path.dirname(os.path.abspath(__file__))

    # ── 1. Cargar lista de cursos de EvolCampus ───────────────────
    raw_path = os.path.join(script_dir, "..", "raw_getCoursesGroups.json")
    print(f"[1] Leyendo cursos desde {raw_path}...")
    with open(raw_path, encoding="utf-8") as f:
        raw = json.load(f)
    courses_raw = raw if isinstance(raw, list) else raw.get("courses", [])
    print(f"  → {len(courses_raw)} cursos encontrados")

    # ── 2. Obtener detalle de grupos via getCourseGroups ──────────
    # Este endpoint devuelve startdate, enddate y numstudents por grupo.
    detail_cache_path = os.path.join(script_dir, "..", "cobertura_groups_cache.json")
    if os.path.exists(detail_cache_path):
        print(f"[2] Cargando detalle de grupos desde caché...")
        with open(detail_cache_path, encoding="utf-8") as f:
            group_details = json.load(f)  # {group_id: {startdate, enddate, numstudents, course, name}}
        print(f"  ✓ {len(group_details)} grupos en caché")
    else:
        print("[2] Autenticando en EvolCampus...")
        evol_token()
        print("  ✓ Token obtenido")
        print(f"[2] Consultando getCourseGroups para {len(courses_raw)} cursos...")
        group_details = {}
        done_c = [0]

        def fetch_course_groups(course):
            cid   = course.get("id")
            cname = (course.get("name") or "").strip()
            try:
                headers = {"Authorization": f"Bearer {evol_token()}"}
                resp = requests.post(f"{EVOLCAMPUS_API}/getCourseGroups",
                                     headers=headers,
                                     json={"idCourse": int(cid)},
                                     timeout=30)
                if not resp.ok:
                    return {}
                data = resp.json()
                groups = data.get("groups", [])
                result = {}
                for g in groups:
                    gid = str(g.get("id") or g.get("groupid") or "")
                    if gid:
                        result[gid] = {
                            "course":      cname,
                            "name":        (g.get("name") or g.get("group") or "").strip(),
                            "numstudents": g.get("numstudents") or 0,
                            "startdate":   g.get("startdate") or "",
                            "enddate":     g.get("enddate") or "",
                        }
                return result
            except Exception:
                return {}

        import time
        with ThreadPoolExecutor(max_workers=3) as ex:
            futures = {ex.submit(fetch_course_groups, c): c for c in courses_raw}
            for fut in as_completed(futures):
                group_details.update(fut.result())
                done_c[0] += 1
                if done_c[0] % 50 == 0:
                    print(f"  ... {done_c[0]}/{len(courses_raw)} cursos")
                time.sleep(0.1)

        with open(detail_cache_path, "w", encoding="utf-8") as f:
            json.dump(group_details, f, ensure_ascii=False)
        print(f"  ✓ {len(group_details)} grupos obtenidos — caché guardado")

    # Construir all_groups desde el detalle (fuente de verdad con fechas)
    all_groups = [
        {"course": v["course"], "group_id": gid,
         "group_name": v["name"], "numstudents": v["numstudents"],
         "startdate": v["startdate"], "enddate": v["enddate"]}
        for gid, v in group_details.items() if v.get("name")
    ]
    # Ordenar por curso, luego grupo
    all_groups.sort(key=lambda g: (_norm(g["course"]), _norm(g["group_name"])))
    print(f"  → {len(all_groups)} grupos con detalle")

    # ── 3. Obtener conteo de respuestas (caché o API) ─────────────
    resp_cache_path = os.path.join(script_dir, "..", "cobertura_cache.json")
    if os.path.exists(resp_cache_path):
        print(f"[3] Cargando conteo de respuestas desde caché...")
        with open(resp_cache_path, encoding="utf-8") as f:
            resp_results = {k: tuple(v) for k, v in json.load(f).items()}
        print(f"  ✓ {len(resp_results)} grupos en caché")
    else:
        print(f"[3] Consultando encuestas para {len(all_groups)} grupos (paralelo, ~3-5 min)...")
        resp_results = {}
        done = [0]

        def fetch(g):
            _, n_resp = fetch_group_surveys(g["group_id"])
            done[0] += 1
            if done[0] % 100 == 0:
                print(f"  ... {done[0]}/{len(all_groups)}")
            return g["group_id"], n_resp

        import time
        with ThreadPoolExecutor(max_workers=3) as ex:
            futures = {ex.submit(fetch, g): g for g in all_groups}
            for fut in as_completed(futures):
                gid, n_resp = fut.result()
                resp_results[gid] = (0, n_resp)
                time.sleep(0.05)

        with open(resp_cache_path, "w", encoding="utf-8") as f:
            json.dump(resp_results, f)
        print(f"  ✓ Consultas completadas — caché guardado")

    # ── 4a. Cargar apellidos manuales y mapa de IDs ───────────────
    apellidos_manual = {}
    ap_manual_path = os.path.join(script_dir, "..", "apellidos_manual.json")
    if os.path.exists(ap_manual_path):
        with open(ap_manual_path, encoding="utf-8") as f:
            apellidos_manual = json.load(f)

    name_to_id = {}
    base_to_id_unique = {}
    cni_path = os.path.join(script_dir, "..", "course_name_to_id.json")
    if os.path.exists(cni_path):
        with open(cni_path, encoding="utf-8") as f:
            cni = json.load(f)
            name_to_id = cni.get("name_to_id", {})
            base_to_id_unique = cni.get("base_to_id_unique", {})

    # group_id → course_id desde raw_getCoursesGroups.json
    group_to_course_id = {}
    for c in courses_raw:
        cid = str(c.get("id", ""))
        for g in c.get("groups", []):
            group_to_course_id[str(g.get("id", "") or g.get("groupid", ""))] = cid

    def get_course_id(gid, cname):
        cid = group_to_course_id.get(str(gid), "")
        if cid: return cid
        cid = name_to_id.get(_norm(cname), "")
        if cid: return cid
        return base_to_id_unique.get(_norm(base_name(cname)), "")

    # ── 4b. Cargar grupos Monday ──────────────────────────────────
    print("[4] Cargando datos de Monday...")
    monday_set, monday_apellidos = load_monday_groups()
    print(f"  → {len(monday_set)} grupos en Monday")

    # ── 5. Construir tabla ────────────────────────────────────────
    # Mismos filtros que evolcampus_monday_sync_cursos.py
    EXCLUDED_COURSE_KW = [
        "eisi hotel", "eisi work", "bienvenidos", "examples",
        "mll sop", "mll hotels",
        "patrón de embarcaciones", "patron de embarcaciones",
        "pruebas", "(preview)",
    ]
    EXCLUDED_GROUP_KW = [
        "matrícula abierta", "matricula abierta", "matriculaabierta", "maríticula abierta",
        "grupo abierto",
        "abierto 2024", "abierta 2024", "abierto - 2024", "abierta - 2024",
        "abierto 2025", "abierta 2025",
        "abierto 2026", "abierta 2026",
        "promo abierta",
        "grupo prueba", "prueba automatizaciones", "prueba fundae", "- demo",
        "prueba",
        "onboarding expertos",
        "scorm para sch",
        "piloto",
        "ejemplo cursos",
        "no matricular",
        "pdt",
    ]

    def _is_excluded(course, group):
        cl = (course or "").strip().lower()
        gl = (group or "").strip().lower()
        return (any(k in cl for k in EXCLUDED_COURSE_KW) or
                any(k in gl for k in EXCLUDED_GROUP_KW))

    print("[5] Generando tabla...")
    rows_html = []
    total_resp = 0
    sync_yes = 0
    sync_no  = 0
    years_seen = set()

    def fmt_num(v):
        if v is None: return '<td class="num" style="color:#aaa">?</td>'
        return f'<td class="num">{v}</td>'

    for g in all_groups:
        if _is_excluded(g["course"], g["group_name"]):
            continue
        _, n_resp   = resp_results.get(g["group_id"], (None, None))
        n_students  = g["numstudents"]
        cname = g["course"]; gname = g["group_name"]
        course_id = get_course_id(g["group_id"], cname)
        ap_manual = apellidos_manual.get(str(course_id), "") if course_id else ""
        ap_evol = extract_apellido(cname)
        base    = base_name(cname) if (ap_manual or ap_evol) else cname
        key_base = (_norm(base), _norm(gname))
        key_full = (_norm(cname), _norm(gname))
        synced   = key_base in monday_set or key_full in monday_set
        key_m    = key_base if key_base in monday_set else key_full
        ap_monday = monday_apellidos.get(key_m, "") if synced else ""
        apellido  = ap_manual or ap_evol or ap_monday
        base      = base_name(cname) if apellido else cname

        sync_label  = "Sí" if synced else "No"
        badge_cls   = "badge-yes" if synced else "badge-no"
        ap_html     = f'<span class="variant">({apellido})</span>' if apellido else ""
        # Año desde startdate (YYYY-MM-DD) o enddate como fallback
        year = "-"
        for date_field in (g.get("startdate"), g.get("enddate")):
            if date_field and len(date_field) >= 4:
                year = date_field[:4]
                break
        if not year or year == "-":
            m_yr = re.search(r'\b(20\d{2})\b', gname)
            if m_yr: year = m_yr.group(1)
        if synced:
            sync_yes += 1
        else:
            sync_no += 1
        if isinstance(n_resp, int):
            total_resp += n_resp
        years_seen.add(year)

        rows_html.append(
            f'<tr data-sync="{sync_label}" data-year="{year}">'
            f'<td class="year-cell">{year}</td>'
            f'<td>{base}{ap_html}</td>'
            f'<td>{gname}</td>'
            f'{fmt_num(n_students)}'
            f'{fmt_num(n_resp)}'
            f'<td><span class="badge {badge_cls}">{sync_label}</span></td>'
            f'</tr>'
        )

    year_options = "\n    ".join(
        f'<option value="{y}">{y}</option>'
        for y in sorted(years_seen, reverse=True)
    )

    from datetime import datetime
    generated = datetime.now().strftime("%d/%m/%Y %H:%M")
    html = HTML_TEMPLATE.format(
        generated=generated,
        total_grupos=sync_yes + sync_no,
        sync_yes=sync_yes,
        sync_no=sync_no,
        total_resp=total_resp,
        year_options=year_options,
        rows="\n".join(rows_html),
    )

    out_path = os.path.join(script_dir, "..", output_file)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(html)

    print(f"\n✓ Tabla guardada en: {out_path}")
    print(f"  Grupos totales:       {sync_yes + sync_no}")
    print(f"  Sincronizados:        {sync_yes}")
    print(f"  No sincronizados:     {sync_no}")
    print(f"  Respuestas totales:   {total_resp}")
    total_students = sum(g["numstudents"] for g in all_groups if isinstance(g.get("numstudents"), int))
    print(f"  Alumnos matriculados: {total_students}")

if __name__ == "__main__":
    main()
