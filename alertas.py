import os
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
import urllib.request
import json
import pandas as pd
import streamlit as st

TIPOS_METRICA_ALERTA = {
    "pico_diario_pronosticado": "Pico diario pronosticado mayor o igual a",
    "caida_diaria_pronosticada": "Caída diaria pronosticada menor o igual a",
    "volumen_acumulado_horizonte": "Volumen total del horizonte mayor o igual a",
    "wape_validacion_mayor_a": "Error WAPE (%) de validación mayor o igual a",
}


def _secret_o_env(clave: str, default: str = "") -> str:
    try:
        if clave in st.secrets:
            return str(st.secrets[clave]).strip()
    except Exception:
        pass
    return os.getenv(clave, default).strip()


def estado_canal_correo() -> tuple[str, str]:
    """Devuelve ('resend'|'smtp'|'simulado', descripcion_legible)."""
    resend_key = _secret_o_env("RESEND_API_KEY")
    if resend_key:
        remitente = _secret_o_env("ALERT_FROM_EMAIL", "onboarding@resend.dev")
        return "resend", f"Resend API activo ({remitente})"

    smtp_host = _secret_o_env("SMTP_HOST")
    smtp_user = _secret_o_env("SMTP_USER")
    smtp_pass = _secret_o_env("SMTP_PASSWORD")
    if smtp_host and smtp_user and smtp_pass:
        return "smtp", f"Servidor SMTP activo ({smtp_user} · {smtp_host})"

    return (
        "simulado",
        "Modo demostración (registra alertas en Supabase; agrega SMTP o RESEND_API_KEY en secrets para envío externo)",
    )


def construir_html_alerta(
    workspace: str,
    dataset: str,
    regla_nombre: str,
    condicion_texto: str,
    valor_observado: float,
    umbral: float,
    unidad: str,
    modelo: str,
    horizonte: int,
) -> str:
    return f"""
    <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; background:#F5F4F0; padding:24px;">
      <div style="max-width:600px; margin:0 auto; background:#FCFBF9; border:1px solid #E2DFD7; border-top:4px solid #A85A3A; border-radius:10px; padding:24px;">
        <div style="font-size:11px; font-weight:700; letter-spacing:0.08em; color:#A85A3A; text-transform:uppercase;">
          CAST · ALERTA DE PLANIFICACIÓN Y DEMANDA
        </div>
        <h2 style="margin:8px 0 4px 0; color:#1E242B; font-size:20px;">{regla_nombre}</h2>
        <p style="margin:0 0 18px 0; color:#646C75; font-size:14px;">
          Espacio de trabajo: <strong>{workspace}</strong> · Conjunto: <strong>{dataset}</strong>
        </p>
        <table style="width:100%; border-collapse:collapse; background:#F5F4F0; border-radius:8px; margin-bottom:18px;">
          <tr>
            <td style="padding:12px 14px; font-size:13px; color:#646C75;">Condición activada</td>
            <td style="padding:12px 14px; font-size:13px; color:#1E242B; font-weight:600;">{condicion_texto}</td>
          </tr>
          <tr>
            <td style="padding:12px 14px; font-size:13px; color:#646C75; border-top:1px solid #E2DFD7;">Valor detectado</td>
            <td style="padding:12px 14px; font-size:15px; color:#A85A3A; font-weight:700; border-top:1px solid #E2DFD7;">
              {valor_observado:,.2f} {unidad}
            </td>
          </tr>
          <tr>
            <td style="padding:12px 14px; font-size:13px; color:#646C75; border-top:1px solid #E2DFD7;">Umbral configurado</td>
            <td style="padding:12px 14px; font-size:13px; color:#1E242B; border-top:1px solid #E2DFD7;">
              {umbral:,.2f} {unidad}
            </td>
          </tr>
          <tr>
            <td style="padding:12px 14px; font-size:13px; color:#646C75; border-top:1px solid #E2DFD7;">Modelo y horizonte</td>
            <td style="padding:12px 14px; font-size:13px; color:#1E242B; border-top:1px solid #E2DFD7;">
              {modelo} · {horizonte} días
            </td>
          </tr>
        </table>
        <p style="margin:0; color:#646C75; font-size:12px;">
          Notificación automática generada por Cast · Plataforma de Forecasting & Control Operativo.
        </p>
      </div>
    </div>
    """


def enviar_correo_alerta(destinatarios: list[str], asunto: str, html_body: str) -> tuple[str, str]:
    """Envía el correo por Resend o SMTP, o registra envío simulado si no hay credenciales."""
    limpios = [d.strip() for d in destinatarios if d and "@" in d]
    if not limpios:
        return "Fallido", "La regla no tiene destinatarios de correo válidos."

    canal, _ = estado_canal_correo()

    if canal == "resend":
        api_key = _secret_o_env("RESEND_API_KEY")
        remitente = _secret_o_env("ALERT_FROM_EMAIL", "onboarding@resend.dev")
        payload = json.dumps(
            {
                "from": remitente,
                "to": limpios,
                "subject": asunto,
                "html": html_body,
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            "https://api.resend.com/emails",
            data=payload,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=12) as resp:
                return "Enviado", f"Entregado vía Resend API (HTTP {resp.status}) a {', '.join(limpios)}"
        except Exception as e:
            return "Fallido", f"Error en Resend API: {e}"

    if canal == "smtp":
        host = _secret_o_env("SMTP_HOST")
        port = int(_secret_o_env("SMTP_PORT", "587"))
        user = _secret_o_env("SMTP_USER")
        password = _secret_o_env("SMTP_PASSWORD")
        from_email = _secret_o_env("ALERT_FROM_EMAIL", user)

        msg = MIMEMultipart("alternative")
        msg["Subject"] = asunto
        msg["From"] = from_email
        msg["To"] = ", ".join(limpios)
        msg.attach(MIMEText(html_body, "html", "utf-8"))

        try:
            with smtplib.SMTP(host, port, timeout=15) as server:
                server.starttls()
                server.login(user, password)
                server.sendmail(from_email, limpios, msg.as_string())
            return "Enviado", f"Correo enviado por SMTP ({host}) a {', '.join(limpios)}"
        except Exception as e:
            return "Fallido", f"Error SMTP: {e}"

    return (
        "Simulado",
        f"Alerta disparada y auditada para {', '.join(limpios)} (configura SMTP o RESEND_API_KEY para despacho real).",
    )


def evaluar_regla_sobre_corrida(regla: dict, run: dict) -> tuple[bool, float]:
    """Evalúa si un pronóstico cumple la condición de disparo de una regla."""
    futuro = run.get("futuro")
    if futuro is None or futuro.empty:
        return False, 0.0

    tipo = regla["metric_type"]
    umbral = float(regla["threshold"])

    if tipo == "pico_diario_pronosticado":
        val = float(futuro["Pronóstico"].max())
        return val >= umbral, val

    if tipo == "caida_diaria_pronosticada":
        val = float(futuro["Pronóstico"].min())
        return val <= umbral, val

    if tipo == "volumen_acumulado_horizonte":
        val = float(futuro["Pronóstico"].sum())
        return val >= umbral, val

    if tipo == "wape_validacion_mayor_a":
        metricas = run.get("metricas")
        if metricas is None or metricas.empty:
            return False, 0.0
        fila = metricas[metricas["Modelo"] == run.get("modelo")]
        if fila.empty:
            fila = metricas.iloc[[0]]
        wape = fila["WAPE (%)"].iloc[0]
        if pd.isna(wape):
            return False, 0.0
        val = float(wape)
        return val >= umbral, val

    return False, 0.0