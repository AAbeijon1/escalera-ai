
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

def create_roi_validator(include_coords, exclude_coords_list):
    include_poly = normalize_polygon(include_coords)
    exclude_polys = [normalize_polygon(excl) for excl in exclude_coords_list]
    exclude_polys = [p for p in exclude_polys if p]
    if not include_poly:
        raise ValueError("Invalid include poly")
    def is_inside(cx, cy):
        pt = Point(cx, cy)
        if not include_poly.contains(pt):
            return False
        return not any(excl.contains(pt) for excl in exclude_polys if excl)
    return is_inside

# Load Cam 16 ROI
with open("/srv/objects/config/cameras.yaml") as f:
    config = yaml.safe_load(f)
cam16 = next(c for c in config['camaras'] if c['id'] == 16)
roi_validate = create_roi_validator(cam16['roi']['include'], cam16['roi']['exclude'])

model = YOLO("/srv/objects/models/yolov8m.pt")
video_path = "/srv/capture/data/CAM16/CAP_CAM16_20260123_201000.mp4"

cap = cv2.VideoCapture(video_path)
count = 0
found = 0
found_in_roi = 0
while True:
    ret, frame = cap.read()
    if not ret: break
    count += 1
    if count % 10 != 0: continue
    
    results = model.predict(frame, conf=0.3, verbose=False) # service uses 0.3
    for box in results[0].boxes:
        cls = int(box.cls[0])
        conf = float(box.conf[0])
        if cls in [2, 5, 7]:
            x1, y1, x2, y2 = map(int, box.xyxy[0].cpu().numpy())
            cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
            found += 1
            if roi_validate(cx, cy):
                print(f"Frame {count}: Found {model.names[cls]} with conf {conf} AT ROI ({cx}, {cy})")
                found_in_roi += 1
            else:
                # print(f"Frame {count}: Found {model.names[cls]} OUTSIDE ROI ({cx}, {cy})")
                pass

print(f"Total frames: {count}, Detections: {found}, In ROI: {found_in_roi}")
cap.release()
