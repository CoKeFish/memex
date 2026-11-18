package com.memex.movil.alarmas;

import android.app.AlarmManager;
import android.app.NotificationManager;
import android.content.Context;
import android.content.Intent;
import android.net.Uri;
import android.os.Build;
import android.provider.Settings;
import com.getcapacitor.JSArray;
import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;
import java.util.ArrayList;
import java.util.List;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

/** Alarmas «como el reloj» para la app: el JS dice qué alarmas tiene cada grupo y lo nativo las
 *  programa, suena y abre la ventana sola. Sirve para cualquier cosa (preparativos, hora de salir…). */
@CapacitorPlugin(name = "Alarmas")
public class AlarmasPlugin extends Plugin {

    /** `{grupo, alarmas: [{id, at (ms), titulo, cuerpo?, link?}]}`: reemplaza las del grupo. Una
     *  alarma pospuesta conserva su hora nueva mientras siga en la lista. */
    @PluginMethod
    public void programar(PluginCall call) {
        Context c = getContext();
        String grupo = call.getString("grupo", "general");
        Boolean oscuro = call.getBoolean("oscuro");
        if (oscuro != null) Almacen.guardarTema(c, oscuro);
        JSArray arr = call.getArray("alarmas", new JSArray());
        long ahora = System.currentTimeMillis();
        List<Alarma> nuevas = new ArrayList<>();
        try {
            for (int i = 0; i < arr.length(); i++) {
                JSONObject o = arr.getJSONObject(i);
                o.put("grupo", grupo);
                Alarma a = Alarma.fromJson(o);
                if (a.at > ahora && !a.id.isEmpty()) nuevas.add(a);
            }
        } catch (JSONException e) {
            call.reject("alarmas mal formadas: " + e.getMessage());
            return;
        }
        List<Alarma> quedan = new ArrayList<>();
        for (Alarma vieja : Almacen.todas(c)) {
            if (!vieja.grupo.equals(grupo)) {
                quedan.add(vieja);
                continue;
            }
            int idx = -1;
            for (int i = 0; i < nuevas.size(); i++) if (nuevas.get(i).id.equals(vieja.id)) idx = i;
            if (idx < 0) Programador.cancelar(c, vieja);
            else if (vieja.at > nuevas.get(idx).at && vieja.at > ahora) {
                nuevas.set(idx, nuevas.get(idx).conHora(vieja.at));
            }
        }
        quedan.addAll(nuevas);
        Almacen.guardarTodas(c, quedan);
        Receptor.asegurarCanal(c);
        for (Alarma a : nuevas) Programador.programar(c, a);
        JSObject r = new JSObject();
        r.put("programadas", nuevas.size());
        call.resolve(r);
    }

    /** Lo que la persona hizo desde la ventana de alarma: `{hechas: [id], abrir: link|null}`. */
    @PluginMethod
    public void novedades(PluginCall call) {
        try {
            call.resolve(JSObject.fromJSONObject(Almacen.consumir(getContext())));
        } catch (JSONException e) {
            call.reject(e.getMessage());
        }
    }

    /** ¿Puede sonar como alarma? `exactas`: a la hora en punto; `pantallaCompleta`: abrir la
     *  ventana sola con el celular bloqueado; `notificaciones`: mostrar algo. */
    @PluginMethod
    public void estado(PluginCall call) {
        Context c = getContext();
        NotificationManager nm = c.getSystemService(NotificationManager.class);
        AlarmManager am = (AlarmManager) c.getSystemService(Context.ALARM_SERVICE);
        JSObject r = new JSObject();
        r.put("notificaciones", nm.areNotificationsEnabled());
        r.put("exactas", Build.VERSION.SDK_INT < Build.VERSION_CODES.S || am.canScheduleExactAlarms());
        r.put("pantallaCompleta", Build.VERSION.SDK_INT < 34 || nm.canUseFullScreenIntent());
        r.put("encima", Build.VERSION.SDK_INT < Build.VERSION_CODES.M || Settings.canDrawOverlays(c));
        r.put("programadas", Almacen.todas(c).size());
        call.resolve(r);
    }

    /** Abre el ajuste del sistema para dar el permiso que falta (`cual`: pantallaCompleta | exactas). */
    @PluginMethod
    public void abrirAjuste(PluginCall call) {
        Context c = getContext();
        Uri paquete = Uri.parse("package:" + c.getPackageName());
        String cual = call.getString("cual", "");
        Intent i;
        if ("encima".equals(cual) && Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) {
            i = new Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, paquete);
        } else if ("pantallaCompleta".equals(cual) && Build.VERSION.SDK_INT >= 34) {
            i = new Intent(Settings.ACTION_MANAGE_APP_USE_FULL_SCREEN_INTENT, paquete);
        } else if ("exactas".equals(cual) && Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            i = new Intent(Settings.ACTION_REQUEST_SCHEDULE_EXACT_ALARM, paquete);
        } else {
            i = new Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS)
                .putExtra(Settings.EXTRA_APP_PACKAGE, c.getPackageName());
        }
        i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        c.startActivity(i);
        call.resolve();
    }

    /** Una alarma de prueba dentro de `segundos` (para probar con el celular bloqueado). */
    @PluginMethod
    public void probar(PluginCall call) {
        Context c = getContext();
        int seg = call.getInt("segundos", 10);
        JSONArray items = new JSONArray().put("Cargar el portátil").put("Llevar la cédula");
        JSONArray acciones = new JSONArray();
        try {
            acciones.put(new JSONObject().put("texto", "Pedir Uber").put("url", "https://m.uber.com/ul/?action=setPickup&pickup=my_location"));
        } catch (JSONException ignored) {
            // no pasa
        }
        Alarma a = new Alarma(
            "prueba",
            "prueba",
            System.currentTimeMillis() + seg * 1000L,
            "Aviso de prueba",
            "Así se abre la ventana de memex a la hora de un preparativo.",
            "/app/preparativos",
            items,
            acciones
        );
        Almacen.poner(c, a);
        Receptor.asegurarCanal(c);
        Programador.programar(c, a);
        call.resolve();
    }
}
