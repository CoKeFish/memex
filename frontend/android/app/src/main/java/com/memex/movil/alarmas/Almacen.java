package com.memex.movil.alarmas;

import android.content.Context;
import android.content.SharedPreferences;
import java.util.ArrayList;
import java.util.List;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

/** Las alarmas viven en SharedPreferences: así sobreviven a que la app se cierre o el celular se
 *  reinicie (el receptor de arranque las vuelve a programar). También guarda lo que la persona
 *  hizo desde la ventana de alarma («Listo», «Abrir») para que la app lo lea al volver. */
final class Almacen {
    private static final String PREFS = "memex_alarmas";
    private static final String TODAS = "todas";
    private static final String HECHAS = "hechas";
    private static final String ABRIR = "abrir";
    private static final String MOSTRADA = "mostrada";
    private static final String OSCURO = "tema_oscuro";

    private Almacen() {}

    private static SharedPreferences prefs(Context c) {
        return c.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
    }

    static synchronized List<Alarma> todas(Context c) {
        List<Alarma> out = new ArrayList<>();
        try {
            JSONArray arr = new JSONArray(prefs(c).getString(TODAS, "[]"));
            for (int i = 0; i < arr.length(); i++) out.add(Alarma.fromJson(arr.getJSONObject(i)));
        } catch (JSONException ignored) {
            // dato roto: se arranca sin alarmas
        }
        return out;
    }

    static synchronized void guardarTodas(Context c, List<Alarma> lista) {
        JSONArray arr = new JSONArray();
        for (Alarma a : lista) {
            try {
                arr.put(a.toJson());
            } catch (JSONException ignored) {
                // no pasa con strings y longs
            }
        }
        prefs(c).edit().putString(TODAS, arr.toString()).apply();
    }

    static Alarma buscar(Context c, String id) {
        for (Alarma a : todas(c)) if (a.id.equals(id)) return a;
        return null;
    }

    static synchronized void poner(Context c, Alarma nueva) {
        List<Alarma> lista = todas(c);
        lista.removeIf(a -> a.id.equals(nueva.id));
        lista.add(nueva);
        guardarTodas(c, lista);
    }

    static synchronized void quitar(Context c, String id) {
        List<Alarma> lista = todas(c);
        lista.removeIf(a -> a.id.equals(id));
        guardarTodas(c, lista);
    }

    static synchronized void marcarHecha(Context c, String id) {
        JSONArray arr;
        try {
            arr = new JSONArray(prefs(c).getString(HECHAS, "[]"));
        } catch (JSONException e) {
            arr = new JSONArray();
        }
        arr.put(id);
        prefs(c).edit().putString(HECHAS, arr.toString()).apply();
    }

    /** La ventana de este aviso (a esta hora) ya se abrió: el respaldo no vuelve a sonar. */
    static void marcarMostrada(Context c, Alarma a) {
        prefs(c).edit().putString(MOSTRADA, a.id + "@" + a.at).apply();
    }

    static boolean fueMostrada(Context c, Alarma a) {
        return (a.id + "@" + a.at).equals(prefs(c).getString(MOSTRADA, null));
    }

    /** El tema de la app (claro u oscuro, lo elige la persona en memex): la ventana lo sigue. */
    static void guardarTema(Context c, boolean oscuro) {
        prefs(c).edit().putBoolean(OSCURO, oscuro).apply();
    }

    static boolean temaOscuro(Context c) {
        return prefs(c).getBoolean(OSCURO, false);
    }

    static void pedirAbrir(Context c, String link) {
        prefs(c).edit().putString(ABRIR, link).apply();
    }

    /** Lo que pasó desde la última vez que la app preguntó, y lo borra. */
    static synchronized JSONObject consumir(Context c) {
        JSONObject o = new JSONObject();
        try {
            o.put("hechas", new JSONArray(prefs(c).getString(HECHAS, "[]")));
            String abrir = prefs(c).getString(ABRIR, null);
            o.put("abrir", abrir == null ? JSONObject.NULL : abrir);
        } catch (JSONException ignored) {
            // no pasa
        }
        prefs(c).edit().remove(HECHAS).remove(ABRIR).apply();
        return o;
    }
}
