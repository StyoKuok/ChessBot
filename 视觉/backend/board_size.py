from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np


@dataclass
class BoardGridResult:
    points_per_side: int | None
    total_points: int | None
    confidence: str
    message: str
    horizontal_lines: list[float]
    vertical_lines: list[float]
    intersections: list[list[float]]
    rectified_intersections: list[list[float]]
    raw_horizontal_peaks: list[int]
    raw_vertical_peaks: list[int]
    board_bbox: list[float] | None
    board_quad: list[list[float]] | None
    binary: np.ndarray
    horizontal_mask: np.ndarray
    vertical_mask: np.ndarray
    board_region_mask: np.ndarray
    rectified_board: np.ndarray
    board_inverse_matrix: np.ndarray | None


def build_manual_board_grid(
    warped: np.ndarray,
    corners: list[list[float]],
    board_square_cols: int,
    board_square_rows: int,
) -> BoardGridResult:
    quad = _order_quad_points(np.asarray(corners, dtype=np.float32))
    points_x = max(1, int(board_square_cols) - 1)
    points_y = max(1, int(board_square_rows) - 1)

    board_region_mask = np.zeros(warped.shape[:2], dtype=np.uint8)
    cv2.fillConvexPoly(board_region_mask, quad.astype(np.int32), 255)
    xs = quad[:, 0]
    ys = quad[:, 1]
    board_bbox = [float(xs.min()), float(ys.min()), float(xs.max()), float(ys.max())]

    horizontal_lines = []
    vertical_lines = []
    intersections = []
    rectified_intersections = []
    for row in range(1, points_y + 1):
        ty = row / float(board_square_rows)
        left = _lerp_point(quad[0], quad[3], ty)
        right = _lerp_point(quad[1], quad[2], ty)
        horizontal_lines.append(float((left[1] + right[1]) * 0.5))
        for col in range(1, points_x + 1):
            tx = col / float(board_square_cols)
            point = _lerp_point(left, right, tx)
            intersections.append([float(point[0]), float(point[1])])
            rectified_intersections.append(
                [
                    float(col * warped.shape[1] / max(1, board_square_cols)),
                    float(row * warped.shape[0] / max(1, board_square_rows)),
                ]
            )
    for col in range(1, points_x + 1):
        tx = col / float(board_square_cols)
        top = _lerp_point(quad[0], quad[1], tx)
        bottom = _lerp_point(quad[3], quad[2], tx)
        vertical_lines.append(float((top[0] + bottom[0]) * 0.5))

    empty = np.zeros(warped.shape[:2], dtype=np.uint8)
    return BoardGridResult(
        points_per_side=min(points_x, points_y),
        total_points=points_x * points_y,
        confidence="high",
        message="Manual board corners defined and fixed",
        horizontal_lines=horizontal_lines,
        vertical_lines=vertical_lines,
        intersections=intersections,
        rectified_intersections=intersections,
        raw_horizontal_peaks=[int(round(v)) for v in horizontal_lines],
        raw_vertical_peaks=[int(round(v)) for v in vertical_lines],
        board_bbox=board_bbox,
        board_quad=quad.astype(float).tolist(),
        binary=empty,
        horizontal_mask=empty,
        vertical_mask=empty,
        board_region_mask=board_region_mask,
        rectified_board=warped.copy(),
        board_inverse_matrix=None,
    )


def _order_quad_points(points: np.ndarray) -> np.ndarray:
    pts = np.asarray(points, dtype=np.float32).reshape(4, 2)
    sums = pts.sum(axis=1)
    diffs = pts[:, 1] - pts[:, 0]
    ordered = np.zeros((4, 2), dtype=np.float32)
    ordered[0] = pts[np.argmin(sums)]
    ordered[1] = pts[np.argmin(diffs)]
    ordered[2] = pts[np.argmax(sums)]
    ordered[3] = pts[np.argmax(diffs)]
    return ordered


def _lerp_point(a: np.ndarray, b: np.ndarray, t: float) -> np.ndarray:
    return (1.0 - t) * a + t * b
