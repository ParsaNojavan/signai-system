import torch
import torch.nn as nn


class SignLanguageBiLSTM(nn.Module):
    def __init__(
        self,
        input_size: int = 218,
        hidden_size: int = 128,
        num_layers: int = 2,
        num_classes: int = 5,
        dropout: float = 0.3,
    ):
        super(SignLanguageBiLSTM, self).__init__()

        self.input_proj = nn.Sequential(
            nn.Linear(input_size, hidden_size),
            nn.LayerNorm(hidden_size),
            nn.ReLU(),
            nn.Dropout(dropout * 0.5),
        )

        self.lstm = nn.LSTM(
            input_size=hidden_size,
            hidden_size=hidden_size,
            num_layers=num_layers,
            batch_first=True,
            bidirectional=True,
            dropout=dropout if num_layers > 1 else 0.0,
        )

        self.fc = nn.Sequential(
            nn.Linear(hidden_size * 4, 128),
            nn.BatchNorm1d(128),
            nn.ReLU(),
            nn.Dropout(dropout),
            nn.Linear(128, 64),
            nn.ReLU(),
            nn.Dropout(dropout * 0.5),
            nn.Linear(64, num_classes),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:

        x = self.input_proj(x)

        lstm_out, _ = self.lstm(x)

        avg_pool = torch.mean(lstm_out, dim=1)           
        max_pool, _ = torch.max(lstm_out, dim=1)

        combined = torch.cat([avg_pool, max_pool], dim=1)

        out = self.fc(combined)
        return out
