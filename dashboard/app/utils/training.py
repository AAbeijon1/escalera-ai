import os
import logging
from datetime import datetime

TRAINING_DIR = "/srv/reentrenamiento"

def save_for_retraining(img_bytes, has_ladder, plate="UNKNOWN"):
    """
    Saves an image to the retraining folder.
    has_ladder: bool
    """
    if not img_bytes:
        return
    
    label = "CON_ESCALERA" if has_ladder else "SIN_ESCALERA"
    target_dir = os.path.join(TRAINING_DIR, label)
    
    if not os.path.exists(target_dir):
        os.makedirs(target_dir, exist_ok=True)
    
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    filename = f"{plate}_{timestamp}.jpg"
    filepath = os.path.join(target_dir, filename)
    
    try:
        with open(filepath, "wb") as f:
            f.write(img_bytes)
        logging.info(f"💾 Imagen guardada para reentrenamiento: {filepath}")
    except Exception as e:
        logging.error(f"❌ Error al guardar imagen de reentrenamiento: {e}")
