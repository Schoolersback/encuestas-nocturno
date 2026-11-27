# -*- coding: utf-8 -*-
"""Carga de secretos desde el entorno (o un fichero .env local), sin dependencias.

Uso en cada script:
    from secrets_env import require
    MONDAY_TOKEN = require("MONDAY_TOKEN")

- En local: crea un fichero .env (ver .env.example) en la raíz del repo.
- En GitHub Actions: las variables llegan desde secrets.* (no hace falta .env).
"""
import os
import sys
import pathlib


def _load_dotenv():
    """Carga un .env (KEY=VALOR por línea) si existe, sin pisar lo ya definido."""
    here = pathlib.Path(__file__).resolve().parent
    for p in (here / ".env", here.parent / ".env"):
        if p.is_file():
            try:
                for line in p.read_text(encoding="utf-8").splitlines():
                    s = line.strip()
                    if not s or s.startswith("#") or "=" not in s:
                        continue
                    k, v = s.split("=", 1)
                    v = v.strip().strip('"').strip("'")
                    if v:   # ignora líneas vacías (KEY=) para no pisar valores por defecto
                        os.environ.setdefault(k.strip(), v)
            except Exception as e:
                sys.stderr.write(f"AVISO: no se pudo leer {p}: {e}\n")


_load_dotenv()


def require(name):
    """Devuelve la variable de entorno `name` o aborta con un mensaje claro."""
    val = os.environ.get(name)
    if not val:
        sys.stderr.write(
            f"\nERROR: falta la variable de entorno obligatoria '{name}'.\n"
            f"       Defínela en el entorno, o copia .env.example a .env y rellénala.\n\n"
        )
        sys.exit(1)
    return val
