import { StrictMode } from "react"
import { createRoot } from "react-dom/client"
import { BrowserRouter } from "react-router-dom"
import "./index.css"
import App from "./App"
import { Toaster } from "@/components/ui/sonner"
import { TooltipProvider } from "@/components/ui/tooltip"
import { AlertsProvider } from "@/state/alerts"
import { AutoRefreshProvider } from "@/state/auto-refresh"
import { DemoStateProvider } from "@/state/demo-state"
import { ThemeProvider } from "@/state/theme"
import { TimeRangeProvider } from "@/state/time-range"
import { isNative } from "@/lib/native"
import { resumeTracking } from "@/mobile/tracking"

// Solo en la app del celular: retoma la ubicación en segundo plano si quedó prendida.
resumeTracking()

// En la app del celular la escala queda fija en 1: al girar el celular, el WebView conservaba el zoom
// de la otra orientación y la página quedaba ampliada hasta pellizcar para alejar.
if (isNative()) {
  document
    .querySelector('meta[name="viewport"]')
    ?.setAttribute("content", "width=device-width, initial-scale=1, maximum-scale=1, user-scalable=no")
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <BrowserRouter>
      <ThemeProvider>
        <AutoRefreshProvider>
          <DemoStateProvider>
            <AlertsProvider>
              <TimeRangeProvider>
                <TooltipProvider delayDuration={150}>
                  <App />
                  <Toaster position="bottom-right" richColors closeButton />
                </TooltipProvider>
              </TimeRangeProvider>
            </AlertsProvider>
          </DemoStateProvider>
        </AutoRefreshProvider>
      </ThemeProvider>
    </BrowserRouter>
  </StrictMode>,
)
