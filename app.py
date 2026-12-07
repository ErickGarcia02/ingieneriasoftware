from csv import Error as ErrorCSV
from datetime import datetime, timezone
from io import BytesIO, StringIO
from pathlib import Path
from zipfile import BadZipFile

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from alertas import TIPOS_METRICA_ALERTA, estado_canal_correo, evaluar_regla_sobre_corrida
from asistente_pm import responder_pm
from db_supabase import (
    asignar_rol_por_email_workspace,
    cambiar_estado_regla_db,
    cargar_estado_usuario,
    cerrar_sesion_auth,
    crear_regla_alerta_db,
    disparar_notificacion_regla_db,
    eliminar_miembro_workspace,
    eliminar_regla_alerta_db,
    guardar_dataset_db,
    guardar_pronostico_db,
    iniciar_sesion_email,
    listar_historial_alertas_db,
    listar_miembros_workspace,
    listar_reglas_alerta_db,
    obtener_cliente_autenticado,
    registrar_evento_db,
    registrar_usuario_email,
)
from motor import AUTO, CONTEO, HORIZONTES, MODELOS, agrupar, limpiar, pronosticar

st.set_page_config(
    page_title="Cast · Demand Intelligence & PM",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="expanded",
)

PAGINAS = [
    "Dashboard",
    "Fuentes y datos",
    "Calidad ETL",
    "Modelos y pronósticos",
    "Alertas y accesos",
    "Asistente PM",
    "Historial",
]

_RUTA_EJEMPLO = Path(__file__).parent / "ejemplo_tickets.csv"
EJEMPLO = (
    _RUTA_EJEMPLO.read_bytes()
    if _RUTA_EJEMPLO.exists()
    else b"Fecha,Tickets\n2026-11-01,74\n2026-11-02,82\n2026-11-03,79\n"
)
HUECOS = ["Repetir último valor", "Usar cero"]


def aplicar_estilos():
    st.markdown(
        """
        <style>
            @import url('https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@500;600&family=Plus+Jakarta+Sans:wght@400;500;600;700&display=swap');

            html, body, [class*="css"] {
                font-family: 'Plus Jakarta Sans', -apple-system, BlinkMacSystemFont, sans-serif;
                color: #1A2027;
            }

            .stApp {
                background-color: #F4F3EF;
            }

            /* Margen superior suficiente debajo del header fijo de Streamlit */
            section[data-testid="stMain"] .block-container,
            .main .block-container {
                padding-top: 3.8rem;
                padding-bottom: 2.5rem;
                max-width: 1380px;
            }

            section[data-testid="stSidebar"] {
                background-color: #FCFBF9;
                border-right: 1px solid #E2DFD7;
            }

            section[data-testid="stSidebar"] .block-container {
                padding-top: 1.4rem;
                padding-bottom: 1.5rem;
            }

            /* Tarjetas KPI empresariales */
            div[data-testid="stMetric"] {
                background-color: #FCFBF9;
                border: 1px solid #E2DFD7;
                border-radius: 12px;
                padding: 16px 20px;
                box-shadow: 0 1px 2px rgba(26, 32, 39, 0.03);
            }

            div[data-testid="stMetricLabel"] {
                color: #5E6670;
                font-size: 0.73rem;
                font-weight: 600;
                text-transform: uppercase;
                letter-spacing: 0.07em;
            }

            div[data-testid="stMetricValue"] {
                font-family: 'JetBrains Mono', monospace;
                color: #1A2027;
                font-size: 1.5rem;
                font-weight: 600;
            }

            div[data-testid="stPlotlyChart"],
            div[data-testid="stDataFrame"] {
                background-color: #FCFBF9;
                border: 1px solid #E2DFD7;
                border-radius: 12px;
                padding: 10px 14px;
                box-shadow: 0 1px 2px rgba(26, 32, 39, 0.02);
            }

            button[kind="primary"] {
                background-color: #A85A3A;
                border: 1px solid #8F4A2E;
                border-radius: 8px;
                color: #FCFBF9;
                font-weight: 600;
            }

            button[kind="primary"]:hover {
                background-color: #8F4A2E;
                border-color: #783C24;
                color: #FFFFFF;
            }

            button[kind="secondary"] {
                background-color: #FCFBF9;
                border: 1px solid #D6D1C7;
                border-radius: 8px;
                color: #1A2027;
                font-weight: 500;
            }

            button[kind="secondary"]:hover {
                border-color: #A85A3A;
                color: #A85A3A;
            }

            .pm-header-bar {
                display: flex;
                align-items: center;
                justify-content: space-between;
                background: linear-gradient(90deg, #FCFBF9 0%, #F9F7F3 100%);
                border: 1px solid #E2DFD7;
                border-left: 4px solid #A85A3A;
                border-radius: 12px;
                padding: 14px 22px;
                margin-bottom: 16px;
            }

            .pm-eyebrow {
                font-family: 'JetBrains Mono', monospace;
                font-size: 0.71rem;
                font-weight: 600;
                letter-spacing: 0.09em;
                color: #A85A3A;
                text-transform: uppercase;
            }

            .pm-breadcrumb {
                color: #1A2027;
                font-size: 0.96rem;
                font-weight: 600;
                margin-left: 8px;
            }

            .pm-meta {
                color: #5E6670;
                font-size: 0.81rem;
            }

            .role-pill {
                display: inline-block;
                padding: 2px 9px;
                border-radius: 999px;
                font-family: 'JetBrains Mono', monospace;
                font-size: 0.68rem;
                font-weight: 600;
                text-transform: uppercase;
                letter-spacing: 0.06em;
            }
            .role-admin { background: #F4E4DC; color: #8F4A2E; border: 1px solid #E0BFB0; }
            .role-editor { background: #E3ECE8; color: #245843; border: 1px solid #BFD5CB; }
            .role-viewer { background: #EAEAEA; color: #4F565E; border: 1px solid #D5D7DA; }

            .user-card {
                background-color: #F6F4EF;
                border: 1px solid #E2DFD7;
                border-radius: 10px;
                padding: 11px 13px;
                margin-bottom: 10px;
            }

            .login-hero {
                background-color: #FCFBF9;
                border: 1px solid #E2DFD7;
                border-top: 4px solid #A85A3A;
                border-radius: 14px;
                padding: 28px 30px;
                box-shadow: 0 6px 24px rgba(26, 32, 39, 0.05);
            }

            .section-card {
                background-color: #FCFBF9;
                border: 1px solid #E2DFD7;
                border-radius: 12px;
                padding: 16px 20px;
                margin-bottom: 14px;
            }

            div[data-testid="stSegmentedControl"] {
                background-color: #FCFBF9;
                border: 1px solid #E2DFD7;
                border-radius: 10px;
                padding: 4px;
                margin-top: 0.25rem;
                margin-bottom: 14px;
            }

            div[data-testid="stChatMessage"] {
                background-color: #FCFBF9;
                border: 1px solid #E2DFD7;
                border-radius: 10px;
                padding: 14px 18px;
                margin-bottom: 10px;
            }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _badge_rol_html(rol: str) -> str:
    r = (rol or "viewer").lower()
    clase = "role-admin" if r == "admin" else ("role-editor" if r == "editor" else "role-viewer")
    return f"<span class='role-pill {clase}'>{r}</span>"


def banner_superior(espacio: str, descripcion: str, rol: str, pagina: str, sync_hora: str):
    desc_html = f" · {descripcion}" if descripcion else ""
    st.markdown(
        f"""
        <div class="pm-header-bar">
            <div>
                <span class="pm-eyebrow">{espacio.upper()}</span>
                {_badge_rol_html(rol)}
                <span class="pm-breadcrumb">/ {pagina}</span>
                <div style="color:#646C75; font-size:0.79rem; margin-top:3px;">
                    Espacio departamental activo{desc_html}
                </div>
            </div>
            <div class="pm-meta" style="text-align:right;">
                <div><strong>Cast Enterprise</strong> · Demand & PM Suite</div>
                <div style="font-size:0.74rem; color:#7A828C;">Última sincronización: {sync_hora}</div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def puede_editar(area: dict) -> bool:
    return area.get("role") in ("admin", "editor")


def es_admin(area: dict) -> bool:
    return area.get("role") == "admin"


def ahora():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def hora_corta():
    return datetime.now().strftime("%H:%M:%S")


def sincronizar_desde_supabase():
    sesion = st.session_state.get("auth_session")
    if not sesion:
        return
    cliente = obtener_cliente_autenticado(sesion.get("access_token"), sesion.get("refresh_token"))
    st.session_state.cast_local_areas = cargar_estado_usuario(cliente, sesion["user_id"])
    st.session_state["cast_last_sync"] = hora_corta()


def registrar(area, tipo, nombre, estado, detalle):
    client = obtener_cliente_autenticado()
    evento = registrar_evento_db(client, area["workspace_id"], tipo, nombre, estado, detalle)
    area["eventos"].insert(0, evento)


def guardar_datos(
    area,
    nombre,
    fuente,
    serie,
    errores,
    validas,
    total,
    promedio,
    huecos,
    unidad,
    frame_crudo=None,
    col_fecha=None,
    col_valor=None,
):
    client = obtener_cliente_autenticado()
    datos = guardar_dataset_db(
        client=client,
        workspace_id=area["workspace_id"],
        nombre=nombre,
        fuente=fuente,
        serie=serie,
        errores=errores,
        validas=validas,
        total=total,
        promedio=promedio,
        huecos=huecos,
        unidad=unidad,
        frame_crudo=frame_crudo,
        col_fecha=col_fecha,
        col_valor=col_valor,
    )
    area["datasets"][nombre] = datos
    area.setdefault("dataset_versions", {})[(nombre, datos["version"])] = datos
    area["eventos"].insert(
        0,
        dict(
            Fecha=ahora(),
            Proceso="Importación",
            Conjunto=nombre,
            Estado="Completada",
            Detalle=f"v{datos['version']} · {validas}/{total} filas válidas · {fuente}",
        ),
    )
    st.session_state["cast_last_sync"] = hora_corta()
    return datos


def ejecutar(area, espacio, datos, h, modelo):
    client = obtener_cliente_autenticado()
    resultado = pronosticar(datos["serie"], h, modelo, datos["huecos"])
    run_guardado, alertas_disp = guardar_pronostico_db(
        client, area["workspace_id"], espacio, datos, h, modelo, resultado
    )
    area["runs"].insert(0, run_guardado)
    area["eventos"].insert(
        0,
        dict(
            Fecha=ahora(),
            Proceso="Pronóstico",
            Conjunto=datos["nombre"],
            Estado="Completado",
            Detalle=f"{run_guardado['modelo']} · {h} días · {run_guardado['id']}",
        ),
    )
    if alertas_disp:
        area["alert_logs"] = listar_historial_alertas_db(client, area["workspace_id"])
        area["alert_rules"] = listar_reglas_alerta_db(client, area["workspace_id"])
    st.session_state["cast_last_sync"] = hora_corta()
    return run_guardado, alertas_disp


# ============================================================================
# PORTAL DE ACCESO (LOGIN + REGISTRO MULTIUSUARIO)
# ============================================================================
def vista_login():
    st.write("")
    col_izq, col_der = st.columns([1.15, 1], gap="large")

    with col_izq:
        st.markdown(
            """
            <div style="padding: 18px 8px;">
                <div class="pm-eyebrow">PLATAFORMA CLOUD DE INTELIGENCIA OPERATIVA</div>
                <h1 style="font-size:2.2rem; margin-top:8px; margin-bottom:10px; color:#1A2027;">
                    Cast · Forecasting & Control Departamental
                </h1>
                <p style="color:#5E6670; font-size:1rem; line-height:1.6; margin-bottom:22px;">
                    Centraliza series históricas de tickets, leads, atención omnicanal y flujos financieros.
                    Valida calidad ETL, proyecta demanda con intervalos empíricos P90 y recibe alertas automáticas por correo.
                </p>
                <div class="section-card">
                    <div style="font-weight:600; margin-bottom:6px;">Capacidades integradas</div>
                    <div style="font-size:0.88rem; color:#5E6670; line-height:1.65;">
                        • <strong>Gobierno multi-espacio (RLS):</strong> Operaciones, Ventas, Servicio al Cliente y Finanzas.<br>
                        • <strong>Backtesting automático:</strong> selección objetiva por menor MAE, RMSE y WAPE.<br>
                        • <strong>Alertas proactivas:</strong> monitoreo de picos de capacidad y desviaciones por correo.<br>
                        • <strong>Asistente PM & IA:</strong> soporte táctico en Scrum, ruta crítica y planificación.
                    </div>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    with col_der:
        st.markdown("<div class='login-hero'>", unsafe_allow_html=True)
        st.markdown("<div class='pm-eyebrow'>AUTENTICACIÓN SUPABASE</div>", unsafe_allow_html=True)
        st.markdown("### Acceso a tu cuenta")

        tab_login, tab_registro = st.tabs(["Iniciar sesión", "Crear cuenta"])

        with tab_login:
            with st.form("form_login_cast"):
                email = st.text_input("Correo corporativo", placeholder="nombre@empresa.com")
                password = st.text_input("Contraseña", type="password", placeholder="••••••••")
                enviado = st.form_submit_button("Entrar a Cast", type="primary", use_container_width=True)
            if enviado:
                try:
                    with st.spinner("Verificando credenciales..."):
                        sesion = iniciar_sesion_email(email, password)
                    st.session_state["auth_session"] = sesion
                    st.session_state.pop("cast_local_areas", None)
                    st.rerun()
                except Exception as e:
                    st.error(f"No fue posible iniciar sesión: {e}")

        with tab_registro:
            st.caption(
                "Al registrarte recibirás acceso inicial de lectura (`viewer`) al espacio de **Operaciones** "
                "para explorar la plataforma de inmediato."
            )
            with st.form("form_signup_cast"):
                nuevo_email = st.text_input("Correo electrónico", placeholder="nuevo.usuario@empresa.com")
                nueva_pass = st.text_input("Contraseña (mínimo 6 caracteres)", type="password")
                confirmar_pass = st.text_input("Confirmar contraseña", type="password")
                crear = st.form_submit_button("Crear cuenta nueva", type="primary", use_container_width=True)
            if crear:
                if nueva_pass != confirmar_pass:
                    st.error("Las contraseñas no coinciden.")
                else:
                    try:
                        with st.spinner("Creando cuenta en Supabase Auth..."):
                            res_reg = registrar_usuario_email(nuevo_email, nueva_pass)
                        if res_reg["requiere_confirmacion"]:
                            st.success(
                                "Cuenta creada. Revisa tu bandeja de correo para confirmar tu cuenta y luego inicia sesión."
                            )
                        else:
                            st.session_state["auth_session"] = res_reg["session"]
                            st.session_state.pop("cast_local_areas", None)
                            st.rerun()
                    except Exception as e:
                        st.error(f"No se pudo registrar la cuenta: {e}")

        st.markdown("</div>", unsafe_allow_html=True)


def csv(df):
    return df.to_csv(index=False).encode("utf-8-sig")


def grafica(lineas, titulo_y, banda=None):
    """Dibuja líneas principales y, si se provee `banda=(df_futuro)`, sombrea el intervalo P90."""
    fig = go.Figure()

    if banda is not None and not banda.empty and {"Inferior", "Superior"}.issubset(banda.columns):
        fig.add_scatter(
            x=banda.index,
            y=banda["Superior"],
            mode="lines",
            line=dict(width=0),
            showlegend=False,
            hoverinfo="skip",
        )
        fig.add_scatter(
            x=banda.index,
            y=banda["Inferior"],
            mode="lines",
            line=dict(width=0),
            fill="tonexty",
            fillcolor="rgba(168, 90, 58, 0.15)",
            name="Banda empírica P90",
            hovertemplate="Rango P90: <b>%{y:,.2f}</b><extra></extra>",
        )

    for nombre, serie, color, estilo in lineas:
        fig.add_scatter(
            x=serie.index,
            y=serie,
            name=nombre,
            mode="lines+markers" if len(serie) <= 35 else "lines",
            line=dict(color=color, width=2.4, dash=estilo),
            marker=dict(size=5, line=dict(width=1, color="#FCFBF9")),
            hovertemplate="%{x|%d/%m/%Y}<br><b>%{y:,.2f}</b><extra>%{fullData.name}</extra>",
        )

    fig.update_layout(
        height=390,
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="Plus Jakarta Sans, sans-serif", color="#1A2027"),
        margin=dict(l=10, r=14, t=14, b=14),
        hovermode="x unified",
        legend=dict(orientation="h", y=-0.16, x=0),
        xaxis=dict(showgrid=False, linecolor="#D6D1C7", tickfont=dict(color="#5E6670")),
        yaxis=dict(
            title=titulo_y,
            gridcolor="#EAE7E1",
            zerolinecolor="#D6D1C7",
            tickfont=dict(color="#5E6670"),
        ),
    )
    return fig


# ============================================================================
# VISTAS PRINCIPALES
# ============================================================================
def dashboard(datos, run, area):
    col_tit, col_ctrl = st.columns([2.3, 2])
    with col_tit:
        st.markdown(f"### {datos['nombre']}")
        if run:
            st.caption(
                f"Fuente: **{datos['fuente']}** (v{datos['version']}) · Modelo activo: **{run['modelo']}** · "
                f"Horizonte: **{run['horizonte']} días** · Corte: **{run['corte']:%d/%m/%Y}**"
            )
        else:
            st.caption(f"Fuente: **{datos['fuente']}** (v{datos['version']}) · Sin pronóstico generado aún.")

    with col_ctrl:
        c_agrup, c_zoom = st.columns([1, 1.3])
        semanal = c_agrup.radio("Agregación", ["Diaria", "Semanal"], horizontal=True) == "Semanal"
        ventana = c_zoom.selectbox(
            "Ventana histórica", ["Últimos 60 días", "Últimos 30 días", "Últimos 90 días", "Todo el historial"]
        )

    serie_limpia = datos["serie"].dropna()
    ultimo_val = float(serie_limpia.iloc[-1]) if not serie_limpia.empty else 0.0

    # Variación últimos 7 días vs 7 previos
    delta_hist_txt = None
    if len(serie_limpia) >= 14:
        reciente_7 = serie_limpia.iloc[-7:].mean() if datos["promedio"] else serie_limpia.iloc[-7:].sum()
        previo_7 = serie_limpia.iloc[-14:-7].mean() if datos["promedio"] else serie_limpia.iloc[-14:-7].sum()
        if previo_7 > 0:
            pct = 100 * (reciente_7 - previo_7) / previo_7
            delta_hist_txt = f"{pct:+.1f}% vs 7d previos"

    # Métrica WAPE de la corrida activa
    wape_kpi = "—"
    if run and run.get("metricas") is not None and not run["metricas"].empty:
        fila_m = run["metricas"][run["metricas"]["Modelo"] == run["modelo"]]
        if fila_m.empty:
            fila_m = run["metricas"].iloc[[0]]
        wv = fila_m["WAPE (%)"].iloc[0]
        if pd.notna(wv):
            wape_kpi = f"{float(wv):.1f}%"

    reglas_activas_ds = [
        r for r in area.get("alert_rules", []) if r.get("is_active") and r.get("dataset_name") == datos["nombre"]
    ]

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Último cierre diario", f"{ultimo_val:,.2f} {datos['unidad']}", delta=delta_hist_txt)
    k2.metric(
        "Proyección horizonte" if not datos["promedio"] else "Promedio proyectado",
        (
            f"{(run['futuro']['Pronóstico'].mean() if datos['promedio'] else run['futuro']['Pronóstico'].sum()):,.1f} {datos['unidad']}"
            if run and not run["futuro"].empty
            else "Pendiente"
        ),
        delta=f"{run['horizonte']} días futuros" if run else None,
        delta_color="off",
    )
    k3.metric("Error WAPE validación", wape_kpi, delta=f"{datos['serie'].count():,} días válidos", delta_color="off")
    k4.metric("Alertas activas", f"{len(reglas_activas_ds)}", delta="Monitoreo por correo", delta_color="off")

    serie_vista = datos["serie"]
    dias_filtro = {"Últimos 30 días": 30, "Últimos 60 días": 60, "Últimos 90 días": 90}.get(ventana)
    if dias_filtro and len(serie_vista) > dias_filtro:
        serie_vista = serie_vista.iloc[-dias_filtro:]

    hist = agrupar(serie_vista, semanal, datos["promedio"])
    lineas = [("Histórico observado", hist, "#1A2027", "solid")]
    banda_df = None

    if run and not run["futuro"].empty:
        proy = agrupar(run["futuro"]["Pronóstico"], semanal, datos["promedio"])
        lineas.append(("Pronóstico", proy, "#A85A3A", "dash"))
        if not semanal:
            banda_df = run["futuro"]

    st.plotly_chart(grafica(lineas, datos["unidad"], banda=banda_df), width="stretch")

    if semanal:
        st.caption(
            "Vista semanal (lunes a domingo). El histórico y el pronóstico se agrupan por separado; cambia a vista diaria para visualizar la banda sombreada P90."
        )
    if run and not run["futuro"].empty:
        with st.expander("Inspeccionar tabla diaria del pronóstico y descargar CSV"):
            resultados(run)


def vista_datos(area, espacio):
    st.subheader("Catálogo de fuentes y conjuntos de datos")
    if area["datasets"]:
        resumen = []
        for d in area["datasets"].values():
            s_valida = d["serie"].dropna()
            rango = (
                f"{s_valida.index.min():%d/%m/%Y} → {s_valida.index.max():%d/%m/%Y}"
                if not s_valida.empty
                else "Sin fechas"
            )
            resumen.append(
                {
                    "Conjunto": d["nombre"],
                    "Fuente": d["fuente"],
                    "Versión": f"v{d['version']}",
                    "Unidad": d["unidad"],
                    "Cobertura": rango,
                    "Días válidos": int(d["serie"].count()),
                    "Tratamiento huecos": d["huecos"],
                }
            )
        st.dataframe(pd.DataFrame(resumen), hide_index=True, width="stretch")

    st.download_button("Descargar plantilla CSV de ejemplo", EJEMPLO, "plantilla_cast.csv", "text/csv")

    st.divider()
    st.markdown("#### Importar nuevo conjunto o actualizar versión")
    if not puede_editar(area):
        st.info(
            f"Tu rol en **{espacio}** es **{area['role']}** (solo lectura). "
            "Un administrador puede otorgarte permisos de `editor` en la pestaña **Alertas y accesos**."
        )
        return

    archivo = st.file_uploader(
        "Seleccionar archivo CSV o Excel (.xlsx)", type=["csv", "xlsx"], key=f"archivo-{espacio}"
    )
    if archivo is None:
        st.caption("Sube una serie diaria agregada o registros transaccionales individuales por ticket, pedido o lead.")
        return
    try:
        if archivo.name.lower().endswith(".xlsx"):
            libro = pd.ExcelFile(BytesIO(archivo.getvalue()), engine="openpyxl")
            hoja = st.selectbox("Hoja de Excel", libro.sheet_names)
            frame = libro.parse(hoja)
        else:
            contenido = archivo.getvalue()
            try:
                texto = contenido.decode("utf-8-sig")
            except UnicodeDecodeError:
                texto = contenido.decode("cp1252")
            sep = st.selectbox("Separador del CSV", ["Automático", "Coma", "Punto y coma", "Tabulación"])
            seps = {"Automático": None, "Coma": ",", "Punto y coma": ";", "Tabulación": "\t"}
            if sep == "Automático" and all(c not in texto.splitlines()[0] for c in [",", ";", "\t", "|"]):
                frame = pd.read_csv(StringIO(texto), sep=",")
            else:
                frame = pd.read_csv(StringIO(texto), sep=seps[sep], engine="python")
        if frame.empty:
            raise ValueError("El archivo está vacío.")
    except (ValueError, OSError, KeyError, IndexError, BadZipFile, ErrorCSV) as e:
        st.error(f"No se pudo leer el archivo. {e}")
        return

    frame.columns = frame.columns.astype(str)
    with st.expander(f"Vista previa del archivo · {len(frame):,} filas detectadas", expanded=True):
        st.dataframe(frame.head(8), hide_index=True, width="stretch")

    nombre = st.text_input(
        "Nombre del conjunto", value=Path(archivo.name).stem, key=f"nombre-{espacio}-{archivo.file_id}"
    ).strip()
    if nombre in area["datasets"]:
        st.info(
            f"Se creará la versión **v{area['datasets'][nombre]['version'] + 1}** de **{nombre}**, "
            "habilitando la auditoría de precisión contra pronósticos previos en Historial."
        )

    cols = st.columns(2)
    fecha = cols[0].selectbox("Columna de fecha", frame.columns)
    otras = [c for c in frame.columns if c != fecha]
    valor = cols[1].selectbox("Columna de volumen / métrica", otras + [CONTEO])

    with st.expander("Reglas de limpieza y normalización ETL"):
        orden = st.checkbox("Interpretar fechas ambiguas como día/mes (DD/MM/AAAA)", True)
        decimal = st.radio("Separador decimal", ["Punto", "Coma"], horizontal=True)
        operacion = st.radio(
            "Agregación diaria", ["Suma", "Promedio"], horizontal=True, disabled=valor == CONTEO
        )
        huecos = st.selectbox("Imputación de días sin actividad para pronóstico", HUECOS)

    if st.button("Procesar y guardar en Supabase", type="primary", disabled=not nombre):
        try:
            with st.spinner("Ejecutando pipeline ETL y guardando en Supabase..."):
                serie, errores, validas = limpiar(frame, fecha, valor, orden, decimal, operacion == "Suma")
                if not validas:
                    st.dataframe(errores.head(100), hide_index=True)
                    raise ValueError("Ninguna fila contiene fecha y volumen válidos.")
                guardar_datos(
                    area,
                    nombre,
                    archivo.name,
                    serie,
                    errores,
                    validas,
                    len(frame),
                    operacion == "Promedio" and valor != CONTEO,
                    huecos,
                    "Eventos" if valor == CONTEO else valor,
                    frame_crudo=frame,
                    col_fecha=fecha,
                    col_valor=None if valor == CONTEO else valor,
                )
            st.session_state[f"activar-{espacio}"] = nombre
            st.session_state[f"aviso-{espacio}"] = (
                f"Conjunto '{nombre}' almacenado correctamente en Supabase."
            )
            st.rerun()
        except (ValueError, OverflowError) as e:
            registrar(area, "Importación", nombre, "Fallida", str(e))
            st.error(str(e))


def calidad(datos):
    st.subheader("Pipeline ETL y auditoría de calidad")
    tasa = (100 * datos["validas"] / datos["total"]) if datos["total"] else 100.0
    a, b, c, d = st.columns(4)
    a.metric("Registros recibidos", f"{datos['total']:,}")
    b.metric("Registros válidos", f"{datos['validas']:,}", delta=f"{tasa:.1f}% aprobados", delta_color="off")
    c.metric("Filas excluidas", f"{len(datos['errores']):,}")
    d.metric("Huecos temporales", f"{int(datos['serie'].isna().sum()):,} días")
    st.caption(
        f"Origen: **{datos['fuente']}** · Versión **{datos['version']}** · "
        f"Política ante huecos: **{datos['huecos'].lower()}**."
    )

    col_izq, col_der = st.columns([1, 1.4], gap="medium")
    with col_izq:
        st.markdown("**Incidencias detectadas en validación**")
        if not datos["errores"].empty:
            st.dataframe(datos["errores"], hide_index=True, width="stretch")
            st.download_button("Descargar reporte de incidencias", csv(datos["errores"]), "cast_incidencias.csv")
        else:
            st.success("Sin registros rechazados en esta versión.")

    with col_der:
        st.markdown("**Serie diaria consolidada**")
        df_hist = datos["serie"].reset_index()
        df_hist.columns = ["Fecha", datos["unidad"]]
        st.dataframe(df_hist, hide_index=True, width="stretch")
        st.download_button("Descargar serie limpia CSV", csv(df_hist), "cast_historico.csv")


def modelos(area, datos, espacio, vigente):
    st.subheader("Entrenamiento, backtesting y pronósticos")
    ident = (espacio, datos["nombre"])
    pref = st.session_state.setdefault("preferencias", {}).get(ident, (14, AUTO))

    c1, c2, c3 = st.columns([1, 2, 1.1])
    h = c1.selectbox("Horizonte (días)", HORIZONTES, index=HORIZONTES.index(pref[0]), key=f"h-{ident}")
    modelo = c2.selectbox(
        "Estrategia de modelado", [AUTO] + MODELOS, index=([AUTO] + MODELOS).index(pref[1]), key=f"m-{ident}"
    )

    with c3:
        st.write("")
        if puede_editar(area):
            ejecutar_click = st.button("Ejecutar pronóstico", type="primary", use_container_width=True)
        else:
            ejecutar_click = False
            st.button("Solo lectura", disabled=True, use_container_width=True)

    if ejecutar_click:
        try:
            with st.spinner("Evaluando modelos en bloques de validación y verificando alertas..."):
                vigente, alertas_disp = ejecutar(area, espacio, datos, h, modelo)
                st.session_state["preferencias"][ident] = (h, modelo)
            st.success(f"Pronóstico `{vigente['id']}` guardado en Supabase ({vigente['modelo']}).")
            for al in alertas_disp:
                st.warning(
                    f"🔔 Alerta activada: **{al['subject']}** → {al['delivery_status']} ({al['detail']})"
                )
        except ValueError as e:
            registrar(area, "Pronóstico", datos["nombre"], "Fallido", str(e))
            st.error(str(e))

    if vigente:
        st.caption(
            f"Corrida activa `{vigente['id']}` · Modelo ganador: **{vigente['modelo']}** · "
            f"Horizonte: **{vigente['horizonte']} días** · Ejecutado: {vigente['fecha']}"
        )
        st.markdown("**Torneo de modelos (validación cruzada en bloques temporales)**")
        st.dataframe(vigente["metricas"], hide_index=True, width="stretch")
        st.caption(
            f"Backtesting sobre tres ventanas consecutivas de {vigente['ancho']} días. "
            "MAE y RMSE están en unidades del conjunto; WAPE mide el error porcentual ponderado por volumen."
        )
        if vigente["fallos"]:
            st.warning("Modelos descartados por falta de convergencia: " + ", ".join(vigente["fallos"]))

        if vigente.get("validacion") is not None and not vigente["validacion"].empty:
            val = vigente["validacion"].set_index("Fecha")
            st.markdown("**Ajuste en validación histórica (Real vs. Pronóstico backtest)**")
            st.plotly_chart(
                grafica(
                    [
                        ("Real observado", val["Real"], "#1A2027", "solid"),
                        ("Backtest del modelo", val["Pronóstico"], "#A85A3A", "dash"),
                    ],
                    datos["unidad"],
                ),
                width="stretch",
            )

        st.markdown("**Proyección futura con bandas P90**")
        st.plotly_chart(
            grafica(
                [("Pronóstico futuro", vigente["futuro"]["Pronóstico"], "#A85A3A", "solid")],
                datos["unidad"],
                banda=vigente["futuro"],
            ),
            width="stretch",
        )
        resultados(vigente)


def resultados(run):
    st.dataframe(run["futuro"].reset_index(), hide_index=True, width="stretch")
    st.caption("Bandas Inferior y Superior calculadas con el percentil 90 del error absoluto en validación.")
    st.download_button(
        "Exportar pronóstico CSV", csv(run["futuro"].reset_index()), f"cast_{run['id']}.csv", "text/csv"
    )


def vista_alertas_y_accesos(area, espacio):
    tab_alertas, tab_accesos = st.tabs(["🔔 Alertas por correo electrónico", "👥 Miembros y permisos del espacio"])

    client = obtener_cliente_autenticado()
    canal_cod, canal_desc = estado_canal_correo()

    with tab_alertas:
        st.subheader(f"Alertas automáticas de demanda · {espacio}")
        if canal_cod == "simulado":
            st.info(f"📨 **Canal de correo:** {canal_desc}")
        else:
            st.success(f"📨 **Canal de correo:** {canal_desc}")

        nombres_ds = list(area["datasets"].keys())
        if puede_editar(area) and nombres_ds:
            with st.expander("➕ Crear nueva regla de alerta por correo", expanded=False):
                with st.form(f"form_alerta_{espacio}"):
                    ca, cb = st.columns(2)
                    ds_sel = ca.selectbox("Conjunto a monitorear", nombres_ds)
                    nombre_regla = cb.text_input(
                        "Nombre descriptivo", placeholder="Ej. Alerta de pico operativo > 130 unidades"
                    )
                    cc, cd = st.columns([2, 1])
                    tipo_m = cc.selectbox(
                        "Condición de disparo al generar pronóstico",
                        list(TIPOS_METRICA_ALERTA.keys()),
                        format_func=lambda k: TIPOS_METRICA_ALERTA[k],
                    )
                    umbral_val = cd.number_input("Valor umbral", min_value=0.0, value=100.0, step=5.0)
                    correos_txt = st.text_input(
                        "Correos destinatarios (separados por coma)",
                        value=st.session_state.get("auth_session", {}).get("email", ""),
                    )
                    crear_btn = st.form_submit_button("Guardar regla de alerta", type="primary")
                if crear_btn:
                    try:
                        destinatarios = [x.strip() for x in correos_txt.split(",") if x.strip()]
                        crear_regla_alerta_db(
                            client,
                            area["workspace_id"],
                            ds_sel,
                            nombre_regla or f"Alerta {ds_sel}",
                            tipo_m,
                            umbral_val,
                            destinatarios,
                        )
                        area["alert_rules"] = listar_reglas_alerta_db(client, area["workspace_id"])
                        st.success("Regla de alerta creada correctamente.")
                        st.rerun()
                    except Exception as e:
                        st.error(f"No se pudo crear la regla: {e}")

        reglas = area.get("alert_rules") or []
        st.markdown("#### Reglas configuradas en este departamento")
        if not reglas:
            st.caption("Todavía no hay reglas configuradas en este espacio.")
        else:
            tabla_r = pd.DataFrame(
                [
                    {
                        "Estado": "Activa" if r["is_active"] else "Pausada",
                        "Regla": r["rule_name"],
                        "Conjunto": r["dataset_name"],
                        "Condición": f"{TIPOS_METRICA_ALERTA.get(r['metric_type'], r['metric_type'])} {r['threshold']:,.2f}",
                        "Destinatarios": ", ".join(r.get("recipients") or []),
                    }
                    for r in reglas
                ]
            )
            st.dataframe(tabla_r, hide_index=True, width="stretch")

            if puede_editar(area):
                mapa_r = {f"{r['rule_name']} ({r['dataset_name']})": r for r in reglas}
                c_sel, c_b1, c_b2, c_b3 = st.columns([2.4, 1, 1, 1])
                etiqueta_r = c_sel.selectbox(
                    "Acciones sobre regla", list(mapa_r.keys()), key=f"sel_regla_{espacio}"
                )
                regla_obj = mapa_r[etiqueta_r]

                with c_b1:
                    st.write("")
                    if st.button("📨 Probar correo", key=f"test_r_{espacio}", use_container_width=True):
                        ds_obj = area["datasets"].get(regla_obj["dataset_name"])
                        run_obj = next(
                            (x for x in area["runs"] if x["dataset"] == regla_obj["dataset_name"]),
                            None,
                        )
                        if not ds_obj or not run_obj:
                            st.warning("Genera primero un pronóstico para este conjunto antes de probar la alerta.")
                        else:
                            _, val_obs = evaluar_regla_sobre_corrida(regla_obj, run_obj)
                            log_ev = disparar_notificacion_regla_db(
                                client=client,
                                workspace_id=area["workspace_id"],
                                workspace_name=espacio,
                                regla=regla_obj,
                                datos=ds_obj,
                                run=run_obj,
                                valor_observado=val_obs,
                                es_prueba=True,
                            )
                            area["alert_logs"] = listar_historial_alertas_db(client, area["workspace_id"])
                            st.success(f"{log_ev['delivery_status']}: {log_ev['detail']}")

                with c_b2:
                    st.write("")
                    nuevo_est = not regla_obj["is_active"]
                    txt_est = "Activar" if nuevo_est else "Pausar"
                    if st.button(txt_est, key=f"tog_r_{espacio}", use_container_width=True):
                        cambiar_estado_regla_db(client, regla_obj["rule_id"], nuevo_est)
                        area["alert_rules"] = listar_reglas_alerta_db(client, area["workspace_id"])
                        st.rerun()

                with c_b3:
                    st.write("")
                    if st.button("Eliminar", key=f"del_r_{espacio}", use_container_width=True):
                        eliminar_regla_alerta_db(client, regla_obj["rule_id"])
                        area["alert_rules"] = listar_reglas_alerta_db(client, area["workspace_id"])
                        st.rerun()

        st.divider()
        st.markdown("#### Bitácora de notificaciones enviadas")
        logs_al = area.get("alert_logs") or []
        if not logs_al:
            st.caption("No se han disparado alertas todavía en este departamento.")
        else:
            st.dataframe(
                pd.DataFrame(
                    [
                        {
                            "Fecha": lg["created_at"][:19].replace("T", " "),
                            "Estado": lg["delivery_status"],
                            "Asunto": lg["subject"],
                            "Conjunto": lg["dataset_name"],
                            "Valor": f"{(lg['observed_value'] or 0):,.2f}",
                            "Umbral": f"{(lg['threshold'] or 0):,.2f}",
                            "Destinatarios": ", ".join(lg.get("recipients") or []),
                            "Detalle": lg.get("detail") or "",
                        }
                        for lg in logs_al
                    ]
                ),
                hide_index=True,
                width="stretch",
            )

    with tab_accesos:
        st.subheader(f"Control de acceso basado en roles (RBAC) · {espacio}")
        st.caption(
            "Permisos por rol: **viewer** (lectura y descargas), **editor** (importar datos, pronosticar y crear alertas), "
            "**admin** (gestión completa de usuarios y roles del departamento)."
        )

        miembros = listar_miembros_workspace(client, area["workspace_id"])
        if miembros:
            st.dataframe(
                pd.DataFrame(
                    [
                        {
                            "Correo electrónico": m.get("email") or m.get("user_id"),
                            "Rol asignado": m["role"].upper(),
                            "Alta en el espacio": str(m.get("created_at", ""))[:10],
                            "UID": m["user_id"],
                        }
                        for m in miembros
                    ]
                ),
                hide_index=True,
                width="stretch",
            )

        if not es_admin(area):
            st.info("Solo los usuarios con rol `admin` en este departamento pueden modificar permisos.")
        else:
            st.markdown("#### Asignar o actualizar rol por correo electrónico")
            with st.form(f"form_rol_{espacio}"):
                c1, c2, c3 = st.columns([2.6, 1.2, 1.1])
                email_input = c1.text_input(
                    "Correo del usuario registrado en Cast", placeholder="usuario@empresa.com"
                )
                rol_input = c2.selectbox("Rol en el departamento", ["viewer", "editor", "admin"])
                guardar_rol = c3.form_submit_button("Asignar rol", type="primary", use_container_width=True)
            if guardar_rol:
                try:
                    asignar_rol_por_email_workspace(client, area["workspace_id"], email_input, rol_input)
                    st.success(f"Permiso `{rol_input}` actualizado para `{email_input.strip()}`.")
                    st.rerun()
                except Exception as e:
                    st.error(f"No se pudo asignar el rol: {e}")

            if len(miembros) > 1:
                mapa_m = {
                    f"{m.get('email') or m['user_id']} ({m['role']})": m["member_id"]
                    for m in miembros
                }
                c_rm1, c_rm2 = st.columns([3, 1])
                elegido_m = c_rm1.selectbox("Revocar acceso a miembro", list(mapa_m.keys()), key=f"del_m_{espacio}")
                with c_rm2:
                    st.write("")
                    if st.button("Quitar acceso", key=f"btn_del_m_{espacio}", use_container_width=True):
                        try:
                            eliminar_miembro_workspace(client, mapa_m[elegido_m])
                            st.success("Acceso revocado.")
                            st.rerun()
                        except Exception as e:
                            st.error(f"No se pudo revocar el acceso: {e}")


def historial(area):
    st.subheader("Auditoría de ejecuciones y contraste Pronóstico vs. Real")
    filtro = st.selectbox("Filtrar por conjunto", ["Todo el departamento"] + list(area["datasets"]))
    eventos = [e for e in area["eventos"] if filtro == "Todo el departamento" or e["Conjunto"] == filtro]
    if not eventos:
        st.info("Todavía no hay eventos registrados en este departamento.")
        return
    st.dataframe(pd.DataFrame(eventos), hide_index=True, width="stretch")

    runs = [r for r in area["runs"] if filtro == "Todo el departamento" or r["dataset"] == filtro]
    if not runs:
        return

    st.divider()
    st.markdown("#### Evaluación ex-post (Pronóstico histórico frente a datos reales posteriores)")
    por_id = {r["id"]: r for r in runs}
    etiquetas = {
        r["id"]: f"{r['dataset']} · v{r['version']} · {r['modelo']} · {r['horizonte']}d · Corte {r['corte']:%d/%m/%Y} ({r['id']})"
        for r in runs
    }
    elegido = st.selectbox("Seleccionar corrida histórica para auditar", list(por_id), format_func=etiquetas.get)
    run = por_id[elegido]

    # Compara contra la versión más reciente disponible del mismo dataset
    ds_actual = area["datasets"].get(run["dataset"])
    real = ds_actual["serie"] if ds_actual else pd.Series(dtype=float)
    comp = run["futuro"][["Pronóstico", "Inferior", "Superior"]].join(real.rename("Real")).dropna(subset=["Real"])

    if comp.empty:
        st.info(
            "Aún no hay observaciones reales posteriores a la fecha de corte de este pronóstico. "
            "(Tip: en **Operaciones → Tickets Mesa de Ayuda TI**, selecciona la corrida `v1` para ver la comparación real contra `v2`)."
        )
    else:
        error = (comp["Real"] - comp["Pronóstico"]).abs()
        total = comp["Real"].abs().sum()
        dentro_banda = ((comp["Real"] >= comp["Inferior"]) & (comp["Real"] <= comp["Superior"])).mean() * 100

        a, b, c, d = st.columns(4)
        a.metric("Días auditados", f"{len(comp)}")
        b.metric("MAE real observado", f"{error.mean():,.2f}")
        c.metric("WAPE real observado", f"{100 * error.sum() / total:.1f}%" if total else "0.0%")
        d.metric("Cobertura banda P90", f"{dentro_banda:.0f}%")

        st.plotly_chart(
            grafica(
                [
                    ("Resultado real (v actual)", comp["Real"], "#1A2027", "solid"),
                    (f"Pronóstico guardado (v{run['version']})", comp["Pronóstico"], "#A85A3A", "dash"),
                ],
                ds_actual["unidad"] if ds_actual else "Volumen",
                banda=comp,
            ),
            width="stretch",
        )
        st.dataframe(comp.reset_index(), hide_index=True, width="stretch")

    with st.expander("Tabla completa de valores pronosticados en esta corrida"):
        resultados(run)


def vista_asistente_pm(espacio, datos, vigente):
    st.markdown("### Asistente Ejecutivo PM & Forecasting")
    st.caption("Consultoría interactiva conectada al contexto actual de tu departamento.")

    contexto_vivo = ""
    if datos is not None:
        s_limpia = datos["serie"].dropna()
        ult = f"{s_limpia.iloc[-1]:,.2f}" if not s_limpia.empty else "N/A"
        mod_txt = (
            f"Modelo activo: {vigente['modelo']} (horizonte {vigente['horizonte']} días, total proyectado {vigente['futuro']['Pronóstico'].sum():,.1f} {datos['unidad']})."
            if vigente and not vigente["futuro"].empty
            else "Sin corrida de pronóstico activa."
        )
        contexto_vivo = (
            f"[Contexto actual en Cast: Departamento={espacio}, Conjunto='{datos['nombre']}', "
            f"Unidad={datos['unidad']}, Días válidos={datos['serie'].count()}, Último cierre={ult}. {mod_txt}]\n\n"
        )

    saludo_inicial = {
        "role": "assistant",
        "content": (
            f"Asistente de **Gestión de Proyectos y Forecasting** activo para **{espacio}**. "
            "Puedo ayudarte a interpretar el pronóstico del conjunto seleccionado, dimensionar capacidad operativa, "
            "gestionar riesgos en Sprints o elegir entre modelos de series temporales."
        ),
    }
    mensajes = st.session_state.setdefault("pm_historial", [saludo_inicial])

    _, col_btn = st.columns([8, 1.2])
    with col_btn:
        if st.button("Limpiar chat", key="pm-limpiar", use_container_width=True):
            st.session_state["pm_historial"] = [saludo_inicial]
            st.rerun()

    if len(mensajes) == 1:
        sugerencias = [
            f"¿Qué riesgos operativos ves en el pronóstico actual de {espacio}?",
            "¿Cuándo conviene Holt amortiguado frente a estacionalidad semanal?",
            "¿Cómo mitigar un pico de demanda inesperado a mitad de un Sprint?",
        ]
        cols = st.columns(len(sugerencias))
        for i, sug in enumerate(sugerencias):
            if cols[i].button(sug, key=f"pm-sug-{i}", use_container_width=True):
                st.session_state["pm_prompt_pendiente"] = sug

    for m in mensajes:
        with st.chat_message(m["role"]):
            st.markdown(m["content"])

    prompt = st.chat_input("Pregunta sobre tu pronóstico actual, capacidad, Scrum, WAPE o riesgos...")
    if "pm_prompt_pendiente" in st.session_state and not prompt:
        prompt = st.session_state.pop("pm_prompt_pendiente")

    if prompt:
        mensajes.append({"role": "user", "content": prompt})
        with st.chat_message("user"):
            st.markdown(prompt)
        try:
            with st.spinner("Analizando contexto y generando recomendación..."):
                respuesta = responder_pm(contexto_vivo + prompt, mensajes[:-1])
        except Exception as e:
            respuesta = f"No se pudo completar la consulta: {e}"
        mensajes.append({"role": "assistant", "content": respuesta})
        with st.chat_message("assistant"):
            st.markdown(respuesta)


# ============================================================================
# INICIALIZACIÓN Y LAYOUT GLOBAL
# ============================================================================
aplicar_estilos()

if not st.session_state.get("auth_session"):
    vista_login()
    st.stop()

sesion_usuario = st.session_state["auth_session"]

if "cast_local_areas" not in st.session_state:
    with st.spinner("Sincronizando espacios, series históricas y permisos desde Supabase..."):
        sincronizar_desde_supabase()

areas_disponibles = list(st.session_state.cast_local_areas.keys())

with st.sidebar:
    st.markdown("<div class='pm-eyebrow'>DEMAND & PM SUITE</div>", unsafe_allow_html=True)
    st.markdown("## Cast")

    if not areas_disponibles:
        st.markdown(
            f"""
            <div class="user-card">
                <div style="font-size:0.8rem; font-weight:600;">{sesion_usuario.get('email', '')}</div>
                <div style="font-size:0.74rem; color:#646C75; margin-top:4px;">Sin espacios asignados</div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        c_s1, c_s2 = st.columns(2)
        if c_s1.button("🔄 Sincronizar", use_container_width=True):
            sincronizar_desde_supabase()
            st.rerun()
        if c_s2.button("Salir", use_container_width=True):
            cerrar_sesion_auth()
            st.rerun()
        st.warning("Pide a un administrador que asigne tu correo a un departamento.")
        st.stop()

    espacio = st.selectbox("Departamento", areas_disponibles)
    area = st.session_state.cast_local_areas[espacio]
    rol_actual = area.get("role", "viewer")

    st.markdown(
        f"""
        <div class="user-card">
            <div style="font-size:0.79rem; font-weight:600; word-break:break-all; margin-bottom:6px;">
                {sesion_usuario.get('email', '')}
            </div>
            <div style="display:flex; align-items:center; justify-content:space-between;">
                <span style="font-size:0.73rem; color:#5E6670;">Rol en {espacio}:</span>
                {_badge_rol_html(rol_actual)}
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    col_sync, col_out = st.columns([1.25, 1])
    if col_sync.button(
        "🔄 Sincronizar",
        key="btn_sync_sb",
        use_container_width=True,
        help="Recargar datos frescos desde Supabase",
    ):
        with st.spinner("Actualizando..."):
            sincronizar_desde_supabase()
        st.toast("Datos sincronizados con Supabase", icon="✅")
        st.rerun()
    if col_out.button("Salir", key="btn_logout", use_container_width=True):
        cerrar_sesion_auth()
        st.rerun()

    st.divider()
    ds_key = f"conjunto-{espacio}"
    activar = st.session_state.pop(f"activar-{espacio}", None)
    if activar:
        st.session_state[ds_key] = activar
    nombres = list(area["datasets"])
    nombre = st.selectbox(
        "Conjunto de datos activo", nombres, key=ds_key, placeholder="Sin conjuntos", disabled=not nombres
    )

    if nombre and nombre in area["datasets"]:
        d_sel = area["datasets"][nombre]
        st.caption(
            f"**Versión:** v{d_sel['version']} · **Unidad:** {d_sel['unidad']}  \n"
            f"**Días válidos:** {d_sel['serie'].count():,} · **Alertas:** "
            f"{sum(1 for r in area.get('alert_rules', []) if r.get('is_active') and r.get('dataset_name') == nombre)}"
        )

    st.divider()
    st.caption("Persistencia cloud: **Supabase PostgreSQL + RLS**")

pagina_seleccionada = st.segmented_control(
    "Navegación",
    PAGINAS,
    default=PAGINAS[0],
    key="nav_top",
    label_visibility="collapsed",
)
pagina = pagina_seleccionada or PAGINAS[0]

banner_superior(
    espacio=espacio,
    descripcion=area.get("description", ""),
    rol=rol_actual,
    pagina=pagina,
    sync_hora=st.session_state.get("cast_last_sync", hora_corta()),
)

if aviso := st.session_state.pop(f"aviso-{espacio}", None):
    st.success(aviso)

datos = area["datasets"].get(nombre)
vigente = (
    next((r for r in area["runs"] if r["dataset"] == nombre and r["version"] == datos["version"]), None)
    if datos is not None
    else None
)

if pagina == "Fuentes y datos":
    vista_datos(area, espacio)
elif pagina == "Alertas y accesos":
    vista_alertas_y_accesos(area, espacio)
elif pagina == "Asistente PM":
    vista_asistente_pm(espacio, datos, vigente)
elif pagina == "Historial":
    historial(area)
elif datos is None:
    st.subheader(pagina)
    st.info("Este departamento no tiene conjuntos activos. Ve a **Fuentes y datos** para importar un archivo.")
elif pagina == "Dashboard":
    dashboard(datos, vigente, area)
elif pagina == "Calidad ETL":
    calidad(datos)
else:
    modelos(area, datos, espacio, vigente)