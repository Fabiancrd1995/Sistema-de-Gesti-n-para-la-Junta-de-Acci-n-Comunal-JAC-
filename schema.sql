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
