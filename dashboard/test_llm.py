import os
from dotenv import load_dotenv
from openai import OpenAI

# 1. Cargar entorno explícitamente
load_dotenv("/srv/dashboard/.env") # Asegúrate que este sea el path correcto a tu .env con la KEY
# Si tu key está en /srv/ocr/.env, cambia la ruta arriba.

API_KEY = os.getenv("OPENROUTER_API_KEY")
MODEL = os.getenv("LLM_MODEL", "qwen/qwen3-vl-30b-a3b-instruct")

print(f"--- DIAGNÓSTICO LLM ---")
print(f"1. Chequeando API Key...")
if not API_KEY:
    print("❌ ERROR: No se encontró OPENROUTER_API_KEY en las variables de entorno.")
    print("   Verifica tu archivo .env")
    exit(1)
else:
    print(f"✅ API Key encontrada: {API_KEY[:6]}...{API_KEY[-4:]}")

print(f"2. Probando conexión con OpenRouter ({MODEL})...")

try:
    client = OpenAI(
        base_url="https://openrouter.ai/api/v1",
        api_key=API_KEY,
    )

    completion = client.chat.completions.create(
        model=MODEL,
        messages=[
            {"role": "user", "content": "Responde solo con la palabra: FUNCIONA"}
        ],
    )
    print(f"3. Respuesta del modelo:")
    print(f"   👉 {completion.choices[0].message.content}")
    print("✅ CONEXIÓN EXITOSA. El problema no es la llave ni la red.")

except Exception as e:
    print(f"❌ ERROR DE CONEXIÓN: {e}")
