-- HU-11: autorización de tratamiento de datos personales (Ley 1581 de 2012)
-- Agrega las columnas a una base que ya existe, sin borrar datos.
-- Ejecutar una sola vez:  mysql -u root -p jac_db < migraciones/hu11.sql
ALTER TABLE personas
    ADD COLUMN autoriza_datos TINYINT(1) NOT NULL DEFAULT 0,
    ADD COLUMN fecha_autorizacion DATETIME NULL,
    ADD COLUMN autorizacion_registrada_por INT NULL,
    ADD CONSTRAINT fk_personas_autorizacion FOREIGN KEY (autorizacion_registrada_por) REFERENCES usuarios(id);
