"""Crea el primer usuario administrador. Ejecutar una sola vez:  python crear_admin.py"""
import getpass

from werkzeug.security import generate_password_hash

import db

nombre = input("Nombre: ").strip()
correo = input("Correo: ").strip().lower()
password = getpass.getpass("Contraseña: ")

db.execute(
    "INSERT INTO usuarios (nombre, correo, password_hash, rol) VALUES (%s, %s, %s, 'administrador')",
    (nombre, correo, generate_password_hash(password)),
)
print("Administrador creado.")
