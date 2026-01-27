
import cv2
import glob
import os

videos = glob.glob("/srv/capture/data/CAM16/*.mp4")[:5]
for v in videos:
    cap = cv2.VideoCapture(v)
    fps = cap.get(cv2.CAP_PROP_FPS)
    step = int(fps / 4)
    print(f"Video: {os.path.basename(v)}, FPS: {fps}, Step (fps/4): {step}, Max(1, step): {max(1, step)}")
    cap.release()
