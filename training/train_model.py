import os
import json
from pathlib import Path
import numpy as np
import torch
import torch.nn as nn
from torch.utils.data import Dataset, DataLoader
from sklearn.model_selection import StratifiedGroupKFold
import matplotlib.pyplot as plt

from model import SignLanguageBiLSTM

# ==================== مسیرها و تنظیمات ====================
BASE_DIR = Path(__file__).resolve().parent.parent
DATA_PATH = BASE_DIR / "dataset" / "MP_Data"
ACTIONS_FILE = BASE_DIR / "dataset" / "actions.json"
MODELS_DIR = BASE_DIR / "models"
MODELS_DIR.mkdir(parents=True, exist_ok=True)

# هایپرپارامترها
BATCH_SIZE = 32
HIDDEN_SIZE = 128
NUM_LAYERS = 2
EPOCHS = 70
LEARNING_RATE = 1e-3
WEIGHT_DECAY = 1e-4
DROPOUT = 0.3

class SignDataset(Dataset):
    def __init__(self, sequences, labels, augment=False):
        self.sequences = torch.tensor(sequences, dtype=torch.float32)
        self.labels = torch.tensor(labels, dtype=torch.long)
        self.augment = augment

    def __len__(self):
        return len(self.labels)

    def __getitem__(self, idx):
        seq = self.sequences[idx].clone()

        if self.augment:

            if torch.rand(1).item() < 0.6:
                noise = torch.randn_like(seq) * 0.015
                seq = seq + noise

            if torch.rand(1).item() < 0.4:
                scale = float(torch.empty(1).uniform_(0.95, 1.05).item())
                seq = seq * scale

        return seq, self.labels[idx]


def load_dataset():
    if not ACTIONS_FILE.exists():
        raise FileNotFoundError(f"فایل اقدامات پیدا نشد: {ACTIONS_FILE}")

    with open(ACTIONS_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)
        actions = data["actions"] if isinstance(data, dict) and "actions" in data else data

    action_map = {action: idx for idx, action in enumerate(actions)}

    sequences, labels, groups = [], [], []
    print("⏳ در حال بارگذاری فریم‌های ذخیره‌شده...")

    for action in actions:
        action_path = DATA_PATH / action
        if not action_path.exists():
            continue

        for seq_folder in sorted(os.listdir(action_path), key=lambda x: int(x) if x.isdigit() else x):
            seq_path = action_path / seq_folder
            if not seq_path.is_dir():
                continue

            window = []
            files = sorted(
                os.listdir(seq_path),
                key=lambda x: int(Path(x).stem) if Path(x).stem.isdigit() else 0
            )

            if len(files) < 30:
                continue

            for frame_file in files[:30]:
                res = np.load(seq_path / frame_file)
                window.append(res)

            sequences.append(window)
            labels.append(action_map[action])

            seq_id = int(seq_folder) if seq_folder.isdigit() else 0
            base_group_id = f"{action}_{seq_id % 30}"
            groups.append(base_group_id)

    X = np.asarray(sequences, dtype=np.float32)
    y = np.asarray(labels, dtype=np.int64)
    groups = np.asarray(groups)

    print(f"✅ بارگذاری تکمیل شد: {X.shape[0]} توالی حرکتی | طول توالی: {X.shape[1]} فریم | ابعاد فیچر: {X.shape[2]}")
    return X, y, groups, actions


def main():
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    if torch.cuda.is_available():
        print(f"🚀 شتاب‌دهنده: {torch.cuda.get_device_name(0)} (CUDA فعال)")
    else:
        print("⚠️ شتاب‌دهنده CUDA یافت نشد، اجرا روی CPU انجام می‌شود.")

    X, y, groups, actions = load_dataset()

    sgkf = StratifiedGroupKFold(n_splits=5)
    train_idx, val_idx = next(sgkf.split(X, y, groups))

    X_train, y_train = X[train_idx], y[train_idx]
    X_val, y_val = X[val_idx], y[val_idx]

    train_dataset = SignDataset(X_train, y_train, augment=True)
    val_dataset = SignDataset(X_val, y_val, augment=False)

    train_loader = DataLoader(
        train_dataset,
        batch_size=BATCH_SIZE,
        shuffle=True,
        pin_memory=torch.cuda.is_available(),
    )
    val_loader = DataLoader(
        val_dataset,
        batch_size=BATCH_SIZE,
        shuffle=False,
        pin_memory=torch.cuda.is_available(),
    )

    sequence_length = X.shape[1]
    input_size = X.shape[2]
    num_classes = len(actions)

    model = SignLanguageBiLSTM(
        input_size=input_size,
        hidden_size=HIDDEN_SIZE,
        num_layers=NUM_LAYERS,
        num_classes=num_classes,
        dropout=DROPOUT,
    ).to(device)

    criterion = nn.CrossEntropyLoss(label_smoothing=0.05)
    optimizer = torch.optim.AdamW(model.parameters(), lr=LEARNING_RATE, weight_decay=WEIGHT_DECAY)
    scheduler = torch.optim.lr_scheduler.ReduceLROnPlateau(
        optimizer, mode="min", factor=0.5, patience=6, min_lr=1e-5
    )

    history = {"train_loss": [], "val_loss": [], "val_acc": []}
    best_val_loss = float("inf")
    best_val_acc = 0.0

    print("\n🔥 شروع فرآیند یادگیری...")
    for epoch in range(1, EPOCHS + 1):

        model.train()
        train_loss = 0.0
        for batch_x, batch_y in train_loader:
            batch_x, batch_y = batch_x.to(device), batch_y.to(device)

            optimizer.zero_grad(set_to_none=True)
            outputs = model(batch_x)
            loss = criterion(outputs, batch_y)
            loss.backward()

            torch.nn.utils.clip_grad_norm_(model.parameters(), max_norm=2.0)

            optimizer.step()
            train_loss += loss.item() * batch_x.size(0)

        train_loss /= len(train_loader.dataset)

        model.eval()
        val_loss = 0.0
        correct = 0
        with torch.no_grad():
            for batch_x, batch_y in val_loader:
                batch_x, batch_y = batch_x.to(device), batch_y.to(device)
                outputs = model(batch_x)
                loss = criterion(outputs, batch_y)
                val_loss += loss.item() * batch_x.size(0)

                preds = torch.argmax(outputs, dim=1)
                correct += (preds == batch_y).sum().item()

        val_loss /= len(val_loader.dataset)
        val_acc = (correct / len(val_loader.dataset)) * 100
        scheduler.step(val_loss)

        history["train_loss"].append(train_loss)
        history["val_loss"].append(val_loss)
        history["val_acc"].append(val_acc)

        if epoch % 5 == 0 or epoch == 1:
            current_lr = optimizer.param_groups[0]["lr"]
            print(
                f"Epoch [{epoch:02d}/{EPOCHS:02d}] | "
                f"Train Loss: {train_loss:.4f} | "
                f"Val Loss: {val_loss:.4f} | "
                f"Val Acc: {val_acc:.2f}% | "
                f"LR: {current_lr:.6f}"
            )

        if val_loss < best_val_loss:
            best_val_loss = val_loss
            best_val_acc = val_acc
            torch.save(
                {
                    "model_state_dict": model.state_dict(),
                    "input_size": input_size,
                    "hidden_size": HIDDEN_SIZE,
                    "num_layers": NUM_LAYERS,
                    "num_classes": num_classes,
                    "dropout": DROPOUT,
                    "sequence_length": sequence_length,
                    "classes": actions,
                    "actions": actions,
                },
                MODELS_DIR / "best_model.pth",
            )

    print(f"\n🎉 فرآیند آموزش پایان یافت.")
    print(f"🏆 بهترین Val Loss: {best_val_loss:.4f} (دقت مدل: {best_val_acc:.2f}%)")
    print(f"💾 مدل ذخیره شد در: {MODELS_DIR / 'best_model.pth'}")

    plt.figure(figsize=(10, 4))
    plt.subplot(1, 2, 1)
    plt.plot(history["train_loss"], label="Train Loss")
    plt.plot(history["val_loss"], label="Val Loss")
    plt.legend()
    plt.title("Loss (CrossEntropy + Smoothing)")

    plt.subplot(1, 2, 2)
    plt.plot(history["val_acc"], label="Val Accuracy", color="green")
    plt.legend()
    plt.title("Validation Accuracy (%)")

    chart_path = MODELS_DIR / "training_result.png"
    plt.savefig(chart_path)
    plt.close()
    print(f"📊 نمودار در مسیر {chart_path} ذخیره شد.")


if __name__ == "__main__":
    main()
