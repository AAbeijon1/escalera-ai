import json, logging, base64
from openai import OpenAI
from app.config import OPENROUTER_API_KEY, LLM_MODEL
from .media import combine_images_side_by_side

# JUEZ 1: VIGILANCIA AUTOMÁTICA
def consult_llm_judge(img_bytes_out, img_bytes_in):
    if not OPENROUTER_API_KEY: return {'is_false_positive': False, 'reason': 'No API Key'}
    combined_b64 = combine_images_side_by_side(img_bytes_out, img_bytes_in)
    if not combined_b64: return {'is_false_positive': False, 'reason': 'Error imagen'}
    
    client = OpenAI(base_url="https://openrouter.ai/api/v1", api_key=OPENROUTER_API_KEY)
    
    # Prompt mejorado para comparación
    prompt = """
    Actúa como Auditor de Seguridad.
    IZQUIERDA: Imagen de referencia.
    DERECHA: Imagen actual de alerta.
    
    Tu misión: Determinar si el sistema cometió un error al decir que NO hay escalera en la imagen de la DERECHA.
    
    REGLAS DE IDENTIFICACIÓN:
    1. Busca líneas paralelas largas que sobresalgan del vehículo (adelante o atrás).
    2. Busca peldaños o escalones transversales distribuidos uniformemente.
    3. Si la estructura tiene bordes de colores (naranja, azul, amarillo, verde) o es de aluminio brillante sobre el rack negro, es una ESCALERA.
    
    Si ves una escalera a la derecha, responde que es FALSO POSITIVO.
    JSON: {"is_false_positive": true/false, "reason": "explicación detallada"}
    """

    try:
        completion = client.chat.completions.create(
            model=LLM_MODEL,
            messages=[{"role": "system", "content": "JSON estricto."}, {"role": "user", "content": [{"type": "text", "text": prompt}, {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{combined_b64}"}}]}],
            response_format={"type": "json_object"},
            temperature=0.0
        )
        return json.loads(completion.choices[0].message.content)
    except Exception as e: return {'is_false_positive': False, 'reason': str(e)}


# JUEZ 2: AUDITORÍA ESTRICTA (Limpieza Masiva)
def audit_image_analysis(img_bytes_in, img_bytes_out=None):
    if not OPENROUTER_API_KEY or not img_bytes_in:
        return {'has_ladder': False, 'reason': 'Datos insuficientes'}

    client = OpenAI(base_url="https://openrouter.ai/api/v1", api_key=OPENROUTER_API_KEY)
    
    final_b64 = ""
    if img_bytes_out:
        final_b64 = combine_images_side_by_side(img_bytes_out, img_bytes_in)
    else:
        final_b64 = base64.b64encode(img_bytes_in).decode('utf-8')

    # --- PROMPT AGRESIVO ANTI-ERROR DE DETECCIÓN ---
    prompt_text = """
    Analiza la imagen del vehículo detalladamente. 
    Tu objetivo es detectar si el vehículo tiene una ESCALERA de mano en el techo.

    ESTRUCTURAS VÁLIDAS (SÍ SON ESCALERAS -> has_ladder: true):
    1. ANATOMÍA: Debes identificar dos rieles paralelos largos conectados por peldaños transversales (escalones).
    2. PROYECCIÓN: Las escaleras suelen ser más largas que el techo del auto y sobresalen por encima del parabrisas o por detrás del baúl.
    3. COLOR Y MATERIAL: Busca materiales metálicos (aluminio) o fibra de vidrio con bordes de colores (Naranja, Amarillo, Azul, Verde, Rojo).
    4. INDEPENDENCIA: La escalera debe verse como un objeto cargado SOBRE los racks negros.

    ESTRUCTURAS PROHIBIDAS (NO SON ESCALERAS -> has_ladder: false):
    1. RACKS/PORTAEQUIPAJES VACÍOS: Solo se ven dos o tres barras transversales negras cortas pegadas al techo.
    2. JAULAS: Estructuras rectangulares vacías que no tienen los peldaños típicos de una escalera.
    3. TECHO DESNUDO: Solo se ve la chapa del vehículo o rieles laterales integrados.

    Si ves una estructura larga con peldaños visibles, aunque sea del mismo color que el rack, es una ESCALERA.
    Responde estrictamente JSON: {"has_ladder": true/false, "reason": "..."}
    """

    try:
        completion = client.chat.completions.create(
            model=LLM_MODEL,
            messages=[
                {"role": "system", "content": "Eres un experto en visión artificial industrial. Tu precisión salvaguarda activos."},
                {"role": "user", "content": [{"type": "text", "text": prompt_text}, {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{final_b64}"}}]}
            ],
            response_format={"type": "json_object"},
            temperature=0.0
        )
        return json.loads(completion.choices[0].message.content)
    except Exception as e:
        return {'has_ladder': False, 'reason': str(e)}


# JUEZ 3: AUDITORÍA EXTERNA (GLM-4)
def audit_glm4_analysis(img_bytes):
    if not OPENROUTER_API_KEY or not img_bytes:
        return {'has_ladder': False, 'reason': 'Datos insuficientes'}

    client = OpenAI(base_url="https://openrouter.ai/api/v1", api_key=OPENROUTER_API_KEY)
    
    img_b64 = base64.b64encode(img_bytes).decode('utf-8')

    prompt_text = """
    Analiza la imagen de este vehículo para determinar si tiene una ESCALERA DE MANO (ladder) en el techo.
    
    CRITERIOS PARA 'SÍ TIENE' (has_ladder: true):
    - Se ven dos rieles paralelos largos.
    - Se ven escalones o peldaños transversales.
    - La estructura puede ser de aluminio (plateado) o fibra de vidrio (colores vivos como naranja, azul o amarillo).
    - Sobresale notablemente del techo.

    CRITERIOS PARA 'NO TIENE' (has_ladder: false):
    - El techo está vacío.
    - Solo hay racks portaequipajes (barras transversales cortas sin peldaños).
    - Hay una jaula portaequipajes pero no tiene peldaños de escalera.

    Responde en formato JSON estricto:
    {"has_ladder": true/false, "reason": "explicación breve del hallazgo"}
    """

    try:
        completion = client.chat.completions.create(
            model="z-ai/glm-4.6v",
            messages=[
                {"role": "system", "content": "Actúa como auditor externo de alta precisión. Responde solo en JSON."},
                {"role": "user", "content": [{"type": "text", "text": prompt_text}, {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{img_b64}"}}]}
            ],
            response_format={"type": "json_object"},
            temperature=0.0
        )
        return json.loads(completion.choices[0].message.content)
    except Exception as e:
        logging.error(f"Error GLM-4: {e}")
        return {'has_ladder': None, 'reason': str(e)}