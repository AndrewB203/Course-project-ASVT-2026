"""Детекция человека: нейросеть YOLOv8n-seg (силуэт-маска) + fallback HOG/Haar.

YOLOv8n-seg — свёрточная нейросеть (backbone CSPDarknet, neck PAN-FPN,
две головы: detection + segmentation), обученная на COCO (класс person).
Сегментационная маска объекта и есть силуэт человека: она очерчивает
контуры тела, а не просто рамку, поэтому работает как детектор силуэта.
Если ultralytics не установлен — автоматический fallback на HOG + Haar.
"""

import cv2
import numpy as np

try:
    from ultralytics import YOLO
    _seg = YOLO("yolov8n-seg.pt")
    _HAS_YOLO = True
except Exception:
    _HAS_YOLO = False

_person_detector = cv2.HOGDescriptor()
_person_detector.setSVMDetector(cv2.HOGDescriptor_getDefaultPeopleDetector())
_face_front = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
_face_profile = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_profileface.xml")


def detect_person_and_faces(image_bytes: bytes) -> dict:
    arr = np.frombuffer(image_bytes, np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("Не удалось декодировать изображение")

    h, w = img.shape[:2]
    res = {
        "persons": 0, "faces": 0, "detected": False, "method": "hog+haar",
        "person_boxes": [], "face_boxes": [], "masks": [],
        "confidence": 0.0, "image_width": w, "image_height": h,
    }

    if _HAS_YOLO:
        res["method"] = "yolov8n-seg (нейросеть)"
        preds = _seg.predict(img, conf=0.35, verbose=False)
        boxes, masks, confs = [], [], []
        for r in preds:
            for i, cls in enumerate(r.boxes.cls):
                if int(cls) != 0:  # 0 = person в COCO
                    continue
                x1, y1, x2, y2 = [int(v) for v in r.boxes.xyxy[i]]
                boxes.append([x1, y1, x2 - x1, y2 - y1])
                confs.append(float(r.boxes.conf[i]))
                if r.masks is not None:
                    m = r.masks.data[i].cpu().numpy()
                    m = cv2.resize(m, (w, h), interpolation=cv2.INTER_NEAREST)
                    masks.append((m > 0.5).astype(np.uint8))
        res["persons"] = len(boxes)
        res["person_boxes"] = boxes
        res["masks"] = masks
        res["confidence"] = float(np.mean(confs)) if confs else 0.0
    else:
        scale = 1.0
        small = img
        if w > 800:
            scale = 800.0 / w
            small = cv2.resize(img, (int(w * scale), int(h * scale)))
        boxes, weights = _person_detector.detectMultiScale(small, winStride=(8, 8), padding=(4, 4), scale=1.05)
        res["persons"] = len(boxes)
        res["person_boxes"] = [[int(x / scale), int(y / scale), int(bw / scale), int(bh / scale)] for (x, y, bw, bh) in boxes]
        if len(weights) > 0:
            res["confidence"] = float(np.mean(weights))

    gray = cv2.equalizeHist(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY))
    faces = list(_face_front.detectMultiScale(gray, 1.3, 5)) + list(_face_profile.detectMultiScale(gray, 1.3, 5))
    res["faces"] = len(faces)
    res["face_boxes"] = [[int(x), int(y), int(bw), int(bh)] for (x, y, bw, bh) in faces]

    res["detected"] = res["persons"] > 0 or res["faces"] > 0
    return res


def annotate_image(image_bytes: bytes, detection: dict) -> bytes:
    arr = np.frombuffer(image_bytes, np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)

    # Силуэты: полупрозрачная заливка маски + контур (если есть маски YOLO)
    for m in detection.get("masks", []):
        overlay = img.copy()
        overlay[m == 1] = (0, 255, 120)
        img = cv2.addWeighted(overlay, 0.35, img, 0.65, 0)
        contours, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        cv2.drawContours(img, contours, -1, (0, 255, 120), 2)

    for (x, y, bw, bh) in detection.get("person_boxes", []):
        cv2.rectangle(img, (x, y), (x + bw, y + bh), (0, 255, 0), 2)
        cv2.putText(img, f"PERSON {detection.get('confidence', 0):.2f}", (x, max(20, y - 10)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2)

    for (x, y, bw, bh) in detection.get("face_boxes", []):
        cv2.rectangle(img, (x, y), (x + bw, y + bh), (255, 100, 0), 2)
        cv2.putText(img, "FACE", (x, max(20, y - 10)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 100, 0), 2)

    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 90])
    return buf.tobytes() if ok else image_bytes