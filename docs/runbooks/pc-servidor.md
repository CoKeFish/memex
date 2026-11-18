# Runbook: el PC como servidor de memex

Objetivo: que este PC siga siendo **el** servidor —el único lugar donde viven los datos— y que la
app del celular y el panel lleguen a él desde cualquier parte, sin pasar nada a un VPS. Complementa
`arranque-memex.md` (qué arranca solo tras un reinicio).

Revisado el 2026-10-15 sobre el PC real. ✅ = ya cumple · ⚠️ = decisión o acción pendiente.

## 1. Que esté encendido

| Requisito | Estado | Detalle |
|---|---|---|
| Equipo de escritorio, sin batería | ✅ | No hay «tapa cerrada» ni modo batería que lo duerma. |
| No se suspende enchufado | ✅ | Plan de energía: suspender = nunca, hibernar = nunca con corriente. memex no corre con el PC dormido. |
| Inicio rápido de Windows apagado | ✅ | Con *Fast Startup* la VM de Docker (WSL) queda en un estado raro tras «apagar»; está deshabilitado. |
| Vuelve solo tras un reinicio | ⚠️ | Docker Desktop arranca **al iniciar sesión**, no al prender el PC. Hoy la cuenta de Windows **no entra sola** (`AutoAdminLogon=0`): tras un reinicio por actualización, memex queda caído hasta que alguien escribe la contraseña. Opciones: (a) inicio de sesión automático (`netplwiz` o Sysinternals Autologon; cualquiera con acceso físico entra), (b) aceptar que un reinicio espera a la persona. **Recomendado (a)** si el PC está en casa bajo llave. |
| Reinicios de Windows Update | ⚠️ | Horas activas = 10:00 a 04:00 → Windows puede reiniciar entre las 04:00 y las 10:00. Con (a) el servicio vuelve solo en ~2 min; sin (a), se queda en la pantalla de inicio. |
| Energía eléctrica | ⚠️ | Un corte apaga todo; al volver, el PC debe encender solo (BIOS: *Restore on AC power loss = On*) y entra la fila de arriba. Una UPS pequeña es opcional. |

## 2. Que los servicios vuelvan solos

| Requisito | Estado | Detalle |
|---|---|---|
| Contenedores con `restart: unless-stopped` | ✅ | Postgres, MinIO, API, dashboard y los 4 daemons (ver `arranque-memex.md`). |
| Secretos sobreviven al reinicio | ✅ | Doppler los graba en la definición del contenedor; recrear siempre con `scripts/memex_up.ps1`. |
| Cliente local (Outlook) | ✅ | Carpeta de Inicio. Sigue dependiendo del inicio de sesión. |

## 3. Que el celular llegue al PC (desde la calle)

| Requisito | Estado | Detalle |
|---|---|---|
| Red privada entre dispositivos | ✅ | **Tailscale** instalado y conectado en el PC (`tailscale status`). El panel ya responde en la dirección de Tailscale del PC: `http://<pc>.<tu-red>.ts.net:5173` es lo que va en la app. |
| Celular en la misma red privada | ⚠️ | App de Tailscale en el celular, misma cuenta, conectada siempre (Batería → sin restricciones). |
| Sin puertos abiertos al internet | ✅ | Tailscale no necesita *port forwarding*. El router da IP pública real (no CGNAT) y dinámica; no importa con Tailscale. |
| Firewall de Windows | ✅ | Ethernet en perfil «Pública» (bloquea entradas de la red local, correcto). La interfaz de Tailscale es «Privada» y su regla «Tailscale-In» deja entrar todo lo que llega por el túnel a la IP del PC → el celular alcanza :5173 sin tocar el firewall. |
| HTTPS | opcional | El túnel ya cifra. Para una URL sin puerto y con certificado: `tailscale serve --bg --https=443 http://localhost:5173` tras habilitar **Serve** y **certificados HTTPS** en la consola de Tailscale (el comando imprime el enlace); la app usaría entonces `https://<pc>.<tu-red>.ts.net`. |

> **Por qué no un túnel público (Cloudflare) ni abrir el puerto**: hoy la API corre con
> `MEMEX_AUTH_ENFORCED=false` —quien llega al puerto entra—. Dentro de la red de Tailscale solo
> llegan tus dispositivos, así que es seguro tal como está. Si algún día se expone a internet, antes:
> `MEMEX_AUTH_ENFORCED=true`, `MEMEX_API_TOKEN` en Doppler, `MEMEX_COOKIE_SECURE=true` (ver
> `DEPLOY.md`) y el token en la pantalla «Celular» de la app.

## 4. Que los datos no se pierdan

| Requisito | Estado | Detalle |
|---|---|---|
| Respaldo de la base | ⚠️ | Todo vive en el volumen `memex_pgdata` de este disco. No hay copia programada. Mínimo: `docker exec memex-postgres pg_dump -U memex memex | gzip > …` a otro disco/nube con frecuencia; idealmente una tarea programada. |
| Llave de firma de la app | ⚠️ | `secrets/android/` (fuera de git). Sin ella no se puede actualizar la app instalada. Respaldar junto con `secrets/`. |

## Verificar

```powershell
tailscale status                                     # el PC y el celular aparecen conectados
curl http://<pc>.<tu-red>.ts.net:5173/api/version    # el PC responde por la red privada
# desde el celular: abrir la misma URL en el navegador, luego ponerla en la app (pantalla «Celular»)
curl http://localhost:8787/gateway/location/latest   # el último punto que mandó el celular
powercfg /query SCHEME_CURRENT SUB_SLEEP STANDBYIDLE  # «Current AC Power Setting Index: 0x00000000»
```

## Decisiones que quedan en manos del dueño

1. Instalar **Tailscale en el celular** con la misma cuenta (sin esto la app solo sirve en casa).
2. **Inicio de sesión automático** en Windows (recomendado) o aceptar reinicios atendidos.
3. Programar el **respaldo** de la base.
4. Opcional: habilitar **Serve + HTTPS** en la consola de Tailscale para una URL sin puerto.
