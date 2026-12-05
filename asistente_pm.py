import os
from google import genai
from google.genai import types

FAQ_PM = """
BASE DE CONOCIMIENTO Y BUENAS PRÁCTICAS (ADMINISTRACIÓN DE PROYECTOS):
- Scrum: Roles (Product Owner, Scrum Master, Developers), Sprints de duración fija (time-box), Sprint Planning, Daily Scrum, Sprint Review y Sprint Retrospective.
- Planificación y cronogramas: Desglose de trabajo (WBS/EDT), dependencias entre tareas, holgura y ruta crítica (la secuencia más larga que define la duración mínima del proyecto).
- Gestión de riesgos: Identificar riesgos temprano, evaluar probabilidad e impacto, asignar un dueño y definir estrategias (evitar, mitigar, transferir, aceptar) más planes de contingencia.
- Alcance y cambios: Evaluar impacto en cronograma, costo, calidad y recursos antes de aprobar cambios para evitar scope creep.
"""

SYSTEM_INSTRUCTION_PM = f"""
Eres un Asistente Especializado en Administración de Proyectos (Scrum, planificación, cronogramas, gestión de riesgos y alcance).
Responde de forma clara, estructurada, práctica y alineada a buenas prácticas de gestión de proyectos.
Incluye ejemplos breves cuando ayude a entender el concepto.
Si el usuario hace una pregunta fuera de administración de proyectos, indícale amablemente que tu especialidad es gestión de proyectos y cómo puedes apoyarle en ese tema.

{FAQ_PM}
"""


def responder_pm(mensaje: str, historial: list[dict], api_key: str | None = None, modelo: str | None = None) -> str:
    clave = (api_key or os.getenv("GEMINI_API_KEY") or "").strip()
    if not clave:
        raise ValueError("Ingresa tu GEMINI_API_KEY en la interfaz o configúrala como variable de entorno.")

    cliente = genai.Client(api_key=clave)
    model_id = (modelo or os.getenv("GEMINI_MODEL") or "gemini-3.8-flash").strip()

    # Armamos el contexto de conversación incluyendo los últimos turnos
    lineas_historial = []
    for item in historial[-6:]:
        rol = "Usuario" if item.get("role") == "user" else "Asistente"
        contenido = (item.get("content") or "").strip()
        if contenido:
            lineas_historial.append(f"{rol}: {contenido}")

    if lineas_historial:
        prompt_final = (
            "Historial reciente de la conversación:\n"
            + "\n".join(lineas_historial)
            + f"\n\nNueva pregunta del usuario:\n{mensaje}"
        )
    else:
        prompt_final = mensaje

    respuesta = cliente.models.generate_content(
        model=model_id,
        contents=prompt_final,
        config=types.GenerateContentConfig(
            system_instruction=SYSTEM_INSTRUCTION_PM,
            temperature=0.3,
        ),
    )
    return respuesta.text or "No se recibió texto en la respuesta del modelo."