# Setup en nuevo ordenador

## 1. Requisitos

- Python 3.9+
- Claude Code instalado (`npm install -g @anthropic/claude-code` o desde claude.ai/code)

## 2. Copiar el proyecto

Copia la carpeta entera a la misma ruta o a donde quieras:

```
/Users/<tu_usuario>/Desktop/Proyectos Claude/Encuestas/
```

## 3. Instalar dependencias Python

```bash
cd "Proyectos Claude/Encuestas"
pip3 install -r requirements.txt
```

## 4. Verificar que los scripts funcionan

```bash
python3 -c "import requests, openpyxl; print('OK')"
```

## 5. Credenciales

Las credenciales están hardcodeadas en los scripts (busca `MONDAY_TOKEN` en cada uno).
Si quieres externalizarlas, consulta el patrón en `CLAUDE.md` → sección "Credenciales".

## 6. Abrir Claude Code

```bash
cd "Proyectos Claude/Encuestas"
claude
```

Claude Code leerá `CLAUDE.md` automáticamente y tendrá el contexto del proyecto.
Para cargar el skill de RSK:

```
/encuestas_rsk
```

## 7. Comandos habituales

```bash
# Sync diario (paralelo)
python3 -u scripts/evolcampus_monday_sync.py --sync > /tmp/sync_egh.log 2>&1 &
python3 -u scripts/evolcampus_monday_sync_cursos.py --sync > /tmp/sync_cursos.log 2>&1 &

# Solo regenerar dashboard
python3 -u scripts/monday_to_dashboard.py

# Re-sync de un curso concreto
python3 -u scripts/evolcampus_monday_sync_cursos.py --sync --rsk \
  --filter-course "RSK009" --force --no-date-filter

# Ver logs en tiempo real
tail -f /tmp/sync_cursos.log
```

## 8. MCP Monday.com

Si usas el MCP de Monday.com en Claude Code, asegúrate de configurarlo en `~/.claude/` o en
la configuración de Claude Code (Settings → MCP Servers).
