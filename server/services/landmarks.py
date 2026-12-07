import numpy as np

POSE_LANDMARKS = 23
HAND_LANDMARKS = 21

POSE_FEATURES = POSE_LANDMARKS * 4  
HAND_FEATURES = HAND_LANDMARKS * 3  
TOTAL_FEATURES = POSE_FEATURES + HAND_FEATURES + HAND_FEATURES 

POSE_PAIRS = (
    (1, 4), (2, 5), (3, 6),            
    (7, 8),                            
    (9, 10),                            
    (11, 12),                           
    (13, 14),                           
    (15, 16),                          
    (17, 18), (19, 20), (21, 22),       
)


def extract_keypoints(results) -> np.ndarray:

    if results.pose_landmarks:
        pose_raw = results.pose_landmarks.landmark

        left_shoulder = np.array([pose_raw[11].x, pose_raw[11].y, pose_raw[11].z], dtype=np.float32)
        right_shoulder = np.array([pose_raw[12].x, pose_raw[12].y, pose_raw[12].z], dtype=np.float32)

        mid_shoulder = (left_shoulder + right_shoulder) * 0.5
        shoulder_dist = float(np.linalg.norm(left_shoulder - right_shoulder))
        scale = shoulder_dist if shoulder_dist > 1e-3 else 1.0

        dx = (right_shoulder[0] - left_shoulder[0]) / scale
        dy = (right_shoulder[1] - left_shoulder[1]) / scale

        rotation = np.array([
            [dx,  dy],
            [-dy, dx],
        ], dtype=np.float32)

        pose_features = []
        for i in range(POSE_LANDMARKS):
            lm = pose_raw[i]
            coord = np.array([lm.x, lm.y, lm.z], dtype=np.float32)

            norm_coord = (coord - mid_shoulder) / scale

            rotated_xy = rotation @ norm_coord[:2]

            pose_features.extend([
                float(rotated_xy[0]),
                float(rotated_xy[1]),
                float(norm_coord[2]),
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

        mcp_mid = np.array([raw[9].x, raw[9].y, raw[9].z], dtype=np.float32)
        hand_scale = float(np.linalg.norm(mcp_mid - wrist))
        if hand_scale < 1e-3:
            hand_scale = 1.0

        points = [
            (np.array([lm.x, lm.y, lm.z], dtype=np.float32) - wrist) / hand_scale
            for lm in raw
        ]
        return np.asarray(points, dtype=np.float32).reshape(-1)

    left_hand_feat = extract_hand(results.left_hand_landmarks)
    right_hand_feat = extract_hand(results.right_hand_landmarks)

    return np.concatenate([pose_feat, left_hand_feat, right_hand_feat]).astype(np.float32)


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

    return np.ascontiguousarray(mirrored, dtype=np.float32)


def check_hand_activity(results) -> bool:
    if results is None:
        return False
    return results.left_hand_landmarks is not None or results.right_hand_landmarks is not None
