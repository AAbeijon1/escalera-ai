
import cv2
import yaml
import numpy as np
import os
import glob

def visualize_rois():
    # Intentar con el archivo que parece más completo
    config_path = "/srv/objects/config/cameras_16_y_17.yaml"
    if not os.path.exists(config_path):
        config_path = "/srv/objects/config/cameras.yaml"
        
    print(f"Usando configuración de: {config_path}")
    
    with open(config_path) as f:
        config = yaml.safe_load(f)

    for cam in config.get("camaras", []):
        cam_id = cam.get("id")
        fuente = cam.get("fuente")
        linea_verde = cam.get("linea_verde")
        roi_include = cam.get("roi", {}).get("include", [])
        roi_exclude = cam.get("roi", {}).get("exclude", [])

        print(f"Procesando Cámara {cam_id}...")

        # Buscar un video para tomar un frame
        # Probar en la fuente configurada y también en tmp
        search_paths = [fuente, "/srv/capture/tmp", "/srv/capture/data/CAM16", "/srv/capture/data/CAM17"]
        video_path = None
        for path in search_paths:
            if not path or not os.path.exists(path):
                continue
            videos = glob.glob(os.path.join(path, f"*CAM{cam_id}*.mp4"))
            if videos:
                video_path = videos[0]
                break
        
        if not video_path:
            print(f"No se encontraron videos para Cámara {cam_id}")
            continue
        
        print(f"Tomando frame de: {video_path}")
        cap = cv2.VideoCapture(video_path)
        ret, frame = cap.read()
        cap.release()

        if not ret:
            print(f"No se pudo leer el frame del video {video_path}")
            continue

        # Dibujar ROI Include (Azul)
        if roi_include:
            pts = np.array(roi_include, np.int32)
            pts = pts.reshape((-1, 1, 2))
            cv2.polylines(frame, [pts], isClosed=True, color=(255, 0, 0), thickness=3)
            # Dibujar fondo para el texto
            cv2.putText(frame, "ROI Include", (roi_include[0][0], roi_include[0][1] - 10), 
                        cv2.FONT_HERSHEY_SIMPLEX, 1.2, (255, 0, 0), 3)

        # Dibujar ROI Exclude (Rojo)
        if roi_exclude:
            for i, excl in enumerate(roi_exclude):
                if isinstance(excl[0], list) and len(excl) == 1 and isinstance(excl[0][0], list):
                    excl = excl[0]
                pts = np.array(excl, np.int32)
                pts = pts.reshape((-1, 1, 2))
                cv2.polylines(frame, [pts], isClosed=True, color=(0, 0, 255), thickness=2)
                cv2.putText(frame, f"ROI Exclude {i+1}", (excl[0][0], excl[0][1] - 10), 
                            cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 0, 255), 2)

        # Dibujar Línea Verde
        if linea_verde:
            try:
                coords = list(map(int, linea_verde.split(',')))
                if len(coords) == 4:
                    x1, y1, x2, y2 = coords
                    cv2.line(frame, (x1, y1), (x2, y2), (0, 255, 0), 5)
                    cv2.putText(frame, "Linea Verde", (x1, y1 - 20), 
                                cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 255, 0), 3)
            except Exception as e:
                print(f"Error parseando linea_verde: {e}")

        # Guardar resultado
        output_file = f"/srv/roi_visualization_cam_{cam_id}.jpg"
        cv2.imwrite(output_file, frame)
        print(f"Imagen guardada en {output_file}")

if __name__ == "__main__":
    visualize_rois()
