
import cv2
from ultralytics import YOLO
import os
from shapely.geometry import Point, Polygon
import yaml

def normalize_polygon(coords):
    if not coords:
        return None
    if isinstance(coords[0], list) and len(coords) == 1 and isinstance(coords[0][0], list):
        coords = coords[0]
    try:
        poly = Polygon(coords)
        return poly if poly.is_valid else None
    except Exception as e:
        print(f"Error poly: {e}")
        return None

# Load Cam 16 ROI
with open("/srv/objects/config/cameras.yaml") as f:
    config = yaml.safe_load(f)
cam16 = next(c for c in config['camaras'] if c['id'] == 16)

inc_poly = normalize_polygon(cam16['roi']['include'])
excl_poly = normalize_polygon(cam16['roi']['exclude'])

model = YOLO("/srv/objects/models/yolov8m.pt")
video_path = "/srv/capture/data/CAM16/CAP_CAM16_20260123_201000.mp4"

cap = cv2.VideoCapture(video_path)
count = 0
found_inc = 0
while True:
    ret, frame = cap.read()
    if not ret: break
    count += 1
    if count % 5 != 0: continue
    
    results = model.predict(frame, conf=0.15, verbose=False)
    for box in results[0].boxes:
        cls = int(box.cls[0])
        if cls in [2, 5, 7]:
            x1, y1, x2, y2 = map(int, box.xyxy[0].cpu().numpy())
            cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
            pt = Point(cx, cy)
            if inc_poly.contains(pt):
                in_excl = any(ex.contains(pt) for ex in [normalize_polygon(e) for e in cam16['roi']['exclude']])
                print(f"Frame {count}: {model.names[cls]} at ({cx}, {cy}). In Exclude: {in_excl}")
                found_inc += 1

print(f"Total frames: {count}, Found in Include: {found_inc}")
cap.release()
