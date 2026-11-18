package com.memex.movil;

import android.graphics.drawable.ColorDrawable;
import android.os.Bundle;
import androidx.core.content.ContextCompat;
import com.getcapacitor.BridgeActivity;
import com.memex.movil.alarmas.AlarmasPlugin;
import com.memex.movil.compartir.CompartidoPlugin;

public class MainActivity extends BridgeActivity {

    @Override
    public void onCreate(Bundle savedInstanceState) {
        registerPlugin(AlarmasPlugin.class);
        registerPlugin(CompartidoPlugin.class);
        super.onCreate(savedInstanceState);
        // Capacitor deja el WebView debajo de la barra de estado (insets nativos); la franja que
        // queda detrás es el fondo de la ventana, blanco por defecto. Que sea el fondo del panel.
        int bg = ContextCompat.getColor(this, R.color.memex_bg);
        getWindow().setBackgroundDrawable(new ColorDrawable(bg));
        getWindow().getDecorView().setBackgroundColor(bg);
    }
}
