from csv import Error as ErrorCSV
from datetime import datetime, timezone
from io import BytesIO, StringIO
from pathlib import Path
from zipfile import BadZipFile

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from asistente_pm import responder_pm
from db_supabase import (
    asignar_rol_por_email_workspace,
    cargar_estado_usuario,
    cerrar_sesion_auth,
    eliminar_miembro_workspace,
    guardar_dataset_db,
    guardar_pronostico_db,
    iniciar_sesion_email,
    listar_miembros_workspace,
    obtener_cliente_autenticado,
    registrar_evento_db,
)
from motor import AUTO, CONTEO, HORIZONTES, MODELOS, agrupar, limpiar, pronosticar

st.set_page_config(
    page_title="Cast · Demanda & PM",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="expanded",
)

PAGINAS = [
    "Dashboard",
    "Fuentes y conjuntos de datos",
    "Pipeline y calidad",
    "Modelos y pronósticos",
    "Asistente PM",
    "Historial",
]
_RUTA_EJEMPLO = Path(__file__).parent / "ejemplo_tickets.csv"
EJEMPLO = _RUTA_EJEMPLO.read_bytes() if _RUTA_EJEMPLO.exists() else None
HUECOS = ["Repetir último valor", "Usar cero"]


def aplicar_estilos():
    st.markdown(
        """
        <style>
            @import url('https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@500;600&family=Plus+Jakarta+Sans:wght@400;500;600;700&display=swap');

            html, body, [class*="css"] {
                font-family: 'Plus Jakarta Sans', -apple-system, BlinkMacSystemFont, sans-serif;
                color: #1E242B;
            }

            .stApp {
                background-color: #F5F4F0;
            }

            section[data-testid="stSidebar"] {
                background-color: #FCFBF9;
                border-right: 1px solid #E2DFD7;
            }

            section[data-testid="stSidebar"] .block-container {
                padding-top: 1.6rem;
                padding-bottom: 1.5rem;
            }

            div[data-testid="stMetric"] {
                background-color: #FCFBF9;
                border: 1px solid #E2DFD7;
                border-radius: 10px;
                padding: 16px 20px;
                box-shadow: none;
            }

            div[data-testid="stMetricLabel"] {
                color: #646C75;
                font-size: 0.74rem;
                font-weight: 600;
                text-transform: uppercase;
                letter-spacing: 0.08em;
            }

            div[data-testid="stMetricValue"] {
                font-family: 'JetBrains Mono', monospace;
                color: #1E242B;
                font-size: 1.55rem;
                font-weight: 600;
            }

            div[data-testid="stPlotlyChart"],
            div[data-testid="stDataFrame"] {
                background-color: #FCFBF9;
                border: 1px solid #E2DFD7;
                border-radius: 10px;
                padding: 10px 14px;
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
                color: #1E242B;
            }

            button[kind="secondary"]:hover {
                border-color: #A85A3A;
                color: #A85A3A;
            }

            .pm-header-bar {
                display: flex;
                align-items: center;
                justify-content: space-between;
                background-color: #FCFBF9;
                border: 1px solid #E2DFD7;
                border-left: 4px solid #A85A3A;
                border-radius: 10px;
                padding: 12px 20px;
                margin-bottom: 12px;
            }

            .pm-eyebrow {
                font-family: 'JetBrains Mono', monospace;
                font-size: 0.72rem;
                font-weight: 600;
                letter-spacing: 0.08em;
                color: #A85A3A;
                text-transform: uppercase;
            }

            .pm-breadcrumb {
                color: #1E242B;
                font-size: 0.92rem;
                font-weight: 600;
                margin-left: 10px;
            }

            .pm-meta {
                color: #646C75;
                font-size: 0.82rem;
            }

            div[data-testid="stSegmentedControl"] {
                background-color: #FCFBF9;
                border: 1px solid #E2DFD7;
                border-radius: 10px;
                padding: 4px;
                margin-bottom: 18px;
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


def banner_superior(espacio: str, rol: str, pagina: str):
    st.markdown(
        f"""
        <div class="pm-header-bar">
            <div>
                <span class="pm-eyebrow">{espacio.upper()} · {rol.upper()}</span>
                <span class="pm-breadcrumb">/ {pagina}</span>
            </div>
            <div class="pm-meta">Cast · Planificación y Control</div>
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
    return datos


def ejecutar(area, datos, h, modelo):
    client = obtener_cliente_autenticado()
    resultado = pronosticar(datos["serie"], h, modelo, datos["huecos"])
    run_guardado = guardar_pronostico_db(client, area["workspace_id"], datos, h, modelo, resultado)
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
    return run_guardado


def vista_login():
    _, col_centro, _ = st.columns([1, 1.3, 1])
    with col_centro:
        st.markdown("<div class='pm-eyebrow'>CAST · ACCESO SEGURO</div>", unsafe_allow_html=True)
        st.markdown("## Iniciar sesión")
        st.caption("Ingresa con tu cuenta de Supabase para acceder a tus espacios y roles asignados.")
        with st.form("form_login_cast"):
            email = st.text_input("Correo electrónico", placeholder="usuario@empresa.com")
            password = st.text_input("Contraseña", type="password", placeholder="••••••••")
            enviado = st.form_submit_button("Entrar", type="primary", use_container_width=True)
        if enviado:
            try:
                with st.spinner("Autenticando..."):
                    sesion = iniciar_sesion_email(email, password)
                st.session_state["auth_session"] = sesion
                st.session_state.pop("cast_local_areas", None)
                st.rerun()
            except Exception as e:
                st.error(f"Error al iniciar sesión: {e}")


def csv(df):
    return df.to_csv(index=False).encode("utf-8-sig")


def grafica(lineas, titulo_y):
    fig = go.Figure()
    for nombre, serie, color, estilo in lineas:
        fig.add_scatter(
            x=serie.index,
            y=serie,
            name=nombre,
            mode="lines+markers" if len(serie) <= 30 else "lines",
            line=dict(color=color, width=2.4, dash=estilo),
            marker=dict(size=5, line=dict(width=1, color="#FCFBF9")),
            hovertemplate="%{x|%d/%m/%Y}<br><b>%{y:,.2f}</b><extra>%{fullData.name}</extra>",
        )
    fig.update_layout(
        height=365,
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="Plus Jakarta Sans, sans-serif", color="#1E242B"),
        margin=dict(l=10, r=12, t=12, b=14),
        hovermode="x unified",
        legend=dict(orientation="h", y=-0.16, x=0),
        xaxis=dict(showgrid=False, linecolor="#D6D1C7", tickfont=dict(color="#646C75")),
        yaxis=dict(
            title=titulo_y,
            gridcolor="#EAE7E1",
            zerolinecolor="#D6D1C7",
            tickfont=dict(color="#646C75"),
        ),
    )
    return fig


def vista_datos(area, espacio):
    st.subheader("Fuentes y conjuntos de datos")
    if area["datasets"]:
        st.dataframe(
            pd.DataFrame([
                {
                    "Conjunto": d["nombre"],
                    "Fuente": d["fuente"],
                    "Versión": d["version"],
                    "Filas válidas": d["validas"],
                }
                for d in area["datasets"].values()
            ]),
            hide_index=True,
            width="stretch",
        )
    if EJEMPLO is not None:
        st.download_button("Descargar plantilla CSV", EJEMPLO, "plantilla_cast.csv", "text/csv")

    if not puede_editar(area):
        st.info(
            f"Tu rol en **{espacio}** es **{area['role']}** (solo lectura). "
            "Solicita rol `editor` o `admin` para importar archivos."
        )
        return

    archivo = st.file_uploader("Subir archivo local", type=["csv", "xlsx"], key=f"archivo-{espacio}")
    if archivo is None:
        st.caption("Carga un historial con fecha y volumen, o un registro por ticket, lead o pedido.")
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
    with st.expander(f"Vista previa · {len(frame):,} filas", expanded=True):
        st.dataframe(frame.head(8), hide_index=True, width="stretch")
    nombre = st.text_input(
        "Nombre del conjunto", value=Path(archivo.name).stem, key=f"nombre-{espacio}-{archivo.file_id}"
    ).strip()
    if nombre in area["datasets"]:
        st.info("La importación guardará una nueva versión. Incluye el historial completo y los resultados reales nuevos.")
    cols = st.columns(2)
    fecha = cols[0].selectbox("Columna de fecha", frame.columns)
    otras = [c for c in frame.columns if c != fecha]
    valor = cols[1].selectbox("Volumen", otras + [CONTEO])
    with st.expander("Formato y reglas de limpieza"):
        orden = st.checkbox("Interpretar fechas ambiguas como día/mes", True)
        decimal = st.radio("Separador decimal", ["Punto", "Coma"], horizontal=True)
        operacion = st.radio(
            "Combinar valores del mismo día", ["Suma", "Promedio"], horizontal=True, disabled=valor == CONTEO
        )
        huecos = st.selectbox("Días sin registros para el pronóstico", HUECOS)
        st.caption(
            "Las filas con fecha inválida o volumen negativo o vacío quedan en el reporte de calidad. "
            "Varias filas del mismo día pueden representar eventos distintos."
        )
    if st.button("Importar conjunto", type="primary", disabled=not nombre):
        try:
            serie, errores, validas = limpiar(frame, fecha, valor, orden, decimal, operacion == "Suma")
            if not validas:
                st.dataframe(errores.head(100), hide_index=True)
                raise ValueError("Ninguna fila tiene fecha y volumen válidos.")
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
                f"{nombre} importado. Abre Modelos y pronósticos para generar su proyección."
            )
            st.rerun()
        except (ValueError, OverflowError) as e:
            registrar(area, "Importación", nombre, "Fallida", str(e))
            st.error(str(e))


def calidad(datos):
    st.subheader("Pipeline y calidad de datos")
    a, b, c, d = st.columns(4)
    a.metric("Filas recibidas", datos["total"])
    b.metric("Filas válidas", datos["validas"])
    c.metric("Filas excluidas", len(datos["errores"]))
    d.metric("Días sin registros", int(datos["serie"].isna().sum()))
    st.caption(
        f"{datos['fuente']} · Versión {datos['version']} · Tratamiento de días vacíos: {datos['huecos'].lower()}."
    )
    if not datos["errores"].empty:
        st.markdown("**Registros excluidos**")
        st.dataframe(datos["errores"], hide_index=True, width="stretch")
        st.download_button("Descargar incidencias", csv(datos["errores"]), "cast_incidencias.csv")
    st.markdown("**Historial procesado**")
    st.dataframe(datos["serie"].reset_index(), hide_index=True, width="stretch")
    st.download_button("Descargar historial limpio", csv(datos["serie"].reset_index()), "cast_historico.csv")


def modelos(area, datos, espacio, vigente):
    st.subheader("Modelos y pronósticos")
    ident = (espacio, datos["nombre"])
    pref = st.session_state.setdefault("preferencias", {}).get(ident, (14, AUTO))
    a, b = st.columns([1, 2])
    h = a.selectbox("Horizonte en días", HORIZONTES, index=HORIZONTES.index(pref[0]), key=f"h-{ident}")
    modelo = b.selectbox("Modelo", [AUTO] + MODELOS, index=([AUTO] + MODELOS).index(pref[1]), key=f"m-{ident}")

    if puede_editar(area):
        if st.button("Generar pronóstico", type="primary"):
            try:
                vigente = ejecutar(area, datos, h, modelo)
                st.session_state["preferencias"][ident] = (h, modelo)
                st.success(f"Pronóstico guardado en Supabase · {vigente['id']}")
            except ValueError as e:
                registrar(area, "Pronóstico", datos["nombre"], "Fallido", str(e))
                st.error(str(e))
    else:
        st.caption(
            f"Modo lectura ({area['role']}): puedes consultar resultados guardados, pero no ejecutar nuevas corridas."
        )

    if vigente:
        st.caption(f"Resultado guardado · {vigente['modelo']} · {vigente['horizonte']} días · {vigente['fecha']}")
        st.dataframe(vigente["metricas"], hide_index=True, width="stretch")
        st.caption(
            f"Validación con tres bloques consecutivos de {vigente['ancho']} días. MAE se expresa en unidades de volumen. "
            "WAPE es el error absoluto total dividido entre el volumen real total y queda vacío si ese volumen es cero."
        )
        if vigente["fallos"]:
            st.warning("Modelos sin ajuste válido: " + ", ".join(vigente["fallos"]))
        if vigente.get("validacion") is not None and not vigente["validacion"].empty:
            val = vigente["validacion"].set_index("Fecha")
            st.markdown("**Validación histórica del modelo elegido**")
            st.plotly_chart(
                grafica(
                    [("Real", val.Real, "#1E242B", "solid"), ("Pronóstico", val["Pronóstico"], "#A85A3A", "dash")],
                    datos["unidad"],
                ),
                width="stretch",
            )
        resultados(vigente)


def resultados(run):
    st.dataframe(run["futuro"].reset_index(), hide_index=True, width="stretch")
    st.caption("Los límites son una referencia empírica basada en el percentil 90 del error absoluto de validación.")
    st.download_button("Descargar pronóstico CSV", csv(run["futuro"].reset_index()), f"cast_{run['id']}.csv", "text/csv")


def dashboard(datos, run):
    st.markdown(f"### {datos['nombre']}")
    col_ctrl, col_info = st.columns([2, 3])
    with col_ctrl:
        semanal = st.radio("Vista del dashboard", ["Diaria", "Semanal"], horizontal=True) == "Semanal"
    with col_info:
        if run:
            st.caption(
                f"Modelo: **{run['modelo']}** · Horizonte: **{run['horizonte']} días** · Corte: **{run['corte']:%d/%m/%Y}**"
            )
        else:
            st.info("Abre Modelos y pronósticos para generar el primer resultado de esta versión.")

    hist = agrupar(datos["serie"], semanal, datos["promedio"])
    a, b, c = st.columns(3)
    a.metric(
        "Último día observado",
        f"{datos['serie'].dropna().iloc[-1]:,.2f}" if not datos["serie"].dropna().empty else "Sin datos",
    )
    b.metric("Días con datos", f"{datos['serie'].count():,}")
    c.metric(
        "Demanda prevista" if not datos["promedio"] else "Promedio previsto",
        (
            f"{(run['futuro']['Pronóstico'].mean() if datos['promedio'] else run['futuro']['Pronóstico'].sum()):,.1f}"
            if run and not run["futuro"].empty
            else "Pendiente"
        ),
    )

    lineas = [("Histórico", hist, "#1E242B", "solid")]
    if run and not run["futuro"].empty:
        proy = agrupar(run["futuro"]["Pronóstico"], semanal, datos["promedio"])
        lineas.append(("Pronóstico", proy, "#A85A3A", "dash"))
    st.plotly_chart(grafica(lineas, datos["unidad"]), width="stretch")
    if semanal:
        st.caption(
            "Semana de lunes a domingo. Histórico y pronóstico se agrupan por separado e incluyen solo los días que "
            "corresponden a cada tramo."
        )
    if run and not run["futuro"].empty:
        with st.expander("Ver valores del pronóstico"):
            resultados(run)


def historial(area):
    st.subheader("Historial de ejecuciones")
    filtro = st.selectbox("Mostrar ejecuciones de", ["Todo el departamento"] + list(area["datasets"]))
    eventos = [e for e in area["eventos"] if filtro == "Todo el departamento" or e["Conjunto"] == filtro]
    if not eventos:
        st.info("Todavía no hay ejecuciones en este departamento.")
        return
    st.dataframe(pd.DataFrame(eventos), hide_index=True, width="stretch")
    runs = [r for r in area["runs"] if filtro == "Todo el departamento" or r["dataset"] == filtro]
    if not runs:
        return
    por_id = {r["id"]: r for r in runs}
    etiquetas = {
        r["id"]: f"{r['dataset']} · v{r['version']} · {r['modelo']} · {r['horizonte']} días · {r['id']}"
        for r in runs
    }
    elegido = st.selectbox("Consultar un pronóstico guardado", list(por_id), format_func=etiquetas.get)
    run = por_id[elegido]
    real = area["datasets"][run["dataset"]]["serie"]
    comp = run["futuro"][["Pronóstico"]].join(real.rename("Real")).dropna()
    if comp.empty:
        st.info("Para comparar contra resultados reales, importa el historial actualizado bajo el mismo nombre de conjunto.")
    else:
        error = (comp.Real - comp["Pronóstico"]).abs()
        total = comp.Real.abs().sum()
        st.markdown("**Pronóstico guardado frente a los resultados reales**")
        a, b, c = st.columns(3)
        a.metric("Días comparables", len(comp))
        b.metric("MAE observado", f"{error.mean():,.2f}")
        c.metric("WAPE observado", f"{100 * error.sum() / total:.1f} %" if total else "Sin volumen")
        st.dataframe(comp.reset_index(), hide_index=True, width="stretch")
    resultados(run)


def panel_admin_miembros(area, espacio):
    st.markdown("### Gestión de roles del espacio")
    st.caption(
        f"Asigna o actualiza roles (`admin`, `editor`, `viewer`) para **{espacio}** "
        "usando el correo electrónico del usuario registrado en Supabase."
    )
    client = obtener_cliente_autenticado()
    with st.form(f"form_rol_{espacio}"):
        c1, c2, c3 = st.columns([3, 1.5, 1])
        email_input = c1.text_input("Correo electrónico", placeholder="companero@empresa.com")
        rol_input = c2.selectbox("Rol", ["viewer", "editor", "admin"])
        guardar_rol = c3.form_submit_button("Guardar rol", type="primary", use_container_width=True)
    if guardar_rol:
        try:
            uid_asignado = asignar_rol_por_email_workspace(client, area["workspace_id"], email_input, rol_input)
            st.success(f"Rol `{rol_input}` asignado a `{email_input.strip()}` (UID: {uid_asignado}).")
            st.rerun()
        except Exception as e:
            st.error(f"No se pudo guardar el rol: {e}")

    miembros = listar_miembros_workspace(client, area["workspace_id"])
    if miembros:
        st.dataframe(pd.DataFrame(miembros), hide_index=True, width="stretch")
        ids_map = {f"{m['user_id']} ({m['role']})": m["member_id"] for m in miembros}
        elegido_m = st.selectbox("Quitar acceso a miembro", list(ids_map.keys()), key=f"del_m_{espacio}")
        if st.button("Eliminar miembro", key=f"btn_del_m_{espacio}"):
            try:
                eliminar_miembro_workspace(client, ids_map[elegido_m])
                st.success("Miembro eliminado del espacio.")
                st.rerun()
            except Exception as e:
                st.error(f"No se pudo eliminar: {e}")


def vista_asistente_pm():
    st.markdown("### Asistente PM")
    st.caption("Administración de proyectos, marcos ágiles, cronogramas, riesgos y modelos de pronóstico.")

    saludo_inicial = {
        "role": "assistant",
        "content": (
            "Asistente de **Administración de Proyectos y Forecasting** listo. "
            "Puedes consultar sobre Scrum, cronogramas, ruta crítica, gestión de riesgos, alcance o técnicas "
            "como media móvil, estacionalidad semanal, Holt amortiguado y métricas MAE, RMSE y WAPE."
        ),
    }
    mensajes = st.session_state.setdefault("pm_historial", [saludo_inicial])

    _, col_btn = st.columns([8, 1])
    with col_btn:
        if st.button("Limpiar", key="pm-limpiar"):
            st.session_state["pm_historial"] = [saludo_inicial]
            st.rerun()

    if len(mensajes) == 1:
        sugerencias = [
            "¿Cuándo conviene Holt amortiguado frente a estacionalidad semanal?",
            "¿Cómo manejar un cambio de alcance a mitad de un Sprint?",
            "¿Qué es la ruta crítica y cómo afecta un retraso?",
        ]
        cols = st.columns(len(sugerencias))
        for i, sug in enumerate(sugerencias):
            if cols[i].button(sug, key=f"pm-sug-{i}", use_container_width=True):
                st.session_state["pm_prompt_pendiente"] = sug

    for m in mensajes:
        with st.chat_message(m["role"]):
            st.markdown(m["content"])

    prompt = st.chat_input("Escribe tu consulta...")
    if "pm_prompt_pendiente" in st.session_state and not prompt:
        prompt = st.session_state.pop("pm_prompt_pendiente")

    if prompt:
        mensajes.append({"role": "user", "content": prompt})
        with st.chat_message("user"):
            st.markdown(prompt)
        try:
            with st.spinner("Procesando consulta..."):
                respuesta = responder_pm(prompt, mensajes[:-1])
        except Exception as e:
            respuesta = f"No se pudo completar la consulta: {e}"
        mensajes.append({"role": "assistant", "content": respuesta})
        with st.chat_message("assistant"):
            st.markdown(respuesta)


aplicar_estilos()

if not st.session_state.get("auth_session"):
    vista_login()
    st.stop()

sesion_usuario = st.session_state["auth_session"]
cliente_auth = obtener_cliente_autenticado(
    sesion_usuario.get("access_token"),
    sesion_usuario.get("refresh_token"),
)

if "cast_local_areas" not in st.session_state:
    with st.spinner("Cargando espacios, datos y permisos..."):
        st.session_state.cast_local_areas = cargar_estado_usuario(cliente_auth, sesion_usuario["user_id"])

areas_disponibles = list(st.session_state.cast_local_areas.keys())

with st.sidebar:
    st.markdown("<div class='pm-eyebrow'>SISTEMA DE ANÁLISIS</div>", unsafe_allow_html=True)
    st.markdown("## Cast")
    st.caption(f"Sesión: {sesion_usuario.get('email', '')}")
    if st.button("Cerrar sesión", key="btn_logout", use_container_width=True):
        cerrar_sesion_auth()
        st.rerun()
    st.divider()

    if not areas_disponibles:
        st.warning("No tienes espacios asignados en `workspace_members`.")
        st.stop()

    espacio = st.selectbox("Espacio de trabajo", areas_disponibles)
    area = st.session_state.cast_local_areas[espacio]
    st.caption(f"Rol activo: **{area.get('role', 'viewer')}**")

    ds_key = f"conjunto-{espacio}"
    activar = st.session_state.pop(f"activar-{espacio}", None)
    if activar:
        st.session_state[ds_key] = activar
    nombres = list(area["datasets"])
    nombre = st.selectbox("Conjunto activo", nombres, key=ds_key, placeholder="Sin conjuntos", disabled=not nombres)
    st.divider()
    st.caption("Supabase Auth + RLS por rol.")

pagina_seleccionada = st.segmented_control(
    "Sección",
    PAGINAS,
    default=PAGINAS[0],
    key="nav_top",
    label_visibility="collapsed",
)
pagina = pagina_seleccionada or PAGINAS[0]

banner_superior(espacio, area.get("role", "viewer"), pagina)

if aviso := st.session_state.pop(f"aviso-{espacio}", None):
    st.success(aviso)

datos = area["datasets"].get(nombre)
if pagina == PAGINAS[1]:
    vista_datos(area, espacio)
    if es_admin(area):
        st.divider()
        panel_admin_miembros(area, espacio)
elif pagina == "Asistente PM":
    vista_asistente_pm()
elif pagina == PAGINAS[5]:
    historial(area)
elif datos is None:
    st.subheader(pagina)
    st.info("Este espacio no tiene conjuntos cargados todavía.")
    if es_admin(area):
        st.divider()
        panel_admin_miembros(area, espacio)
else:
    vigente = next((r for r in area["runs"] if r["dataset"] == nombre and r["version"] == datos["version"]), None)
    if pagina == PAGINAS[0]:
        dashboard(datos, vigente)
    elif pagina == PAGINAS[2]:
        calidad(datos)
    else:
        modelos(area, datos, espacio, vigente)