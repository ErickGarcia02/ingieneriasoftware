import os
import streamlit as st
from openai import OpenAI

DEFAULT_MODEL = "openai/gpt-oss-20b"

FAQ_PM_Y_FORECASTING = """
BASE DE CONOCIMIENTO Y BUENAS PRÁCTICAS (ADMINISTRACIÓN DE PROYECTOS Y FORECASTING):

1. Scrum y Marcos Ágiles:
- Roles: Product Owner (maximiza valor y prioriza el Product Backlog), Scrum Master (facilita el proceso, elimina impedimentos y protege el marco), Developers (construyen el Incremento con calidad).
- Eventos con time-box fijo: Sprint (1 a 4 semanas), Sprint Planning, Daily Scrum, Sprint Review y Sprint Retrospective.
- Cambios durante el Sprint: El alcance del Sprint es estable en cuanto al Sprint Goal; cambios mayores se evalúan y priorizan en el Product Backlog.

2. Planificación, Alcance y Cronogramas:
- WBS / EDT: Descomposición jerárquica del trabajo entregable del proyecto.
- Dependencias y Ruta Crítica: Dependencias (FS, SS, FF, SF), holgura (slack/float) y ruta crítica (la secuencia más larga de actividades que determina la duración mínima del proyecto).
- Control de cambios (Scope Creep): Evaluar impacto en cronograma, costo, calidad, riesgos y capacidad del equipo antes de aprobar cambios.

3. Gestión de Riesgos:
- Identificar riesgos temprano, evaluar probabilidad e impacto, asignar un dueño (risk owner) y definir respuestas (evitar, mitigar, transferir, aceptar) más planes de contingencia.

4. Técnicas y Métricas de Forecasting (alineadas al motor del proyecto):
- Último valor (Naive): Toma el último dato observado como proyección constante; útil como línea base simple en series estables o de corto plazo, pero no captura tendencias ni estacionalidad semanal.
- Media móvil (7 días): Promedia los últimos 7 días observados para suavizar ruido diario; reacciona con rezago ante cambios bruscos o tendencias marcadas.
- Mismo día de la semana (Estacionalidad semanal): Proyecta repitiendo el patrón de los últimos 7 días según el día de la semana; funciona bien cuando hay fuerte estacionalidad de lunes a domingo (por ejemplo, picos o caídas en fines de semana).
- Holt · tendencia amortiguada (Holt's Damped Trend): Suavizamiento exponencial con tendencia amortiguada; útil cuando existe tendencia pero conviene evitar que se proyecte linealmente al infinito en horizontes largos.
- Selección automática por menor MAE: Evalúa los modelos candidatos en validación histórica y elige el de menor MAE (Error Absoluto Medio).
- Métricas de evaluación:
  - MAE (Mean Absolute Error): Promedio del error absoluto en las mismas unidades del volumen (ej. tickets o eventos).
  - RMSE (Root Mean Squared Error): Raíz del error cuadrático medio; penaliza más los errores grandes o atípicos.
  - WAPE (%): Error absoluto total dividido entre el volumen real total (en porcentaje); útil para evaluar error global acumulado.
- Preparación de series y límites de pronóstico:
  - Días sin registros ("huecos"): Repetir último valor (forward fill) o usar cero afecta el nivel de la serie y las métricas de validación.
  - Bandas / límites: Referencia empírica construida a partir del percentil 90 del error absoluto en validación.
"""

SYSTEM_INSTRUCTION_PM = f"""
Eres un Asistente Especializado en Administración de Proyectos (Scrum, planificación, cronogramas, gestión de riesgos y alcance) y en Técnicas de Forecasting aplicadas a demanda/operaciones (modelos naive, media móvil, estacionalidad semanal, suavizamiento exponencial con tendencia amortiguada, validación temporal y métricas MAE, RMSE y WAPE).
Tus reglas de respuesta:
- Responde de forma clara, directa, estructurada y práctica, con ejemplos aplicados a proyectos y pronósticos.
- Cuando expliques modelos o métricas de pronóstico, aclara cuándo conviene usar cada uno y sus limitaciones.
- Si el usuario hace una pregunta fuera de administración de proyectos o forecasting, indícale amablemente que tu especialidad es gestión de proyectos y técnicas de pronóstico, y ofrece cómo enfocarlo en esos temas.

{FAQ_PM_Y_FORECASTING}
"""


def _obtener_groq_key() -> str:
    try:
        if "GROQ_API_KEY" in st.secrets:
            return str(st.secrets["GROQ_API_KEY"]).strip()
    except Exception:
        pass
    return os.getenv("GROQ_API_KEY", "").strip()


def responder_pm(mensaje: str, historial: list[dict]) -> str:
    clave = _obtener_groq_key()
    if not clave:
        raise ValueError("Configura tu API Key de Groq en GROQ_API_KEY dentro de .streamlit/secrets.toml o variables de entorno.")

    cliente = OpenAI(
        api_key=clave,
        base_url="https://api.groq.com/openai/v1",
    )

    mensajes = [{"role": "system", "content": SYSTEM_INSTRUCTION_PM}]
    for item in historial[-8:]:
        rol = item.get("role")
        contenido = (item.get("content") or "").strip()
        if rol in ("user", "assistant") and contenido:
            mensajes.append({"role": rol, "content": contenido})
    mensajes.append({"role": "user", "content": mensaje})

    resp = cliente.chat.completions.create(
        model=DEFAULT_MODEL,
        temperature=0.3,
        messages=mensajes,
    )
    return resp.choices[0].message.content or "No se pudo generar una respuesta."