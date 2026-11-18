package com.memex.movil.compartir;

import android.content.Intent;
import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;
import java.util.ArrayDeque;

/** Recibe lo que otra app comparte con memex (menú Compartir: un enlace, un texto seleccionado).
 *  Lo retiene hasta que el JS lo toma con `tomar()` y, si la app ya estaba abierta, avisa con el
 *  evento `compartido`. Cada envío se entrega una sola vez. */
@CapacitorPlugin(name = "Compartido")
public class CompartidoPlugin extends Plugin {

    /** Marca en el intent: ya se leyó (la actividad puede recrearse con el mismo intent). */
    private static final String LEIDO = "memex_compartido_leido";
    private static final int TOPE = 20;

    private final ArrayDeque<JSObject> pendientes = new ArrayDeque<>();

    @Override
    public void load() {
        leer(getActivity().getIntent());
    }

    @Override
    protected void handleOnNewIntent(Intent intent) {
        super.handleOnNewIntent(intent);
        if (leer(intent)) notifyListeners("compartido", new JSObject());
    }

    private synchronized boolean leer(Intent intent) {
        if (intent == null || !Intent.ACTION_SEND.equals(intent.getAction())) return false;
        if (intent.getBooleanExtra(LEIDO, false)) return false;
        intent.putExtra(LEIDO, true);
        CharSequence texto = intent.getCharSequenceExtra(Intent.EXTRA_TEXT);
        String titulo = intent.getStringExtra(Intent.EXTRA_SUBJECT);
        String t = texto == null ? "" : texto.toString().trim();
        String s = titulo == null ? "" : titulo.trim();
        if (t.isEmpty() && s.isEmpty()) return false;
        JSObject o = new JSObject();
        o.put("texto", t);
        o.put("titulo", s);
        if (pendientes.size() >= TOPE) pendientes.pollFirst();
        pendientes.addLast(o);
        return true;
    }

    /** El envío más viejo sin entregar, o un objeto vacío si no hay ninguno. */
    @PluginMethod
    public synchronized void tomar(PluginCall call) {
        JSObject o = pendientes.pollFirst();
        call.resolve(o == null ? new JSObject() : o);
    }
}
