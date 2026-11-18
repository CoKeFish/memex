package com.memex.movil.alarmas;

import android.app.ActivityOptions;
import android.app.AlarmManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.os.Build;
import android.os.Bundle;
import com.memex.movil.MainActivity;

/** Programa y cancela en AlarmManager. `setAlarmClock` es el mismo mecanismo del reloj: suena a la
 *  hora exacta aunque el celular esté en reposo profundo. Su operación ABRE la ventana del aviso
 *  directamente (como el reloj): la notificación con «pantalla completa» sola no basta, porque
 *  Samsung la baja a notificación normal. Un segundo disparo unos segundos después publica la
 *  notificación si la ventana no llegó a abrirse. */
final class Programador {
    static final String EXTRA_ID = "alarma_id";
    /** El respaldo (la notificación) sale este tiempo después, si la ventana no se abrió. */
    static final long RESPALDO_MS = 4000L;

    private Programador() {}

    private static PendingIntent respaldo(Context c, Alarma a, int flags) {
        Intent i = new Intent(c, Receptor.class).setAction(Receptor.SONAR).putExtra(EXTRA_ID, a.id);
        return PendingIntent.getBroadcast(c, a.codigo(), i, flags | PendingIntent.FLAG_IMMUTABLE);
    }

    /** La ventana del aviso como PendingIntent que puede abrirse con la app en segundo plano. */
    static PendingIntent ventana(Context c, Alarma a, int flags) {
        Intent i = new Intent(c, VentanaAlarma.class)
            .putExtra(EXTRA_ID, a.id)
            .putExtra(VentanaAlarma.EXTRA_DESDE_ALARMA, true)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_NO_USER_ACTION);
        Bundle opciones = null;
        if (Build.VERSION.SDK_INT >= 34) {
            opciones = ActivityOptions.makeBasic()
                .setPendingIntentCreatorBackgroundActivityStartMode(
                    ActivityOptions.MODE_BACKGROUND_ACTIVITY_START_ALLOWED
                )
                .toBundle();
        }
        return PendingIntent.getActivity(c, a.codigo(), i, flags | PendingIntent.FLAG_IMMUTABLE, opciones);
    }

    static void programar(Context c, Alarma a) {
        AlarmManager am = (AlarmManager) c.getSystemService(Context.ALARM_SERVICE);
        PendingIntent abrir = ventana(c, a, PendingIntent.FLAG_UPDATE_CURRENT);
        PendingIntent despues = respaldo(c, a, PendingIntent.FLAG_UPDATE_CURRENT);
        PendingIntent mostrar = PendingIntent.getActivity(
            c, 0, new Intent(c, MainActivity.class), PendingIntent.FLAG_IMMUTABLE
        );
        try {
            am.setAlarmClock(new AlarmManager.AlarmClockInfo(a.at, mostrar), abrir);
            am.setExactAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, a.at + RESPALDO_MS, despues);
        } catch (SecurityException e) {
            // sin permiso de alarmas exactas: al menos la notificación, con unos minutos de holgura
            am.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, a.at, despues);
        }
    }

    static void cancelar(Context c, Alarma a) {
        AlarmManager am = (AlarmManager) c.getSystemService(Context.ALARM_SERVICE);
        PendingIntent pi = respaldo(c, a, PendingIntent.FLAG_NO_CREATE);
        if (pi != null) {
            am.cancel(pi);
            pi.cancel();
        }
        PendingIntent v = ventana(c, a, PendingIntent.FLAG_NO_CREATE);
        if (v != null) {
            am.cancel(v);
            v.cancel();
        }
    }
}
