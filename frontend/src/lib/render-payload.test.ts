import { describe, expect, it } from "vitest";
import {
  QUOTE_OMITTED,
  renderPayload,
  stripQuotedReplies,
} from "./render-payload";

// VECTORES ESPEJO de tests/test_processing_render.py (strip_quoted_replies).
const REPLY_OUTLOOK =
  "Dear Customer,\n\nWe're pleased to confirm that your reservation is confirmed. A confirmation " +
  "email has already been sent to you.\n\nBest regards\nSimon\n\n________________________________\n" +
  "From: Cliente <c@example.test>\nSent: Friday, October 9, 2026 6:41 AM\nTo: Soporte\n" +
  "Subject: estado del tiquete\n\nHello, the old itinerary was 3 Nov 10:10…";
const REPLY_GMAIL =
  "Perfecto, entonces quedamos el martes a las 10 en la sede del centro, gracias por confirmar.\n\n" +
  "El jue, 8 oct 2026 a las 18:57, Ana (<ana@example.test>) escribió:\n> ¿Podemos el martes?\n";
const FORWARD =
  "FYI\n---------- Forwarded message ---------\nFrom: X\nDate: hoy\nSubject: Acta\n\nContenido largo del acta reenviada.";

describe("correo escrito por la persona", () => {
  it("renderiza como «yo (la propia persona)» (vector espejo de tests/test_processing_render.py)", () => {
    const r = renderPayload({
      subject: "Re: reserva",
      body_text: "Adjunto el comprobante.",
      from: { name: "Yo Mismo", email: "me@gmail.com" },
      is_self: true,
    });
    expect(r.line).toBe(
      "yo (la propia persona): Asunto: Re: reserva\nAdjunto el comprobante.",
    );
  });
});

describe("stripQuotedReplies", () => {
  it("corta el bloque citado de Outlook", () => {
    const out = stripQuotedReplies(REPLY_OUTLOOK);
    expect(out.endsWith(QUOTE_OMITTED)).toBe(true);
    expect(out).not.toContain("old itinerary");
    expect(out).toContain("Best regards\nSimon");
  });
  it("corta en «El … escribió:»", () => {
    const out = stripQuotedReplies(REPLY_GMAIL);
    expect(out).not.toContain("¿Podemos el martes?");
    expect(out.startsWith("Perfecto")).toBe(true);
  });
  it("un reenvío cuyo contenido ES la cita se conserva", () => {
    expect(stripQuotedReplies(FORWARD)).toBe(FORWARD);
  });
  it("sin marcadores no toca nada", () => {
    const plain = "Hola,\nDe todas formas vamos el lunes.\nSaludos";
    expect(stripQuotedReplies(plain)).toBe(plain);
  });
  it("renderPayload recorta solo en correos", () => {
    const mail = renderPayload({
      subject: "Re: x",
      body_text: REPLY_OUTLOOK,
      from: { name: "S" },
    });
    expect(mail.body).toContain(QUOTE_OMITTED);
    expect(mail.body).not.toContain("old itinerary");
    const chat = renderPayload({
      sender: { display_name: "Beto" },
      text: REPLY_OUTLOOK,
    });
    expect(chat.body).toContain("old itinerary");
  });
});

// VECTORES ESPEJO de tests/test_processing_render.py (render Python): no hay runner
// cross-language, la paridad se fija duplicando estos vectores — cambiar uno = cambiar el otro.
describe("attachmentsManifest (vía renderPayload)", () => {
  it("línea completa con sender (pinea separadores, orden y formato exactos)", () => {
    const r = renderPayload({
      from: { name: "Ana" },
      body_text: "hola",
      attachments: [{ filename: "a.pdf", size: 2500 }],
    });
    expect(r.line).toBe("Ana: hola\n[Adjuntos: a.pdf (3 KB)]");
  });

  it("duplicados se listan ambos, sin dedup (caso real inbox 1357)", () => {
    const r = renderPayload({
      subject: "ATUNALIPA ABRIL",
      body_text: "ver adjunto",
      from: { name: "Erika" },
      attachments: [
        {
          filename: "CAPTURA.xlsx",
          size: 38738,
          content_type: "application/vnd.x",
        },
        { filename: "CAPTURA.xlsx", size: 38738 },
      ],
    });
    expect(r.body).toContain(
      "[Adjuntos: CAPTURA.xlsx (39 KB), CAPTURA.xlsx (39 KB)]",
    );
  });

  it("redondeo half-up base 1000 con aritmética entera (no Math.round/toFixed)", () => {
    const cases: Array<[number, string]> = [
      [999, "999 B"],
      [1_000, "1 KB"],
      [2_500, "3 KB"],
      [38_738, "39 KB"],
      [999_499, "999 KB"],
      [999_500, "1000 KB"], // quirk asumido: el corte a MB es por tamaño crudo, no redondeado
      [1_000_000, "1.0 MB"],
      [1_250_000, "1.3 MB"],
      [1_950_000, "2.0 MB"],
      [10_400_000, "10.4 MB"],
    ];
    for (const [size, expected] of cases) {
      const r = renderPayload({
        body_text: "x",
        attachments: [{ filename: "f", size }],
      });
      expect(r.body, `size=${size}`).toContain(`[Adjuntos: f (${expected})]`);
    }
  });

  it("fallbacks de nombre (filename → content_type → adjunto) y tamaño solo si > 0", () => {
    const r = renderPayload({
      body_text: "x",
      attachments: [
        { filename: null, content_type: "application/pdf", size: 0 },
        { filename: "", content_type: "", size: -5 },
        { size: 123 },
      ],
    });
    expect(r.body).toContain(
      "[Adjuntos: application/pdf, adjunto, adjunto (123 B)]",
    );
  });

  it("attachments ausente / vacío / no-lista / entradas no-dict ⇒ render previo idéntico", () => {
    const base = renderPayload({
      subject: "Hola",
      body_text: "x",
      from: { name: "Ana" },
    });
    for (const atts of [
      [],
      "no-lista",
      { filename: "a" },
      [42, "x", []],
      null,
    ]) {
      const r = renderPayload({
        subject: "Hola",
        body_text: "x",
        from: { name: "Ana" },
        attachments: atts,
      });
      expect(r.line, JSON.stringify(atts)).toBe(base.line);
    }
  });

  it("posición fija: body < manifest < bloque OCR", () => {
    const r = renderPayload(
      {
        subject: "Recibo",
        body_text: "va adjunto",
        from: { name: "Tienda" },
        attachments: [{ filename: "recibo.png", size: 2048 }],
      },
      "TOTAL: $99",
    );
    const iBody = r.body.indexOf("va adjunto");
    const iManifest = r.body.indexOf("[Adjuntos: recibo.png (2 KB)]");
    const iOcr = r.body.indexOf("[Texto en imágenes adjuntas]");
    expect(iBody).toBeGreaterThanOrEqual(0);
    expect(iManifest).toBeGreaterThan(iBody);
    expect(iOcr).toBeGreaterThan(iManifest);
  });

  it("nota: título con ruta, sin remitente (espejo de test_note_render_uses_title_and_path_without_sender)", () => {
    const r = renderPayload({
      provider: "notion",
      page_id: "p1",
      title: "Diario",
      path: ["Proyectos", "memex"],
      body_text: "1. uno\n2. dos",
    });
    expect(r.line).toBe("Título: Diario (Proyectos > memex)\n1. uno\n2. dos");
    expect(
      renderPayload({ page_id: "p2", title: "Solo", body_text: "x" }).line,
    ).toBe("Título: Solo\nx");
  });

  it("documento: nombre de archivo y OCR (espejo de test_document_render_leads_with_the_filename_and_carries_the_ocr)", () => {
    const r = renderPayload(
      {
        filename: "extracto-agosto.pdf",
        content_type: "application/pdf",
        size: 1024,
        sha256: "abc",
        captured_from: "carpeta memex",
      },
      "Compra 12.345\nCompra 6.789",
    );
    expect(r.line).toBe(
      "Documento: extracto-agosto.pdf (carpeta memex)\n[Texto en imágenes adjuntas]:\nCompra 12.345\nCompra 6.789",
    );
    expect(
      renderPayload({ filename: "recibo.pdf", captured_from: "" }).line,
    ).toBe("Documento: recibo.pdf");
  });
});
