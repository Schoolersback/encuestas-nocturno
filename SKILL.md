---
name: dashboard-encuestas
description: "Mantener y actualizar el sistema de sincronización de encuestas EvolCampus → Monday.com → Dashboard HTML de Schôolers.io, incluyendo gestión de comentarios."
---

# Dashboard Encuestas — Schôolers.io

## Contexto del proyecto

Sistema que sincroniza encuestas de satisfacción de alumnos desde **EvolCampus** (LMS) a **Monday.com** y genera un dashboard HTML interactivo. Los datos se almacenan en Monday como fuente de verdad; el dashboard se genera desde ahí.

**Ruta del proyecto:** `/Users/schoolers/Desktop/Proyectos Claude/Encuestas/`  
**Dashboard:** `index/dashboard.html` (datos incrustados inline como `let DATA = {...}`)  
**Datos:** `datos_dashboard.json`

---

## Estructura de archivos

```
Encuestas/
├── scripts/
│   ├── evolcampus_monday_sync.py          # Sync EGH → Monday board 5093144633
│   ├── evolcampus_monday_sync_cursos.py   # Sync Cursos → Monday board 5094417029
│   ├── monday_to_dashboard.py             # Monday → dashboard.html + datos_dashboard.json
│   ├── link_encuestas_alumnos.py          # Vincula empresa por DNI en boards de encuestas
│   ├── fix_tracking_duplicates.py         # Limpia duplicados en board de tracking
│   ├── monday_config.json                 # IDs columnas board EGH
│   └── monday_config_cursos.json          # IDs columnas board Cursos
├── index/
│   └── dashboard.html                     # Dashboard final
└── datos_dashboard.json                   # JSON generado
```

---

## Boards Monday.com

| Board | ID | Propósito |
|---|---|---|
| Encuestas: EGH | `5093144633` | Respuestas EGH/CSUL |
| Encuestas: Cursos | `5094417029` | Resto de cursos |
| Tracking comentarios | `5094293806` | Gestión centralizada de comentarios |
| Alumnos | `1388079440` | Fuente de empresa por DNI |

Cada board de encuestas tiene grupos: **Por Encuesta** (alumno×módulo), **Por Módulo** (agregado), **Por Programa** (global por grupo).

---

## Cómo ejecutar

### Actualización diaria (EGH + Cursos en paralelo)
```bash
cd "/Users/schoolers/Desktop/Proyectos Claude/Encuestas"
python3 -u scripts/evolcampus_monday_sync.py --sync > /tmp/sync_egh.log 2>&1 &
python3 -u scripts/evolcampus_monday_sync_cursos.py --sync > /tmp/sync_cursos.log 2>&1 &
tail -f /tmp/sync_cursos.log
```

### Forzar resync de un curso concreto
```bash
python3 -u scripts/evolcampus_monday_sync_cursos.py --sync --filter-course "LGTBI"
```
`--filter-course` omite la detección de "sin cambios" y sincroniza todos los grupos del curso.

### Solo regenerar dashboard
```bash
python3 -u scripts/monday_to_dashboard.py
```

### Sincronizar comentarios al board de tracking
```bash
python3 -u scripts/monday_to_dashboard.py --sync-tracking
```
Usar **después** del sync, nunca en paralelo con otro proceso que también llame `--sync-tracking` (causaría duplicados).

### Limpiar duplicados en tracking
```bash
python3 scripts/fix_tracking_duplicates.py           # dry-run
python3 scripts/fix_tracking_duplicates.py --delete  # real
```

---

## Flujo de datos

```
EvolCampus API (getSurveysByGroup, activities:True)
        │
        ├─► evolcampus_monday_sync.py ──────────► Board EGH (5093144633)
        └─► evolcampus_monday_sync_cursos.py ──► Board Cursos (5094417029)
                                                        │
                                          link_encuestas_alumnos.py
                                          (rellena empresa por DNI)
                                                        │
                                          monday_to_dashboard.py
                                          ├─► datos_dashboard.json
                                          ├─► index/dashboard.html
                                          └─► (--sync-tracking) Board Tracking (5094293806)
```

---

## Lógica de skip (grupos sin cambios)

Antes de procesar un grupo, el script lee `fecha_ultima_dt` (columna `text_mm4d695s` en "Por Programa"). Si la fecha almacenada es más reciente que la última actividad del grupo en EvolCampus, el grupo se omite.

`--filter-course` o `--year` desactivan este skip para los grupos afectados.

---

## Gestión de comentarios — Tracking board (5094293806)

### Identity hash
Cada comentario se identifica por: `SHA-256[:16](curso || grupo || módulo || alumno)`  
Este hash es la clave de upsert — independiente del texto del comentario.

### Lógica UPSERT en `sync_comments_to_tracking_board`
1. Lee todos los ítems del board → indexa por identity_hash derivado de los campos de texto
2. Para cada comentario del dashboard:
   - Calcula `sig = texto || sentimiento || requiere_acción`
   - Si el identity_hash existe y el sig es igual → **skip** (sin API call)
   - Si el sig cambió → **update** (solo texto, sentimiento, requiere_acción, hash_id)
   - Si no existe → **create** con estado "Nuevo"
3. Campos **nunca** sobreescritos automáticamente: estado, responsable, acción

### Columnas del tracking board (TCOL)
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

### Estados de prioridad (para resolución de duplicados)
```
Problema solucionado (6) > Comunicación final (5) > Comunicación inicial (4)
> En proceso (3) > Leído (2) > Nuevo (1) > sin estado (0)
```

---

## Filtros de cursos

### Script EGH
Solo grupos que contengan: `["EGH", "Executive Global Hospitality", "Gestión Responsable"]`  
⚠️ No añadir "Hospitality" (demasiado genérico).

### Script Cursos
Excluye:
```python
EXCLUDED_COURSES = [
    "EGH", "Executive Global Hospitality", "Gestión Responsable",
    "EISI HOTEL", "Bienvenidos", "Examples", "EISI WORK", "MLL SOP",
    "Patrón de Embarcaciones",
]
EXCLUDED_GROUP_KW = ["matrícula abierta", "matricula abierta", "grupo abierto", ...]
```

---

## Casos especiales

### PAFB — tres versiones del mismo curso
```python
COURSE_NAME_OVERRIDES = {
    489:  "Programa Avanzado de Alimentos y Bebidas (2023)",
    780:  "Programa Avanzado de Alimentos y Bebidas (2025)",
    1118: "Programa Avanzado de Alimentos y Bebidas (Actualizado)",
}
```

### EGH — clasificación por Partes
Los módulos EGH se clasifican en Parte 1/2/3 leyendo `Estructura máster/Control producción máster EGH_actualizado.xlsx`. Se almacena como `egh_parte` en cada actividad del JSON.

### Múltiples formadores por módulo
Cuando un módulo tiene N formadores, se crean N actividades. Solo el formador 0 tiene `n_count=True` (para evitar doble conteo). Los demás llevan `n_count: false`.

### Encuestas de actividad (LGTBI, etc.)
Los cursos como LGTBI usan `getSurveysByGroup` con `{"activities": True}`. Cada grupo de actividad tiene su propio ID en EvolCampus. Si faltan alumnos, usar `--filter-course "LGTBI"` para forzar resync completo.

---

## Estructura de `datos_dashboard.json`

```json
{
  "generated": "19/06/2026 12:47",
  "courses": {
    "Nombre del curso": {
      "Nombre del grupo": {
        "group_name": "...",
        "course_name": "...",
        "start_date": "DD/MM/YYYY",
        "end_date": "DD/MM/YYYY",
        "overall_avg": 89.6,
        "n_total": 80,
        "last_survey_date": "DD/MM/YYYY",
        "modules_with_responses": 27,
        "total_modules": 147,
        "activities": [
          {
            "module": "2.2. Nombre del módulo",
            "trainer": "Nombre Formador",
            "n": 4,
            "trainer_pct": 87.5,
            "content_pct": 87.5,
            "format_pct": 87.5,
            "global_pct": 87.5,
            "comments": [
              {"text": "...", "student": "...", "sentiment": "positive", "requires_action": false}
            ],
            "last_date": "DD/MM/YYYY",
            "egh_parte": "Parte 1"   // solo EGH
          }
        ]
      }
    }
  }
}
```

---

## EvolCampus API

- **Base URL:** `https://api.evolcampus.com/api/v1`
- **Client ID:** `21675` | **Key:** `<EVOLCAMPUS_KEY>`
- **Autenticación:** token JWT via `POST /token` (se cachea en memoria, caduca ~1h)
- **Endpoint principal:** `getSurveysByGroup` con `{"groupid": gid, "activities": True}`
- **Escala de respuestas:** 1–4 → `(avg / 4) * 100` para convertir a %
- **Sin fechas individuales:** la API no devuelve fecha de respuesta por alumno

---

## Credenciales

> ⚠️ Hardcodeadas en todos los scripts. No publicar en repositorios públicos.

- **EvolCampus:** `client_id=21675`, `key=<EVOLCAMPUS_KEY>`
- **Monday API Token:** variable `MONDAY_TOKEN` (mismo en todos los scripts)
- **Monday API Version:** `2024-01` | **URL:** `https://api.monday.com/v2`

---

## Bugs resueltos relevantes

| Bug | Fix |
|---|---|
| Comentarios duplicados/triplicados en tracking board | Cambio a identity hash (sin texto) como clave de upsert; detección de cambios con `sig` antes de llamar a la API |
| Dashboard se colgaba al sincronizar comentarios | Eliminado botón "Sincronizar nuevos" del frontend; el sync es automático vía Python |
| PAL/PALH renombrado creó duplicados en encuestas | `fix_pal_duplicates.py` detectó y borró 665 ítems antiguos |
| Timeout en borrado masivo de duplicados | Retry automático para HTTP 4xx/5xx y `ReadTimeout` en `fix_tracking_duplicates.py` |
| Output del sync no visible al redirigir a fichero | `python3 -u` (unbuffered stdout) |
| HTTP 503 en llamadas paralelas a Monday | Retry con espera incremental hasta 5 intentos |
