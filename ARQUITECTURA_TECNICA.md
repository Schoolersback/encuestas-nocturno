# Arquitectura técnica — Pipeline de Encuestas

**Propósito de este documento:** descripción completa del sistema actual para que un ingeniero pueda evaluarlo y diseñar su automatización en la nube.

---

## 1. Visión general

El sistema recoge las respuestas de encuestas de satisfacción de los alumnos desde EvolCampus, las almacena estructuradamente en Monday.com y genera un dashboard HTML estático con los resultados procesados. Adicionalmente, sincroniza todos los comentarios a un board de tracking para su gestión.

```
EvolCampus API
      │
      ▼
Scripts Python (local)
      │   • Sync EGH
      │   • Sync Cursos
      │   • Link empresas
      ▼
Monday.com (base de datos intermedia)
      │   • Board EGH (encuestas)
      │   • Board Cursos (encuestas)
      │   • Board Tracking (gestión comentarios)
      ▼
Script Python — Generador de dashboard
      │
      ▼
index/dashboard.html + datos_dashboard.json
      │
      ▼
Netlify (deploy manual)
```

**Estado actual de la automatización:** los scripts se ejecutan manualmente desde terminal. No hay automatización activa en producción.

---

## 2. Sistemas externos

| Sistema | Rol | Credenciales |
|---|---|---|
| **EvolCampus** | LMS donde viven los cursos y encuestas | `CLIENT_ID: 21675`, `KEY: <EVOLCAMPUS_KEY>` |
| **Monday.com** | Base de datos intermedia; almacena respuestas procesadas y tracking de comentarios | Token JWT (ver ⚠️ abajo) |
| **Netlify** | Hosting del dashboard HTML | Deploy manual |

> ⚠️ **Problema de seguridad crítico:** los tokens de Monday y las credenciales de EvolCampus están hardcodeados en el código fuente de todos los scripts. Deben moverse a variables de entorno antes de subir el código a cualquier repositorio.

---

## 3. Boards de Monday.com

| Board | ID | Propósito |
|---|---|---|
| **Encuestas: EGH** | `5093144633` | Respuestas de encuestas del Executive Global Hospitality |
| **Encuestas: Cursos** | `5094417029` | Respuestas de encuestas del resto de cursos |
| **Tracking comentarios** | `5094293806` | Seguimiento centralizado de todos los comentarios |
| **Alumnos** | `1388079440` | Datos de alumnos (fuente para vincular empresa) |
| **Matrículas FUNDAE** | `1407763206` | Matrículas (fuente alternativa de empresa/marca) |
| **Sociedades** | `1562861517` | Relación entre matrículas y cuentas de empresa |

Cada board de encuestas tiene tres grupos internos:
- **Por Módulo** — una fila por módulo × grupo, con métricas agregadas
- **Por Encuesta** — una fila por alumno × módulo (nivel individual)
- **Por Programa** — una fila por grupo, con métricas globales del programa

### Board de Tracking — Columnas principales

| Columna | ID | Descripción |
|---|---|---|
| `hash_id` | `text_mm27be5f` | Identity hash (SHA-256[:16] de curso\|\|grupo\|\|módulo\|\|alumno) |
| `curso` | `text_mm27jjry` | Nombre del curso |
| `grupo` | `text_mm27k5q4` | Nombre del grupo |
| `modulo` | `text_mm27xwta` | Nombre del módulo |
| `alumno` | `text_mm27zzhx` | Nombre del alumno |
| `comentario` | `long_text_mm27g5mj` | Texto del comentario |
| `estado` | `color_mm2739ch` | Nuevo / Leído / En proceso / Comunicación inicial / Comunicación final / Problema solucionado |
| `sentimiento` | `color_mm278p6e` | Positivo / Negativo / Neutro |
| `requiere_accion` | `boolean_mm27brc9` | ¿Requiere acción? |
| `fecha_deteccion` | `date_mm27y3f8` | Fecha en que se detectó el comentario |
| `accion` | `text_mm2797ee` | Descripción de la acción tomada |
| `responsable` | `text_mm27hvwa` | Persona responsable del seguimiento |

---

## 4. Scripts Python

Todos están en `/scripts/`. Requieren `pip install requests openpyxl`. Python 3.9+.

---

### 4.1 `evolcampus_monday_sync.py` — Sync EGH

**Propósito:** sincroniza las respuestas de encuestas del Executive Global Hospitality (EGH/CSUL) desde EvolCampus a Monday.

**Ejecución:**
```bash
python3 -u scripts/evolcampus_monday_sync.py --sync
```

**Flujo interno:**
1. Obtiene JWT de EvolCampus (caduca, se renueva automáticamente)
2. Descarga la lista de grupos activos del campus
3. Para cada grupo EGH: comprueba si hubo cambios desde la última sincronización (`fecha_ultima`). Si no hay cambios, lo omite
4. Si hay cambios: descarga las respuestas, calcula métricas (% satisfacción por categoría), extrae comentarios
5. Crea o actualiza los items en Monday (Por Módulo y Por Encuesta)
6. Vincula cada encuesta individual con su alumno en el board Alumnos (por DNI)

**Parámetros:**
- `--sync` — ejecutar sincronización
- `--dry-run` — simular sin escribir en Monday
- `--filter-course TEXTO` — sincronizar solo grupos cuyo curso contenga ese texto
- `--explore` — solo listar estructura de datos (solo lectura)

**Cursos que procesa:** todos los del campus que contengan "EGH", "Executive Global Hospitality" o "Gestión Responsable" en el nombre.

**Tiempo estimado:** 5-20 minutos.

---

### 4.2 `evolcampus_monday_sync_cursos.py` — Sync Cursos

**Propósito:** sincroniza todos los demás cursos (no EGH) al board Encuestas: Cursos. Al terminar, regenera automáticamente el dashboard.

**Ejecución:**
```bash
python3 -u scripts/evolcampus_monday_sync_cursos.py --sync
```

**Flujo interno:** idéntico al sync EGH. Al finalizar, llama a `monday_to_dashboard.py` como subprocess para regenerar el dashboard.

**Parámetros:**
- `--sync` — ejecutar sincronización
- `--dry-run` — simular sin escribir en Monday
- `--filter-course TEXTO` — fuerza resync completo de grupos cuyo curso contenga ese texto (omite la lógica de "sin cambios")
- `--year NNNN` — sincroniza grupos del año especificado (usa `is_group_in_year` en vez de `is_group_active`)

**Cursos excluidos** (`EXCLUDED_COURSES`): EGH, Executive Global Hospitality, Gestión Responsable, EISI HOTEL, EISI WORK, MLL SOP, Patrón de Embarcaciones, demos/admin.

**Caso especial — PAFB:** el curso "Programa Avanzado de Alimentos y Bebidas" existe en tres versiones en EvolCampus (IDs 489, 780, 1118). Se resuelve con:
```python
COURSE_NAME_OVERRIDES = {
    489:  "Programa Avanzado de Alimentos y Bebidas (2023)",
    780:  "Programa Avanzado de Alimentos y Bebidas (2025)",
    1118: "Programa Avanzado de Alimentos y Bebidas (Actualizado)",
}
```

**Tiempo estimado:** 20-60 minutos (es el script más lento).

---

### 4.3 `monday_to_dashboard.py` — Generador del dashboard

**Propósito:** lee los dos boards de encuestas de Monday y genera el dashboard HTML.

**Ejecución:**
```bash
python3 -u scripts/monday_to_dashboard.py
python3 -u scripts/monday_to_dashboard.py --sync-tracking   # también sincroniza comentarios al tracking board
```

**Salida:**
- `datos_dashboard.json` — JSON con toda la estructura de cursos, grupos, módulos y métricas
- `index/dashboard.html` — el JSON se inyecta dentro del HTML estático

**Parámetros:**
- `--sync-tracking` — además de generar el dashboard, sincroniza todos los comentarios al board de tracking (UPSERT con detección de cambios)
- `--tracking-board ID` — usar un board de tracking alternativo

**`--sync-tracking` — lógica UPSERT:**
1. Lee todos los ítems del board de tracking
2. Para cada ítem existente: calcula `sig = texto||sentimiento||requiere_acción`
3. Para cada comentario del dashboard: calcula su identity_hash y su sig actual
4. Si el identity_hash ya existe en el board Y el sig no ha cambiado → **skip** (sin llamada a la API)
5. Si el sig cambió → **update** (solo campos automáticos; estado/responsable/acción nunca se tocan)
6. Si es nuevo → **create** con estado "Nuevo"

**Identity hash:** `SHA-256[:16](curso || grupo || módulo || alumno)` — identifica unívocamente un comentario por su origen, independientemente del texto.

**Tiempo estimado:** 5-10 minutos sin `--sync-tracking`; con `--sync-tracking` el tiempo adicional depende del número de comentarios nuevos o modificados (típicamente < 1 minuto si no hay muchos cambios).

---

### 4.4 `link_encuestas_alumnos.py` — Vinculación alumno → empresa

**Propósito:** busca cada alumno (por DNI) en el board Alumnos y rellena la columna "Empresa - dashboard" en los boards de Encuestas.

**Ejecución:**
```bash
python3 scripts/link_encuestas_alumnos.py                  # ambos boards
python3 scripts/link_encuestas_alumnos.py --board egh      # solo EGH
python3 scripts/link_encuestas_alumnos.py --board cursos   # solo Cursos
```

---

### 4.5 `fix_tracking_duplicates.py` — Limpieza de duplicados en tracking

**Propósito:** elimina ítems duplicados del board de tracking. Para cada combinación (curso, grupo, módulo, alumno) conserva el ítem con el estado más avanzado y borra los demás.

**Ejecución:**
```bash
python3 scripts/fix_tracking_duplicates.py           # dry-run (muestra qué borraría)
python3 scripts/fix_tracking_duplicates.py --delete  # ejecutar de verdad
```

**Orden de preferencia de estados:** Problema solucionado > Comunicación final > Comunicación inicial > En proceso > Leído > Nuevo.

**Nota:** incluye retry automático para errores HTTP 4xx/5xx y timeouts (hasta 5 intentos con espera incremental).

---

### 4.6 Scripts auxiliares

| Script | Propósito |
|---|---|
| `link_marca_matriculas.py` | Alternativa a link_encuestas: obtiene empresa desde Matrículas → Sociedades → Cuentas. **Limitado** por la API de Monday (columnas board_relation devuelven null) |
| `sync_mirror_empresa.py` | Actualiza columna texto "Cuenta empresa" leyendo la columna espejo (workaround para la limitación de mirror columns en la API) |
| `serve.py` | Servidor HTTP local para previsualizar el dashboard en `http://localhost:8765/` |

---

## 5. Flujo completo de actualización

```
1. python3 -u scripts/evolcampus_monday_sync.py --sync          (paralelo)
   └─ EvolCampus → Monday Board EGH · Tiempo: ~5-20 min

2. python3 -u scripts/evolcampus_monday_sync_cursos.py --sync   (paralelo con 1)
   └─ EvolCampus → Monday Board Cursos · Tiempo: ~20-60 min
   └─ Al terminar: genera automáticamente index/dashboard.html

3. (opcional) python3 -u scripts/monday_to_dashboard.py --sync-tracking
   └─ Sincroniza comentarios nuevos/modificados al board de tracking
   └─ Tiempo: < 2 min si pocos cambios
```

Los pasos 1 y 2 se ejecutan en paralelo. El paso 3 debe esperar a que termine el 2.

---

## 6. Archivos de configuración

| Archivo | Propósito |
|---|---|
| `scripts/monday_config.json` | Mapeo de IDs de columnas del board EGH |
| `scripts/monday_config_cursos.json` | Mapeo de IDs de columnas del board Cursos |
| `Estructura máster/Control producción máster EGH_actualizado.xlsx` | Estructura del máster EGH (Parte 1/2/3 por módulo). Lo lee `monday_to_dashboard.py` |

---

## 7. Problemas conocidos y deuda técnica

### Seguridad
- **Tokens hardcodeados:** `MONDAY_TOKEN` y `EVOLCAMPUS_KEY` están en el código fuente. Mover a variables de entorno antes de publicar en cualquier repositorio.

### Arquitectura
- **Código duplicado:** `monday_query()` (cliente GraphQL con retry) está replicada en todos los scripts. Extraer a módulo compartido.
- **Sin tests automatizados.** Los errores se detectan por el output del script.
- **Columnas board_relation y mirror devuelven null vía API.** Las columnas de tipo "Conectar tableros" y "Espejo" no son accesibles via GraphQL. Workaround actual: columnas de texto duplicadas con automatizaciones de Monday.

### Operacional
- **Ejecución manual:** no hay automatización programada activa.
- **Sin notificaciones:** si un sync falla no hay alerta automática.
- **`--sync-tracking` no está en el subprocess automático** del sync de Cursos (se desactivó para evitar ejecuciones en paralelo que causan duplicados). Ejecutar manualmente después del sync.

---

## 8. Objetivo de automatización

El objetivo es que el proceso completo se ejecute automáticamente cada noche, sin intervención manual, y que el dashboard en Netlify se actualice solo.

**Consideraciones:**
- El proceso completo puede tardar entre 30 y 90 minutos.
- El sync de Cursos y el de EGH pueden correr en paralelo.
- `--sync-tracking` debe correr como paso separado, no en paralelo con otros syncs (para evitar race conditions que generen duplicados).
- La plataforma elegida debe soportar ejecuciones de al menos 90 minutos sin timeout.

---

## 9. Estructura de carpetas

```
Encuestas/
├── scripts/
│   ├── evolcampus_monday_sync.py          # Sync EGH
│   ├── evolcampus_monday_sync_cursos.py   # Sync Cursos + llama dashboard al final
│   ├── monday_to_dashboard.py             # Generador dashboard + sync tracking
│   ├── link_encuestas_alumnos.py          # Vinculación empresa por alumno
│   ├── link_marca_matriculas.py           # Vinculación empresa por matrícula (limitado)
│   ├── sync_mirror_empresa.py             # Sincronización columnas espejo
│   ├── fix_tracking_duplicates.py         # Limpieza duplicados board tracking
│   ├── serve.py                           # Servidor local dev
│   ├── monday_config.json                 # Config board EGH
│   └── monday_config_cursos.json          # Config board Cursos
├── index/
│   └── dashboard.html                     # Dashboard HTML (desplegado en Netlify)
├── datos_dashboard.json                   # JSON de datos (generado, desplegado en Netlify)
├── Estructura máster/
│   └── Control producción máster EGH_actualizado.xlsx
├── README.md
├── ARQUITECTURA_TECNICA.md                # Este documento
└── SKILL_encuestas_schoolers.md           # Referencia técnica detallada para Claude
```
