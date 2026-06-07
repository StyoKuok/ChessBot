from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from threading import Lock
from typing import Any

import cv2
import numpy as np
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response, StreamingResponse

from backend.board_calibration import (
    build_calibration,
    detect_calibration_board,
    project_points,
    warp_with_matrix,
)
from backend.board_size import BoardGridResult, build_manual_board_grid
from backend.camera import CameraService
from backend.config import ConfigManager
from backend.piece_detection import BaselinePieceDetectionResult, detect_new_piece_from_baseline


@dataclass
class RuntimeState:
    calibrated: bool = False
    calibration_corners: list[list[float]] | None = None
    perspective_matrix: np.ndarray | None = None
    inverse_matrix: np.ndarray | None = None
    warped_output_size: tuple[int, int] | None = None
    manual_board_grid: BoardGridResult | None = None
    baseline_image: np.ndarray | None = None
    occupied_indices: list[int] = field(default_factory=list)
    last_piece_pixel: list[float] | None = None
    last_piece_coord: dict[str, int] | None = None
    last_piece_score: float | None = None
    last_message: str = "Waiting for calibration"
    last_timestamp: str = ""
    last_calibrated_at: str | None = None
    baseline_captured_at: str | None = None
    debug_views: dict[str, bytes] = field(default_factory=dict)


BASE_DIR = Path(__file__).resolve().parent
config_manager = ConfigManager(BASE_DIR / "config.json")
config = config_manager.load()
camera = CameraService(config.camera_index)
state = RuntimeState()
state_lock = Lock()

app = FastAPI(title="Board Vision App", version="0.4.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def on_startup() -> None:
    camera.start()


@app.on_event("shutdown")
def on_shutdown() -> None:
    camera.stop()


@app.get("/api/health")
def health() -> dict[str, Any]:
    snapshot = camera.get_snapshot()
    return {
        "ok": True,
        "camera_online": snapshot.online,
        "camera_index": snapshot.camera_index,
        "timestamp": _now_iso(),
    }


@app.get("/api/config")
def get_config() -> dict[str, Any]:
    return config.model_dump()


@app.put("/api/config")
def put_config(payload: dict[str, Any]) -> dict[str, Any]:
    global config
    try:
        new_config = config_manager.update(config, payload)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    old_camera_index = config.camera_index
    config = new_config
    if config.camera_index != old_camera_index:
        camera.set_camera_index(config.camera_index)
    return config.model_dump()


@app.post("/api/recalibrate")
def recalibrate() -> dict[str, Any]:
    snapshot = camera.get_snapshot()
    if snapshot.frame is None:
        raise HTTPException(status_code=503, detail="No camera frame available for calibration")
    try:
        detection = detect_calibration_board(
            snapshot.frame,
            pattern_cols=config.calibration_pattern_cols,
            pattern_rows=config.calibration_pattern_rows,
        )
        calibration = build_calibration(
            snapshot.frame,
            detection.outer_corners,
            squares_x=config.calibration_pattern_cols + 1,
            squares_y=config.calibration_pattern_rows + 1,
            calibration_square_px=config.calibration_square_px,
        )
    except Exception as exc:
        with state_lock:
            state.last_message = f"Calibration failed: {exc}"
            state.last_timestamp = _now_iso()
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    with state_lock:
        state.calibrated = True
        state.calibration_corners = detection.outer_corners.astype(float).tolist()
        state.perspective_matrix = calibration.perspective_matrix
        state.inverse_matrix = calibration.inverse_matrix
        state.warped_output_size = calibration.output_size
        state.manual_board_grid = None
        state.baseline_image = None
        state.occupied_indices = []
        state.last_piece_pixel = None
        state.last_piece_coord = None
        state.last_piece_score = None
        state.last_message = "Calibration successful. Remove the checkerboard and click the four board corners."
        state.last_timestamp = _now_iso()
        state.last_calibrated_at = state.last_timestamp
        state.baseline_captured_at = None
        state.debug_views = {}
    return {
        "success": True,
        "corners": state.calibration_corners,
        "message": state.last_message,
    }


@app.post("/api/manual_board_corners")
def set_manual_board_corners(payload: dict[str, Any]) -> dict[str, Any]:
    corners = payload.get("corners")
    if not isinstance(corners, list) or len(corners) != 4:
        raise HTTPException(status_code=400, detail="Exactly four board corners are required")
    snapshot = camera.get_snapshot()
    if snapshot.frame is None:
        raise HTTPException(status_code=503, detail="No camera frame available")
    with state_lock:
        perspective_matrix = None if state.perspective_matrix is None else state.perspective_matrix.copy()
        output_size = state.warped_output_size
    if perspective_matrix is None or output_size is None:
        raise HTTPException(status_code=400, detail="Run checkerboard calibration before marking board corners")

    try:
        normalized = [[float(point[0]), float(point[1])] for point in corners]
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Invalid corner format") from exc

    warped = warp_with_matrix(snapshot.frame, perspective_matrix, output_size)
    manual_grid = build_manual_board_grid(
        warped=warped,
        corners=normalized,
        board_square_cols=config.board_square_cols,
        board_square_rows=config.board_square_rows,
    )
    with state_lock:
        state.manual_board_grid = manual_grid
        state.baseline_image = None
        state.occupied_indices = []
        state.last_piece_pixel = None
        state.last_piece_coord = None
        state.last_piece_score = None
        state.baseline_captured_at = None
        state.last_message = "Manual board corners saved. Capture an empty-board baseline before detecting new moves."
        state.last_timestamp = _now_iso()
    return {
        "success": True,
        "manual_board_ready": True,
        "board_locked": True,
        "points_per_side": manual_grid.points_per_side,
        "total_points": manual_grid.total_points,
        "message": state.last_message,
    }


@app.delete("/api/manual_board_corners")
def clear_manual_board_corners() -> dict[str, Any]:
    with state_lock:
        state.manual_board_grid = None
        state.baseline_image = None
        state.occupied_indices = []
        state.last_piece_pixel = None
        state.last_piece_coord = None
        state.last_piece_score = None
        state.baseline_captured_at = None
        state.last_message = "Manual board corners cleared"
        state.last_timestamp = _now_iso()
    return {"success": True, "message": state.last_message}


@app.post("/api/vision/capture-baseline")
def capture_baseline() -> dict[str, Any]:
    snapshot = camera.get_snapshot()
    if snapshot.frame is None:
        raise HTTPException(status_code=503, detail="No camera frame available")

    current = _snapshot_state()
    if not current.calibrated or current.perspective_matrix is None or current.warped_output_size is None:
        raise HTTPException(status_code=400, detail="Run checkerboard calibration before capturing a baseline")
    if current.manual_board_grid is None:
        raise HTTPException(status_code=400, detail="Define the four board corners before capturing a baseline")

    warped = warp_with_matrix(snapshot.frame, current.perspective_matrix, current.warped_output_size)
    baseline_gray = cv2.cvtColor(warped, cv2.COLOR_BGR2GRAY)
    with state_lock:
        state.baseline_image = baseline_gray
        state.occupied_indices = []
        state.last_piece_pixel = None
        state.last_piece_coord = None
        state.last_piece_score = None
        state.last_timestamp = _now_iso()
        state.baseline_captured_at = state.last_timestamp
        state.last_message = "Empty-board baseline captured. You can now detect the next placed piece."
        state.debug_views = _build_debug_views(warped, current.manual_board_grid, baseline_gray, None)
    return {
        "success": True,
        "baseline_ready": True,
        "baseline_captured_at": state.baseline_captured_at,
        "message": state.last_message,
    }


@app.post("/api/vision/detect-new-piece")
def detect_new_piece() -> dict[str, Any]:
    snapshot = camera.get_snapshot()
    if snapshot.frame is None:
        raise HTTPException(status_code=503, detail="No camera frame available")

    current = _snapshot_state()
    if not current.calibrated or current.perspective_matrix is None or current.inverse_matrix is None:
        raise HTTPException(status_code=400, detail="Run checkerboard calibration before detecting a piece")
    if current.warped_output_size is None:
        raise HTTPException(status_code=400, detail="Calibration output size is not available")
    if current.manual_board_grid is None:
        raise HTTPException(status_code=400, detail="Define the four board corners before detecting a piece")
    if current.baseline_image is None:
        raise HTTPException(status_code=400, detail="Capture an empty-board baseline before detecting a piece")

    warped = warp_with_matrix(snapshot.frame, current.perspective_matrix, current.warped_output_size)
    piece = detect_new_piece_from_baseline(
        warped=warped,
        baseline_gray=current.baseline_image,
        intersections=current.manual_board_grid.intersections,
        previous_occupied_indices=current.occupied_indices,
    )
    piece_pixel = None
    if piece.center is not None:
        raw_pixel = project_points(np.array([piece.center], dtype=np.float32), current.inverse_matrix)[0]
        piece_pixel = [float(raw_pixel[0]), float(raw_pixel[1])]
    piece_coord = None if piece.coord is None else {"row": piece.coord[0], "col": piece.coord[1]}

    with state_lock:
        state.occupied_indices = list(piece.occupied_indices)
        state.last_piece_pixel = piece_pixel
        state.last_piece_coord = piece_coord
        state.last_piece_score = piece.score
        state.last_message = piece.message
        state.last_timestamp = _now_iso()
        state.debug_views = _build_debug_views(warped, current.manual_board_grid, current.baseline_image, piece)

    return {
        "success": True,
        "piece_detected": piece.found,
        "piece_coord": piece_coord,
        "piece_pixel": piece_pixel,
        "piece_score": piece.score,
        "occupied_points_count": len(piece.occupied_indices),
        "threshold": piece.threshold,
        "message": piece.message,
        "timestamp": state.last_timestamp,
    }


@app.post("/api/vision/commit-known-move")
def commit_known_move(payload: dict[str, Any]) -> dict[str, Any]:
    current = _snapshot_state()
    _require_board_ready_for_known_occupancy(current)
    board_grid = current.manual_board_grid
    if board_grid is None:
        raise HTTPException(status_code=400, detail="Define the four board corners before committing a move")

    row = _parse_payload_int(payload.get("row"), "row")
    col = _parse_payload_int(payload.get("col"), "col")
    index = _rowcol_to_index(board_grid, row, col)

    with state_lock:
        already_known = index in state.occupied_indices
        if not already_known:
            state.occupied_indices = [*state.occupied_indices, index]
        state.last_message = (
            f"Known occupied move recorded at row {row}, col {col}"
            if not already_known
            else f"Known occupied move already recorded at row {row}, col {col}"
        )
        state.last_timestamp = _now_iso()
        occupied_points_count = len(state.occupied_indices)

    return {
        "success": True,
        "row": row,
        "col": col,
        "already_known": already_known,
        "occupied_points_count": occupied_points_count,
        "message": state.last_message,
        "timestamp": state.last_timestamp,
    }


@app.post("/api/vision/reset-known-occupancy")
def reset_known_occupancy() -> dict[str, Any]:
    with state_lock:
        state.occupied_indices = []
        state.last_piece_pixel = None
        state.last_piece_coord = None
        state.last_piece_score = None
        state.last_message = (
            "Known occupied intersections were cleared. Ensure the board is in the intended state before the next detection."
        )
        state.last_timestamp = _now_iso()

    return {
        "success": True,
        "occupied_points_count": 0,
        "baseline_ready": state.baseline_image is not None,
        "message": state.last_message,
        "timestamp": state.last_timestamp,
    }


@app.get("/api/detection")
def get_detection() -> dict[str, Any]:
    snapshot = camera.get_snapshot()
    result = _compute_detection(snapshot.frame)
    return {
        "camera_online": snapshot.online,
        "calibrated": result["calibrated"],
        "board_corners": result["board_corners"],
        "manual_board_ready": result["manual_board_ready"],
        "manual_board_corners": result["manual_board_corners"],
        "detected_board_points_per_side": result["detected_board_points_per_side"],
        "detected_total_points": result["detected_total_points"],
        "board_size_confidence": result["board_size_confidence"],
        "board_size_mode": "manual" if result["manual_board_ready"] else "unset",
        "effective_board_points_per_side": result["effective_board_points_per_side"],
        "effective_total_points": result["effective_total_points"],
        "baseline_ready": result["baseline_ready"],
        "baseline_captured_at": result["baseline_captured_at"],
        "occupied_points_count": result["occupied_points_count"],
        "piece_detected": result["piece_detected"],
        "piece_pixel": result["piece_pixel"],
        "piece_coord": result["piece_coord"],
        "piece_score": result["piece_score"],
        "board_locked": result["board_locked"],
        "debug_views": result["debug_views"],
        "message": result["message"],
        "timestamp": result["timestamp"],
    }


@app.get("/api/debug_view/{name}.jpg")
def get_debug_view(name: str) -> Response:
    allowed = {"top_view", "binary", "board_region", "horizontal", "vertical", "intersections"}
    if name not in allowed:
        raise HTTPException(status_code=404, detail="Unknown debug view")
    with state_lock:
        data = state.debug_views.get(name)
        message = state.last_message
    if data is None:
        data = _encode_jpeg(_placeholder_debug_view(name, message))
    return Response(content=data, media_type="image/jpeg")


@app.get("/api/stream.mjpg")
def stream() -> StreamingResponse:
    return StreamingResponse(_frame_generator(), media_type="multipart/x-mixed-replace; boundary=frame")


def _frame_generator():
    while True:
        snapshot = camera.get_snapshot()
        frame = snapshot.frame
        if frame is None:
            frame = np.zeros((720, 1280, 3), dtype=np.uint8)
            cv2.putText(
                frame,
                "Waiting for camera...",
                (40, 80),
                cv2.FONT_HERSHEY_SIMPLEX,
                1.2,
                (255, 255, 255),
                2,
                cv2.LINE_AA,
            )
        else:
            frame = _build_overlay_frame(frame)
        ok, encoded = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
        if not ok:
            continue
        yield b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + encoded.tobytes() + b"\r\n"


def _build_overlay_frame(frame: np.ndarray) -> np.ndarray:
    overlay = frame.copy()
    result = _compute_detection(frame)
    calibration_corners = result["board_corners"]
    if calibration_corners:
        pts = np.asarray(calibration_corners, dtype=np.int32).reshape(-1, 1, 2)
        cv2.polylines(overlay, [pts], isClosed=True, color=(60, 220, 255), thickness=3)
    if result["grid_intersections"]:
        _draw_projected_grid(overlay, result["grid_intersections"])
    if result["piece_pixel"]:
        cx, cy = result["piece_pixel"]
        cv2.circle(overlay, (int(cx), int(cy)), 10, (0, 255, 0), 3)
    if config.show_debug_overlay:
        _draw_status_panel(overlay, result)
    return overlay


def _draw_projected_grid(image: np.ndarray, intersections: list[list[float]]) -> None:
    with state_lock:
        inv = None if state.inverse_matrix is None else state.inverse_matrix.copy()
    if inv is None or not intersections:
        return
    warped_points = np.asarray(intersections, dtype=np.float32)
    raw_points = project_points(warped_points, inv).astype(np.int32)
    for point in raw_points:
        cv2.circle(image, tuple(point), 3, (120, 180, 255), -1, cv2.LINE_AA)


def _draw_status_panel(image: np.ndarray, result: dict[str, Any]) -> None:
    lines = [
        f"Calibrated: {'yes' if result['calibrated'] else 'no'}",
        f"Manual board: {'ready' if result['manual_board_ready'] else 'not set'}",
        f"Baseline: {'ready' if result['baseline_ready'] else 'not set'}",
        f"Grid: {result['effective_board_points_per_side'] or '-'} x {result['effective_board_points_per_side'] or '-'}",
        f"Piece: {result['piece_coord'] if result['piece_coord'] else '-'}",
        result["message"],
    ]
    x, y = 24, 30
    for idx, line in enumerate(lines):
        color = (250, 250, 250) if idx < len(lines) - 1 else (120, 255, 160)
        cv2.putText(
            image,
            str(line),
            (x, y + idx * 28),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.7,
            color,
            2,
            cv2.LINE_AA,
        )


def _parse_payload_int(value: Any, field_name: str) -> int:
    if isinstance(value, bool):
        raise HTTPException(status_code=400, detail=f"{field_name} must be an integer")
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    raise HTTPException(status_code=400, detail=f"{field_name} must be an integer")


def _require_board_ready_for_known_occupancy(current: RuntimeState) -> None:
    if not current.calibrated or current.perspective_matrix is None or current.warped_output_size is None:
        raise HTTPException(status_code=400, detail="Run checkerboard calibration before committing a move")
    if current.manual_board_grid is None:
        raise HTTPException(status_code=400, detail="Define the four board corners before committing a move")
    if current.baseline_image is None:
        raise HTTPException(status_code=400, detail="Capture an empty-board baseline before committing a move")


def _board_grid_shape(board_grid: BoardGridResult) -> tuple[int, int]:
    row_count = len(board_grid.horizontal_lines)
    col_count = len(board_grid.vertical_lines)
    if row_count <= 0 or col_count <= 0:
        raise HTTPException(status_code=400, detail="Board grid is not available for row/col mapping")
    return row_count, col_count


def _rowcol_to_index(board_grid: BoardGridResult, row: int, col: int) -> int:
    row_count, col_count = _board_grid_shape(board_grid)
    if row < 0 or row >= row_count or col < 0 or col >= col_count:
        raise HTTPException(
            status_code=400,
            detail=f"row/col out of range for current board: row 0-{row_count - 1}, col 0-{col_count - 1}",
        )
    return row * col_count + col


def _compute_detection(frame: np.ndarray | None) -> dict[str, Any]:
    current = _snapshot_state()

    result = {
        "calibrated": current.calibrated,
        "board_corners": current.calibration_corners,
        "manual_board_ready": current.manual_board_grid is not None,
        "manual_board_corners": None if current.manual_board_grid is None else current.manual_board_grid.board_quad,
        "detected_board_points_per_side": None,
        "detected_total_points": None,
        "board_size_confidence": "low",
        "effective_board_points_per_side": None,
        "effective_total_points": None,
        "baseline_ready": current.baseline_image is not None,
        "baseline_captured_at": current.baseline_captured_at,
        "occupied_points_count": len(current.occupied_indices),
        "grid_intersections": [],
        "piece_detected": current.last_piece_coord is not None,
        "piece_pixel": current.last_piece_pixel,
        "piece_coord": current.last_piece_coord,
        "piece_score": current.last_piece_score,
        "board_locked": current.manual_board_grid is not None,
        "debug_views": {name: f"/api/debug_view/{name}.jpg" for name in _debug_view_names()},
        "message": current.last_message,
        "timestamp": _now_iso(),
    }
    if frame is None or not current.calibrated or current.perspective_matrix is None or current.inverse_matrix is None:
        return result
    if current.warped_output_size is None:
        result["message"] = "Calibration exists, but no warped output size is available"
        return result

    warped = warp_with_matrix(frame, current.perspective_matrix, current.warped_output_size)
    board_grid = current.manual_board_grid
    if board_grid is None:
        debug_views = _build_debug_views(warped, None, current.baseline_image, None)
        with state_lock:
            state.debug_views = debug_views
        result["message"] = "Checkerboard calibration is done. Click the four wood-board corners to define the board."
        return result

    result["detected_board_points_per_side"] = board_grid.points_per_side
    result["detected_total_points"] = board_grid.total_points
    result["board_size_confidence"] = board_grid.confidence
    result["effective_board_points_per_side"] = board_grid.points_per_side
    result["effective_total_points"] = board_grid.total_points
    result["grid_intersections"] = list(board_grid.intersections)

    preview_piece = None
    if current.baseline_image is None:
        result["message"] = "Board is fixed. Capture an empty-board baseline before detecting new pieces."
    else:
        preview_piece = detect_new_piece_from_baseline(
            warped=warped,
            baseline_gray=current.baseline_image,
            intersections=board_grid.intersections,
            previous_occupied_indices=current.occupied_indices,
        )
        if result["piece_coord"] is None:
            result["message"] = preview_piece.message

    debug_views = _build_debug_views(warped, board_grid, current.baseline_image, preview_piece)
    with state_lock:
        state.debug_views = debug_views
    return result


def _build_debug_views(
    warped: np.ndarray,
    board_grid: BoardGridResult | None,
    baseline_gray: np.ndarray | None,
    piece: BaselinePieceDetectionResult | None,
) -> dict[str, bytes]:
    top_view = warped.copy()
    if board_grid is None:
        blank = np.zeros(warped.shape[:2], dtype=np.uint8)
        return {
            "top_view": _encode_jpeg(top_view),
            "binary": _encode_jpeg(_gray_to_bgr(blank)),
            "board_region": _encode_jpeg(_gray_to_bgr(blank)),
            "horizontal": _encode_jpeg(_gray_to_bgr(blank)),
            "vertical": _encode_jpeg(_gray_to_bgr(blank)),
            "intersections": _encode_jpeg(top_view),
        }

    gray_current = cv2.cvtColor(warped, cv2.COLOR_BGR2GRAY)
    diff_view = np.zeros_like(gray_current)
    if baseline_gray is not None and baseline_gray.shape == gray_current.shape:
        diff_view = cv2.absdiff(gray_current, baseline_gray)
    binary_view = _gray_to_bgr(piece.binary if piece is not None else diff_view)
    board_region_view = _gray_to_bgr(board_grid.board_region_mask)
    horizontal_view = _gray_to_bgr(baseline_gray if baseline_gray is not None else board_grid.horizontal_mask)
    vertical_view = _gray_to_bgr(gray_current)
    intersections_view = warped.copy()

    top_view = _overlay_region_mask(top_view, board_grid.board_region_mask, fill_color=(70, 210, 160), alpha=0.22)
    if board_grid.board_quad is not None:
        quad = np.asarray(board_grid.board_quad, dtype=np.int32).reshape(-1, 1, 2)
        cv2.polylines(top_view, [quad], isClosed=True, color=(255, 180, 70), thickness=2)
    if board_grid.board_bbox is not None:
        x0, y0, x1, y1 = [int(round(x)) for x in board_grid.board_bbox]
        cv2.rectangle(board_region_view, (x0, y0), (x1, y1), (255, 180, 70), 2, cv2.LINE_AA)
        board_region_view = _dim_outside_bbox(board_region_view, (x0, y0, x1, y1), alpha=0.35)

    for y in board_grid.horizontal_lines:
        yy = int(round(y))
        cv2.line(horizontal_view, (0, yy), (horizontal_view.shape[1] - 1, yy), (0, 255, 255), 2, cv2.LINE_AA)
    for x in board_grid.vertical_lines:
        xx = int(round(x))
        cv2.line(vertical_view, (xx, 0), (xx, vertical_view.shape[0] - 1), (255, 255, 0), 2, cv2.LINE_AA)
    for index, (x, y) in enumerate(board_grid.intersections):
        color = (0, 255, 0)
        radius = 4
        if piece is not None:
            if index in piece.occupied_indices:
                color = (255, 210, 70)
            if index in piece.new_indices:
                color = (0, 255, 255)
                radius = 6
        cv2.circle(intersections_view, (int(round(x)), int(round(y))), radius, color, -1, cv2.LINE_AA)

    if piece is not None and piece.center is not None:
        cx, cy = piece.center
        cv2.circle(top_view, (int(round(cx)), int(round(cy))), 9, (0, 255, 0), 2, cv2.LINE_AA)

    return {
        "top_view": _encode_jpeg(top_view),
        "binary": _encode_jpeg(binary_view),
        "board_region": _encode_jpeg(board_region_view),
        "horizontal": _encode_jpeg(horizontal_view),
        "vertical": _encode_jpeg(vertical_view),
        "intersections": _encode_jpeg(intersections_view),
    }


def _gray_to_bgr(image: np.ndarray) -> np.ndarray:
    if image.ndim == 2:
        return cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    return image.copy()


def _overlay_region_mask(
    image: np.ndarray,
    mask: np.ndarray,
    fill_color: tuple[int, int, int],
    alpha: float,
) -> np.ndarray:
    out = image.copy()
    overlay = np.zeros_like(out)
    overlay[:, :] = np.array(fill_color, dtype=np.uint8)
    active = mask > 0
    if not np.any(active):
        return out
    blended = cv2.addWeighted(out, 1.0 - alpha, overlay, alpha, 0.0)
    out[active] = blended[active]
    return out


def _dim_outside_bbox(
    image: np.ndarray,
    bbox: tuple[int, int, int, int],
    alpha: float,
) -> np.ndarray:
    x0, y0, x1, y1 = bbox
    mask = np.zeros(image.shape[:2], dtype=np.uint8)
    cv2.rectangle(mask, (x0, y0), (x1, y1), 255, thickness=-1)
    darkened = (image * alpha).astype(np.uint8)
    out = darkened.copy()
    out[mask == 255] = image[mask == 255]
    return out


def _encode_jpeg(image: np.ndarray) -> bytes:
    ok, encoded = cv2.imencode(".jpg", image, [int(cv2.IMWRITE_JPEG_QUALITY), 90])
    if not ok:
        raise RuntimeError("Failed to encode debug image")
    return encoded.tobytes()


def _placeholder_debug_view(name: str, message: str) -> np.ndarray:
    image = np.zeros((540, 720, 3), dtype=np.uint8)
    cv2.putText(image, name, (28, 60), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (255, 255, 255), 2, cv2.LINE_AA)
    cv2.putText(image, "Debug view not ready yet", (28, 120), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (190, 190, 190), 2, cv2.LINE_AA)
    _put_wrapped_text(image, message or "Waiting for detection", origin=(28, 180), color=(120, 255, 180))
    return image


def _put_wrapped_text(image: np.ndarray, text: str, origin: tuple[int, int], color: tuple[int, int, int]) -> None:
    words = (text or "").split()
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = word if not current else f"{current} {word}"
        if len(candidate) > 34:
            if current:
                lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    if not lines:
        lines = ["Waiting for detection"]
    x, y = origin
    for idx, line in enumerate(lines[:6]):
        cv2.putText(image, line, (x, y + idx * 34), cv2.FONT_HERSHEY_SIMPLEX, 0.75, color, 2, cv2.LINE_AA)


def _debug_view_names() -> list[str]:
    return ["top_view", "binary", "board_region", "horizontal", "vertical", "intersections"]


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _snapshot_state() -> RuntimeState:
    with state_lock:
        return RuntimeState(
            calibrated=state.calibrated,
            calibration_corners=None if state.calibration_corners is None else [list(p) for p in state.calibration_corners],
            perspective_matrix=None if state.perspective_matrix is None else state.perspective_matrix.copy(),
            inverse_matrix=None if state.inverse_matrix is None else state.inverse_matrix.copy(),
            warped_output_size=state.warped_output_size,
            manual_board_grid=state.manual_board_grid,
            baseline_image=None if state.baseline_image is None else state.baseline_image.copy(),
            occupied_indices=list(state.occupied_indices),
            last_piece_pixel=None if state.last_piece_pixel is None else list(state.last_piece_pixel),
            last_piece_coord=None if state.last_piece_coord is None else dict(state.last_piece_coord),
            last_piece_score=state.last_piece_score,
            last_message=state.last_message,
            last_timestamp=state.last_timestamp,
            last_calibrated_at=state.last_calibrated_at,
            baseline_captured_at=state.baseline_captured_at,
            debug_views=dict(state.debug_views),
        )
