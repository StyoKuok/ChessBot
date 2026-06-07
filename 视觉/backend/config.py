from __future__ import annotations

import json
from pathlib import Path
from threading import Lock
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class AppConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")

    camera_index: int = 0
    board_size_mode: Literal["auto", "manual"] = "auto"
    board_points_override: int = Field(default=9, ge=3, le=25)
    board_square_cols: int = Field(default=10, ge=2, le=30)
    board_square_rows: int = Field(default=10, ge=2, le=30)
    calibration_pattern_cols: int = Field(default=9, ge=3, le=25)
    calibration_pattern_rows: int = Field(default=9, ge=3, le=25)
    calibration_square_px: int = Field(default=90, ge=20, le=300)
    min_board_area_ratio: float = Field(default=0.08, gt=0.01, lt=0.95)
    polygon_epsilon_ratio: float = Field(default=0.02, gt=0.001, lt=0.2)
    threshold_block_size: int = Field(default=31, ge=3, le=101)
    threshold_c: int = Field(default=7, ge=-30, le=30)
    grid_switch_confirm_frames: int = Field(default=4, ge=1, le=30)
    grid_hold_bad_frames: int = Field(default=6, ge=0, le=30)
    grid_smoothing_alpha: float = Field(default=0.78, gt=0.0, lt=1.0)
    piece_min_area: float = Field(default=250.0, ge=10.0, le=100000.0)
    piece_max_area: float = Field(default=15000.0, ge=50.0, le=500000.0)
    piece_circularity_min: float = Field(default=0.55, gt=0.05, lt=1.5)
    snap_distance_ratio: float = Field(default=0.42, gt=0.05, lt=1.0)
    show_debug_overlay: bool = True

    @field_validator("threshold_block_size")
    @classmethod
    def validate_block_size(cls, value: int) -> int:
        if value % 2 == 0:
            return value + 1
        return value

    @field_validator("piece_max_area")
    @classmethod
    def validate_piece_areas(cls, value: float, info) -> float:
        min_area = info.data.get("piece_min_area")
        if min_area is not None and value <= min_area:
            return float(min_area) + 1.0
        return value


class ConfigManager:
    def __init__(self, path: Path):
        self._path = path
        self._lock = Lock()

    def load(self) -> AppConfig:
        with self._lock:
            if not self._path.exists():
                cfg = AppConfig()
                self._write_unlocked(cfg)
                return cfg
            data = json.loads(self._path.read_text(encoding="utf-8"))
            cfg = AppConfig(**data)
            self._write_unlocked(cfg)
            return cfg

    def save(self, config: AppConfig) -> AppConfig:
        with self._lock:
            self._write_unlocked(config)
            return config

    def update(self, current: AppConfig, patch: dict) -> AppConfig:
        merged = current.model_copy(update=patch)
        return self.save(AppConfig(**merged.model_dump()))

    def _write_unlocked(self, config: AppConfig) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.write_text(
            json.dumps(config.model_dump(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
