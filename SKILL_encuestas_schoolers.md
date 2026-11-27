---
name: encuestas-schoolers
description: "Referencia técnica completa del sistema de encuestas Schôolers: EvolCampus → Monday.com → Dashboard HTML. Cubre la arquitectura, los scripts, el modelo de datos, los flujos API y las decisiones de diseño."
---

# Sistema de Encuestas Schôolers — Referencia Técnica Completa

## 1. Visión general

Pipeline de sincronización unidireccional en tres capas:

```
EvolCampus LMS  ──(API REST)──►  Monday.com  ──(GraphQL)──►  Dashboard HTML
   (fuente)                      (almacén)                    (visualización)
```

**Ruta del proyecto:** `/Users/schoolers/Desktop/Proyectos Claude/Encuestas/`

Los scripts se ejecutan manualmente desde terminal. No hay scheduler automático.

---

## 2. Ficheros clave

```
Encuestas/
├── scripts/
│   ├── evolcampus_monday_sync.py          # Sync EGH/CSUL → Board 5093144633
│   ├── evolcampus_monday_sync_cursos.py   # Sync Cursos → Board 5094417029
│   ├── monday_to_dashboard.py             # Monday → datos_dashboard.json + HTML
│   ├── fix_tracking_duplicates.py         # Limpia duplicados en tracking board
│   ├── cobertura_evolcampus_monday.py     # Tabla comparativa cobertura sync
│   ├── link_encuestas_alumnos.py          # Rellena empresa por DNI en boards
│   ├── monday_config.json                 # IDs de columnas del board EGH
│   └── monday_config_cursos.json          # IDs de columnas del board Cursos
├── index/
│   └── dashboard.html                     # Dashboard final (datos incrustados)
├── datos_dashboard.json                   # JSON generado por monday_to_dashboard.py
├── cobertura_groups_cache.json            # Caché: group_id → {startdate, enddate, numstudents}
├── cobertura_cache.json                   # Caché: group_id → [n_students, n_resp]
├── apellidos_manual.json                  # course_id → apellido (e.g. "786": "RSK009")
├── course_name_to_id.json                 # name_to_id + base_to_id_unique
├── raw_getCoursesGroups.json              # Snapshot (puede estar desactualizado) de getCoursesGroups
└── Tabla cursos>grupos/
    └── tabla_cobertura.html               # Tabla HTML de cobertura
```

---

## 3. Boards de Monday.com

| Board | ID | Propósito |
|---|---|---|
| Encuestas: EGH | `5093144633` | Respuestas EGH/CSUL |
| Encuestas: Cursos | `5094417029` | Resto de cursos |
| Tracking comentarios | `5094293806` | Gestión centralizada de comentarios |
| Alumnos | `1388079440` | Fuente de empresa por DNI |

Cada board de encuestas tiene **tres grupos** fijos:
- **Por Programa** — un ítem por grupo (datos agregados del grupo completo)
- **Por Módulo** — un ítem por módulo por grupo (datos agregados del módulo)
- **Por Encuesta** — un ítem por alumno por módulo (respuesta individual)

---

## 4. EvolCampus API

**Base URL:** `https://api.evolcampus.com/api/v1`  
**Autenticación:** Token JWT vía `POST /token` con `{clientid, key}`. El token se cachea en memoria durante la sesión (~1h de validez).

```python
resp = requests.post(f"{EVOLCAMPUS_API}/token",
    json={"clientid": EVOLCAMPUS_CLIENT_ID, "key": EVOLCAMPUS_KEY})
token = resp.json()["token"]
headers = {"Authorization": f"Bearer {token}"}
```

### Endpoints usados

| Endpoint | Método | Descripción |
|---|---|---|
| `POST /token` | POST | Obtiene JWT de sesión |
| `GET /getCoursesGroups` | GET | Lista todos los cursos activos con sus grupos. Devuelve `{courses: [{id, name, groups: [{groupid, group}]}]}` |
| `POST /getSurveysByGroup` | POST | Encuestas de un grupo. Payload: `{groupid: int, activities: True}` |

### `getSurveysByGroup` — estructura de respuesta

```json
{
  "group": {
    "id": 5633,
    "name": "Inglés_Grupo 3_...",
    "course": "Programa de Inglés Hotelero",
    "surveys": [
      {
        "name": "Encuesta módulo",
        "subject": "1. Introducción",
        "type": "normal",
        "date": "2025-03-15T...",
        "records": [
          {
            "name": "ALUMNO APELLIDO",
            "id_card": "12345678A",
            "date": "2025-03-15T...",
            "questions": [
              {
                "type": 0,
                "question": "¿Cómo valoras al formador?",
                "learner_answer": {"value_answer": 4}
              },
              {
                "type": 1,
                "question": "Comentarios",
                "learner_answer": {"text_answer": "Muy buen módulo"}
              }
            ]
          }
        ]
      }
    ]
  }
}
```

**Tipos de pregunta:**
- `type: 0` — numérica (escala 1–4 o 1–5, detectada automáticamente)
- `type: 1` — texto libre (comentario)

**Conversión a porcentaje:**
```python
def detect_survey_scale(survey):   # → 4 o 5 (mira si algún value_answer > 4)
def val_to_pct(val, scale):        # → round(val / scale * 100, 1)
```

**Limitación clave:** la API no devuelve apellido/variante del curso en el nombre. "Programa de Inglés Hotelero" puede corresponder a 4 course_id distintos (RSK009, Conforcat, I, Básico-Actualizado). La desambiguación se hace vía `COURSE_NAME_OVERRIDES` en los scripts de sync, y vía `apellidos_manual.json` en la tabla de cobertura.

---

## 5. Script `evolcampus_monday_sync_cursos.py` — Cursos (no EGH)

### Flujo general

```
get_all_groups()          # lista todos los grupos via getCoursesGroups
    │
    ├── filtrar excluidos (EXCLUDED_COURSES, EXCLUDED_GROUP_KW)
    ├── filtrar por fecha (is_group_active / is_group_in_year / --no-date-filter)
    └── para cada grupo:
            get_surveys_by_group(group_id)
                │
                process_group_data()
                │ ├── program_row  → Monday "Por Programa"
                │ ├── module_rows  → Monday "Por Módulo"
                │ └── individual_rows → Monday "Por Encuesta"
                │
                monday_upsert_item() × 3 secciones
```

### COURSE_NAME_OVERRIDES

La API `getCoursesGroups` puede devolver el mismo nombre para distintos `course_id`. Esto provocaría que grupos de cursos distintos se mezclasen bajo el mismo ítem de Monday. El diccionario `COURSE_NAME_OVERRIDES` resuelve esto asignando nombres únicos por ID:

```python
COURSE_NAME_OVERRIDES = {
    489:  "Programa Avanzado de Alimentos y Bebidas (2023)",
    780:  "Programa Avanzado de Alimentos y Bebidas (2025)",
    1118: "Programa Avanzado de Alimentos y Bebidas (Actualizado)",
    729:  "Programa Avanzado de Liderazgo Hotelero (40 horas)",
    1103: "Programa Avanzado de Liderazgo Hotelero (66 horas)",
    # Programa de Inglés Hotelero — 4 cursos con el mismo nombre en la API
    786:  "Programa de Inglés Hotelero (RSK009)",
    996:  "Programa de Inglés Hotelero (Conforcat)",
    1001: "Programa de Inglés Hotelero (I)",
    1097: "Programa de Inglés Hotelero (Básico - Actualizado)",
    # Programa Avanzado de Inglés Hotelero — 2 cursos con el mismo nombre en la API
    1115: "Programa Avanzado de Inglés Hotelero (2025)",
    1219: "Programa Avanzado de Inglés Hotelero (Actualizado 2026)",
}
```

Se aplican en `get_all_groups()` antes de cualquier procesamiento. Cuando se añade un nuevo conflicto de nombres, basta con añadir la entrada aquí.

### Filtrado de grupos por fecha

```python
def is_group_active(group_name):
    """Solo grupos cuya end_date >= hoy y >= 2025."""
    start_date, end_date = parse_group_dates(group_name)
    if not end_date or end_date[:4] < "2025": return False
    today = datetime.now().strftime("%Y-%m-%d")
    if start_date and start_date > today: return False
    return end_date >= today

def is_group_in_year(group_name, year):
    """True si str(year) aparece literalmente en el nombre del grupo."""
    return str(year) in group_name
```

`parse_group_dates()` extrae fechas del patrón `DD/MM - DD/MM` o `DD/MM/YYYY - DD/MM/YYYY` del nombre del grupo.

**Limitación:** grupos sin fechas en el nombre (ej. los de RSK009 como `Inglés_Grupo 10_439_RSKB23/...`) nunca son detectados como activos → usar `--no-date-filter` para sincronizarlos.

### Flags de ejecución

| Flag | Efecto |
|---|---|
| `--sync` | Sincronización real |
| `--dry-run` | Simula sin escribir en Monday |
| `--year YYYY` | Sincroniza grupos con ese año literal en su nombre |
| `--filter-course TEXTO` | Solo grupos cuyo curso contenga TEXTO. Omite precarga de items y desactiva skip de "sin cambios" |
| `--no-date-filter` | Sin filtro de fecha — sincroniza todos los grupos independientemente de fechas |

### Lógica de skip (sin cambios)

Antes de llamar a la API de EvolCampus para un grupo, compara `fecha_ultima_dt` en Monday ("Por Programa") con la última actividad del grupo:

```python
cmp_evol = evol_dt[:len(monday_dt)] if monday_dt else evol_dt
if cmp_evol and monday_dt and cmp_evol == monday_dt and not dry_run:
    print(f"  ⏭ Sin cambios desde {monday_dt}, omitiendo")
    continue
```

`--filter-course` desactiva esta lógica para los grupos afectados (fuerza re-sync completo).

### Procesamiento de respuestas (`process_group_data`)

Para cada survey del grupo:
1. Excluye surveys de tipo FUNDAE y encuestas de programa global (`EXCLUDED_SURVEY_NAMES`)
2. Detecta escala (4 o 5) mirando si algún `value_answer > 4`
3. Por cada record (alumno):
   - `type=0`: normaliza a % y clasifica la pregunta en `formador / contenido / formato / otro`
   - `type=1`: extrae texto del comentario
4. Acumula puntuaciones a tres niveles: por respuesta individual, por módulo, por programa completo

**Detección de formador por nombre en la pregunta:**
```python
re.search(r'(?:formador[a]?|ponente|docente|profesor[a]?)\s+([A-ZÁÉÍÓÚÑ][a-záéíóúñ]+...)', question_text)
```
Si hay múltiples formadores en un módulo → columnas `formador_1..6` y `pct_formador_1..6`.

### Estructura de ítems en Monday

**Por Programa** (un ítem por grupo):

| Campo | Valor |
|---|---|
| Nombre ítem | `"Curso — Grupo"` |
| pct_global | Media global del programa (%) |
| respuestas | Nº alumnos únicos con respuesta |
| fecha_ultima | Fecha más reciente de respuesta |
| fecha_inicio / fecha_fin | Extraídas del nombre del grupo |

**Por Módulo** (un ítem por módulo por grupo):

| Campo | Valor |
|---|---|
| Nombre ítem | `"Curso — Grupo — Módulo"` |
| modulo | Nombre del módulo (`survey.subject`) |
| formador | Todos los formadores separados por ` / ` |
| pct_global / pct_formador / pct_contenido / pct_formato | Medias por categoría (%) |
| respuestas | Nº alumnos con respuesta en ese módulo |
| comentarios | JSON: `[{text, student, date}]` |
| formador_1..6 / pct_formador_1..6 | Por formador individual |

**Por Encuesta** (un ítem por alumno por módulo):

| Campo | Valor |
|---|---|
| Nombre ítem | `"Curso — Grupo — Módulo — Alumno"` |
| alumno | Nombre del alumno |
| dni | DNI (para link_encuestas_alumnos.py) |
| pct_global / pct_formador / pct_contenido / pct_formato | Medias individuales |
| comentarios | JSON de comentarios del alumno |
| fecha_encuesta | Fecha de respuesta |

### Upsert en Monday (`monday_upsert_item`)

```
1. Busca el ítem por nombre en caché local (preloaded al inicio del sync)
2. Si no está en caché → búsqueda en Monday: search_items_by_name
3. Si existe → change_item_column_values
4. Si no existe → create_item en el grupo (Por Programa / Por Módulo / Por Encuesta)
5. Actualiza caché local con el ID nuevo
```

Con `--filter-course` activo, no se precarga la caché → búsqueda individual siempre (evita usar items de otros cursos como false-positives).

---

## 6. Script `evolcampus_monday_sync.py` — EGH/CSUL

Igual que el de Cursos con estas diferencias:

- Solo procesa grupos con `["EGH", "Executive Global Hospitality", "Gestión Responsable"]` en el nombre del curso
- Escala fija 1–4 (no detectada dinámicamente)
- Módulos clasificados en **Parte 1/2/3** vía `egh_parte_from_module()` (ver §8)
- Board distinto: `5093144633`

---

## 7. Script `monday_to_dashboard.py`

### Qué hace

Lee los dos boards de Monday (EGH + Cursos) vía GraphQL paginado y genera:
1. `datos_dashboard.json` — JSON estructurado para el dashboard
2. `index/dashboard.html` y `index/index.html` — inyecta el JSON en `let DATA = {...}`
3. Opcional con `--sync-tracking`: sincroniza comentarios al board de tracking

### Lectura de Monday — paginación

```python
def fetch_all_items(board_id):
    # Primera página: 500 ítems via items_page(limit: 500)
    # Páginas siguientes via cursor: next_items_page(limit: 500, cursor: $cursor)
```

Para cada ítem se leen columnas por ID (`col_text()`, `col_date()`, `col_comments()`). Los comentarios están serializados como JSON dentro de una columna `long_text`.

### Construcción del JSON (`_process_board_items` → `build_dashboard_json`)

Los ítems se clasifican por `group.id` en tres secciones:
- `GROUP_PROGRAMA_ID` → datos de programa (fechas, overall_avg, n_total)
- `GROUP_MODULO_ID` → datos de módulo (actividades con módulo+formador+scores+comentarios)
- `GROUP_ENC_EGH_ID` → datos individuales (fuente de empresa por alumno)

**Desambiguación de cursos con mismo nombre en Monday:**
- `_classify_pafb()` — clasifica PAFB por número de promo en el nombre del grupo
- `_classify_palh()` — clasifica PALH por prefijo del nombre (`PALH` vs `PALEM`)

### Estructura final `datos_dashboard.json`

```json
{
  "generated": "06/07/2026 08:42",
  "courses": {
    "Programa de Dirección Hotelera": {
      "PDH - Promo 60 - Mañana - 2025": {
        "group_name":              "PDH - Promo 60 - Mañana - 2025",
        "course_name":             "Programa de Dirección Hotelera",
        "start_date":              "15/09/2025",
        "end_date":                "15/12/2025",
        "overall_avg":             88.3,
        "n_total":                 24,
        "last_survey_date":        "15/12/2025",
        "modules_with_responses":  18,
        "total_modules":           18,
        "activities": [
          {
            "module":       "1. Introducción a la dirección hotelera",
            "trainer":      "Carlos García",
            "n":            24,
            "n_count":      true,
            "trainer_pct":  91.2,
            "content_pct":  87.5,
            "format_pct":   85.0,
            "global_pct":   87.9,
            "comments": [
              {
                "text":            "Muy buen módulo, muy práctico",
                "student":         "ALUMNO NOMBRE",
                "sentiment":       "positive",
                "requires_action": false
              }
            ],
            "last_date":  "15/12/2025",
            "egh_parte":  null
          }
        ]
      }
    }
  }
}
```

**Nota `n_count`:** cuando un módulo tiene múltiples formadores, aparece N veces en `activities` (una por formador). Solo el primero tiene `n_count: true`. El dashboard suma solo los `n_count: true` para evitar contar el mismo alumno varias veces.

### Análisis de sentimiento

```python
def analyze_sentiment(text):
    # Cuenta palabras positivas y negativas con detección de negación
    # "bien" → positivo; "no bien" → no cuenta
    # Regla: pos > neg → positive; neg > pos → negative; mixto → neutral
    ...

def _is_negated(text_lower, match_start):
    # Mira los 55 caracteres previos buscando "no ", "nunca ", "jamás "...
    preceding = text_lower[max(0, match_start - 55): match_start]
    return any(m in preceding for m in _NEGATION_MARKERS)
```

### Detección de "Requiere acción"

`True` si el comentario contiene `?`, palabras de problema/sugerencia (`_ACTION_WORDS`), o si el sentimiento es negativo.

### Inyección en HTML

```python
new_content = re.sub(
    r'let DATA\s*=\s*\{.*?\};',
    f'let DATA = {json_str};',
    html_content, flags=re.DOTALL
)
```

---

## 8. EGH Parte (clasificación de módulos)

Los módulos EGH se clasifican en Parte 1, 2 o 3 con tres mecanismos en cascada:

1. **Búsqueda exacta** en el mapa construido desde `Estructura máster/Control producción máster EGH_actualizado.xlsx` (hoja "Estructura")
2. **Búsqueda por cobertura** — mismo prefijo numérico + ≥75% palabras comunes entre el nombre del módulo y el del Excel
3. **Fallback por palabras clave** — listas `_EGH_KW_P1/P2/P3` hardcodeadas (~100 términos cada una)

```python
def egh_parte_from_module(module_name, course_name) -> (parte_str, order_int):
    # Solo actúa para cursos con "EGH" o "Hospitality" en el nombre
    # Devuelve ("Parte 1/2/3", orden_en_excel) o (None, None)
```

---

## 9. Board de Tracking de Comentarios

### Propósito

Centraliza todos los comentarios de encuestas para gestionarlos: asignar responsable, cambiar estado, registrar acción tomada. Independiente del dashboard de visualización.

### Identity hash

Clave de upsert — identifica cada combinación única curso+grupo+módulo+alumno:

```python
def _identity_hash(curso, grupo, modulo, alumno):
    raw = f"{curso}||{grupo}||{modulo}||{alumno}"
    return hashlib.sha256(raw.encode()).hexdigest()[:16]
```

El hash **no incluye el texto** del comentario → si el texto cambia, el ítem se actualiza (no se duplica).

### Lógica UPSERT

```
sig = texto || sentimiento || requiere_accion

Si identity_hash existe en el board:
    Si sig == sig_guardado  →  skip (sin API call)
    Si sig cambió           →  update (comentario, sentimiento, requiere_accion, hash_id)
Si identity_hash no existe  →  create con estado "Nuevo"

Campos NUNCA sobreescritos: estado, responsable, acción (se gestionan manualmente)
```

### Prioridad de estados (fix_tracking_duplicates.py)

```
Problema solucionado (6) > Comunicación final (5) > Comunicación inicial (4)
> En proceso (3) > Leído (2) > Nuevo (1) > sin estado (0)
```

### Columnas del tracking board

```python
TRACKING_COL = {
    "curso":           "text_mm27jjry",
    "grupo":           "text_mm27k5q4",
    "modulo":          "text_mm27xwta",
    "alumno":          "text_mm27zzhx",
    "comentario":      "long_text_mm27g5mj",
    "estado":          "color_mm2739ch",
    "sentimiento":     "color_mm278p6e",
    "requiere_accion": "boolean_mm27brc9",
    "fecha_deteccion": "date_mm27y3f8",
    "hash_id":         "text_mm27be5f",
    "accion":          "text_mm2797ee",
    "responsable":     "text_mm27hvwa",
}
```

### Aviso crítico

`--sync-tracking` **nunca debe correr en paralelo** con otro proceso que también lo llame. Causa race condition → duplicados. Siempre ejecutar manualmente y solo cuando no haya otro sync activo.

---

## 10. Script `cobertura_evolcampus_monday.py`

### Propósito

Genera `Tabla cursos>grupos/tabla_cobertura.html`: tabla comparativa de todos los grupos de EvolCampus vs cuáles están sincronizados en Monday. Permite identificar qué falta por sincronizar.

### Fuentes de datos

| Fuente | Para qué |
|---|---|
| `cobertura_groups_cache.json` | startdate, enddate, numstudents por grupo |
| `cobertura_cache.json` | n_resp por grupo (nº encuestas respondidas) |
| `datos_dashboard.json` | qué grupos están en Monday (monday_set + apellidos) |
| `apellidos_manual.json` | course_id → apellido para badge azul en columna Programa |
| `course_name_to_id.json` | name_to_id, base_to_id_unique |
| `raw_getCoursesGroups.json` | group_id → course_id (snapshot) |

### Lógica de apellido (badge azul en columna Programa)

Prioridad de resolución:
1. `apellidos_manual.get(course_id)` — fuente manual desde Excels de EvolCampus
2. `extract_apellido(cname)` — extrae paréntesis final del nombre API
3. `monday_apellidos.get(key)` — extrae del nombre en Monday (solo si sincronizado)

```python
def extract_apellido(name):
    m = re.search(r'_?\(([^)]+)\)\s*$', name or "")
    return m.group(1).strip() if m else ""

def base_name(name):
    return re.sub(r'_?\([^)]*\)\s*', '', name or "").rstrip('_').strip()
```

### Tabla HTML — columnas y filtros

**Columnas:** Año | ID Curso | Programa (con badge apellido) | Grupo | Alumnos | Encuestas respondidas | Sincronizado (Sí/No)

**Filtros JS client-side:**
- Búsqueda de texto libre
- Selector de año (2021–2026 + "Sin año")
- Selector sync (Todos / Sí / No)

Cada `<tr>` lleva `data-sync="Sí|No"` y `data-year="YYYY"` para el filtrado sin reload.

### Regenerar la tabla

```bash
python3 scripts/cobertura_evolcampus_monday.py
```

Si `cobertura_cache.json` no existe, llama a `getSurveysByGroup` para todos los grupos (~30 min). Si existe, lo usa. Para construirlo manualmente desde datos parciales:

```python
# Construir cobertura_cache.json desde cobertura_cache_2025.json + 0 para el resto
result = {}
for gid, d in cache_2025.items():
    result[str(gid)] = [n_students, d.get("n_resp", 0)]
for gid, d in groups_cache.items():
    if gid not in result:
        result[gid] = [d.get("numstudents", 0), 0]
```

---

## 11. Ficheros de caché y mapas

### `apellidos_manual.json`

Construido desde los Excels de EvolCampus (`listado de cursos-activos.xlsx`, `no activos`, `archivados`). Mapea `course_id (str) → apellido (str)`. 289 entradas.

```json
{"_fuente": "Excels EvolCampus julio 2026", "786": "RSK009", "848": "Hotusa", "950": "RSK011"}
```

### `course_name_to_id.json`

```json
{
  "name_to_id": {"programa de inglés hotelero (rsk009)": "786", ...},
  "base_to_id_unique": {"programa avanzado de liderazgo hotelero": "729", "programa de inglés hotelero": null}
}
```

`base_to_id_unique` solo tiene valor cuando un nombre base mapea a **exactamente un** course_id. Si hay conflicto (ej. "Programa de Inglés Hotelero" → 4 IDs), el valor es `null`.

### `cobertura_groups_cache.json`

```json
{"5633": {"course": "Programa de Inglés Hotelero", "name": "Inglés_Grupo 3_...", "numstudents": 45, "startdate": "2025-01-15", "enddate": "2025-06-30"}}
```

**Fuente autoritativa** para nombres originales de EvolCampus. Se usa en `cobertura_evolcampus_monday.py` en lugar del HTML ya generado para evitar corrupción en cascada de apellidos.

### `raw_getCoursesGroups.json`

Snapshot estático (268 cursos). **Puede estar desactualizado**: grupos creados después no tienen entrada en `group_to_course_id`. Fallback: lookup por nombre en `course_name_to_id.json`.

---

## 12. Credenciales

> ⚠️ Hardcodeadas en todos los scripts. No publicar en repositorios públicos.

- **EvolCampus:** `client_id = "21675"`, `key = "<EVOLCAMPUS_KEY>"`
- **Monday Token:** JWT en `MONDAY_TOKEN` (igual en todos los scripts)
- **Monday API:** `https://api.monday.com/v2`, `API-Version: 2024-01`

Para mover a variables de entorno ver `CLAUDE.md §Credenciales`.

---

## 13. Comandos habituales

```bash
cd "/Users/schoolers/Desktop/Proyectos Claude/Encuestas"

# Sincronización diaria completa (paralelo)
python3 -u scripts/evolcampus_monday_sync.py --sync > /tmp/sync_egh.log 2>&1 &
python3 -u scripts/evolcampus_monday_sync_cursos.py --sync > /tmp/sync_cursos.log 2>&1 &
tail -f /tmp/sync_cursos.log

# Resync histórico de un curso (grupos sin fechas en nombre)
python3 -u scripts/evolcampus_monday_sync_cursos.py --sync --filter-course "Inglés Hotelero" --no-date-filter

# Resync de un año concreto (grupos con "2025" en el nombre)
python3 -u scripts/evolcampus_monday_sync_cursos.py --sync --year 2025

# Solo regenerar dashboard
python3 -u scripts/monday_to_dashboard.py

# Sincronizar comentarios al tracking board (NUNCA en paralelo con otro sync)
python3 -u scripts/monday_to_dashboard.py --sync-tracking

# Regenerar tabla de cobertura
python3 scripts/cobertura_evolcampus_monday.py

# Limpiar duplicados en tracking
python3 scripts/fix_tracking_duplicates.py           # dry-run
python3 scripts/fix_tracking_duplicates.py --delete  # real
```

> Usar siempre `python3 -u` cuando se redirige a fichero (stdout unbuffered).

---

## 14. Decisiones de diseño importantes

### Por qué `cobertura_groups_cache.json` como fuente de verdad para nombres

Si se regenera la tabla leyendo nombres desde el HTML ya generado, los apellidos se corrompen en cascada (doble paréntesis, underscores residuales). El caché guarda los nombres originales de la API sin modificar.

### Por qué identity hash sin el texto del comentario

Permite que si el texto del comentario se actualiza en EvolCampus/Monday, el tracking board se actualice (`sig` cambia) sin crear un duplicado. El hash solo identifica la identidad del comentario (quién, dónde), no su contenido.

### Por qué `--sync-tracking` no está en el subprocess automático

El subprocess de `monday_to_dashboard.py` se llama al final de cada sync. Si EGH + Cursos corren en paralelo, ambos llamarían a `--sync-tracking` a la vez → race condition → duplicados. Se desactivó; hay que ejecutarlo manualmente.

### Grupos sin fechas en el nombre (RSK009, etc.)

`is_group_active` devuelve `False` porque `parse_group_dates` no encuentra el patrón `DD/MM - DD/MM`. Solución: `--no-date-filter` (añadido en julio 2026).

### Múltiples cursos con el mismo nombre en la API

EvolCampus puede devolver el mismo `name` para distintos `course_id`. Sin `COURSE_NAME_OVERRIDES`, los grupos de cursos distintos se mezclarían en un solo ítem de Monday. Los conflictos conocidos: Inglés Hotelero (4), PAFB (3), Inglés Avanzado (2), PALH (2).

---

## 15. Bugs resueltos relevantes

| Bug | Fix |
|---|---|
| Duplicados en tracking board | Identity hash sin texto + detección de cambios con `sig` |
| Apellidos corruptos en tabla (doble paréntesis, `((81.Gestión...)`) | Reconstruir desde `cobertura_groups_cache.json`, no desde HTML |
| `ap_manual` desaparecido de `cobertura_evolcampus_monday.py` | Restaurar carga de `apellidos_manual.json` + `course_name_to_id.json` y aplicar `ap_manual or ap_evol or ap_monday` |
| Grupos RSK009 no sincronizados (sin fechas en nombre) | Flag `--no-date-filter` añadido |
| 4 cursos "Programa de Inglés Hotelero" mezclados en Monday | `COURSE_NAME_OVERRIDES` para IDs 786, 996, 1001, 1097 |
| HTTP 503 en llamadas paralelas a Monday | Retry exponencial hasta 5 intentos |
| Output no visible al redirigir a fichero | `python3 -u` (stdout unbuffered) |
| `cobertura_cache.json` inexistente → llamada API para 2600 grupos (~horas) | Construir desde `cobertura_cache_2025.json` + 0 para el resto |
| `n_resp = 0` para todos los grupos no sincronizados al reconstruir desde caché | Cargar `cobertura_cache_2025.json` con los datos reales antes de regenerar la tabla |
