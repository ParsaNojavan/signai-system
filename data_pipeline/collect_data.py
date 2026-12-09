import os
import time
from pathlib import Path
import cv2
import numpy as np
import mediapipe as mp
from utils import load_actions

BASE_DIR = Path(__file__).resolve().parent.parent
CONFIG_FILE = BASE_DIR / "dataset" / "actions.json"
DATA_PATH = BASE_DIR / "dataset" / "MP_Data"

ACTIONS = load_actions(CONFIG_FILE)
NO_SEQUENCES = 30 
SEQUENCE_LENGTH = 30
TARGET_FPS = 12   
FRAME_INTERVAL = 1.0 / TARGET_FPS

POSE_LANDMARKS = 23
HAND_LANDMARKS = 21
POSE_FEATURES = POSE_LANDMARKS * 4
HAND_FEATURES = HAND_LANDMARKS * 3
TOTAL_FEATURES = POSE_FEATURES + HAND_FEATURES + HAND_FEATURES


POSE_PAIRS = (
    (1, 4), (2, 5), (3, 6),
    (7, 8), (9, 10),
    (11, 12), (13, 14), (15, 16),
    (17, 18), (19, 20), (21, 22),
)

print(f"✅ کلمات بارگذاری‌شده ({len(ACTIONS)} کلاس): {list(ACTIONS)}")
print(f"⏱️ نرخ نمونه‌برداری قفل شده روی {TARGET_FPS} FPS (منطبق با خروجی دوربین ESP32)")

TOTAL_SEQUENCES = NO_SEQUENCES * 2

for action in ACTIONS:
    for sequence in range(TOTAL_SEQUENCES):
        os.makedirs(os.path.join(DATA_PATH, action, str(sequence)), exist_ok=True)


def extract_keypoints(results) -> np.ndarray:

    if results.pose_landmarks:
        pose_raw = results.pose_landmarks.landmark

        left_shoulder = np.array(
            [pose_raw[11].x, pose_raw[11].y, pose_raw[11].z],
            dtype=np.float32
        )
        right_shoulder = np.array(
            [pose_raw[12].x, pose_raw[12].y, pose_raw[12].z],
            dtype=np.float32
        )

        mid_shoulder = (left_shoulder + right_shoulder) / 2.0
        shoulder_dist = np.linalg.norm(left_shoulder - right_shoulder)
        scale = float(shoulder_dist) if shoulder_dist > 1e-4 else 1.0

        dx = right_shoulder[0] - left_shoulder[0]
        dy = right_shoulder[1] - left_shoulder[1]
        angle = -np.arctan2(dy, dx)

        rotation = np.array(
            [
                [np.cos(angle), -np.sin(angle)],
                [np.sin(angle),  np.cos(angle)],
            ],
            dtype=np.float32
        )

        pose_features = []
        for i in range(POSE_LANDMARKS):
            lm = pose_raw[i]
            coord = np.array([lm.x, lm.y, lm.z], dtype=np.float32)
            normalized = (coord - mid_shoulder) / scale
            rotated_xy = rotation @ normalized[:2]
            pose_features.extend([
                float(rotated_xy[0]),
                float(rotated_xy[1]),
                float(normalized[2]),
                float(lm.visibility),
            ])

        pose_feat = np.asarray(pose_features, dtype=np.float32)
    else:
        pose_feat = np.zeros(POSE_FEATURES, dtype=np.float32)

    def extract_hand(hand_landmarks) -> np.ndarray:
        if hand_landmarks is None:
            return np.zeros(HAND_FEATURES, dtype=np.float32)

        raw = hand_landmarks.landmark
        wrist = np.array([raw[0].x, raw[0].y, raw[0].z], dtype=np.float32)

        hand_scale = float(np.linalg.norm(
            np.array([raw[9].x, raw[9].y, raw[9].z], dtype=np.float32) - wrist
        ))
        if hand_scale <= 1e-4:
            hand_scale = 1.0

        points = [
            (np.array([lm.x, lm.y, lm.z], dtype=np.float32) - wrist) / hand_scale
            for lm in raw
        ]
        return np.asarray(points, dtype=np.float32).reshape(-1)

    left_hand_feat = extract_hand(results.left_hand_landmarks)
    right_hand_feat = extract_hand(results.right_hand_landmarks)

    features = np.concatenate([pose_feat, left_hand_feat, right_hand_feat]).astype(np.float32)
    return features


def mirror_keypoints(keypoints: np.ndarray) -> np.ndarray:

    mirrored = keypoints.astype(np.float32).copy()

    pose = mirrored[:POSE_FEATURES].reshape(POSE_LANDMARKS, 4)
    pose[:, 0] *= -1.0 

    for a, b in POSE_PAIRS:
        pose[[a, b]] = pose[[b, a]]

    mirrored[:POSE_FEATURES] = pose.reshape(-1)

    left_start = POSE_FEATURES
    right_start = POSE_FEATURES + HAND_FEATURES

    left_hand = mirrored[left_start:right_start].reshape(HAND_LANDMARKS, 3).copy()
    right_hand = mirrored[right_start:right_start + HAND_FEATURES].reshape(HAND_LANDMARKS, 3).copy()

    left_hand[:, 0] *= -1.0
    right_hand[:, 0] *= -1.0

    mirrored[left_start:right_start] = right_hand.reshape(-1)
    mirrored[right_start:right_start + HAND_FEATURES] = left_hand.reshape(-1)

    return mirrored

mp_holistic = mp.solutions.holistic
mp_drawing = mp.solutions.drawing_utils

cap = cv2.VideoCapture(0)
cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)

with mp_holistic.Holistic(
    min_detection_confidence=0.5,
    min_tracking_confidence=0.5,
    model_complexity=1
) as holistic:

    for action in ACTIONS:
        print(f"\n==========================================")
        print(f"🎬 آماده‌سازی برای ضبط کلمه: [{action}]")
        print(f"==========================================")

        for sequence in range(NO_SEQUENCES):

            start_wait = time.time()
            while time.time() - start_wait < 1.2:
                ret, frame = cap.read()
                if not ret:
                    break

                countdown = max(0.0, 1.2 - (time.time() - start_wait))
                cv2.putText(frame, f'GET READY... {countdown:.1f}s', (160, 240),
                            cv2.FONT_HERSHEY_SIMPLEX, 1.1, (0, 255, 255), 3, cv2.LINE_AA)
                cv2.putText(frame, f'Action: {action} (#{sequence + 1}/{NO_SEQUENCES})', (20, 40),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 255, 0), 2, cv2.LINE_AA)
                cv2.imshow('SignAI Collector', frame)
                if cv2.waitKey(1) & 0xFF == ord('q'):
                    cap.release()
                    cv2.destroyAllWindows()
                    exit()

            for frame_num in range(SEQUENCE_LENGTH):
                loop_start = time.time()

                ret, frame = cap.read()
                if not ret:
                    break

                image = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                image.flags.writeable = False
                results = holistic.process(image)
                image.flags.writeable = True
                image = cv2.cvtColor(image, cv2.COLOR_RGB2BGR)

                mp_drawing.draw_landmarks(image, results.pose_landmarks, mp_holistic.POSE_CONNECTIONS)
                mp_drawing.draw_landmarks(image, results.left_hand_landmarks, mp_holistic.HAND_CONNECTIONS)
                mp_drawing.draw_landmarks(image, results.right_hand_landmarks, mp_holistic.HAND_CONNECTIONS)

                cv2.putText(image, f'REC [ {frame_num + 1} / {SEQUENCE_LENGTH} ]', (20, 80),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.75, (0, 0, 255), 2, cv2.LINE_AA)
                cv2.putText(image, f'Action: {action} (#{sequence + 1})', (20, 40),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 255, 0), 2, cv2.LINE_AA)
                cv2.imshow('SignAI Collector', image)

                keypoints = extract_keypoints(results)

                npy_path_orig = os.path.join(DATA_PATH, action, str(sequence), str(frame_num))
                np.save(npy_path_orig, keypoints)

                mirrored_seq_id = str(sequence + NO_SEQUENCES)
                mirrored_keypoints = mirror_keypoints(keypoints)
                npy_path_mirr = os.path.join(DATA_PATH, action, mirrored_seq_id, str(frame_num))
                np.save(npy_path_mirr, mirrored_keypoints)

                if cv2.waitKey(1) & 0xFF == ord('q'):
                    cap.release()
                    cv2.destroyAllWindows()
                    exit()

                elapsed = time.time() - loop_start
                if elapsed < FRAME_INTERVAL:
                    time.sleep(FRAME_INTERVAL - elapsed)

cap.release()
cv2.destroyAllWindows()
print("\n🎉 ضبط داده‌ها به پایان رسید.")
print(f"💡 به ازای هر کلمه، ۶۰ نمونه ذخیره شد (۳۰ اصلی + ۳۰ قرینهٔ کاملاً آینه‌ای برای بی‌تفاوتی دست چپ و راست).")
