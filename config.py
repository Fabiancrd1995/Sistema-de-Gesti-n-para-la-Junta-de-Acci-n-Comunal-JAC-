import os

from dotenv import load_dotenv

# Lee las variables del archivo .env (ver .env.example)
load_dotenv()

DB_HOST = os.getenv("JAC_DB_HOST", "localhost")
DB_USER = os.getenv("JAC_DB_USER", "root")
DB_PASSWORD = os.getenv("JAC_DB_PASSWORD", "")
DB_NAME = os.getenv("JAC_DB_NAME", "jac_db")
SECRET_KEY = os.getenv("JAC_SECRET_KEY")
NOMBRE_BARRIO = os.getenv("JAC_NOMBRE_BARRIO", "El Brillante")
# Inasistencias seguidas a reuniones que deshabilitan a un afiliado
INASISTENCIAS_MAX = int(os.getenv("JAC_INASISTENCIAS_MAX", "10"))

# 1 solo en tu computadora. En el servidor debe quedar en 0 (o no definirse).
DEBUG = os.getenv("JAC_DEBUG", "0") == "1"

if not SECRET_KEY:
    raise RuntimeError("Falta JAC_SECRET_KEY en el archivo .env (ver .env.example).")
