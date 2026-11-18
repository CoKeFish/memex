// La app Android de memex es el MISMO dashboard (build de producción en `dist`) dentro de un
// WebView nativo (Capacitor), más la ubicación en segundo plano. Todo lo que entra al panel entra
// a la app sin trabajo extra; lo nativo vive en `src/mobile/`. Ver docs/movil.md.
import type { CapacitorConfig } from "@capacitor/cli"

const config: CapacitorConfig = {
  appId: "com.memex.movil",
  appName: "memex",
  webDir: "dist",
  // Fondo del WebView y de las barras del sistema = el fondo del tema oscuro del panel.
  backgroundColor: "#15161c",
  android: {
    // Exigido por el plugin de ubicación en segundo plano: con el bridge nuevo Android frena las
    // actualizaciones a los 5 minutos de mandar la app atrás.
    useLegacyBridge: true,
  },
  plugins: {
    // `fetch` sale por HTTP nativo en vez del WebView: no lo frena el sistema en segundo plano (los
    // pings de ubicación tienen que llegar aunque la pantalla esté apagada) y no hay CORS contra el
    // servidor, que es otro origen (la app corre en https://localhost).
    CapacitorHttp: { enabled: true },
    // Sin `viewport-fit=cover` Capacitor deja el WebView debajo de la barra de estado por su cuenta;
    // los íconos de la barra en claro, porque el fondo es oscuro.
    SystemBars: { style: "DARK" },
  },
}

export default config
