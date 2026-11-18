package com.memex.movil.alarmas;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

/** Un aviso programado: cuándo sale, qué muestra (lista y botones rápidos) y qué abre. `grupo` dice quién la puso
 *  (preparativos, transporte…): programar un grupo reemplaza solo las alarmas de ese grupo. */
public final class Alarma {
    public final String id;
    public final String grupo;
    public final long at;
    public final String titulo;
    public final String cuerpo;
    public final String link;
    /** La lista de la ventana y los botones rápidos ({texto, url}), tal cual llegaron del JS. */
    public final JSONArray items;
    public final JSONArray acciones;

    public Alarma(String id, String grupo, long at, String titulo, String cuerpo, String link) {
        this(id, grupo, at, titulo, cuerpo, link, new JSONArray(), new JSONArray());
    }

    public Alarma(
        String id, String grupo, long at, String titulo, String cuerpo, String link, JSONArray items, JSONArray acciones
    ) {
        this.id = id;
        this.grupo = grupo;
        this.at = at;
        this.titulo = titulo;
        this.cuerpo = cuerpo;
        this.link = link;
        this.items = items;
        this.acciones = acciones;
    }

    public Alarma conHora(long nuevo) {
        return new Alarma(id, grupo, nuevo, titulo, cuerpo, link, items, acciones);
    }

    /** Número estable para PendingIntent y notificación (el id es texto). */
    public int codigo() {
        return id.hashCode();
    }

    public JSONObject toJson() throws JSONException {
        JSONObject o = new JSONObject();
        o.put("id", id);
        o.put("grupo", grupo);
        o.put("at", at);
        o.put("titulo", titulo);
        o.put("cuerpo", cuerpo);
        o.put("link", link);
        o.put("items", items);
        o.put("acciones", acciones);
        return o;
    }

    public static Alarma fromJson(JSONObject o) {
        return new Alarma(
            o.optString("id"),
            o.optString("grupo", "general"),
            o.optLong("at"),
            o.optString("titulo"),
            o.optString("cuerpo", ""),
            o.optString("link", ""),
            o.optJSONArray("items") != null ? o.optJSONArray("items") : new JSONArray(),
            o.optJSONArray("acciones") != null ? o.optJSONArray("acciones") : new JSONArray()
        );
    }
}
