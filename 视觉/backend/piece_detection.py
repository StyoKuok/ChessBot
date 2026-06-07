from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np


@dataclass
class PieceDetectionResult:
    found: bool
    center: tuple[float, float] | None
    coord: tuple[int, int] | None
    distance: float | None
    binary: np.ndarray
    contour: np.ndarray | None
    message: str


@dataclass
class BaselinePieceDetectionResult:
    found: bool
    center: tuple[float, float] | None
    coord: tuple[int, int] | None
    score: float | None
    threshold: float
    occupied_indices: list[int]
    new_indices: list[int]
    scores: list[float]
    binary: np.ndarray
    contour: np.ndarray | None
    message: str


def detect_single_black_piece(
    warped: np.ndarray,
    intersections: list[list[float]],
    board_region_mask: np.ndarray,
    piece_min_area: float,
    piece_max_area: float,
    piece_circularity_min: float,
    snap_distance_ratio: float,
) -> PieceDetectionResult:
    if len(intersections) < 9:
        empty = np.zeros(warped.shape[:2], dtype=np.uint8)
        return PieceDetectionResult(
            found=False,
            center=None,
            coord=None,
            distance=None,
            binary=empty,
            contour=None,
            message="Board intersections are not available yet",
        )

    gray = cv2.cvtColor(warped, cv2.COLOR_BGR2GRAY)
    blur = cv2.GaussianBlur(gray, (7, 7), 0)
    _, otsu = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    adaptive = cv2.adaptiveThreshold(
        blur,
        255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY_INV,
        31,
        6,
    )
    binary = cv2.bitwise_and(otsu, adaptive)
    binary = cv2.bitwise_and(binary, board_region_mask)
    spacing = _estimate_spacing(np.asarray(intersections, dtype=np.float32))
    horizontal_kernel = cv2.getStructuringElement(
        cv2.MORPH_RECT,
        (max(15, int(round(spacing * 0.9))), 1),
    )
    vertical_kernel = cv2.getStructuringElement(
        cv2.MORPH_RECT,
        (1, max(15, int(round(spacing * 0.9)))),
    )
    horizontal_mask = cv2.morphologyEx(binary, cv2.MORPH_OPEN, horizontal_kernel)
    vertical_mask = cv2.morphologyEx(binary, cv2.MORPH_OPEN, vertical_kernel)
    grid_mask = cv2.bitwise_or(horizontal_mask, vertical_mask)
    binary = cv2.subtract(binary, grid_mask)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    binary = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, kernel, iterations=2)
    binary = cv2.morphologyEx(binary, cv2.MORPH_OPEN, kernel, iterations=1)

    contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    best_score = -1.0
    best_contour = None
    best_center = None
    best_coord = None
    best_distance = None
    for contour in contours:
        area = float(cv2.contourArea(contour))
        if area < piece_min_area or area > piece_max_area:
            continue
        perimeter = float(cv2.arcLength(contour, True))
        if perimeter <= 1e-6:
            continue
        circularity = float(4.0 * np.pi * area / (perimeter * perimeter))
        if circularity < piece_circularity_min:
            continue
        x, y, w, h = cv2.boundingRect(contour)
        aspect = max(w, h) / max(1.0, min(w, h))
        if aspect > 1.55:
            continue
        moments = cv2.moments(contour)
        if abs(moments["m00"]) <= 1e-6:
            continue
        cx = float(moments["m10"] / moments["m00"])
        cy = float(moments["m01"] / moments["m00"])
        coord, distance = snap_to_intersections(cx, cy, intersections, snap_distance_ratio)
        darkness = 1.0 - (cv2.mean(gray, mask=_contour_mask(gray.shape, contour))[0] / 255.0)
        score = circularity * 0.65 + darkness * 0.35
        if score > best_score:
            best_score = score
            best_contour = contour
            best_center = (cx, cy)
            best_coord = coord
            best_distance = distance

    if best_contour is None or best_center is None:
        return PieceDetectionResult(
            found=False,
            center=None,
            coord=None,
            distance=None,
            binary=binary,
            contour=None,
            message="No valid black piece contour found on the board",
        )
    if best_coord is None:
        return PieceDetectionResult(
            found=False,
            center=best_center,
            coord=None,
            distance=best_distance,
            binary=binary,
            contour=best_contour,
            message="Black piece found, but it is too far from the nearest board intersection",
        )
    return PieceDetectionResult(
        found=True,
        center=best_center,
        coord=best_coord,
        distance=best_distance,
        binary=binary,
        contour=best_contour,
        message="Black piece detected on the board",
    )


def detect_new_piece_from_baseline(
    warped: np.ndarray,
    baseline_gray: np.ndarray,
    intersections: list[list[float]],
    previous_occupied_indices: list[int] | None = None,
) -> BaselinePieceDetectionResult:
    if len(intersections) < 9:
        empty = np.zeros(warped.shape[:2], dtype=np.uint8)
        return BaselinePieceDetectionResult(
            found=False,
            center=None,
            coord=None,
            score=None,
            threshold=0.0,
            occupied_indices=[],
            new_indices=[],
            scores=[],
            binary=empty,
            contour=None,
            message="Board intersections are not available yet",
        )

    gray = cv2.cvtColor(warped, cv2.COLOR_BGR2GRAY)
    if baseline_gray.shape != gray.shape:
        empty = np.zeros(warped.shape[:2], dtype=np.uint8)
        return BaselinePieceDetectionResult(
            found=False,
            center=None,
            coord=None,
            score=None,
            threshold=0.0,
            occupied_indices=[],
            new_indices=[],
            scores=[],
            binary=empty,
            contour=None,
            message="Baseline image size does not match the current warped frame",
        )

    diff = cv2.absdiff(gray, baseline_gray)
    diff = cv2.GaussianBlur(diff, (5, 5), 0)
    points = np.asarray(intersections, dtype=np.float32)
    spacing = _estimate_spacing(points)
    roi_radius = int(np.clip(round(spacing * 0.24), 6, 18))
    scores: list[float] = []
    binary = np.zeros_like(diff)
    for point in points:
        cx = int(round(float(point[0])))
        cy = int(round(float(point[1])))
        roi, mask, _, _ = _extract_circular_roi(diff, cx, cy, roi_radius)
        score = 0.0 if roi.size == 0 else float(cv2.mean(roi, mask=mask)[0])
        scores.append(score)
        if score <= 0.0:
            continue
        normalized = int(np.clip(round(score * 4.0), 0, 255))
        cv2.circle(binary, (cx, cy), roi_radius, normalized, -1, cv2.LINE_AA)
        cv2.circle(binary, (cx, cy), roi_radius, 255, 1, cv2.LINE_AA)

    threshold = _compute_occupancy_threshold(scores)
    occupied_indices = [idx for idx, score in enumerate(scores) if score >= threshold]
    previous = set(previous_occupied_indices or [])
    new_indices = [idx for idx in occupied_indices if idx not in previous]

    if not new_indices:
        occupied_count = len(occupied_indices)
        message = "No new piece detected"
        if occupied_count and previous == set(occupied_indices):
            message = "Board occupancy is unchanged since the last detection"
        elif occupied_count:
            message = f"{occupied_count} occupied intersections detected, but no newly added piece was found"
        return BaselinePieceDetectionResult(
            found=False,
            center=None,
            coord=None,
            score=None,
            threshold=threshold,
            occupied_indices=occupied_indices,
            new_indices=[],
            scores=scores,
            binary=binary,
            contour=None,
            message=message,
        )

    best_index = max(new_indices, key=lambda idx: scores[idx])
    chosen = points[best_index]
    _, col_count = _infer_grid_shape(points)
    row = best_index // col_count
    col = best_index % col_count
    center = (float(chosen[0]), float(chosen[1]))
    cv2.circle(binary, (int(round(center[0])), int(round(center[1]))), roi_radius + 2, 255, 2, cv2.LINE_AA)
    return BaselinePieceDetectionResult(
        found=True,
        center=center,
        coord=(row, col),
        score=scores[best_index],
        threshold=threshold,
        occupied_indices=occupied_indices,
        new_indices=new_indices,
        scores=scores,
        binary=binary,
        contour=None,
        message="New piece detected from baseline difference",
    )


def snap_to_intersections(
    x: float,
    y: float,
    intersections: list[list[float]],
    snap_distance_ratio: float,
) -> tuple[tuple[int, int] | None, float]:
    points = np.asarray(intersections, dtype=np.float32)
    if points.shape[0] < 4:
        return None, float("inf")
    deltas = points - np.array([x, y], dtype=np.float32)
    distances = np.linalg.norm(deltas, axis=1)
    idx = int(np.argmin(distances))
    nearest = points[idx]
    distance = float(distances[idx])

    x_clusters = _cluster_axis(points[:, 0].tolist(), tolerance=max(3.0, float(np.ptp(points[:, 0])) / 40.0))
    y_clusters = _cluster_axis(points[:, 1].tolist(), tolerance=max(3.0, float(np.ptp(points[:, 1])) / 40.0))
    col_idx = int(np.argmin(np.abs(np.asarray(x_clusters, dtype=np.float32) - nearest[0])))
    row_idx = int(np.argmin(np.abs(np.asarray(y_clusters, dtype=np.float32) - nearest[1])))
    spacing = _estimate_spacing(points)
    limit = snap_distance_ratio * max(1.0, spacing)
    if distance > limit:
        return None, distance
    return (row_idx, col_idx), distance


def _estimate_spacing(points: np.ndarray) -> float:
    nearest: list[float] = []
    for idx in range(points.shape[0]):
        deltas = points - points[idx]
        distances = np.linalg.norm(deltas, axis=1)
        non_zero = distances[distances > 1e-3]
        if non_zero.size:
            nearest.append(float(non_zero.min()))
    if not nearest:
        return 1.0
    return float(np.median(np.asarray(nearest, dtype=np.float32)))


def _compute_occupancy_threshold(scores: list[float]) -> float:
    if not scores:
        return 0.0
    arr = np.asarray(scores, dtype=np.float32)
    median = float(np.median(arr))
    spread = float(np.std(arr))
    high_tail = float(np.percentile(arr, 90)) if arr.size >= 5 else float(arr.max())
    baseline = median + max(6.0, spread * 2.5)
    return max(12.0, min(high_tail, baseline) if high_tail > baseline else baseline)


def _infer_grid_shape(points: np.ndarray) -> tuple[int, int]:
    x_clusters = _cluster_axis(points[:, 0].tolist(), tolerance=max(3.0, float(np.ptp(points[:, 0])) / 40.0))
    y_clusters = _cluster_axis(points[:, 1].tolist(), tolerance=max(3.0, float(np.ptp(points[:, 1])) / 40.0))
    return len(y_clusters), len(x_clusters)


def _cluster_axis(values: list[float], tolerance: float) -> list[float]:
    if not values:
        return []
    sorted_values = sorted(float(v) for v in values)
    groups: list[list[float]] = [[sorted_values[0]]]
    for value in sorted_values[1:]:
        if abs(value - groups[-1][-1]) <= tolerance:
            groups[-1].append(value)
        else:
            groups.append([value])
    return [float(sum(group) / len(group)) for group in groups]


def _contour_mask(shape: tuple[int, int], contour: np.ndarray) -> np.ndarray:
    mask = np.zeros(shape, dtype=np.uint8)
    cv2.drawContours(mask, [contour], -1, 255, thickness=-1)
    return mask


def _extract_circular_roi(
    image: np.ndarray,
    center_x: int,
    center_y: int,
    radius: int,
) -> tuple[np.ndarray, np.ndarray, int, int]:
    h, w = image.shape[:2]
    x0 = max(0, center_x - radius)
    y0 = max(0, center_y - radius)
    x1 = min(w, center_x + radius + 1)
    y1 = min(h, center_y + radius + 1)
    roi = image[y0:y1, x0:x1]
    mask = np.zeros(roi.shape[:2], dtype=np.uint8)
    if roi.size == 0:
        return roi, mask, x0, y0
    local_x = center_x - x0
    local_y = center_y - y0
    cv2.circle(mask, (local_x, local_y), radius, 255, -1, cv2.LINE_AA)
    return roi, mask, x0, y0
