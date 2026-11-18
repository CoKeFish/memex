package com.memex.movil.alarmas;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.media.AudioAttributes;
import android.media.RingtoneManager;
import android.net.Uri;
import android.os.Build;
import androidx.core.app.NotificationCompat;
import com.memex.movil.R;

/** Saca un aviso, atiende «Posponer»/«Listo» desde la notificación y, al reiniciar el celular,
 *  vuelve a programar las que siguen pendientes. */
public class Receptor extends BroadcastReceiver {
    static final String SONAR = "com.memex.movil.alarmas.SONAR";
    static final String POSPONER = "com.memex.movil.alarmas.POSPONER";
    static final String LISTO = "com.memex.movil.alarmas.LISTO";
    static final String CANAL = "memex_avisos_v1";
    private static final String CANAL_VIEJO = "memex_alarmas_v1";
    static final long POSPONER_MS = 10 * 60 * 1000L;
    /** Una alarma que se perdió con el celular apagado suena al prender si es de hace menos de esto. */
    private static final long TARDE_MS = 60 * 60 * 1000L;

    @Override
    public void onReceive(Context c, Intent intent) {
        String action = intent.getAction();
        if (action == null) return;
        if (Intent.ACTION_BOOT_COMPLETED.equals(action) || Intent.ACTION_MY_PACKAGE_REPLACED.equals(action)) {
            reprogramar(c);
            return;
        }
        String id = intent.getStringExtra(Programador.EXTRA_ID);
        if (id == null) return;
        if (SONAR.equals(action)) {
            // respaldo: la ventana no se abrió sola (o el sistema no la dejó): la notificación
            Alarma a = Almacen.buscar(c, id);
            if (a == null || Almacen.fueMostrada(c, a)) return;
            if (puedeAparecerEncima(c)) {
                // con «aparecer encima» se abre aunque el celular esté en uso; la ventana suena
                try {
                    Programador.ventana(c, a, PendingIntent.FLAG_UPDATE_CURRENT).send();
                    return;
                } catch (PendingIntent.CanceledException ignored) {
                    // sigue con la notificación
                }
            }
            sonar(c, a);
        } else if (POSPONER.equals(action)) {
            posponer(c, id);
        } else if (LISTO.equals(action)) {
            listo(c, id);
        }
    }

    static boolean puedeAparecerEncima(Context c) {
        return Build.VERSION.SDK_INT < Build.VERSION_CODES.M || android.provider.Settings.canDrawOverlays(c);
    }

    static void reprogramar(Context c) {
        long ahora = System.currentTimeMillis();
        for (Alarma a : Almacen.todas(c)) {
            if (a.at > ahora) Programador.programar(c, a);
            else if (ahora - a.at < TARDE_MS) sonar(c, a);
            else Almacen.quitar(c, a.id);
        }
    }

    static void posponer(Context c, String id) {
        Alarma a = Almacen.buscar(c, id);
        callar(c, id);
        if (a == null) return;
        Alarma luego = a.conHora(System.currentTimeMillis() + POSPONER_MS);
        Almacen.poner(c, luego);
        Programador.programar(c, luego);
    }

    static void listo(Context c, String id) {
        callar(c, id);
        Almacen.quitar(c, id);
        Almacen.marcarHecha(c, id);
    }

    static void callar(Context c, String id) {
        NotificationManager nm = c.getSystemService(NotificationManager.class);
        nm.cancel(id.hashCode());
    }

    static void asegurarCanal(Context c) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return;
        NotificationManager nm = c.getSystemService(NotificationManager.class);
        nm.deleteNotificationChannel(CANAL_VIEJO);
        if (nm.getNotificationChannel(CANAL) != null) return;
        NotificationChannel canal = new NotificationChannel(CANAL, "Avisos con ventana", NotificationManager.IMPORTANCE_HIGH);
        canal.setDescription("Preparativos y avisos que abren la ventana de memex a su hora");
        canal.setSound(
            RingtoneManager.getDefaultUri(RingtoneManager.TYPE_NOTIFICATION),
            new AudioAttributes.Builder()
                .setUsage(AudioAttributes.USAGE_NOTIFICATION_EVENT)
                .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
                .build()
        );
        canal.enableVibration(true);
        canal.setVibrationPattern(new long[] {0, 400, 250, 400});
        canal.setLockscreenVisibility(Notification.VISIBILITY_PUBLIC);
        nm.createNotificationChannel(canal);
    }

    private static String resumen(Alarma a) {
        StringBuilder sb = new StringBuilder(a.cuerpo);
        for (int i = 0; i < a.items.length(); i++) {
            if (sb.length() > 0) sb.append('\n');
            sb.append("• ").append(a.items.optString(i));
        }
        return sb.toString();
    }

    private static PendingIntent accion(Context c, Alarma a, String action) {
        Intent i = new Intent(c, Receptor.class).setAction(action).putExtra(Programador.EXTRA_ID, a.id);
        return PendingIntent.getBroadcast(
            c, (a.id + action).hashCode(), i, PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE
        );
    }

    /** La notificación del aviso: suena una vez y, con la pantalla apagada o bloqueada, abre sola
     *  la ventana de memex (pantalla completa); con el celular en uso queda arriba con los botones. */
    static void sonar(Context c, Alarma a) {
        asegurarCanal(c);
        Intent ventana = new Intent(c, VentanaAlarma.class)
            .putExtra(Programador.EXTRA_ID, a.id)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_NO_USER_ACTION);
        PendingIntent pantalla = PendingIntent.getActivity(
            c, (a.id + "#notificacion").hashCode(), ventana, PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE
        );
        Notification n = new NotificationCompat.Builder(c, CANAL)
            .setSmallIcon(R.drawable.ic_memex_aviso)
            .setContentTitle(a.titulo)
            .setContentText(a.cuerpo)
            .setStyle(new NotificationCompat.BigTextStyle().bigText(resumen(a)))
            .setPriority(NotificationCompat.PRIORITY_MAX)
            .setCategory(NotificationCompat.CATEGORY_ALARM)
            .setVisibility(NotificationCompat.VISIBILITY_PUBLIC)
            .setOngoing(true)
            .setAutoCancel(false)
            .setTimeoutAfter(10 * 60 * 1000L)
            .setContentIntent(pantalla)
            .setFullScreenIntent(pantalla, true)
            .addAction(0, "Posponer 10 min", accion(c, a, POSPONER))
            .addAction(0, "Listo", accion(c, a, LISTO))
            .build();
        NotificationManager nm = c.getSystemService(NotificationManager.class);
        // Si el aviso anterior sigue a la vista (pospuesto, o la misma prueba otra vez), actualizarlo
        // no vuelve a abrir la ventana: se quita y se publica de nuevo.
        nm.cancel(a.codigo());
        nm.notify(a.codigo(), n);
    }
}
