from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import cv2
import numpy as np


@dataclass
class CalibrationDetection:
    inner_corners: np.ndarray
    outer_corners: np.ndarray
    debug: dict[str, Any]


@dataclass
class CalibrationResult:
    outer_corners: np.ndarray
    perspective_matrix: np.ndarray
    inverse_matrix: np.ndarray
    warped: np.ndarray
    output_size: tuple[int, int]
    debug: dict[str, Any]


def order_quad_points(points: np.ndarray) -> np.ndarray:
    pts = np.asarray(points, dtype=np.float32).reshape(4, 2)
    sums = pts.sum(axis=1)
    diffs = pts[:, 1] - pts[:, 0]
    ordered = np.zeros((4, 2), dtype=np.float32)
    ordered[0] = pts[np.argmin(sums)]
    ordered[1] = pts[np.argmin(diffs)]
    ordered[2] = pts[np.argmax(sums)]
    ordered[3] = pts[np.argmax(diffs)]
    return ordered


def detect_calibration_board(
    image: np.ndarray,
    pattern_cols: int,
    pattern_rows: int,
) -> CalibrationDetection:
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    flags = 0
    flags |= getattr(cv2, "CALIB_CB_EXHAUSTIVE", 0)
    flags |= getattr(cv2, "CALIB_CB_ACCURACY", 0)
    flags |= getattr(cv2, "CALIB_CB_NORMALIZE_IMAGE", 0)
    ok, corners = cv2.findChessboardCornersSB(gray, (pattern_cols, pattern_rows), flags=flags)
    if not ok or corners is None:
        raise ValueError("Calibration checkerboard was not found")

    grid = corners.reshape(pattern_rows, pattern_cols, 2).astype(np.float32)
    outer = _extrapolate_outer_corners(grid)
    return CalibrationDetection(
        inner_corners=grid,
        outer_corners=order_quad_points(outer),
        debug={
            "pattern_cols": pattern_cols,
            "pattern_rows": pattern_rows,
            "inner_corner_count": int(pattern_cols * pattern_rows),
        },
    )


def build_calibration(
    image: np.ndarray,
    outer_corners: np.ndarray,
    squares_x: int,
    squares_y: int,
    calibration_square_px: int,
) -> CalibrationResult:
    width = max(2, int(round(squares_x * calibration_square_px)))
    height = max(2, int(round(squares_y * calibration_square_px)))
    dst = np.array(
        [
            [0, 0],
            [width - 1, 0],
            [width - 1, height - 1],
            [0, height - 1],
        ],
        dtype=np.float32,
    )
    base_matrix = cv2.getPerspectiveTransform(outer_corners.astype(np.float32), dst)
    image_h, image_w = image.shape[:2]
    source_image_corners = np.array(
        [[0, 0], [image_w - 1, 0], [image_w - 1, image_h - 1], [0, image_h - 1]],
        dtype=np.float32,
    )
    warped_image_corners = project_points(source_image_corners, base_matrix)
    min_xy = warped_image_corners.min(axis=0)
    max_xy = warped_image_corners.max(axis=0)

    shift = np.array(
        [
            [1.0, 0.0, -float(min_xy[0])],
            [0.0, 1.0, -float(min_xy[1])],
            [0.0, 0.0, 1.0],
        ],
        dtype=np.float32,
    )
    perspective_matrix = shift @ base_matrix
    output_w = max(2, int(np.ceil(max_xy[0] - min_xy[0])) + 1)
    output_h = max(2, int(np.ceil(max_xy[1] - min_xy[1])) + 1)
    warped = cv2.warpPerspective(image, perspective_matrix, (output_w, output_h))
    inverse_matrix = np.linalg.inv(perspective_matrix)
    return CalibrationResult(
        outer_corners=outer_corners.astype(np.float32),
        perspective_matrix=perspective_matrix,
        inverse_matrix=inverse_matrix,
        warped=warped,
        output_size=(output_w, output_h),
        debug={
            "destination_size": [width, height],
            "warped_output_size": [output_w, output_h],
        },
    )


def warp_with_matrix(
    image: np.ndarray,
    matrix: np.ndarray,
    output_size: tuple[int, int],
) -> np.ndarray:
    return cv2.warpPerspective(image, matrix, output_size)


def project_points(points: np.ndarray, matrix: np.ndarray) -> np.ndarray:
    pts = np.asarray(points, dtype=np.float32).reshape(-1, 1, 2)
    return cv2.perspectiveTransform(pts, matrix).reshape(-1, 2)


def _extrapolate_outer_corners(grid: np.ndarray) -> np.ndarray:
    top_left = grid[0, 0]
    top_right = grid[0, -1]
    bottom_left = grid[-1, 0]
    bottom_right = grid[-1, -1]

    top_step = grid[0, 1] - grid[0, 0]
    left_step = grid[1, 0] - grid[0, 0]
    right_step = grid[1, -1] - grid[0, -1]
    bottom_step = grid[-1, 1] - grid[-1, 0]

    outer = np.array(
        [
            top_left - 0.5 * top_step - 0.5 * left_step,
            top_right + 0.5 * top_step - 0.5 * right_step,
            bottom_right + 0.5 * (grid[-1, -1] - grid[-1, -2]) + 0.5 * (grid[-1, -1] - grid[-2, -1]),
            bottom_left - 0.5 * bottom_step + 0.5 * (grid[-1, 0] - grid[-2, 0]),
        ],
        dtype=np.float32,
    )
    return outer
