
import cv2
from ultralytics import YOLO
import os

model = YOLO("/srv/objects/models/yolov8m.pt")
video_path = "/srv/capture/data/CAM16/CAP_CAM16_20260123_201000.mp4"

if not os.path.exists(video_path):
    print(f"File not found: {video_path}")
    exit(1)

cap = cv2.VideoCapture(video_path)
count = 0
found = 0
while True:
    ret, frame = cap.read()
    if not ret: break
    count += 1
    if count % 10 != 0: continue # Check every 10 frames
    
    results = model.predict(frame, conf=0.1, verbose=False) # Low conf to see what it sees
    for box in results[0].boxes:
        cls = int(box.cls[0])
        conf = float(box.conf[0])
        if cls in [2, 5, 7]: # car, bus, truck
            print(f"Frame {count}: Found {model.names[cls]} with conf {conf}")
            found += 1

print(f"Total frames: {count}, Detections: {found}")
cap.release()
