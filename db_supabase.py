import os
from datetime import datetime, timezone
from uuid import uuid4

import numpy as np
import pandas as pd
import streamlit as st
from supabase import Client, create_client

from alertas import (
    TIPOS_METRICA_ALERTA,
    construir_html_alerta,
    enviar_correo_alerta,
    evaluar_regla_sobre_corrida,
)
from motor import HORIZONTES, MODELOS, pronosticar

AREAS_DEFAULT = ["Operaciones", "Ventas", "Servicio al Cliente", "Finanzas"]
ROLES_VALIDOS = ("admin", "editor", "viewer")


def _obtener_credenciales() -> tuple[str, str]:
    url = ""
    key = ""
    try:
        url = st.secrets.get("SUPABASE_URL", "")
        key = st.secrets.get("SUPABASE_KEY", "")
    except Exception:
        pass
    url = (url or os.getenv("SUPABASE_URL", "")).strip()
    key = (key or os.getenv("SUPABASE_KEY", "")).strip()
    if not url or not key:
        raise RuntimeError("Faltan SUPABASE_URL o SUPABASE_KEY en st.secrets o variables de entorno.")
    return url, key


@st.cache_resource
def obtener_cliente_base() -> Client:
    url, key = _obtener_credenciales()
    return create_client(url, key)


def obtener_cliente_autenticado(access_token: str | None = None, refresh_token: str | None = None) -> Client:
    url, key = _obtener_credenciales()
    cliente = create_client(url, key)
    token = access_token
    ref = refresh_token
    if not token and "auth_session" in st.session_state and st.session_state["auth_session"]:
        token = st.session_state["auth_session"].get("access_token")
        ref = st.session_state["auth_session"].get("refresh_token")
    if token:
        try:
            cliente.auth.set_session(token, ref or "")
        except Exception:
            pass
        cliente.postgrest.auth(token)
    return cliente


def iniciar_sesion_email(email: str, password: str) -> dict:
    cliente = obtener_cliente_base()
    resp = cliente.auth.sign_in_with_password({"email": email.strip(), "password": password})
    if not resp.session or not resp.user:
        raise ValueError("No se pudo iniciar sesión. Verifica tu correo y contraseña.")
    return {
        "access_token": resp.session.access_token,
        "refresh_token": resp.session.refresh_token,
        "user_id": str(resp.user.id),
        "email": resp.user.email or email.strip(),
    }


def registrar_usuario_email(email: str, password: str) -> dict:
    limpio = (email or "").strip()
    if not limpio or "@" not in limpio:
        raise ValueError("Ingresa un correo electrónico válido.")
    if len(password or "") < 6:
        raise ValueError("La contraseña debe tener al menos 6 caracteres.")
    cliente = obtener_cliente_base()
    resp = cliente.auth.sign_up({"email": limpio, "password": password})
    if not resp.user:
        raise ValueError("No fue posible registrar la cuenta.")
    if resp.session:
        return {
            "requiere_confirmacion": False,
            "session": {
                "access_token": resp.session.access_token,
                "refresh_token": resp.session.refresh_token,
                "user_id": str(resp.user.id),
                "email": resp.user.email or limpio,
            },
        }
    return {"requiere_confirmacion": True, "session": None}


def cerrar_sesion_auth():
    try:
        token = (st.session_state.get("auth_session") or {}).get("access_token")
        if token:
            c = obtener_cliente_autenticado(
                token, (st.session_state.get("auth_session") or {}).get("refresh_token")
            )
            c.auth.sign_out()
    except Exception:
        pass
    for k in ["auth_session", "cast_local_areas", "preferencias"]:
        st.session_state.pop(k, None)


def _utc_str(dt=None) -> str:
    if dt is None:
        dt = datetime.now(timezone.utc)
    if isinstance(dt, str):
        return dt
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def _inferir_tipo_fuente(fuente: str) -> str:
    baja = (fuente or "").lower()
    if baja.endswith(".xlsx"):
        return "xlsx"
    if baja.endswith(".csv"):
        return "csv"
    if "api" in baja or "http" in baja or "sync" in baja:
        return "api"
    if "simulado" in baja or "ejemplo" in baja or "dummy" in baja:
        return "simulado"
    return "otro"


def _consultar_todo_paginado(
    client: Client,
    tabla: str,
    columnas: str = "*",
    orden_cols: list[tuple[str, bool]] | None = None,
    tam_pagina: int = 1000,
) -> list[dict]:
    """Lee todas las filas de una tabla paginando con .range() para evitar el tope de 1,000 filas de PostgREST."""
    acumulado: list[dict] = []
    offset = 0
    while True:
        q = client.table(tabla).select(columnas)
        for col, es_desc in orden_cols or []:
            q = q.order(col, desc=es_desc)
        res = q.range(offset, offset + tam_pagina - 1).execute()
        lote = res.data or []
        acumulado.extend(lote)
        if len(lote) < tam_pagina:
            break
        offset += tam_pagina
    return acumulado


def obtener_o_crear_fuente(client: Client, workspace_id: str, nombre_fuente: str) -> str:
    res = (
        client.table("data_sources")
        .select("source_id")
        .eq("workspace_id", workspace_id)
        .eq("name", nombre_fuente)
        .limit(1)
        .execute()
    )
    if res.data:
        source_id = res.data[0]["source_id"]
        client.table("data_sources").update({"last_sync": datetime.now(timezone.utc).isoformat()}).eq(
            "source_id", source_id
        ).execute()
        return source_id

    ins = (
        client.table("data_sources")
        .insert(
            {
                "workspace_id": workspace_id,
                "name": nombre_fuente,
                "source_type": _inferir_tipo_fuente(nombre_fuente),
                "last_sync": datetime.now(timezone.utc).isoformat(),
            }
        )
        .execute()
    )
    return ins.data[0]["source_id"]


def registrar_evento_db(
    client: Client,
    workspace_id: str,
    tipo: str,
    nombre_conjunto: str,
    estado: str,
    detalle: str,
    dataset_id: str | None = None,
) -> dict:
    payload = {
        "workspace_id": workspace_id,
        "dataset_id": dataset_id,
        "process_type": tipo,
        "dataset_name": nombre_conjunto,
        "status": estado,
        "detail": detalle,
    }
    res = client.table("pipeline_logs").insert(payload).execute()
    created_at = res.data[0]["created_at"] if res.data else datetime.now(timezone.utc).isoformat()
    return {
        "Fecha": _utc_str(datetime.fromisoformat(created_at.replace("Z", "+00:00"))),
        "Proceso": tipo,
        "Conjunto": nombre_conjunto,
        "Estado": estado,
        "Detalle": detalle,
    }


def guardar_dataset_db(
    client: Client,
    workspace_id: str,
    nombre: str,
    fuente: str,
    serie: pd.Series,
    errores: pd.DataFrame,
    validas: int,
    total: int,
    promedio: bool,
    huecos: str,
    unidad: str,
    frame_crudo: pd.DataFrame | None = None,
    col_fecha: str | None = None,
    col_valor: str | None = None,
) -> dict:
    prev = (
        client.table("datasets")
        .select("version")
        .eq("workspace_id", workspace_id)
        .eq("name", nombre)
        .order("version", desc=True)
        .limit(1)
        .execute()
    )
    version = (prev.data[0]["version"] + 1) if prev.data else 1
    source_id = obtener_o_crear_fuente(client, workspace_id, fuente)

    ds_ins = (
        client.table("datasets")
        .insert(
            {
                "workspace_id": workspace_id,
                "source_id": source_id,
                "name": nombre,
                "version": version,
                "unit": unidad,
                "gap_strategy": huecos,
                "is_average": bool(promedio),
                "total_rows": int(total),
                "valid_rows": int(validas),
                "status": "activo",
            }
        )
        .execute()
    )
    dataset_id = ds_ins.data[0]["dataset_id"]

    if not serie.empty:
        obs_rows = [
            {
                "dataset_id": dataset_id,
                "period_start": pd.Timestamp(dt_idx).strftime("%Y-%m-%d"),
                "metric_name": unidad,
                "actual_value": None if pd.isna(val) or not np.isfinite(val) else float(val),
            }
            for dt_idx, val in serie.items()
        ]
        for i in range(0, len(obs_rows), 500):
            client.table("time_series_observations").insert(obs_rows[i : i + 500]).execute()

    if errores is not None and not errores.empty:
        issue_rows = [
            {
                "dataset_id": dataset_id,
                "row_number": int(r["Registro"]),
                "reason": str(r["Motivo"]),
            }
            for _, r in errores.iterrows()
        ]
        for i in range(0, len(issue_rows), 500):
            client.table("data_quality_issues").insert(issue_rows[i : i + 500]).execute()

    if frame_crudo is not None and not frame_crudo.empty:
        raw_rows = []
        for idx, row in frame_crudo.iterrows():
            clean_obj = {
                str(k): (None if pd.isna(v) else (v.isoformat() if hasattr(v, "isoformat") else v))
                for k, v in row.to_dict().items()
            }
            raw_rows.append(
                {
                    "dataset_id": dataset_id,
                    "row_number": int(idx) + 1,
                    "raw_payload": clean_obj,
                }
            )
        inserted_raw = []
        for i in range(0, len(raw_rows), 500):
            res_raw = client.table("raw_records").insert(raw_rows[i : i + 500]).execute()
            inserted_raw.extend(res_raw.data or [])

        if col_fecha and col_fecha in frame_crudo.columns and inserted_raw:
            fechas_parsed = pd.to_datetime(frame_crudo[col_fecha], errors="coerce")
            proc_rows = []
            for pos, r_db in enumerate(inserted_raw):
                f_val = fechas_parsed.iloc[pos] if pos < len(fechas_parsed) else pd.NaT
                if pd.isna(f_val):
                    continue
                qty = 1.0
                if col_valor and col_valor in frame_crudo.columns:
                    num = pd.to_numeric(frame_crudo[col_valor].iloc[pos], errors="coerce")
                    if pd.isna(num) or num < 0:
                        continue
                    qty = float(num)
                proc_rows.append(
                    {
                        "dataset_id": dataset_id,
                        "raw_id": r_db["raw_id"],
                        "event_timestamp": pd.Timestamp(f_val).to_pydatetime().isoformat(),
                        "event_type": unidad,
                        "quantity": qty,
                    }
                )
            for i in range(0, len(proc_rows), 500):
                client.table("processed_records").insert(proc_rows[i : i + 500]).execute()

    registrar_evento_db(
        client,
        workspace_id,
        "Importación",
        nombre,
        "Completada",
        f"v{version} · {validas}/{total} filas válidas · {fuente}",
        dataset_id=dataset_id,
    )

    return {
        "dataset_id": dataset_id,
        "nombre": nombre,
        "fuente": fuente,
        "serie": serie,
        "errores": errores,
        "validas": validas,
        "total": total,
        "promedio": promedio,
        "huecos": huecos,
        "unidad": unidad,
        "version": version,
    }


def guardar_pronostico_db(
    client: Client,
    workspace_id: str,
    workspace_name: str,
    datos: dict,
    h: int,
    seleccion: str,
    resultado: dict,
) -> tuple[dict, list[dict]]:
    dataset_id = datos["dataset_id"]
    run_id = uuid4().hex[:8]

    cfg_ins = (
        client.table("model_configs")
        .insert(
            {
                "dataset_id": dataset_id,
                "selection_mode": seleccion,
                "model_name": resultado["modelo"],
                "horizon_days": int(h),
                "parameters": {"gap_strategy": datos["huecos"], "run_code": run_id},
            }
        )
        .execute()
    )
    model_config_id = cfg_ins.data[0]["model_config_id"]

    metricas_df = resultado["metricas"]
    fila_ganador = metricas_df[metricas_df["Modelo"] == resultado["modelo"]]
    if fila_ganador.empty:
        fila_ganador = metricas_df.iloc[[0]]
    mae_val = float(fila_ganador["MAE"].iloc[0]) if pd.notna(fila_ganador["MAE"].iloc[0]) else None
    wape_val = (
        float(fila_ganador["WAPE (%)"].iloc[0]) if pd.notna(fila_ganador["WAPE (%)"].iloc[0]) else None
    )
    rmse_val = (
        float(fila_ganador["RMSE"].iloc[0]) if pd.notna(fila_ganador["RMSE"].iloc[0]) else None
    )

    corte_dt = pd.Timestamp(datos["serie"].index[-1]).strftime("%Y-%m-%d")
    run_ins = (
        client.table("forecast_runs")
        .insert(
            {
                "dataset_id": dataset_id,
                "model_config_id": model_config_id,
                "model_used": resultado["modelo"],
                "horizon_days": int(h),
                "cutoff_date": corte_dt,
                "validation_window_days": int(resultado["ancho"]),
                "mae": mae_val,
                "rmse": rmse_val,
                "wape": wape_val,
                "failed_models": list(resultado.get("fallos") or []),
                "status": "completado",
            }
        )
        .execute()
    )
    forecast_id = run_ins.data[0]["forecast_id"]

    futuro_df = resultado["futuro"]
    val_rows = [
        {
            "forecast_id": forecast_id,
            "forecast_date": pd.Timestamp(dt_idx).strftime("%Y-%m-%d"),
            "predicted_volume": float(r["Pronóstico"]),
            "lower_bound": float(r["Inferior"]) if pd.notna(r["Inferior"]) else None,
            "upper_bound": float(r["Superior"]) if pd.notna(r["Superior"]) else None,
        }
        for dt_idx, r in futuro_df.iterrows()
    ]
    for i in range(0, len(val_rows), 500):
        client.table("forecast_values").insert(val_rows[i : i + 500]).execute()

    created_at = run_ins.data[0]["created_at"]
    fecha_fmt = _utc_str(datetime.fromisoformat(created_at.replace("Z", "+00:00")))

    registrar_evento_db(
        client,
        workspace_id,
        "Pronóstico",
        datos["nombre"],
        "Completado",
        f"{resultado['modelo']} · {h} días · {run_id}",
        dataset_id=dataset_id,
    )

    run_enriquecido = dict(resultado)
    run_enriquecido.update(
        id=run_id,
        forecast_id=forecast_id,
        fecha=fecha_fmt,
        dataset=datos["nombre"],
        version=datos["version"],
        horizonte=h,
        seleccion=seleccion,
        corte=datos["serie"].index[-1],
        promedio=datos["promedio"],
    )

    alertas_disparadas = evaluar_y_despachar_alertas_db(
        client=client,
        workspace_id=workspace_id,
        workspace_name=workspace_name,
        datos=datos,
        run=run_enriquecido,
    )
    return run_enriquecido, alertas_disparadas


# ============================================================================
# GESTIÓN DE ROLES CON CORREO ELECTRÓNICO
# ============================================================================
def listar_miembros_workspace(client: Client, workspace_id: str) -> list[dict]:
    try:
        resp = client.rpc(
            "list_workspace_members_with_email",
            {"p_workspace_id": workspace_id},
        ).execute()
        return resp.data or []
    except Exception:
        res = (
            client.table("workspace_members")
            .select("member_id, user_id, role, created_at")
            .eq("workspace_id", workspace_id)
            .order("created_at", desc=False)
            .execute()
        )
        filas = res.data or []
        for f in filas:
            f.setdefault("email", f.get("user_id", ""))
        return filas


def asignar_rol_por_email_workspace(client: Client, workspace_id: str, email: str, role: str) -> str:
    if role not in ROLES_VALIDOS:
        raise ValueError(f"Rol no válido: {role}")
    limpio = (email or "").strip()
    if not limpio:
        raise ValueError("Ingresa un correo electrónico válido.")
    resp = client.rpc(
        "assign_workspace_role_by_email",
        {
            "p_workspace_id": workspace_id,
            "p_email": limpio,
            "p_role": role,
        },
    ).execute()
    return str(resp.data)


def eliminar_miembro_workspace(client: Client, member_id: str) -> None:
    client.table("workspace_members").delete().eq("member_id", member_id).execute()


# ============================================================================
# GESTIÓN DE ALERTAS POR CORREO
# ============================================================================
def listar_reglas_alerta_db(client: Client, workspace_id: str) -> list[dict]:
    try:
        res = (
            client.table("alert_rules")
            .select("*")
            .eq("workspace_id", workspace_id)
            .order("created_at", desc=True)
            .execute()
        )
        return res.data or []
    except Exception:
        return []


def listar_historial_alertas_db(client: Client, workspace_id: str) -> list[dict]:
    try:
        res = (
            client.table("alert_logs")
            .select("*")
            .eq("workspace_id", workspace_id)
            .order("created_at", desc=True)
            .limit(50)
            .execute()
        )
        return res.data or []
    except Exception:
        return []


def crear_regla_alerta_db(
    client: Client,
    workspace_id: str,
    dataset_name: str,
    rule_name: str,
    metric_type: str,
    threshold: float,
    recipients: list[str],
) -> dict:
    limpios = [r.strip() for r in recipients if r and "@" in r]
    if not limpios:
        raise ValueError("Agrega al menos un correo destinatario válido.")
    ins = (
        client.table("alert_rules")
        .insert(
            {
                "workspace_id": workspace_id,
                "dataset_name": dataset_name,
                "rule_name": rule_name.strip(),
                "metric_type": metric_type,
                "threshold": float(threshold),
                "recipients": limpios,
                "is_active": True,
            }
        )
        .execute()
    )
    return ins.data[0]


def cambiar_estado_regla_db(client: Client, rule_id: str, activa: bool) -> None:
    client.table("alert_rules").update({"is_active": activa}).eq("rule_id", rule_id).execute()


def eliminar_regla_alerta_db(client: Client, rule_id: str) -> None:
    client.table("alert_rules").delete().eq("rule_id", rule_id).execute()


def disparar_notificacion_regla_db(
    client: Client,
    workspace_id: str,
    workspace_name: str,
    regla: dict,
    datos: dict,
    run: dict,
    valor_observado: float,
    es_prueba: bool = False,
) -> dict:
    unidad = "%" if regla["metric_type"] == "wape_validacion_mayor_a" else datos["unidad"]
    prefijo = "[PRUEBA] " if es_prueba else ""
    asunto = f"{prefijo}Cast Alerta · {regla['rule_name']} ({workspace_name})"
    condicion_txt = (
        f"{TIPOS_METRICA_ALERTA.get(regla['metric_type'], regla['metric_type'])} {regla['threshold']:,.2f}"
    )

    html = construir_html_alerta(
        workspace=workspace_name,
        dataset=datos["nombre"],
        regla_nombre=regla["rule_name"],
        condicion_texto=condicion_txt,
        valor_observado=valor_observado,
        umbral=float(regla["threshold"]),
        unidad=unidad,
        modelo=run["modelo"],
        horizonte=int(run["horizonte"]),
    )

    estado_envio, detalle_envio = enviar_correo_alerta(regla.get("recipients") or [], asunto, html)

    log_payload = {
        "workspace_id": workspace_id,
        "rule_id": regla["rule_id"],
        "dataset_name": datos["nombre"],
        "subject": asunto,
        "recipients": regla.get("recipients") or [],
        "observed_value": float(valor_observado),
        "threshold": float(regla["threshold"]),
        "delivery_status": estado_envio,
        "detail": detalle_envio,
    }
    ins = client.table("alert_logs").insert(log_payload).execute()
    if not es_prueba:
        client.table("alert_rules").update(
            {"last_triggered_at": datetime.now(timezone.utc).isoformat()}
        ).eq("rule_id", regla["rule_id"]).execute()
    return ins.data[0] if ins.data else log_payload


def evaluar_y_despachar_alertas_db(
    client: Client,
    workspace_id: str,
    workspace_name: str,
    datos: dict,
    run: dict,
) -> list[dict]:
    reglas = listar_reglas_alerta_db(client, workspace_id)
    disparadas = []
    for r in reglas:
        if not r.get("is_active") or r.get("dataset_name") != datos["nombre"]:
            continue
        cumple, val_obs = evaluar_regla_sobre_corrida(r, run)
        if cumple:
            reg_log = disparar_notificacion_regla_db(
                client=client,
                workspace_id=workspace_id,
                workspace_name=workspace_name,
                regla=r,
                datos=datos,
                run=run,
                valor_observado=val_obs,
                es_prueba=False,
            )
            disparadas.append(reg_log)
    return disparadas


# ============================================================================
# CARGA COMPLETA CON PAGINACIÓN Y RECONSTRUCCIÓN DE VALIDACIÓN HISTÓRICA
# ============================================================================
def _reconstruir_validacion_si_aplica(
    serie: pd.Series,
    huecos: str,
    horizonte: int,
    modelo_usado: str,
) -> tuple[pd.DataFrame | None, pd.DataFrame, int, list[str]]:
    """Recalcula las métricas comparativas de los 4 modelos y la serie de validación al recargar."""
    if serie is None or len(serie) < 14 or serie.count() < 10:
        return None, pd.DataFrame(columns=["Fecha", "Real", "Pronóstico"]), 1, []
    if horizonte not in HORIZONTES or modelo_usado not in MODELOS:
        return None, pd.DataFrame(columns=["Fecha", "Real", "Pronóstico"]), 1, []
    try:
        recalc = pronosticar(serie, int(horizonte), modelo_usado, huecos)
        return (
            recalc["metricas"],
            recalc["validacion"],
            int(recalc["ancho"]),
            list(recalc.get("fallos") or []),
        )
    except Exception:
        return None, pd.DataFrame(columns=["Fecha", "Real", "Pronóstico"]), 1, []


def cargar_estado_usuario(client: Client, user_id: str) -> dict:
    ws_res = (
        client.table("workspaces")
        .select("workspace_id, name, description")
        .order("name", desc=False)
        .execute()
    )
    ws_rows = ws_res.data or []

    mem_res = (
        client.table("workspace_members")
        .select("workspace_id, role")
        .eq("user_id", user_id)
        .execute()
    )
    rol_por_ws = {m["workspace_id"]: m["role"] for m in (mem_res.data or [])}

    orden_areas = {nombre: idx for idx, nombre in enumerate(AREAS_DEFAULT)}
    ws_rows.sort(key=lambda r: (orden_areas.get(r["name"], 99), r["name"]))

    estado: dict[str, dict] = {}
    ws_id_to_name: dict[str, str] = {}
    for w in ws_rows:
        wid = w["workspace_id"]
        wname = w["name"]
        rol = rol_por_ws.get(wid)
        if not rol:
            continue
        ws_id_to_name[wid] = wname
        estado[wname] = {
            "workspace_id": wid,
            "description": w.get("description") or "",
            "role": rol,
            "datasets": {},
            "dataset_versions": {},
            "eventos": [],
            "runs": [],
            "alert_rules": [],
            "alert_logs": [],
        }

    if not estado:
        return estado

    datasets_rows = _consultar_todo_paginado(
        client, "datasets", "*", orden_cols=[("version", False)]
    )
    ds_by_id = {d["dataset_id"]: d for d in datasets_rows}

    src_rows = _consultar_todo_paginado(client, "data_sources", "source_id, name")
    src_by_id = {s["source_id"]: s["name"] for s in src_rows}

    obs_rows = _consultar_todo_paginado(
        client,
        "time_series_observations",
        "*",
        orden_cols=[("dataset_id", False), ("period_start", False)],
    )
    obs_by_ds: dict[str, list] = {}
    for o in obs_rows:
        obs_by_ds.setdefault(o["dataset_id"], []).append(o)

    iss_rows = _consultar_todo_paginado(
        client,
        "data_quality_issues",
        "*",
        orden_cols=[("dataset_id", False), ("row_number", False)],
    )
    iss_by_ds: dict[str, list] = {}
    for q in iss_rows:
        iss_by_ds.setdefault(q["dataset_id"], []).append(q)

    series_por_dataset_id: dict[str, pd.Series] = {}

    for d in datasets_rows:
        ws_name = ws_id_to_name.get(d["workspace_id"])
        if not ws_name:
            continue
        did = d["dataset_id"]
        obs_list = obs_by_ds.get(did, [])
        if obs_list:
            idx = pd.to_datetime([x["period_start"] for x in obs_list])
            vals = [np.nan if x["actual_value"] is None else float(x["actual_value"]) for x in obs_list]
            serie = pd.Series(vals, index=idx, name="Volumen").asfreq("D")
        else:
            serie = pd.Series(dtype=float, name="Volumen", index=pd.DatetimeIndex([], name="Fecha"))

        series_por_dataset_id[did] = serie

        iss_list = iss_by_ds.get(did, [])
        errores = (
            pd.DataFrame([{"Registro": x["row_number"], "Motivo": x["reason"]} for x in iss_list])
            if iss_list
            else pd.DataFrame(columns=["Registro", "Motivo"])
        )

        fuente_nombre = src_by_id.get(d.get("source_id"), "Supabase")
        ficha_ds = {
            "dataset_id": did,
            "nombre": d["name"],
            "fuente": fuente_nombre,
            "serie": serie,
            "errores": errores,
            "validas": d["valid_rows"],
            "total": d["total_rows"],
            "promedio": bool(d["is_average"]),
            "huecos": d["gap_strategy"],
            "unidad": d["unit"],
            "version": d["version"],
        }
        estado[ws_name]["datasets"][d["name"]] = ficha_ds
        estado[ws_name]["dataset_versions"][(d["name"], d["version"])] = ficha_ds

    runs_rows = _consultar_todo_paginado(
        client, "forecast_runs", "*", orden_cols=[("created_at", True)]
    )
    fvals_rows = _consultar_todo_paginado(
        client,
        "forecast_values",
        "*",
        orden_cols=[("forecast_id", False), ("forecast_date", False)],
    )
    fvals_by_run: dict[str, list] = {}
    for fv in fvals_rows:
        fvals_by_run.setdefault(fv["forecast_id"], []).append(fv)

    cache_validacion: dict[tuple[str, int, str], tuple] = {}

    for r in runs_rows:
        d = ds_by_id.get(r["dataset_id"])
        if not d:
            continue
        ws_name = ws_id_to_name.get(d["workspace_id"])
        if not ws_name:
            continue

        fv_list = fvals_by_run.get(r["forecast_id"], [])
        if fv_list:
            futuro_df = pd.DataFrame(
                {
                    "Pronóstico": [float(x["predicted_volume"]) for x in fv_list],
                    "Inferior": [
                        float(x["lower_bound"]) if x["lower_bound"] is not None else 0.0 for x in fv_list
                    ],
                    "Superior": [
                        float(x["upper_bound"]) if x["upper_bound"] is not None else 0.0 for x in fv_list
                    ],
                },
                index=pd.DatetimeIndex([x["forecast_date"] for x in fv_list], name="Fecha"),
            )
        else:
            futuro_df = pd.DataFrame(columns=["Pronóstico", "Inferior", "Superior"])

        # Reconstruir tabla comparativa de modelos y serie de validación histórica
        clave_val = (d["dataset_id"], int(r["horizon_days"]), r["model_used"])
        if clave_val not in cache_validacion:
            cache_validacion[clave_val] = _reconstruir_validacion_si_aplica(
                serie=series_por_dataset_id.get(d["dataset_id"]),
                huecos=d["gap_strategy"],
                horizonte=int(r["horizon_days"]),
                modelo_usado=r["model_used"],
            )
        metricas_recalc, validacion_df, ancho_recalc, fallos_recalc = cache_validacion[clave_val]

        if metricas_recalc is not None and not metricas_recalc.empty:
            metricas_df = metricas_recalc
        else:
            metricas_df = pd.DataFrame(
                [
                    {
                        "Modelo": r["model_used"],
                        "MAE": r["mae"],
                        "WAPE (%)": r["wape"],
                        "RMSE": r["rmse"],
                    }
                ]
            )

        dt_obj = datetime.fromisoformat(r["created_at"].replace("Z", "+00:00"))
        estado[ws_name]["runs"].append(
            {
                "id": r["forecast_id"][:8],
                "forecast_id": r["forecast_id"],
                "fecha": _utc_str(dt_obj),
                "dataset": d["name"],
                "version": d["version"],
                "modelo": r["model_used"],
                "horizonte": r["horizon_days"],
                "seleccion": r["model_used"],
                "corte": pd.Timestamp(r["cutoff_date"]),
                "promedio": bool(d["is_average"]),
                "futuro": futuro_df,
                "metricas": metricas_df,
                "validacion": validacion_df,
                "ancho": r.get("validation_window_days") or ancho_recalc,
                "fallos": r.get("failed_models") or fallos_recalc,
            }
        )

    logs_res = client.table("pipeline_logs").select("*").order("created_at", desc=True).limit(200).execute()
    for lg in logs_res.data or []:
        ws_name = ws_id_to_name.get(lg["workspace_id"])
        if not ws_name:
            continue
        dt_obj = datetime.fromisoformat(lg["created_at"].replace("Z", "+00:00"))
        estado[ws_name]["eventos"].append(
            {
                "Fecha": _utc_str(dt_obj),
                "Proceso": lg["process_type"],
                "Conjunto": lg["dataset_name"],
                "Estado": lg["status"],
                "Detalle": lg.get("detail") or "",
            }
        )

    for ws_name, ficha_ws in estado.items():
        wid = ficha_ws["workspace_id"]
        ficha_ws["alert_rules"] = listar_reglas_alerta_db(client, wid)
        ficha_ws["alert_logs"] = listar_historial_alertas_db(client, wid)

    return estado