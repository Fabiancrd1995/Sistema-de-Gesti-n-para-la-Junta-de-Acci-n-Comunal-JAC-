import re
import secrets
from datetime import date, datetime, timedelta
from functools import wraps

import pymysql
from flask import Flask, abort, flash, redirect, render_template, request, session, url_for
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash

import config
import db

app = Flask(__name__)
app.secret_key = config.SECRET_KEY

# ---------- Seguridad para producción ----------
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,          # JavaScript no puede leer la cookie de sesión
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=not config.DEBUG,  # en el servidor la cookie solo viaja por HTTPS
    PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
)
if not config.DEBUG:
    # En PythonAnywhere la app está detrás de un proxy: así se lee la IP real del visitante
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)

# Límite de intentos (login y consulta pública) para frenar ataques por fuerza bruta
limiter = Limiter(get_remote_address, app=app, storage_uri="memory://")


@app.errorhandler(429)
def demasiados_intentos(_):
    flash("Demasiados intentos. Espera un minuto e inténtalo de nuevo.", "error")
    if request.endpoint == "consulta_certificados":
        return redirect(url_for("index") + "#consulta")
    return redirect(url_for("login"))


# ---------- Protección CSRF para todos los formularios POST ----------
def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(16)
    return session["csrf_token"]


app.jinja_env.globals["csrf_token"] = csrf_token


@app.before_request
def verificar_csrf():
    if request.method == "POST":
        esperado = session.get("csrf_token", "")
        recibido = request.form.get("csrf_token", "")
        if not esperado or not secrets.compare_digest(esperado, recibido):
            flash("El formulario expiró o no es válido. Inténtalo de nuevo.", "error")
            return redirect(request.url)


# ---------- Utilidades para las plantillas ----------
def calcular_edad(nacimiento, hoy=None):
    if not nacimiento:
        return None
    hoy = hoy or date.today()
    return hoy.year - nacimiento.year - ((hoy.month, hoy.day) < (nacimiento.month, nacimiento.day))


app.jinja_env.filters["edad"] = calcular_edad


@app.template_filter("fecha")
def formato_fecha(valor):
    return valor.strftime("%d/%m/%Y") if valor else "-"


MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
         "septiembre", "octubre", "noviembre", "diciembre"]
DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]


@app.template_filter("fecha_larga")
def fecha_larga(valor):
    """date -> 'sábado 6 de diciembre de 2026'"""
    return f"{DIAS[valor.weekday()]} {valor.day} de {MESES[valor.month - 1]} de {valor.year}"


@app.template_filter("mes_corto")
def mes_corto(valor):
    return MESES[valor.month - 1][:3]


@app.template_filter("hora")
def formato_hora(valor):
    """MySQL TIME llega como timedelta: lo muestra como '7:00 p. m.'"""
    if valor is None:
        return "-"
    minutos = int(valor.total_seconds()) // 60
    h, m = divmod(minutos, 60)
    sufijo = "a. m." if h < 12 else "p. m."
    return f"{(h % 12) or 12}:{m:02d} {sufijo}"


@app.context_processor
def datos_globales():
    return {"nombre_barrio": config.NOMBRE_BARRIO}


# ---------- Control de acceso por rol (HU-01) ----------
def login_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if "usuario_id" not in session:
            flash("Debes iniciar sesión para continuar.", "error")
            return redirect(url_for("login"))
        # HU-09: si el administrador desactivó al usuario, se cierra su sesión de inmediato
        usuario = db.query_one("SELECT rol, activo FROM usuarios WHERE id = %s",
                               (session["usuario_id"],))
        if not usuario or not usuario["activo"]:
            session.clear()
            flash("Tu usuario fue desactivado. Comunícate con el administrador.", "error")
            return redirect(url_for("login"))
        session["rol"] = usuario["rol"]
        return f(*args, **kwargs)
    return wrapper


def roles_required(*roles):
    def decorator(f):
        @wraps(f)
        @login_required
        def wrapper(*args, **kwargs):
            if session.get("rol") not in roles:
                flash("No tienes permisos para acceder a esa sección.", "error")
                return redirect(url_for("dashboard"))
            return f(*args, **kwargs)
        return wrapper
    return decorator


puede_editar = roles_required("administrador", "secretario")


# ---------- HU-07: página principal pública del barrio ----------
def reuniones_portada():
    proximas = db.query_all(
        "SELECT * FROM reuniones WHERE fecha >= CURDATE() ORDER BY fecha, hora LIMIT 6")
    recientes = db.query_all(
        "SELECT * FROM reuniones WHERE fecha < CURDATE() ORDER BY fecha DESC, hora DESC LIMIT 3")
    return proximas, recientes


def nombre_parcial(persona):
    """'Ana María' 'Pérez Gómez' -> 'Ana María P. G.' (no se muestra el nombre completo en público)."""
    iniciales = " ".join(f"{a[0]}." for a in persona["apellidos"].split())
    return f"{persona['nombres']} {iniciales}"


@app.route("/")
def index():
    proximas, recientes = reuniones_portada()
    return render_template("index.html", proximas=proximas, recientes=recientes,
                           comisiones=COMISIONES, consulta=None)


@app.route("/consulta", methods=["POST"])
@limiter.limit("20 per minute")
def consulta_certificados():
    """Un vecino escribe su documento y ve si está habilitado y qué certificados puede pedir."""
    documento = request.form.get("documento", "").strip()
    consulta = {"documento": documento}
    if not documento.isdigit() or not (5 <= len(documento) <= 12):
        consulta["error"] = "Escribe un número de documento válido (entre 5 y 12 dígitos)."
    else:
        persona = db.query_one("SELECT * FROM personas WHERE numero_documento = %s", (documento,))
        if not persona:
            consulta["error"] = ("No encontramos ese documento en los libros de la junta. "
                                 "Acércate al salón comunal para inscribirte.")
        else:
            afiliacion = db.query_one("SELECT estado FROM afiliados WHERE persona_id = %s",
                                      (persona["id"],))
            predios = db.query_one(
                """SELECT COUNT(*) total, COALESCE(SUM(estado = 'habilitado'), 0) habilitados
                   FROM propietarios WHERE persona_id = %s""",
                (persona["id"],))
            consulta.update(
                nombre=nombre_parcial(persona),
                afiliado=afiliacion["estado"] if afiliacion else None,
                predios_total=predios["total"],
                predios_habilitados=int(predios["habilitados"]),
            )
    proximas, recientes = reuniones_portada()
    return render_template("index.html", proximas=proximas, recientes=recientes,
                           comisiones=COMISIONES, consulta=consulta)


# ---------- HU-11: política de tratamiento de datos (Ley 1581 de 2012) ----------
@app.route("/politica-datos")
def politica_datos():
    return render_template("politica_datos.html")


# ---------- Rutas ----------


@app.route("/login", methods=["GET", "POST"])
@limiter.limit("5 per minute", methods=["POST"])
def login():
    if request.method == "POST":
        correo = request.form.get("correo", "").strip().lower()
        password = request.form.get("password", "")

        usuario = db.query_one(
            "SELECT * FROM usuarios WHERE correo = %s AND activo = 1", (correo,)
        )
        if usuario and check_password_hash(usuario["password_hash"], password):
            session.clear()
            session.permanent = True  # la sesión caduca a las 8 horas
            session["usuario_id"] = usuario["id"]
            session["nombre"] = usuario["nombre"]
            session["rol"] = usuario["rol"]
            return redirect(url_for("dashboard"))

        flash("Correo o contraseña incorrectos.", "error")
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("Sesión cerrada correctamente.", "ok")
    return redirect(url_for("index"))


@app.route("/dashboard")
@login_required
def dashboard():
    return render_template("dashboard.html")


# ---------- HU-02: registrar afiliado / propietario ----------
# Reglas de inscripción:
#  - Libro de afiliados: solo quien RESIDE en el barrio (como propietario o
#    arrendatario) y tiene 14 años o más.
#  - Libro de propietarios: dueños de un predio del barrio, vivan o no en él.
#  - Si no reside ni es propietario, no se puede inscribir.
TIPOS_DOC = ["CC", "CE", "TI", "PPT"]
COMISIONES = ["Salud", "Deportes", "Obras", "Convivencia", "Cultura", "Educación", "Medio ambiente"]
TIPOS_RESIDENTE = ["propietario", "arrendatario"]
EDAD_MINIMA_AFILIADO = 14

CORREO_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
# Matrícula inmobiliaria: código del círculo registral + número. Ej. 50C-1234567, 001-98765
MATRICULA_RE = re.compile(r"^\d{2,3}[A-Z]?-\d{1,10}$")
CODIGO_PREDIO_RE = re.compile(r"^[A-Z0-9]{1,10}$")

CAMPOS_PERSONA = ["tipo_documento", "numero_documento", "nombres", "apellidos", "fecha_nacimiento",
                  "telefono", "correo", "ocupacion", "observaciones"]
CAMPOS_AFILIACION = ["fecha_afiliacion", "direccion_residencia", "tipo_residente", "comision"]
CAMPOS_PREDIO = ["manzana", "lote", "matricula_inmobiliaria"]

# Longitudes máximas según las columnas de la base de datos
MAX_LEN = {"nombres": 100, "apellidos": 100, "correo": 120, "ocupacion": 100,
           "observaciones": 1000, "direccion_residencia": 150, "manzana": 10, "lote": 10,
           "matricula_inmobiliaria": 30}


class ErrorValidacion(Exception):
    """Error de una regla de negocio detectado dentro de una transacción."""


def leer_formulario(campos):
    datos = {c: request.form.get(c, "").strip() for c in campos}
    if "correo" in datos:
        datos["correo"] = datos["correo"].lower()
    if "telefono" in datos:
        datos["telefono"] = datos["telefono"].replace(" ", "")
    for c in CAMPOS_PREDIO:
        if c in datos:
            datos[c] = datos[c].upper().replace(" ", "")
    return datos


def validar_longitudes(datos, errores):
    for campo, maximo in MAX_LEN.items():
        if campo in datos and len(datos[campo]) > maximo:
            errores.append(f"El campo {campo.replace('_', ' ')} admite máximo {maximo} caracteres.")


def leer_fecha(texto, nombre, errores, obligatoria=False):
    """Convierte AAAA-MM-DD a date. Devuelve None si falta o no es válida."""
    if not texto:
        if obligatoria:
            errores.append(f"La {nombre} es obligatoria.")
        return None
    try:
        fecha = datetime.strptime(texto, "%Y-%m-%d").date()
    except ValueError:
        errores.append(f"La {nombre} no es válida.")
        return None
    if fecha.year < 1900:
        errores.append(f"La {nombre} no es válida.")
        return None
    if fecha > date.today():
        errores.append(f"La {nombre} no puede ser futura.")
        return None
    return fecha


def validar_persona(d, errores):
    """Valida los datos personales y devuelve la fecha de nacimiento."""
    if d["tipo_documento"] not in TIPOS_DOC:
        errores.append("Tipo de documento no válido.")
    if not d["numero_documento"].isdigit() or not (5 <= len(d["numero_documento"]) <= 12):
        errores.append("El número de documento debe tener entre 5 y 12 dígitos.")
    if not d["nombres"]:
        errores.append("Los nombres son obligatorios.")
    if not d["apellidos"]:
        errores.append("Los apellidos son obligatorios.")
    nacimiento = leer_fecha(d["fecha_nacimiento"], "fecha de nacimiento", errores, obligatoria=True)
    if d["telefono"] and (not d["telefono"].isdigit() or not (7 <= len(d["telefono"]) <= 15)):
        errores.append("El teléfono debe tener entre 7 y 15 dígitos.")
    if d["correo"] and not CORREO_RE.match(d["correo"]):
        errores.append("El correo no tiene un formato válido.")
    validar_longitudes(d, errores)
    return nacimiento


def validar_afiliacion(d, nacimiento, errores):
    """Valida los datos del libro de afiliados (solo residentes mayores de 14)."""
    fecha_af = leer_fecha(d["fecha_afiliacion"], "fecha de afiliación", errores, obligatoria=True)
    if not d["direccion_residencia"]:
        errores.append("La dirección de residencia es obligatoria para afiliarse.")
    if d["tipo_residente"] not in TIPOS_RESIDENTE:
        errores.append("Indica si reside como propietario o como arrendatario.")
    if d["comision"] and d["comision"] not in COMISIONES:
        errores.append("Comisión de trabajo no válida.")
    if nacimiento and fecha_af:
        if calcular_edad(nacimiento, fecha_af) < EDAD_MINIMA_AFILIADO:
            errores.append(f"Para afiliarse debe tener al menos {EDAD_MINIMA_AFILIADO} años "
                           "en la fecha de afiliación.")
    validar_longitudes(d, errores)
    return fecha_af


def validar_predio(d, errores):
    if not CODIGO_PREDIO_RE.match(d["manzana"]):
        errores.append("La manzana es obligatoria (letras o números, máximo 10).")
    if not CODIGO_PREDIO_RE.match(d["lote"]):
        errores.append("El lote es obligatorio (letras o números, máximo 10).")
    if not MATRICULA_RE.match(d["matricula_inmobiliaria"]):
        errores.append("La matrícula inmobiliaria debe tener el formato círculo-número, "
                       "por ejemplo 50C-1234567.")


def resolver_predio(cur, d):
    """Devuelve el id del predio si ya existe (copropietarios) o None si es nuevo.

    Lanza ErrorValidacion si la matrícula y la manzana/lote no coinciden con lo registrado.
    """
    cur.execute("SELECT * FROM predios WHERE matricula_inmobiliaria = %s",
                (d["matricula_inmobiliaria"],))
    por_matricula = cur.fetchone()
    cur.execute("SELECT * FROM predios WHERE manzana = %s AND lote = %s", (d["manzana"], d["lote"]))
    por_ubicacion = cur.fetchone()

    if por_matricula and por_ubicacion and por_matricula["id"] == por_ubicacion["id"]:
        return por_matricula["id"]
    if por_matricula:
        raise ErrorValidacion(
            f"La matrícula {d['matricula_inmobiliaria']} ya está registrada para la manzana "
            f"{por_matricula['manzana']}, lote {por_matricula['lote']}.")
    if por_ubicacion:
        raise ErrorValidacion(
            f"La manzana {d['manzana']}, lote {d['lote']} ya está registrada con la matrícula "
            f"{por_ubicacion['matricula_inmobiliaria']}.")
    return None


def registrar_propiedad(cur, persona_id, d):
    predio_id = resolver_predio(cur, d)
    if predio_id is None:
        cur.execute("INSERT INTO predios (manzana, lote, matricula_inmobiliaria) VALUES (%s, %s, %s)",
                    (d["manzana"], d["lote"], d["matricula_inmobiliaria"]))
        predio_id = cur.lastrowid
    cur.execute("SELECT id FROM propietarios WHERE persona_id = %s AND predio_id = %s",
                (persona_id, predio_id))
    if cur.fetchone():
        raise ErrorValidacion("Esta persona ya figura como propietaria de ese predio.")
    cur.execute("INSERT INTO propietarios (persona_id, predio_id, fecha_registro) VALUES (%s, %s, %s)",
                (persona_id, predio_id, date.today()))


def insertar_afiliacion(cur, persona_id, d):
    cur.execute(
        """INSERT INTO afiliados (persona_id, fecha_afiliacion, direccion_residencia,
                                  tipo_residente, comision)
           VALUES (%s, %s, %s, %s, %s)""",
        (persona_id, d["fecha_afiliacion"], d["direccion_residencia"], d["tipo_residente"],
         d["comision"] or None),
    )


@app.route("/afiliados/nuevo", methods=["GET", "POST"])
@puede_editar
def afiliado_nuevo():
    campos = CAMPOS_PERSONA + CAMPOS_AFILIACION + CAMPOS_PREDIO
    datos = {c: "" for c in campos}
    datos.update(tipo_documento="CC", tipo_residente="arrendatario",
                 fecha_afiliacion=date.today().isoformat())
    reside, es_propietario, autoriza = True, False, False

    if request.method == "POST":
        datos = leer_formulario(campos)
        reside = request.form.get("reside") == "1"
        es_propietario = request.form.get("es_propietario") == "1"
        autoriza = request.form.get("autoriza_datos") == "1"

        errores = []
        nacimiento = validar_persona(datos, errores)
        if not autoriza:
            errores.append("Sin la autorización de tratamiento de datos (Ley 1581) no se puede "
                           "inscribir a la persona.")
        if not reside and not es_propietario:
            errores.append("Solo se puede inscribir a quien reside en el barrio o es propietario "
                           "de un predio en él.")
        if reside:
            validar_afiliacion(datos, nacimiento, errores)
            if datos["tipo_residente"] == "propietario" and not es_propietario:
                errores.append("Si vive en un predio propio, marca también «Es propietario» y "
                               "registra el predio.")
        if es_propietario:
            validar_predio(datos, errores)

        # Validación de duplicados antes de guardar
        if not errores and db.query_one("SELECT id FROM personas WHERE numero_documento = %s",
                                        (datos["numero_documento"],)):
            errores.append("Ya existe una persona con ese número de documento. Búscala en el "
                           "listado para agregarle un predio o su afiliación.")

        if not errores:
            try:
                with db.transaccion() as cur:
                    cur.execute(
                        """INSERT INTO personas (tipo_documento, numero_documento, nombres, apellidos,
                               fecha_nacimiento, telefono, correo, ocupacion, observaciones,
                               autoriza_datos, fecha_autorizacion, autorizacion_registrada_por)
                           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 1, NOW(), %s)""",
                        (datos["tipo_documento"], datos["numero_documento"], datos["nombres"],
                         datos["apellidos"], datos["fecha_nacimiento"], datos["telefono"] or None,
                         datos["correo"] or None, datos["ocupacion"] or None,
                         datos["observaciones"] or None, session["usuario_id"]),
                    )
                    persona_id = cur.lastrowid
                    if reside:
                        insertar_afiliacion(cur, persona_id, datos)
                    if es_propietario:
                        registrar_propiedad(cur, persona_id, datos)
            except ErrorValidacion as e:
                errores.append(str(e))
            except pymysql.err.IntegrityError:
                # Dos registros simultáneos con el mismo documento o predio: lo frena la BD
                errores.append("Ya existe un registro con ese documento o predio. Revisa los datos.")
            else:
                flash("Persona inscrita correctamente.", "ok")
                return redirect(url_for("afiliado_detalle", persona_id=persona_id))

        for e in errores:
            flash(e, "error")

    return render_template("afiliado_form.html", datos=datos, reside=reside,
                           es_propietario=es_propietario, autoriza=autoriza, tipos=TIPOS_DOC, comisiones=COMISIONES,
                           edad_minima=EDAD_MINIMA_AFILIADO, hoy=date.today().isoformat())


# ---------- HU-02: ficha de la persona y cambios de condición ----------
def obtener_persona(persona_id):
    persona = db.query_one("SELECT * FROM personas WHERE id = %s", (persona_id,))
    if not persona:
        abort(404)
    return persona


@app.route("/afiliados/<int:persona_id>")
@login_required
def afiliado_detalle(persona_id):
    persona = obtener_persona(persona_id)
    afiliacion = db.query_one("SELECT * FROM afiliados WHERE persona_id = %s", (persona_id,))
    propiedades = db.query_all(
        """SELECT pr.*, p.manzana, p.lote, p.matricula_inmobiliaria
           FROM propietarios pr JOIN predios p ON p.id = pr.predio_id
           WHERE pr.persona_id = %s ORDER BY p.manzana, p.lote""",
        (persona_id,),
    )
    autorizo = None
    if persona["autorizacion_registrada_por"]:
        usuario = db.query_one("SELECT nombre FROM usuarios WHERE id = %s",
                               (persona["autorizacion_registrada_por"],))
        autorizo = usuario["nombre"] if usuario else None
    nueva_afiliacion = {"fecha_afiliacion": date.today().isoformat(), "direccion_residencia": "",
                        "tipo_residente": "arrendatario", "comision": ""}
    return render_template("afiliado_detalle.html", p=persona, afiliacion=afiliacion,
                           propiedades=propiedades, comisiones=COMISIONES,
                           maximo_faltas=config.INASISTENCIAS_MAX,
                           nueva=nueva_afiliacion, autorizo=autorizo, hoy=date.today().isoformat())


# ---------- HU-10: editar datos personales y de afiliación ----------
@app.route("/afiliados/<int:persona_id>/editar", methods=["GET", "POST"])
@puede_editar
def afiliado_editar(persona_id):
    persona = obtener_persona(persona_id)
    afiliacion = db.query_one("SELECT * FROM afiliados WHERE persona_id = %s", (persona_id,))
    campos = CAMPOS_PERSONA + (CAMPOS_AFILIACION if afiliacion else [])

    if request.method == "GET":
        datos = {}
        for c in campos:
            valor = (afiliacion if c in CAMPOS_AFILIACION else persona)[c]
            datos[c] = valor.isoformat() if isinstance(valor, date) else (valor or "")
        return render_template("afiliado_editar.html", p=persona, datos=datos, afiliacion=afiliacion,
                               tipos=TIPOS_DOC, comisiones=COMISIONES, hoy=date.today().isoformat())

    datos = leer_formulario(campos)
    errores = []
    nacimiento = validar_persona(datos, errores)
    if db.query_one("SELECT id FROM personas WHERE numero_documento = %s AND id <> %s",
                    (datos["numero_documento"], persona_id)):
        errores.append("Ya existe otra persona con ese número de documento.")
    if afiliacion:
        fecha_af = validar_afiliacion(datos, nacimiento, errores)
        if datos["tipo_residente"] == "propietario" and not db.query_one(
                "SELECT id FROM propietarios WHERE persona_id = %s AND estado = 'habilitado'",
                (persona_id,)):
            errores.append("Para residir como propietario debe tener un predio habilitado a su nombre.")
        # La fecha de afiliación no puede quedar después de reuniones en las que ya se le contó
        primera = db.query_one(
            """SELECT MIN(r.fecha) AS fecha FROM asistencias s
               JOIN reuniones r ON r.id = s.reunion_id WHERE s.afiliado_id = %s""",
            (afiliacion["id"],))
        if fecha_af and primera["fecha"] and fecha_af > primera["fecha"]:
            errores.append("La fecha de afiliación no puede ser posterior a la primera reunión en "
                           f"la que se le tomó asistencia ({primera['fecha']:%d/%m/%Y}).")

    if not errores:
        try:
            with db.transaccion() as cur:
                cur.execute(
                    """UPDATE personas SET tipo_documento = %s, numero_documento = %s, nombres = %s,
                              apellidos = %s, fecha_nacimiento = %s, telefono = %s, correo = %s,
                              ocupacion = %s, observaciones = %s
                       WHERE id = %s""",
                    (datos["tipo_documento"], datos["numero_documento"], datos["nombres"],
                     datos["apellidos"], datos["fecha_nacimiento"], datos["telefono"] or None,
                     datos["correo"] or None, datos["ocupacion"] or None,
                     datos["observaciones"] or None, persona_id),
                )
                if afiliacion:
                    cur.execute(
                        """UPDATE afiliados SET fecha_afiliacion = %s, direccion_residencia = %s,
                                  tipo_residente = %s, comision = %s
                           WHERE persona_id = %s""",
                        (datos["fecha_afiliacion"], datos["direccion_residencia"],
                         datos["tipo_residente"], datos["comision"] or None, persona_id),
                    )
        except pymysql.err.IntegrityError:
            errores.append("Ya existe otra persona con ese número de documento.")
        else:
            flash("Datos actualizados.", "ok")
            return redirect(url_for("afiliado_detalle", persona_id=persona_id))

    for e in errores:
        flash(e, "error")
    return render_template("afiliado_editar.html", p=persona, datos=datos, afiliacion=afiliacion,
                           tipos=TIPOS_DOC, comisiones=COMISIONES, hoy=date.today().isoformat())


@app.route("/afiliados/<int:persona_id>/autorizacion", methods=["POST"])
@puede_editar
def autorizacion_registrar(persona_id):
    """HU-11: registra la autorización de datos de alguien inscrito antes de esta HU."""
    obtener_persona(persona_id)
    db.execute(
        """UPDATE personas SET autoriza_datos = 1, fecha_autorizacion = NOW(),
                  autorizacion_registrada_por = %s
           WHERE id = %s AND autoriza_datos = 0""",
        (session["usuario_id"], persona_id),
    )
    flash("Autorización de datos registrada.", "ok")
    return redirect(url_for("afiliado_detalle", persona_id=persona_id))


@app.route("/afiliados/<int:persona_id>/afiliacion", methods=["POST"])
@puede_editar
def afiliacion_agregar(persona_id):
    """Afilia a una persona ya inscrita como propietaria que pasa a vivir en el barrio."""
    persona = obtener_persona(persona_id)
    datos = leer_formulario(CAMPOS_AFILIACION)
    errores = []
    validar_afiliacion(datos, persona["fecha_nacimiento"], errores)
    if not errores and datos["tipo_residente"] == "propietario" and not db.query_one(
            "SELECT id FROM propietarios WHERE persona_id = %s AND estado = 'habilitado'", (persona_id,)):
        errores.append("Para residir como propietario debe tener un predio habilitado a su nombre.")
    if not errores:
        try:
            with db.transaccion() as cur:
                insertar_afiliacion(cur, persona_id, datos)
        except pymysql.err.IntegrityError:
            errores.append("Esta persona ya está en el libro de afiliados.")
        else:
            flash("Afiliación registrada.", "ok")
    for e in errores:
        flash(e, "error")
    return redirect(url_for("afiliado_detalle", persona_id=persona_id))


@app.route("/afiliados/<int:persona_id>/predios", methods=["POST"])
@puede_editar
def predio_agregar(persona_id):
    obtener_persona(persona_id)
    datos = leer_formulario(CAMPOS_PREDIO)
    errores = []
    validar_predio(datos, errores)
    if not errores:
        try:
            with db.transaccion() as cur:
                registrar_propiedad(cur, persona_id, datos)
        except ErrorValidacion as e:
            errores.append(str(e))
        except pymysql.err.IntegrityError:
            errores.append("Ese predio ya está registrado. Revisa los datos.")
        else:
            flash("Predio agregado al libro de propietarios.", "ok")
    for e in errores:
        flash(e, "error")
    return redirect(url_for("afiliado_detalle", persona_id=persona_id))


def leer_cambio_estado():
    """Lee acción y motivo del formulario. Devuelve (nuevo_estado, motivo) o (None, None)."""
    accion = request.form.get("accion")
    motivo = request.form.get("motivo", "").strip()[:255]
    if accion not in ("habilitar", "deshabilitar"):
        flash("Acción no válida.", "error")
        return None, None
    if accion == "deshabilitar" and not motivo:
        flash("Indica el motivo de la deshabilitación (por ejemplo, «ya no reside en el barrio»).",
              "error")
        return None, None
    return ("habilitado" if accion == "habilitar" else "deshabilitado"), motivo or None


@app.route("/afiliados/<int:persona_id>/afiliacion/estado", methods=["POST"])
@puede_editar
def afiliacion_estado(persona_id):
    obtener_persona(persona_id)
    estado, motivo = leer_cambio_estado()
    if estado:
        # Al rehabilitar se reinicia el conteo de inasistencias
        filas = db.query_one("SELECT id FROM afiliados WHERE persona_id = %s", (persona_id,))
        if filas:
            db.execute(
                """UPDATE afiliados SET estado = %s, motivo_estado = %s,
                          faltas_consecutivas = IF(%s = 'habilitado', 0, faltas_consecutivas)
                   WHERE persona_id = %s""",
                (estado, motivo, estado, persona_id),
            )
            flash(f"Afiliación {estado[:-1]}a.", "ok")  # habilitada / deshabilitada
    return redirect(url_for("afiliado_detalle", persona_id=persona_id))


@app.route("/afiliados/<int:persona_id>/propiedad/<int:propiedad_id>/estado", methods=["POST"])
@puede_editar
def propiedad_estado(persona_id, propiedad_id):
    obtener_persona(persona_id)
    estado, motivo = leer_cambio_estado()
    if estado:
        db.execute("UPDATE propietarios SET estado = %s, motivo_estado = %s "
                   "WHERE id = %s AND persona_id = %s",
                   (estado, motivo, propiedad_id, persona_id))
        flash(f"Registro de propietario {estado}.", "ok")
        if estado == "deshabilitado":
            afiliacion = db.query_one(
                "SELECT tipo_residente, estado FROM afiliados WHERE persona_id = %s", (persona_id,))
            otra = db.query_one("SELECT id FROM propietarios WHERE persona_id = %s "
                                "AND estado = 'habilitado'", (persona_id,))
            if afiliacion and afiliacion["estado"] == "habilitado" \
                    and afiliacion["tipo_residente"] == "propietario" and not otra:
                flash("Revisa la afiliación: figura como residente propietario y ya no tiene "
                      "predios habilitados. Si ya no vive en el barrio, deshabilítala.", "error")
    return redirect(url_for("afiliado_detalle", persona_id=persona_id))


# ---------- HU-03: listado de afiliados con búsqueda ----------
FILTROS_LISTADO = {
    "todos": ("Todos los inscritos", ""),
    "habilitados": ("Afiliados habilitados", "a.estado = 'habilitado'"),
    "deshabilitados": ("Afiliados deshabilitados", "a.estado = 'deshabilitado'"),
    "propietarios": ("Propietarios", "EXISTS (SELECT 1 FROM propietarios x WHERE x.persona_id = p.id)"),
    "sin_autorizacion": ("Sin autorización de datos", "p.autoriza_datos = 0"),
}


@app.route("/afiliados")
@login_required
def afiliados():
    q = " ".join(request.args.get("q", "").split())[:100]  # normaliza espacios
    filtro = request.args.get("filtro", "todos")
    if filtro not in FILTROS_LISTADO:
        filtro = "todos"

    condiciones, params = [], []
    # Cada palabra debe aparecer en el documento, los nombres o los apellidos
    # ("Ana Pérez" encuentra a "Ana María Pérez Gómez").
    for palabra in q.split()[:5]:
        # Escapa los comodines de LIKE para que "%" o "_" se busquen literalmente
        escapada = palabra.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        like = f"%{escapada}%"
        condiciones.append("(p.numero_documento LIKE %s OR p.nombres LIKE %s OR p.apellidos LIKE %s)")
        params += [like, like, like]
    if FILTROS_LISTADO[filtro][1]:
        condiciones.append(FILTROS_LISTADO[filtro][1])
    where = ("WHERE " + " AND ".join(condiciones)) if condiciones else ""

    filas = db.query_all(
        f"""SELECT p.id, p.tipo_documento, p.numero_documento, p.nombres, p.apellidos,
                   p.fecha_nacimiento, p.telefono, a.estado AS estado_afiliado, a.comision,
                   (SELECT COUNT(*) FROM propietarios x WHERE x.persona_id = p.id) AS predios,
                   (SELECT COUNT(*) FROM propietarios x
                     WHERE x.persona_id = p.id AND x.estado = 'habilitado') AS predios_habilitados
            FROM personas p LEFT JOIN afiliados a ON a.persona_id = p.id
            {where}
            ORDER BY p.apellidos, p.nombres""",
        params,
    )
    return render_template("afiliados.html", personas=filas, q=q, filtro=filtro,
                           filtros=FILTROS_LISTADO)


# ---------- HU-07: reuniones (se publican en la página principal) ----------
TIPOS_REUNION = ["ordinaria", "extraordinaria"]
CAMPOS_REUNION = ["fecha", "hora", "lugar", "tema", "tipo", "descripcion"]


def validar_reunion(d):
    errores = []
    try:
        datetime.strptime(d["fecha"], "%Y-%m-%d")
    except ValueError:
        errores.append("La fecha de la reunión no es válida.")
    try:
        datetime.strptime(d["hora"], "%H:%M")
    except ValueError:
        errores.append("La hora de la reunión no es válida.")
    if not d["lugar"]:
        errores.append("El lugar es obligatorio.")
    if not d["tema"]:
        errores.append("El tema es obligatorio.")
    if d["tipo"] not in TIPOS_REUNION:
        errores.append("Tipo de reunión no válido.")
    if len(d["lugar"]) > 150 or len(d["tema"]) > 150 or len(d["descripcion"]) > 2000:
        errores.append("Lugar y tema admiten 150 caracteres; la descripción, 2000.")
    return errores


@app.route("/reuniones", methods=["GET", "POST"])
@login_required
def reuniones():
    datos = {c: "" for c in CAMPOS_REUNION}
    datos.update(tipo="ordinaria", lugar="Salón comunal", hora="19:00")
    if request.method == "POST":
        if session.get("rol") not in ("administrador", "secretario"):
            flash("No tienes permisos para programar reuniones.", "error")
            return redirect(url_for("reuniones"))
        datos = {c: request.form.get(c, "").strip() for c in CAMPOS_REUNION}
        errores = validar_reunion(datos)
        if not errores:
            db.execute(
                """INSERT INTO reuniones (fecha, hora, lugar, tema, tipo, descripcion, creado_por)
                   VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                (datos["fecha"], datos["hora"], datos["lugar"], datos["tema"], datos["tipo"],
                 datos["descripcion"] or None, session["usuario_id"]),
            )
            if datos["fecha"] >= date.today().isoformat():
                flash("Reunión programada. Ya aparece en la página principal.", "ok")
            else:
                flash("Reunión registrada en el historial.", "ok")
            return redirect(url_for("reuniones"))
        for e in errores:
            flash(e, "error")

    lista = db.query_all("SELECT * FROM reuniones ORDER BY fecha DESC, hora DESC")
    return render_template("reuniones.html", reuniones=lista, datos=datos, tipos=TIPOS_REUNION,
                           hoy=date.today())


@app.route("/reuniones/<int:reunion_id>/eliminar", methods=["POST"])
@puede_editar
def reunion_eliminar(reunion_id):
    reunion = db.query_one("SELECT * FROM reuniones WHERE id = %s", (reunion_id,))
    if not reunion:
        abort(404)
    if reunion["fecha"] < date.today() or reunion["asistencia_registrada"]:
        flash("Solo se pueden eliminar reuniones que aún no se han realizado.", "error")
    else:
        db.execute("DELETE FROM reuniones WHERE id = %s", (reunion_id,))
        flash("Reunión eliminada.", "ok")
    return redirect(url_for("reuniones"))


# ---------- Asistencia a reuniones y deshabilitación por inasistencia ----------
# Regla: un afiliado que falta a INASISTENCIAS_MAX reuniones SEGUIDAS queda
# deshabilitado automáticamente. Asistir a una reunión reinicia el conteo.
def afiliados_convocados(reunion):
    """Afiliados habilitados que ya estaban afiliados en la fecha de la reunión."""
    return db.query_all(
        """SELECT a.id, a.faltas_consecutivas, p.id AS persona_id, p.nombres, p.apellidos,
                  p.tipo_documento, p.numero_documento
           FROM afiliados a JOIN personas p ON p.id = a.persona_id
           WHERE a.estado = 'habilitado' AND a.fecha_afiliacion <= %s
           ORDER BY p.apellidos, p.nombres""",
        (reunion["fecha"],),
    )


@app.route("/reuniones/<int:reunion_id>/asistencia", methods=["GET", "POST"])
@puede_editar
def reunion_asistencia(reunion_id):
    reunion = db.query_one("SELECT * FROM reuniones WHERE id = %s", (reunion_id,))
    if not reunion:
        abort(404)
    maximo = config.INASISTENCIAS_MAX

    if reunion["asistencia_registrada"]:
        registro = db.query_all(
            """SELECT s.asistio, p.id AS persona_id, p.nombres, p.apellidos, p.tipo_documento,
                      p.numero_documento
               FROM asistencias s JOIN afiliados a ON a.id = s.afiliado_id
               JOIN personas p ON p.id = a.persona_id
               WHERE s.reunion_id = %s ORDER BY p.apellidos, p.nombres""",
            (reunion_id,),
        )
        return render_template("asistencia.html", reunion=reunion, registro=registro, maximo=maximo)

    if reunion["fecha"] > date.today():
        flash("La asistencia se toma el día de la reunión o después.", "error")
        return redirect(url_for("reuniones"))
    # Las faltas se cuentan en orden: no se puede registrar una reunión anterior
    # a otra que ya tiene la asistencia tomada.
    posterior = db.query_one(
        """SELECT fecha FROM reuniones WHERE asistencia_registrada = 1
           AND (fecha > %s OR (fecha = %s AND hora > %s)) LIMIT 1""",
        (reunion["fecha"], reunion["fecha"], reunion["hora"]),
    )
    if posterior:
        flash("Ya se registró la asistencia de una reunión posterior; para no alterar el conteo "
              "de faltas seguidas, esta reunión ya no admite registro.", "error")
        return redirect(url_for("reuniones"))

    convocados = afiliados_convocados(reunion)

    if request.method == "POST":
        presentes = set(request.form.getlist("asistio"))
        deshabilitados, n_presentes = [], 0
        try:
            with db.transaccion() as cur:
                # Bloquea la reunión para que no se registre dos veces al mismo tiempo
                cur.execute("SELECT asistencia_registrada FROM reuniones WHERE id = %s FOR UPDATE",
                            (reunion_id,))
                if cur.fetchone()["asistencia_registrada"]:
                    raise ErrorValidacion("La asistencia de esta reunión ya fue registrada.")
                for a in convocados:
                    asistio = str(a["id"]) in presentes
                    n_presentes += asistio
                    cur.execute("INSERT INTO asistencias (reunion_id, afiliado_id, asistio) "
                                "VALUES (%s, %s, %s)", (reunion_id, a["id"], asistio))
                    if asistio:
                        cur.execute("UPDATE afiliados SET faltas_consecutivas = 0 WHERE id = %s",
                                    (a["id"],))
                    elif a["faltas_consecutivas"] + 1 >= maximo:
                        cur.execute(
                            """UPDATE afiliados SET faltas_consecutivas = faltas_consecutivas + 1,
                                      estado = 'deshabilitado', motivo_estado = %s WHERE id = %s""",
                            (f"{maximo} inasistencias seguidas (última: reunión del "
                             f"{reunion['fecha']:%d/%m/%Y})", a["id"]),
                        )
                        deshabilitados.append(f"{a['nombres']} {a['apellidos']}")
                    else:
                        cur.execute("UPDATE afiliados SET faltas_consecutivas = faltas_consecutivas + 1 "
                                    "WHERE id = %s", (a["id"],))
                cur.execute("UPDATE reuniones SET asistencia_registrada = 1 WHERE id = %s",
                            (reunion_id,))
        except ErrorValidacion as e:
            flash(str(e), "error")
            return redirect(url_for("reunion_asistencia", reunion_id=reunion_id))

        flash(f"Asistencia registrada: {n_presentes} de {len(convocados)} afiliados asistieron.", "ok")
        if deshabilitados:
            flash(f"Deshabilitados por {maximo} inasistencias seguidas: {', '.join(deshabilitados)}.",
                  "error")
        return redirect(url_for("reunion_asistencia", reunion_id=reunion_id))

    return render_template("asistencia.html", reunion=reunion, convocados=convocados, maximo=maximo)


# ---------- HU-09: gestión de usuarios del sistema ----------
# Solo el administrador crea, desactiva y reactiva usuarios. No puede
# desactivarse a sí mismo, para que el sistema nunca quede sin administrador.
ROLES = ["administrador", "secretario", "consulta"]
PASSWORD_MIN = 8
solo_admin = roles_required("administrador")


def validar_usuario(d):
    errores = []
    if not d["nombre"] or len(d["nombre"]) > 100:
        errores.append("El nombre es obligatorio (máximo 100 caracteres).")
    if not CORREO_RE.match(d["correo"]) or len(d["correo"]) > 120:
        errores.append("Escribe un correo válido.")
    elif db.query_one("SELECT id FROM usuarios WHERE correo = %s", (d["correo"],)):
        errores.append("Ya existe un usuario con ese correo.")
    if d["rol"] not in ROLES:
        errores.append("Rol no válido.")
    if len(d["password"]) < PASSWORD_MIN:
        errores.append(f"La contraseña debe tener al menos {PASSWORD_MIN} caracteres.")
    elif d["password"] != d["password2"]:
        errores.append("Las contraseñas no coinciden.")
    return errores


@app.route("/usuarios", methods=["GET", "POST"])
@solo_admin
def usuarios():
    datos = {"nombre": "", "correo": "", "rol": "secretario"}
    if request.method == "POST":
        datos = {
            "nombre": request.form.get("nombre", "").strip(),
            "correo": request.form.get("correo", "").strip().lower(),
            "rol": request.form.get("rol", ""),
            "password": request.form.get("password", ""),
            "password2": request.form.get("password2", ""),
        }
        errores = validar_usuario(datos)
        if not errores:
            try:
                db.execute(
                    "INSERT INTO usuarios (nombre, correo, password_hash, rol) VALUES (%s, %s, %s, %s)",
                    (datos["nombre"], datos["correo"], generate_password_hash(datos["password"]),
                     datos["rol"]),
                )
            except pymysql.err.IntegrityError:
                errores.append("Ya existe un usuario con ese correo.")
            else:
                flash(f"Usuario {datos['correo']} creado con rol {datos['rol']}.", "ok")
                return redirect(url_for("usuarios"))
        for e in errores:
            flash(e, "error")
        datos.pop("password", None)
        datos.pop("password2", None)

    lista = db.query_all("SELECT id, nombre, correo, rol, activo, creado_en FROM usuarios "
                         "ORDER BY activo DESC, nombre")
    return render_template("usuarios.html", usuarios=lista, datos=datos, roles=ROLES)


@app.route("/usuarios/<int:usuario_id>/estado", methods=["POST"])
@solo_admin
def usuario_estado(usuario_id):
    usuario = db.query_one("SELECT id, correo, activo FROM usuarios WHERE id = %s", (usuario_id,))
    if not usuario:
        abort(404)
    if usuario_id == session["usuario_id"]:
        flash("No puedes desactivar tu propio usuario.", "error")
        return redirect(url_for("usuarios"))
    nuevo = 0 if usuario["activo"] else 1
    db.execute("UPDATE usuarios SET activo = %s WHERE id = %s", (nuevo, usuario_id))
    flash(f"Usuario {usuario['correo']} {'reactivado' if nuevo else 'desactivado'}.", "ok")
    return redirect(url_for("usuarios"))


@app.errorhandler(404)
def no_encontrado(_):
    return render_template("404.html"), 404


@app.errorhandler(500)
def error_interno(_):
    return render_template("500.html"), 500


if __name__ == "__main__":
    app.run(debug=config.DEBUG)
