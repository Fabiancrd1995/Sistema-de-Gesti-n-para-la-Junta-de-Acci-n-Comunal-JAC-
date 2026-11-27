"""Punto de entrada para servidores WSGI (PythonAnywhere). Ver DESPLIEGUE.md."""
import os
import sys

CARPETA = os.path.dirname(os.path.abspath(__file__))
if CARPETA not in sys.path:
    sys.path.insert(0, CARPETA)
os.chdir(CARPETA)  # para que se encuentre el archivo .env

from app import app as application  # noqa: E402
