# Despliegue en Google Cloud (e2-micro, nivel gratuito)

Guía para publicar el sistema de la JAC en una máquina virtual de Google Cloud con
Ubuntu 24.04. La app queda así:

```
Visitante ──HTTPS──> Nginx (puerto 443) ──> gunicorn + Flask (127.0.0.1:8000) ──> MySQL (local)
```

Los archivos de configuración están en la carpeta `deploy/`.

## 0. Requisitos de la máquina (nivel gratuito)

- Tipo **e2-micro**, región **us-east1**, us-central1 o us-west1.
- Disco de arranque **persistente estándar** de 30 GB como máximo, Ubuntu 24.04 LTS.
- Sin copias de seguridad / instantáneas ni Agente de operaciones.
- Firewall: HTTP y HTTPS permitidos. IP externa **efímera**.
- Alerta de presupuesto creada en *Facturación → Presupuestos y alertas* para todos los proyectos.

> La IP efímera se conserva al **reiniciar**, pero cambia si **detienes** la máquina y la vuelves
> a iniciar. Si cambia, repite los pasos 7 y 8 con la IP nueva.

## 1. Entrar al servidor

En *Compute Engine → Instancias de VM*, pulsa **SSH** en la fila de la máquina. Se abre una
terminal en el navegador. Copia y pega los comandos de esta guía uno por uno (bloque por bloque).

## 2. Preparar el sistema

```bash
# Hora de Colombia: las reuniones "próximas" dependen de la fecha del servidor
sudo timedatectl set-timezone America/Bogota

sudo apt update && sudo apt -y upgrade
sudo apt -y install python3-venv mysql-server nginx git certbot python3-certbot-nginx
```

Memoria swap de 1 GB (la máquina solo tiene 1 GB de RAM):

```bash
sudo fallocate -l 1G /swapfile && sudo chmod 600 /swapfile
sudo mkswap /swapfile && sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
```

## 3. Bajar el código

Se crea un usuario `jac` sin privilegios que es dueño de la app.

```bash
sudo useradd --system --create-home --home-dir /home/jac --shell /bin/bash jac
sudo mkdir -p /srv/jac && sudo chown jac:www-data /srv/jac
sudo -u jac git config --global credential.helper store
sudo -u jac git -C /srv/jac clone https://github.com/Fabiancrd1995/Sistema-de-Gesti-n-para-la-Junta-de-Acci-n-Comunal-JAC-.git .
```

Cuando pida *Username* escribe tu usuario de GitHub, y en *Password* pega el **token de solo
lectura** (no se ve mientras lo pegas). Queda guardado para los siguientes `git pull`.
Si el token vence (90 días), crea otro en GitHub y ejecuta
`sudo -u jac rm /home/jac/.git-credentials`; el próximo `git pull` lo pedirá de nuevo.

Entorno virtual de Python e instalación de dependencias:

```bash
sudo -u jac python3 -m venv /srv/jac/venv
sudo -u jac /srv/jac/venv/bin/pip install -r /srv/jac/requirements.txt
```

## 4. Base de datos MySQL

```bash
sudo cp /srv/jac/deploy/mysql-bajo-consumo.cnf /etc/mysql/mysql.conf.d/zz-jac-bajo-consumo.cnf
sudo systemctl restart mysql
sudo mysql < /srv/jac/schema.sql
sudo mysql
```

Dentro de MySQL (cambia la clave por una larga, solo para la base de datos):

```sql
CREATE USER 'jac'@'localhost' IDENTIFIED BY 'escribe-aqui-una-clave-larga';
GRANT ALL PRIVILEGES ON jac_db.* TO 'jac'@'localhost';
EXIT;
```

## 5. Archivo .env del servidor

```bash
python3 -c "import secrets; print(secrets.token_hex(32))"   # copia el resultado
sudo -u jac cp /srv/jac/.env.example /srv/jac/.env
sudo -u jac nano /srv/jac/.env
```

Deja el archivo así (Ctrl+O y Enter para guardar, Ctrl+X para salir):

```
JAC_DB_HOST=localhost
JAC_DB_USER=jac
JAC_DB_PASSWORD=la clave del paso 4
JAC_DB_NAME=jac_db
JAC_SECRET_KEY=el valor que generaste
JAC_DEBUG=0
JAC_NOMBRE_BARRIO=El Brillante
JAC_INASISTENCIAS_MAX=10
```

**JAC_DEBUG debe ser 0 en el servidor.** Luego protege el archivo:

```bash
sudo chmod 600 /srv/jac/.env
```

Crear el administrador (usa una contraseña nueva, distinta a la de tu computadora):

```bash
cd /srv/jac && sudo -u jac venv/bin/python crear_admin.py
```

## 6. Servicio de la app (gunicorn)

```bash
sudo cp /srv/jac/deploy/jac.service /etc/systemd/system/jac.service
sudo systemctl daemon-reload
sudo systemctl enable --now jac
sudo systemctl status jac --no-pager
```

Debe decir **active (running)**. La app arranca sola cada vez que se enciende la máquina.

## 7. Nginx

Mientras no haya dominio propio se usa **sslip.io**, que convierte la IP en un nombre:
la IP `35.211.189.163` queda como `35-211-189-163.sslip.io` (puntos por guiones).

```bash
DOMINIO=35-211-189-163.sslip.io
sudo sed "s/DOMINIO/$DOMINIO/" /srv/jac/deploy/nginx-jac.conf | sudo tee /etc/nginx/sites-available/jac > /dev/null
sudo ln -sf /etc/nginx/sites-available/jac /etc/nginx/sites-enabled/jac
sudo rm -f /etc/nginx/sites-enabled/default
sudo nginx -t && sudo systemctl reload nginx
```

## 8. HTTPS gratis (Let's Encrypt)

```bash
sudo certbot --nginx -d $DOMINIO --redirect
```

Pide un correo (para avisos de vencimiento) y aceptar los términos. El certificado se renueva solo.
Abre `https://35-211-189-163.sslip.io` en el navegador.

> El inicio de sesión **solo funciona por HTTPS** (las cookies de sesión son seguras cuando
> `JAC_DEBUG=0`).

## 9. Respaldo diario de la base de datos

Copia diaria a las 3:00 a. m.; se guardan los últimos 14 días en `/var/backups/jac`.

```bash
sudo mkdir -p /var/backups/jac
echo '0 3 * * * root mysqldump --single-transaction jac_db | gzip > /var/backups/jac/jac_$(date +\%F).sql.gz && find /var/backups/jac -name "*.sql.gz" -mtime +14 -delete' | sudo tee /etc/cron.d/jac-respaldo
```

Los respaldos quedan en el mismo disco: de vez en cuando descarga uno a tu computadora
(en la ventana SSH: engranaje ⚙ → *Descargar archivo*).

## Actualizar después de un cambio

En tu computadora haz `git push`. Luego, por SSH:

```bash
cd /srv/jac
sudo -u jac git pull
sudo -u jac venv/bin/pip install -r requirements.txt
sudo systemctl restart jac
```

Si el cambio toca `schema.sql`, aplica también el cambio en la base (`sudo mysql jac_db`).

## Cambiar a un dominio propio

1. En Cloudflare crea un registro **A** `jac` → IP del servidor (nube gris, "Solo DNS").
2. Repite los pasos 7 y 8 con `DOMINIO=jac.fabianrodriguezd.dev`.

## Si algo falla

| Revisar | Comando |
|---|---|
| Errores de la app | `sudo journalctl -u jac -n 50 --no-pager` |
| Errores de Nginx | `sudo tail -n 50 /var/log/nginx/error.log` |
| Estado de los servicios | `sudo systemctl status jac nginx mysql --no-pager` |
| Memoria libre | `free -h` |

Revisa también *Facturación → Informes* en Google Cloud cada mes: el costo neto debe ser 0.
