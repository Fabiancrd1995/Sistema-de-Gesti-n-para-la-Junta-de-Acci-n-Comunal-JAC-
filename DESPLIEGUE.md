# Despliegue en PythonAnywhere

Guía para publicar el sistema de la JAC en internet. En los comandos, cambia
`TUUSUARIO` por tu usuario de PythonAnywhere y `jac-barrio` por el nombre de tu
repositorio si es distinto.

## 1. Cuenta y token de GitHub

1. Crea una cuenta gratuita en https://www.pythonanywhere.com (plan "Beginner").
2. Como el repositorio es privado, PythonAnywhere necesita permiso para leerlo.
   En GitHub ve a *Settings → Developer settings → Personal access tokens →
   Fine-grained tokens* y crea un token:
   - *Repository access*: solo `jac-barrio`.
   - *Permissions → Contents*: **Read-only**.
   - Guarda el token; GitHub lo muestra una sola vez. No lo pongas en ningún archivo del proyecto.

## 2. Bajar el código

En PythonAnywhere abre *Consoles → Bash* y ejecuta:

```bash
git clone https://github.com/TU_USUARIO_GITHUB/jac-barrio.git
```

Cuando pida usuario escribe tu usuario de GitHub, y como contraseña pega el token.

## 3. Entorno virtual e instalación

```bash
cd ~/jac-barrio
mkvirtualenv --python=python3.12 jac-venv
pip install -r requirements.txt
```

(Si `python3.12` no está disponible, usa la versión más nueva que ofrezca.)

## 4. Base de datos MySQL

1. Pestaña *Databases*: define una contraseña de MySQL (distinta a la de tu cuenta).
2. Crea una base llamada `jac_db`. PythonAnywhere la nombrará `TUUSUARIO$jac_db`.
3. Carga las tablas (se quitan las dos líneas `CREATE DATABASE` / `USE`, porque
   en PythonAnywhere la base ya existe con otro nombre):

```bash
cd ~/jac-barrio
sed '/^CREATE DATABASE/d;/^USE /d' schema.sql | mysql -u TUUSUARIO -h TUUSUARIO.mysql.pythonanywhere-services.com -p 'TUUSUARIO$jac_db'
```

## 5. Archivo .env del servidor

```bash
cd ~/jac-barrio
cp .env.example .env
python -c "import secrets; print(secrets.token_hex(32))"   # copia el resultado
nano .env
```

Deja el archivo así (Ctrl+O para guardar, Ctrl+X para salir):

```
JAC_DB_HOST=TUUSUARIO.mysql.pythonanywhere-services.com
JAC_DB_USER=TUUSUARIO
JAC_DB_PASSWORD=la contraseña de MySQL del paso 4
JAC_DB_NAME=TUUSUARIO$jac_db
JAC_SECRET_KEY=el valor que generaste
JAC_DEBUG=0
JAC_NOMBRE_BARRIO=El Brillante
JAC_INASISTENCIAS_MAX=10
```

**JAC_DEBUG debe ser 0 en el servidor.**

## 6. Crear el administrador

```bash
cd ~/jac-barrio
python crear_admin.py
```

Usa una contraseña nueva y segura (no la misma de tu computadora).

## 7. Aplicación web

1. Pestaña *Web → Add a new web app → Manual configuration* → misma versión de Python del paso 3.
2. *Virtualenv*: `/home/TUUSUARIO/.virtualenvs/jac-venv`
3. *Source code*: `/home/TUUSUARIO/jac-barrio`
4. Abre el *WSGI configuration file*, borra todo su contenido y deja solo:

```python
import sys
sys.path.insert(0, "/home/TUUSUARIO/jac-barrio")
from wsgi import application  # noqa
```

5. *Static files*: URL `/static/` → Directory `/home/TUUSUARIO/jac-barrio/static`
6. Activa *Force HTTPS*.
7. Pulsa **Reload** y abre `https://TUUSUARIO.pythonanywhere.com`.

## Actualizar después de un cambio

En tu computadora haz `git push`. Luego, en la consola Bash de PythonAnywhere:

```bash
cd ~/jac-barrio
git pull
workon jac-venv
pip install -r requirements.txt   # solo si cambió requirements.txt
```

Si el cambio toca `schema.sql`, aplica también el cambio de la base. Al final pulsa
**Reload** en la pestaña *Web*.

## Si algo falla

- En la pestaña *Web* revisa el **Error log** (el enlace está en la sección *Log files*).
- El plan gratuito se debe renovar cada 3 meses con el botón *Run until 3 months from today*.
- El plan gratuito solo permite conexiones a una lista de sitios aprobados; para
  conectar una pasarela de pagos más adelante probablemente se necesite el plan pago.
