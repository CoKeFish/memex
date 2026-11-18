package com.memex.movil.alarmas;

import android.app.Activity;
import android.app.KeyguardManager;
import android.content.Context;
import android.content.Intent;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.Typeface;
import android.graphics.drawable.Drawable;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.LayerDrawable;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.View;
import android.view.WindowManager;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import com.memex.movil.MainActivity;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Locale;
import org.json.JSONObject;

/** La ventana propia de memex que se abre sola a la hora de un aviso (encima de la pantalla
 *  bloqueada o de lo que se esté usando): la lista de lo que hay que hacer (tocar una cosa la
 *  marca), los atajos para ir (pedir el Uber, ver la ruta) y Listo / Posponer 10 min / Abrir.
 *  Mismo mundo que la app: contorno grueso de tinta, sombra dura y campos planos (amarillo = ahora). */
public class VentanaAlarma extends Activity {
    /** La abrió la alarma (no un toque en la notificación): suena y deja la notificación. */
    static final String EXTRA_DESDE_ALARMA = "desde_alarma";

    // Los tokens del cliente (.cliente en index.css), claro y oscuro.
    private int fondo;
    private int sup;
    private int tinta;
    private int tenue;
    private int borde;
    private static final int AMARILLO = Color.parseColor("#FFD23F");
    private static final int SOBRE = Color.parseColor("#0D0E12");

    private String id;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O_MR1) {
            setShowWhenLocked(true);
            setTurnScreenOn(true);
        } else {
            getWindow().addFlags(
                WindowManager.LayoutParams.FLAG_SHOW_WHEN_LOCKED | WindowManager.LayoutParams.FLAG_TURN_SCREEN_ON
            );
        }
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        mostrar(getIntent());
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        mostrar(intent);
    }

    private void colores() {
        boolean oscuro = Almacen.temaOscuro(this);
        fondo = Color.parseColor(oscuro ? "#14151B" : "#E9EDF3");
        sup = Color.parseColor(oscuro ? "#1F2129" : "#FFFFFF");
        tinta = Color.parseColor(oscuro ? "#F1F2F6" : "#0D0E12");
        tenue = Color.parseColor(oscuro ? "#B3B8C5" : "#4A4F5C");
        borde = tinta;
        getWindow().setStatusBarColor(fondo);
        getWindow().setNavigationBarColor(fondo);
    }

    private int dp(float v) {
        return Math.round(TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, v, getResources().getDisplayMetrics()));
    }

    private TextView texto(String s, int sp, int color, Typeface tipo) {
        TextView t = new TextView(this);
        t.setText(s);
        t.setTextSize(TypedValue.COMPLEX_UNIT_SP, sp);
        t.setTextColor(color);
        t.setTypeface(tipo);
        t.setIncludeFontPadding(false);
        return t;
    }

    private static final Typeface NEGRA = Typeface.create("sans-serif-black", Typeface.NORMAL);
    private static final Typeface FUERTE = Typeface.create("sans-serif", Typeface.BOLD);
    private static final Typeface NORMAL = Typeface.create("sans-serif", Typeface.NORMAL);
    private static final Typeface ANGOSTA = Typeface.create("sans-serif-condensed", Typeface.BOLD);

    /** La caja del mundo: contorno grueso + sombra dura desplazada (`sombra` dp abajo a la derecha). */
    private Drawable caja(int relleno, int sombra) {
        GradientDrawable s = new GradientDrawable();
        s.setColor(borde);
        s.setCornerRadius(dp(6));
        GradientDrawable c = new GradientDrawable();
        c.setColor(relleno);
        c.setCornerRadius(dp(6));
        c.setStroke(dp(2.5f), borde);
        LayerDrawable capas = new LayerDrawable(new Drawable[] {s, c});
        int d = dp(sombra);
        capas.setLayerInset(0, d, d, 0, 0);
        capas.setLayerInset(1, 0, 0, d, d);
        return capas;
    }

    private TextView boton(String s, int relleno, View.OnClickListener al) {
        TextView b = texto(s, 18, relleno == AMARILLO ? SOBRE : tinta, FUERTE);
        b.setGravity(Gravity.CENTER);
        b.setBackground(caja(relleno, 3));
        // el relleno de abajo/derecha deja lugar a la sombra
        b.setPadding(dp(14), 0, dp(17), dp(3));
        b.setClickable(true);
        b.setOnClickListener(al);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, dp(58));
        lp.topMargin = dp(12);
        b.setLayoutParams(lp);
        return b;
    }

    private void mostrar(Intent intent) {
        id = intent.getStringExtra(Programador.EXTRA_ID);
        Alarma a = id == null ? null : Almacen.buscar(this, id);
        if (a == null) {
            finish();
            return;
        }
        if (intent.getBooleanExtra(EXTRA_DESDE_ALARMA, false) && !Almacen.fueMostrada(this, a)) {
            Almacen.marcarMostrada(this, a);
            Receptor.sonar(this, a);
        }
        colores();

        LinearLayout col = new LinearLayout(this);
        col.setOrientation(LinearLayout.VERTICAL);
        col.setPadding(dp(20), dp(28), dp(20), dp(28));

        // Cabecera: la hora en un bloque blanco y el título en el campo amarillo (como «Hoy»).
        LinearLayout cabecera = new LinearLayout(this);
        cabecera.setOrientation(LinearLayout.VERTICAL);
        cabecera.setBackground(caja(AMARILLO, 4));
        cabecera.setPadding(dp(18), dp(16), dp(22), dp(20));
        String hora = new SimpleDateFormat("h:mm a", new Locale("es", "CO")).format(new Date());
        cabecera.addView(texto(hora, 34, SOBRE, ANGOSTA));
        TextView titulo = texto(a.titulo, 26, SOBRE, NEGRA);
        titulo.setPadding(0, dp(10), 0, 0);
        cabecera.addView(titulo);
        if (!a.cuerpo.isEmpty()) {
            TextView cuerpo = texto(a.cuerpo, 17, SOBRE, FUERTE);
            cuerpo.setPadding(0, dp(6), 0, 0);
            cabecera.addView(cuerpo);
        }
        col.addView(cabecera);

        if (a.items.length() > 0) {
            TextView seccion = texto("Para preparar", 20, tinta, NEGRA);
            seccion.setPadding(0, dp(22), 0, dp(10));
            col.addView(seccion);
            LinearLayout lista = new LinearLayout(this);
            lista.setOrientation(LinearLayout.VERTICAL);
            lista.setBackground(caja(sup, 4));
            lista.setPadding(dp(16), dp(4), dp(20), dp(8));
            for (int i = 0; i < a.items.length(); i++) {
                if (i > 0) lista.addView(raya());
                lista.addView(fila(a.items.optString(i)));
            }
            col.addView(lista);
        }

        for (int i = 0; i < a.acciones.length(); i++) {
            JSONObject ac = a.acciones.optJSONObject(i);
            if (ac == null) continue;
            String url = ac.optString("url");
            TextView b = boton(ac.optString("texto"), i == 0 ? Color.parseColor("#7C9CFF") : sup, v -> ir(a, url));
            if (i == 0) b.setTextColor(SOBRE);
            if (i == 0) ((LinearLayout.LayoutParams) b.getLayoutParams()).topMargin = dp(20);
            col.addView(b);
        }

        TextView listo = boton("Listo", AMARILLO, v -> {
            Receptor.listo(this, id);
            finish();
        });
        ((LinearLayout.LayoutParams) listo.getLayoutParams()).topMargin = dp(22);
        col.addView(listo);
        col.addView(boton("Posponer 10 min", sup, v -> {
            Receptor.posponer(this, id);
            finish();
        }));
        TextView abrir = texto("Abrir en memex", 16, tinta, FUERTE);
        abrir.setGravity(Gravity.CENTER);
        abrir.setPadding(0, dp(20), 0, dp(6));
        abrir.setPaintFlags(abrir.getPaintFlags() | Paint.UNDERLINE_TEXT_FLAG);
        abrir.setOnClickListener(v -> ir(a, a.link.isEmpty() ? "/app" : a.link));
        col.addView(abrir);

        ScrollView scroll = new ScrollView(this);
        scroll.setBackgroundColor(fondo);
        scroll.setFillViewport(true);
        scroll.addView(col);
        setContentView(scroll);
    }

    private View raya() {
        View v = new View(this);
        v.setBackgroundColor(borde);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, dp(1.5f));
        v.setLayoutParams(lp);
        return v;
    }

    /** Una cosa de la lista con su casilla cuadrada (como en Preparativos): tocarla la marca, solo a la
     *  vista; «Listo» marca todo. */
    private LinearLayout fila(String s) {
        LinearLayout f = new LinearLayout(this);
        f.setOrientation(LinearLayout.HORIZONTAL);
        f.setGravity(Gravity.CENTER_VERTICAL);
        f.setPadding(0, dp(12), 0, dp(12));
        TextView casilla = texto("", 16, SOBRE, FUERTE);
        casilla.setGravity(Gravity.CENTER);
        casilla.setBackground(caja(sup, 2));
        LinearLayout.LayoutParams lc = new LinearLayout.LayoutParams(dp(28), dp(28));
        lc.rightMargin = dp(14);
        f.addView(casilla, lc);
        TextView t = texto(s, 18, tinta, FUERTE);
        f.addView(t, new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f));
        f.setOnClickListener(v -> {
            boolean hecha = (t.getPaintFlags() & Paint.STRIKE_THRU_TEXT_FLAG) != 0;
            t.setPaintFlags(hecha ? t.getPaintFlags() & ~Paint.STRIKE_THRU_TEXT_FLAG : t.getPaintFlags() | Paint.STRIKE_THRU_TEXT_FLAG);
            t.setTextColor(hecha ? tinta : tenue);
            casilla.setBackground(caja(hecha ? sup : Color.parseColor("#3CCF8E"), 2));
            casilla.setText(hecha ? "" : "✓");
        });
        return f;
    }

    /** Un atajo o «Abrir en memex»: una ruta de la app («/app/…») abre memex ahí; un enlace (Uber,
     *  Maps) abre esa app. Con el celular bloqueado primero se desbloquea. */
    private void ir(Alarma a, String url) {
        Receptor.callar(this, a.id);
        Intent destino;
        if (url.startsWith("/")) {
            Almacen.pedirAbrir(this, url);
            destino = new Intent(this, MainActivity.class);
        } else {
            destino = new Intent(Intent.ACTION_VIEW, Uri.parse(url));
        }
        destino.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        KeyguardManager km = (KeyguardManager) getSystemService(Context.KEYGUARD_SERVICE);
        if (km != null && km.isKeyguardLocked() && Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            km.requestDismissKeyguard(this, new KeyguardManager.KeyguardDismissCallback() {
                @Override
                public void onDismissSucceeded() {
                    startActivity(destino);
                    finish();
                }
            });
            return;
        }
        startActivity(destino);
        finish();
    }
}
