# La app del celular (Android)

> **Estado: primera versión construida (2026-10-15).** Es el mismo panel web empaquetado como app
> Android, más lo que solo un celular puede dar: **tu ubicación en segundo plano**. El servidor sigue
> siendo el PC de casa; la app llega a él por Tailscale. Qué necesita el PC para seguir siendo el
> servidor: `docs/runbooks/pc-servidor.md`.

## Qué es (y qué no)

- **Es el panel completo.** La app abre el dashboard de React (`frontend/`) dentro de un WebView
  nativo con [Capacitor](https://capacitorjs.com). Lo que se agregue al panel aparece en la app en el
  siguiente build, sin escribir nada dos veces. La decisión viene del pedido del dueño: «la idea es que
  eventualmente esté todo lo que hay en la web».
- **Más la ubicación.** Un plugin nativo (`@capacitor-community/background-geolocation`) entrega cada
  movimiento aunque la app esté atrás o la pantalla apagada; la app registra con una **cadencia que
  depende del desplazamiento** (quieto: cada 10 min; moviéndote: cada 20 s si avanzaste 30 m) y lo
  manda a `POST /gateway/location/pings`, el contrato que el servidor tenía listo desde hace meses
  (ver `docs/subsistema-geo.md`). Con eso el daemon de transporte y el catálogo de lugares pasan a
  tener la **posición real** en vez de solo lo que dice el calendario.
- **No es** una app con pantallas propias (todavía): las vistas son las del panel, que ya se adapta
  al ancho del celular (menú en ☰). Tampoco manda notificaciones push: los avisos siguen llegando por
  Telegram y se ven en `/notificaciones`.

## Cómo se conecta al PC

En el navegador el panel pega a `/api` del mismo origen y nginx lo lleva a la API. En el celular no
hay «mismo origen» (la app corre en `https://localhost`), así que la primera pantalla —**Celular**,
`/celular`— pide la **dirección del servidor**: la misma URL del panel, p. ej. la que da Tailscale
(`https://<pc>.<tu-red>.ts.net`). Queda guardada solo en el dispositivo (`lib/server.ts`); nunca en
el código ni en el repo. Si el servidor exige login (`MEMEX_AUTH_ENFORCED=true`), ahí mismo va el
token de la API.

`fetch` sale por **HTTP nativo** (`CapacitorHttp`, en `capacitor.config.ts`): Android no lo frena en
segundo plano y no hay CORS, así que el servidor no cambió nada para la app.

### Tailscale

Es la recomendación para llegar al PC desde la calle: una red privada entre tus dispositivos, sin
abrir puertos en el router ni comprar dominio; todo el tráfico va cifrado por el túnel. Con
Tailscale conectado en el PC y en el celular, la dirección del servidor es directamente

```
http://<pc>.<tu-red>.ts.net:5173
```

(el nombre lo da `tailscale status`; el firewall de Windows ya deja entrar lo que llega por
Tailscale, regla «Tailscale-In»). Por eso la app acepta HTTP (`usesCleartextTraffic`): el túnel ya
cifra, y exigir HTTPS obligaría a configurar más antes de poder usarla.

Opcional, para tener HTTPS y una URL sin puerto: publicar el panel con `tailscale serve --bg
--https=443 http://localhost:5173` (la primera vez pide habilitar **Serve** y los **certificados
HTTPS** en la consola de Tailscale; el comando imprime el enlace) y usar
`https://<pc>.<tu-red>.ts.net`.

En el celular: instalar la app de Tailscale, iniciar sesión con la misma cuenta y dejarla conectada
(en Ajustes → Batería, «sin restricciones», igual que memex).

## La ubicación, en detalle

### Cadencia: depende de si te movés

Pedido del dueño: que el reporte dependa del desplazamiento. Hay dos ritmos, y la persona los
ajusta en la pantalla «Celular» (quedan guardados en el dispositivo):

| Situación | Qué pasa | Default |
|---|---|---|
| **Quieto** | Se registra la misma posición cada tanto, como un «sigo acá», y se manda de inmediato. | cada **10 min** |
| **Moviéndote** | Se registra un punto como mucho cada tantos segundos, y solo si avanzaste la distancia configurada; los puntos viajan al servidor en lotes (cada ~20 s). | cada **20 s**, si avanzaste **30 m** |

Cómo funciona por dentro: el plugin entrega **una lectura del GPS por segundo** (sin filtro de
distancia) y la cadencia, en JavaScript, decide cuál se registra. Es a propósito que no haya
temporizadores: con la app atrás Android congela los timers del WebView (medido en el emulador: el
primer tick salió y después silencio), pero las lecturas que empuja el código nativo sí llegan, así
que la lectura es el único «reloj» —también para reintentar envíos pendientes—.

Reglas que lo hacen honesto:

- Siempre se compara contra el **último punto registrado**, no contra la última lectura: caminar
  3 × 10 m en 15 s no suma; 60 m en 25 s sí.
- La **imprecisión del GPS no cuenta como viaje**: un salto de 55 m con ±80 m de error se trata como
  «quieto» (no se inventan desplazamientos adentro de un edificio).
- Cada ping lleva `metadata.motion` = `inicio` · `movimiento` · `quieto`, así el servidor y el
  mapa saben por qué existe ese punto.
- Batería: el plugin pide ubicación de alta precisión cada segundo mientras está prendido (es
  cosa del plugin, con o sin filtro de distancia). Quieto, lo que ahorra la cadencia es **no mandar**
  (radio) y no acumular puntos; el costo del GPS en sí no cambia.
- Sin señal de GPS (un sótano) no hay lecturas y por lo tanto tampoco «sigo acá»: la pantalla
  muestra la hora de la última lectura para que se note.

### Piezas

| Pieza | Qué hace |
|---|---|
| `frontend/src/mobile/pings.ts` | Lógica pura: lectura del GPS → ping del contrato de la API (`captured_at` tz-aware, lat/lng, precisión, altitud, rumbo, velocidad, `source="device"`, `metadata.app="android"`, `simulated` si la generó software); la **cadencia** (`decideAccept`, configuración acotada a rangos sensatos); la **cola persistida** (sin señal, los puntos esperan; tope 2000) y la regla de cuándo enviar (cada 20 s si hay algo; de inmediato con 100 juntos). |
| `frontend/src/mobile/tracking.ts` | El adaptador al plugin: prender/apagar el vigía (notificación fija «memex · Registrando tu ubicación»), permisos (ubicación «todo el tiempo» + notificaciones en Android 13+), cada lectura pasa por la cadencia, envío en lotes, reintento, y **retomar solo** al abrir la app si quedó prendido. Sin temporizadores (ver arriba). Estado observable con `useTracking()`. |
| `frontend/src/pages/celular.tsx` | La pantalla: servidor (guardar y probar contra `/version`) y ubicación (interruptor, último registro y por qué, última lectura del GPS, último envío, pendientes, errores, cadencia, «Enviar ahora», ajustes de la app). |

Reglas de Android que hay que saber:

- **Permiso «todo el tiempo»**: Android lo pide en dos pasos (primero «mientras uso la app»; el
  segundo lleva a ajustes). Sin él, los puntos llegan solo con la app abierta.
- **Si la cerrás del todo** (deslizándola en recientes) el servicio se detiene; al reabrirla se
  retoma solo. Dejar memex «sin restricciones» en Batería evita que el sistema la mate por su cuenta.
- Lo que manda es **solo posición e instante**: nada de contactos, fotos ni otros datos del celular.

## Construir e instalar

Requisitos en el PC (ya estaban): Android Studio (su JDK) y el SDK en `%LOCALAPPDATA%\Android\Sdk`.

```powershell
.\scripts\build_android.ps1                  # APK de release firmado
.\scripts\build_android.ps1 -Debug -Install  # variante de depuración, instalada en el emulador/celular conectado
```

El script hace `npm run build` → `npx cap sync android` → Gradle, y versiona el APK con el **sello
git** (`versionName` = el mismo `MEMEX_CODE_VERSION` del servidor, `versionCode` = cantidad de
commits), así cada build se instala encima del anterior.

- **Firma de release**: `frontend/android/keystore.properties` apunta al `.jks` en `secrets/android/`.
  Ambos están fuera de git. **Respaldar esa carpeta**: si se pierde la llave, el celular no acepta
  actualizar la app (hay que desinstalar y volver a instalar).
- La app habla HTTP o HTTPS (ver «Tailscale» arriba). Desde el emulador el PC es
  `http://10.0.2.2:5173`.
- Instalar en el celular: pasarle el `app-release.apk` (p. ej. descargándolo desde el panel por
  Tailscale o por cable con `adb install -r`) y permitir «instalar apps de esta fuente». Como no está en
  Play Store, Play Protect puede preguntar; es la misma app firmada con tu llave.

### Probar en el emulador

```powershell
emulator -avd <nombre>                       # Android Studio → Device Manager tiene la lista
.\scripts\build_android.ps1 -Debug -Install
adb emu geo fix -74.07 4.64                  # simula una posición (lng lat)
curl http://localhost:8787/gateway/location/latest
```

En la app: servidor `http://10.0.2.2:5173` (el `localhost` del PC visto desde el emulador), prender
«Mandar mi ubicación», aceptar permisos, y el punto simulado aparece en `/gateway/location/latest`
con `metadata.simulated = true`.

## Dónde vive cada cosa

| Ruta | Qué es |
|---|---|
| `frontend/capacitor.config.ts` | Configuración de la app: id `com.memex.movil`, `webDir=dist`, HTTP nativo, bridge legado (lo exige el plugin de ubicación). |
| `frontend/android/` | Proyecto Android generado por Capacitor y versionado (manifiesto, Gradle, íconos). Se edita a mano solo lo nuestro: `usesCleartextTraffic` en el manifiesto, canal de la notificación, fondo oscuro detrás del WebView (`MainActivity`), firma y versión en `app/build.gradle`. |
| `frontend/src/lib/native.ts` · `lib/server.ts` | ¿Corre en la app? · servidor guardado en el dispositivo. |
| `frontend/src/mobile/` | Ubicación en segundo plano (ver arriba). |
| `frontend/src/pages/celular.tsx` | La pantalla «Celular» (solo aparece en el menú dentro de la app). |
| `scripts/build_android.ps1` | Build + sync + Gradle + versión + instalación. |

## Pendiente

- **Ícono propio** (hoy el de Capacitor) y pantalla de arranque.
- **Notificaciones push** (FCM) para los avisos; hoy siguen por Telegram.
- ~~Pantalla «Hoy»~~ HECHO 2026-10-19: la app abre en el cliente de uso diario (`/app`, ver
  `docs/app-uso-diario.md`); la consola queda a un toque.
- **Retomar tras reinicio del celular** (hoy hay que abrir la app una vez).
- **Captura rápida** (voz, foto de un recibo) hacia el asistente, lo que terminará de reemplazar el
  canal de Telegram como entrada ([[ingestion-access-architecture]]).
- **iOS**: Capacitor lo soporta (`npx cap add ios`), pero exige Mac o build en la nube y cuenta de
  Apple Developer.
