import type { ReactNode } from "react"
import { Navigate, Route, Routes } from "react-router-dom"
import { AppShell } from "@/components/shell/app-shell"
import { LoginPage } from "@/pages/login"
import { SessionProvider, useSession } from "@/state/session"
import { OverviewPage } from "@/pages/overview"
import { PipelinePage } from "@/pages/pipeline"
import { ReviewPage } from "@/pages/review"
import { NotificationsPage } from "@/pages/notifications"
import { DataPage } from "@/pages/data"
import { MessageDetailPage } from "@/pages/message-detail"
import { MetricsPage } from "@/pages/metrics"
import { LogsPage } from "@/pages/logs"
import { AccountPage } from "@/pages/account"
import { FinancePage } from "@/pages/finance"
import { BienestarPage } from "@/pages/bienestar"
import { HackathonesPage } from "@/pages/hackathones"
import { CalendarPage } from "@/pages/calendar"
import { MapaPage } from "@/pages/mapa"
import { IdentidadesPage } from "@/pages/identidades"
import { JerarquiaPage } from "@/pages/jerarquia"
import { GraphPage } from "@/pages/graph"
import { ClusterStoryPage } from "@/pages/cluster-story"
import { AsuntosPage } from "@/pages/asuntos"
import { TareasPage } from "@/pages/tareas"
import { AsuntoStoryPage } from "@/pages/asunto-story"
import { IngestPage } from "@/pages/ingest"
import { ProcessingPage } from "@/pages/processing"
import { PromptsPage } from "@/pages/prompts"
import { RadarPage } from "@/pages/radar"
import { FiltersPage } from "@/pages/filters"
import { QualityPage } from "@/pages/quality"
import { SenderRelevancePage } from "@/pages/sender-relevance"
import { OcrMediaPage } from "@/pages/ocr-media"
import { CelularPage } from "@/pages/celular"
import { StubView } from "@/pages/stub"
import { ClienteShell } from "@/cliente/shell"
import { HoyPage } from "@/cliente/pages/hoy"
import { AgendaPage } from "@/cliente/pages/agenda"
import { PendientesPage } from "@/cliente/pages/pendientes"
import { AsuntoPage } from "@/cliente/pages/asunto"
import { PlataPage } from "@/cliente/pages/plata"
import { AvisosPage } from "@/cliente/pages/avisos"
import { PreparativosPage } from "@/cliente/pages/preparativos"
import { ChatPage } from "@/cliente/pages/chat"
import { MapaAppPage } from "@/cliente/pages/mapa"
import { GuardadosPage } from "@/cliente/pages/guardados"
import { InventarioPage } from "@/cliente/pages/inventario"
import { PreparativosConsolaPage } from "@/pages/preparativos"
import { isNative } from "@/lib/native"
import { currentServer } from "@/lib/server"

/** En la app del celular, sin servidor guardado no hay a quién pedirle nada: primero «Celular». */
function RequireServer({ children }: { children: ReactNode }) {
  if (isNative() && !currentServer().url) return <Navigate to="/celular" replace />
  return <>{children}</>
}

function RequireAuth({ children }: { children: ReactNode }) {
  const { user, loading } = useSession()
  if (loading) {
    return (
      <div className="flex min-h-screen items-center justify-center text-sm text-muted-foreground">
        Cargando…
      </div>
    )
  }
  if (!user) return <Navigate to="/login" replace />
  return <>{children}</>
}

/** La raíz: en la app del celular abre el cliente de uso diario (la consola técnica queda a un toque,
 * con el ícono de la llave); en el navegador sigue siendo el resumen de la consola. */
function InicioConsola() {
  let elegida: boolean
  try {
    elegida = sessionStorage.getItem("memex:consola") === "1"
  } catch {
    elegida = false
  }
  if (isNative() && !elegida) return <Navigate to="/app" replace />
  return <OverviewPage />
}

export default function App() {
  return (
    <SessionProvider>
      <Routes>
        <Route path="/celular" element={<CelularPage />} />
        <Route
          path="/login"
          element={
            <RequireServer>
              <LoginPage />
            </RequireServer>
          }
        />
        <Route
          path="/app"
          element={
            <RequireServer>
              <RequireAuth>
                <ClienteShell />
              </RequireAuth>
            </RequireServer>
          }
        >
          <Route index element={<HoyPage />} />
          <Route path="agenda" element={<AgendaPage />} />
          <Route path="pendientes" element={<PendientesPage />} />
          <Route path="asuntos/:id" element={<AsuntoPage />} />
          <Route path="mapa" element={<MapaAppPage />} />
          <Route path="guardados" element={<GuardadosPage />} />
          <Route path="inventario" element={<InventarioPage />} />
          <Route path="plata" element={<PlataPage />} />
          <Route path="avisos" element={<AvisosPage />} />
          <Route path="preparativos" element={<PreparativosPage />} />
          <Route path="chat" element={<ChatPage />} />
          <Route path="*" element={<Navigate to="/app" replace />} />
        </Route>
        <Route
          element={
            <RequireServer>
              <RequireAuth>
                <AppShell />
              </RequireAuth>
            </RequireServer>
          }
        >
        <Route index element={<InicioConsola />} />
        <Route path="pipeline" element={<PipelinePage />} />
        <Route path="revision" element={<ReviewPage />} />
        <Route path="notificaciones" element={<NotificationsPage />} />
        <Route path="datos" element={<DataPage />} />
        <Route path="datos/:id" element={<MessageDetailPage />} />
        <Route path="calendario" element={<CalendarPage />} />
        <Route path="mapa" element={<MapaPage />} />
        <Route path="directorio" element={<IdentidadesPage />} />
        <Route path="jerarquia" element={<JerarquiaPage />} />
        <Route path="grafo" element={<GraphPage />} />
        <Route path="grafo/cumulo/:id" element={<ClusterStoryPage />} />
        <Route path="asuntos" element={<AsuntosPage />} />
        <Route path="asuntos/:id" element={<AsuntoStoryPage />} />
        <Route path="tareas" element={<TareasPage />} />
        <Route path="preparativos" element={<PreparativosConsolaPage />} />
        <Route path="finanzas" element={<FinancePage />} />
        <Route path="bienestar" element={<BienestarPage />} />
        <Route path="hackathones" element={<HackathonesPage />} />
        <Route path="metricas" element={<MetricsPage />} />
        <Route path="logs" element={<LogsPage />} />
        <Route path="cuenta" element={<AccountPage />} />
        <Route path="carga" element={<IngestPage />} />
        <Route path="filtros" element={<FiltersPage />} />
        <Route path="ocr" element={<OcrMediaPage />} />
        <Route path="calidad" element={<QualityPage />} />
        <Route path="relevancia" element={<SenderRelevancePage />} />
        <Route path="procesamiento" element={<ProcessingPage />} />
        <Route path="prompts" element={<PromptsPage />} />
        <Route path="radar" element={<RadarPage />} />
        <Route
          path="*"
          element={<StubView eyebrow="404" title="Vista no encontrada" description="La ruta no existe." features={[]} />}
        />
        </Route>
      </Routes>
    </SessionProvider>
  )
}
