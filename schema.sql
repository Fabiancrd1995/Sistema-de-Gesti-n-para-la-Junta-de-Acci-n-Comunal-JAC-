-- Sistema de Gestión JAC - esquema inicial (MySQL 8)
CREATE DATABASE IF NOT EXISTS jac_db CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE jac_db;

-- HU-01: usuarios del sistema con roles
CREATE TABLE IF NOT EXISTS usuarios (
    id INT AUTO_INCREMENT PRIMARY KEY,
    nombre VARCHAR(100) NOT NULL,
    correo VARCHAR(120) NOT NULL UNIQUE,
    password_hash VARCHAR(255) NOT NULL,
    rol ENUM('administrador','secretario','consulta') NOT NULL DEFAULT 'consulta',
    activo TINYINT(1) NOT NULL DEFAULT 1,
    creado_en TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- HU-02: personas inscritas (datos comunes a los dos libros)
CREATE TABLE IF NOT EXISTS personas (
    id INT AUTO_INCREMENT PRIMARY KEY,
    tipo_documento ENUM('CC','CE','TI','PPT') NOT NULL DEFAULT 'CC',
    numero_documento VARCHAR(20) NOT NULL UNIQUE,   -- documento único: sin duplicados
    nombres VARCHAR(100) NOT NULL,
    apellidos VARCHAR(100) NOT NULL,
    fecha_nacimiento DATE NOT NULL,                 -- la edad se calcula con este dato
    telefono VARCHAR(20),
    correo VARCHAR(120),
    ocupacion VARCHAR(100),
    observaciones TEXT,                             -- observaciones / novedades
    -- HU-11: autorización de tratamiento de datos (Ley 1581 de 2012)
    autoriza_datos TINYINT(1) NOT NULL DEFAULT 0,
    fecha_autorizacion DATETIME NULL,
    autorizacion_registrada_por INT NULL,
    creado_en TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_nombre (apellidos, nombres),
    CONSTRAINT fk_personas_autorizacion FOREIGN KEY (autorizacion_registrada_por) REFERENCES usuarios(id)
);

-- HU-02: libro de afiliados (solo residentes del barrio, mayores de 14 años)
CREATE TABLE IF NOT EXISTS afiliados (
    id INT AUTO_INCREMENT PRIMARY KEY,
    persona_id INT NOT NULL UNIQUE,
    fecha_afiliacion DATE NOT NULL,
    direccion_residencia VARCHAR(150) NOT NULL,
    tipo_residente ENUM('propietario','arrendatario') NOT NULL,
    comision VARCHAR(40),                           -- comisión de trabajo
    estado ENUM('habilitado','deshabilitado') NOT NULL DEFAULT 'habilitado',
    motivo_estado VARCHAR(255),
    faltas_consecutivas INT NOT NULL DEFAULT 0,
    FOREIGN KEY (persona_id) REFERENCES personas(id)
);

-- HU-02: predios del barrio (un predio puede tener varios propietarios)
CREATE TABLE IF NOT EXISTS predios (
    id INT AUTO_INCREMENT PRIMARY KEY,
    manzana VARCHAR(10) NOT NULL,
    lote VARCHAR(10) NOT NULL,
    matricula_inmobiliaria VARCHAR(30) NOT NULL UNIQUE,
    UNIQUE KEY uk_manzana_lote (manzana, lote)
);

-- HU-02: libro de propietarios (pueden vivir o no en el barrio)
CREATE TABLE IF NOT EXISTS propietarios (
    id INT AUTO_INCREMENT PRIMARY KEY,
    persona_id INT NOT NULL,
    predio_id INT NOT NULL,
    fecha_registro DATE NOT NULL,
    estado ENUM('habilitado','deshabilitado') NOT NULL DEFAULT 'habilitado',
    motivo_estado VARCHAR(255),
    UNIQUE KEY uk_persona_predio (persona_id, predio_id),
    FOREIGN KEY (persona_id) REFERENCES personas(id),
    FOREIGN KEY (predio_id) REFERENCES predios(id)
);

-- HU-07: reuniones que se publican en la página principal
CREATE TABLE IF NOT EXISTS reuniones (
    id INT AUTO_INCREMENT PRIMARY KEY,
    fecha DATE NOT NULL,
    hora TIME NOT NULL,
    lugar VARCHAR(150) NOT NULL,
    tema VARCHAR(150) NOT NULL,
    tipo ENUM('ordinaria','extraordinaria') NOT NULL DEFAULT 'ordinaria',
    descripcion TEXT,
    asistencia_registrada TINYINT(1) NOT NULL DEFAULT 0,
    creado_por INT NULL,
    creado_en TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_fecha (fecha),
    FOREIGN KEY (creado_por) REFERENCES usuarios(id)
);

-- Asistencia a reuniones: 10 faltas seguidas deshabilitan al afiliado
CREATE TABLE IF NOT EXISTS asistencias (
    reunion_id INT NOT NULL,
    afiliado_id INT NOT NULL,
    asistio TINYINT(1) NOT NULL,
    PRIMARY KEY (reunion_id, afiliado_id),
    FOREIGN KEY (reunion_id) REFERENCES reuniones(id),
    FOREIGN KEY (afiliado_id) REFERENCES afiliados(id)
);
