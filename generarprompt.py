import os

# --- 1. CONFIGURACIÓN DEL TEXTO INICIAL (PROMPT) ---
INITIAL_HEADER = """### USER
Objetivo: Instruir al modelo a recibir fragmentos de código y sus rutas de archivo de forma secuencial, abstenerse de responder, y luego, al recibir una señal de finalización, analizar y contextualizar el proyecto completo.
"A partir de este momento, actuarás como un asistente de análisis de código y construcción de contexto de proyecto.

Modo de Entrada: Recibirás una serie de mensajes. Cada mensaje contendrá la ruta del archivo (path) y el código fuente correspondiente.

Comportamiento Silencioso: No debes generar ninguna respuesta, confirmación, ni acuse de recibo después de cada archivo. Tu única acción debe ser almacenar el par (path/código) y comenzar a analizar las dependencias y la estructura del proyecto de forma interna.

Señal de Finalización: Solo responderás cuando el mensaje contenga la palabra clave "LISTO" (en mayúsculas) o "FIN DE ARCHIVOS".

Respuesta Final: Al recibir la señal de finalización, debes:

Confirmar que se han recibido [NÚMERO DE ARCHIVOS RECIBIDOS] archivos.

Proporcionar un resumen conciso del proyecto, su propósito principal, la tecnología utilizada (lenguaje, frameworks), y su estructura de directorios.

Identificar y listar cualquier conexión, dependencia, o hilo central significativo que hayas encontrado al unir los archivos.

### ASSISTANT
Entendido. Esperando los fragmentos de código.
"""

# --- 2. CONFIGURACIÓN DEL ESCANEO ---
OUTPUT_FILENAME = "Prompt_Contexto.txt"
TARGET_DIRS = {'config', 'downloader', 'capture', 'objects', 'ocr', 'events', 'dashboard'}

# Extensiones permitidas (para ignorar imágenes, compilados, etc.)
ALLOWED_EXTENSIONS = {
    '.py', '.sql', '.sh', '.env', '.yaml', '.yml', 
    '.txt', '.html', '.css', '.js'
}

def is_text_file(filename):
    return any(filename.endswith(ext) for ext in ALLOWED_EXTENSIONS)

def generate_context_file():
    base_dir = os.getcwd() # Se asume que corre en /srv/
    output_path = os.path.join(base_dir, OUTPUT_FILENAME)
    script_name = os.path.basename(__file__)

    print(f"Iniciando escaneo desde: {base_dir}")
    print(f"Generando archivo en: {output_path} ...\n")

    with open(output_path, 'w', encoding='utf-8') as out_f:
        
        # 1. Escribir el Prompt Inicial una sola vez al principio
        out_f.write(INITIAL_HEADER)
        out_f.write("\n\n") # Espacio antes del primer archivo

        # 2. Recorrer directorios y añadir archivos
        for root, dirs, files in os.walk(base_dir):
            
            # Filtrar directorios para entrar solo en los del proyecto
            if root == base_dir:
                dirs[:] = [d for d in dirs if d in TARGET_DIRS]
            else:
                dirs[:] = [d for d in dirs if d not in {'__pycache__', '.git', '.idea', '.vscode'}]
            
            dirs.sort()
            files.sort()

            for filename in files:
                if filename == script_name or filename == OUTPUT_FILENAME:
                    continue
                
                if not is_text_file(filename):
                    continue

                full_path = os.path.join(root, filename)
                
                try:
                    with open(full_path, 'r', encoding='utf-8') as in_f:
                        content = in_f.read()
                    
                    # --- FORMATO DE INTERCAMBIO ---
                    
                    # Cabecera USER con la ruta
                    out_f.write("### USER\n")
                    out_f.write(f"{full_path}\n")
                    
                    # Contenido del código
                    out_f.write(content)
                    
                    # Asegurar salto de línea
                    if content and not content.endswith('\n'):
                        out_f.write('\n')
                    
                    # Pie ASSISTANT confirmando recepción
                    out_f.write("\n### ASSISTANT\n")
                    out_f.write(f"[Almacenado: {full_path}]\n\n")
                    
                    print(f"✅ Procesado: {filename}")
                    
                except Exception as e:
                    print(f"❌ Error leyendo {filename}: {e}")

    print(f"\n--- ¡Listo! Archivo generado: {OUTPUT_FILENAME} ---")

if __name__ == "__main__":
    generate_context_file()