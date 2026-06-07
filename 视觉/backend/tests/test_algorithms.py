from pathlib import Path
import sys

import cv2
import numpy as np
from fastapi.testclient import TestClient

ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend import main as main_module
from backend.board_calibration import build_calibration, order_quad_points
from backend.camera import CameraSnapshot
from backend.board_size import build_manual_board_grid
from backend.piece_detection import (
    detect_new_piece_from_baseline,
    detect_single_black_piece,
    snap_to_intersections,
)


def test_order_quad_points_is_stable():
    points = np.array([[200, 50], [20, 20], [220, 220], [30, 230]], dtype=np.float32)
    ordered = order_quad_points(points)
    assert ordered.tolist() == [[20.0, 20.0], [200.0, 50.0], [220.0, 220.0], [30.0, 230.0]]


def test_build_calibration_maps_corners_to_rectified_plane():
    image = np.zeros((240, 240, 3), dtype=np.uint8)
    corners = np.array([[20, 20], [200, 40], [220, 220], [30, 210]], dtype=np.float32)
    calibration = build_calibration(image, corners, squares_x=10, squares_y=10, calibration_square_px=30)
    projected = cv2.perspectiveTransform(corners.reshape(-1, 1, 2), calibration.perspective_matrix).reshape(-1, 2)
    width = np.linalg.norm(projected[1] - projected[0])
    height = np.linalg.norm(projected[3] - projected[0])
    assert np.isclose(width, 299, atol=3.0)
    assert np.isclose(height, 299, atol=3.0)


def test_build_manual_board_grid_generates_9x9_points_from_10x10_squares():
    image = np.zeros((900, 900, 3), dtype=np.uint8)
    corners = [[100, 100], [700, 100], [700, 700], [100, 700]]
    grid = build_manual_board_grid(image, corners, board_square_cols=10, board_square_rows=10)
    assert grid.points_per_side == 9
    assert grid.total_points == 81
    assert len(grid.intersections) == 81
    assert grid.intersections[0] == [160.0, 160.0]
    assert grid.intersections[-1] == [640.0, 640.0]


def test_build_manual_board_grid_handles_perspective_quad():
    image = np.zeros((900, 900, 3), dtype=np.uint8)
    corners = [[160, 120], [680, 140], [640, 760], [120, 720]]
    grid = build_manual_board_grid(image, corners, board_square_cols=10, board_square_rows=10)
    assert grid.points_per_side == 9
    assert grid.board_quad is not None
    assert len(grid.horizontal_lines) == 9
    assert len(grid.vertical_lines) == 9


def test_detect_single_black_piece_on_detected_intersection():
    size = 900
    image = np.full((size, size, 3), 240, dtype=np.uint8)
    offset = 100
    step = 60
    corners = [[offset, offset], [offset + 10 * step, offset], [offset + 10 * step, offset + 10 * step], [offset, offset + 10 * step]]
    grid = build_manual_board_grid(image, corners, board_square_cols=10, board_square_rows=10)
    for y in range(11):
        pos = offset + y * step
        cv2.line(image, (offset, pos), (offset + 10 * step, pos), (70, 70, 70), 3)
    for x in range(11):
        pos = offset + x * step
        cv2.line(image, (pos, offset), (pos, offset + 10 * step), (70, 70, 70), 3)
    center = tuple(map(int, grid.intersections[4 * 9 + 3]))
    cv2.circle(image, center, 24, (10, 10, 10), -1)
    result = detect_single_black_piece(
        image,
        intersections=grid.intersections,
        board_region_mask=grid.board_region_mask,
        piece_min_area=200.0,
        piece_max_area=6000.0,
        piece_circularity_min=0.5,
        snap_distance_ratio=0.45,
    )
    assert result.found
    assert result.coord == (4, 3)


def test_snap_to_intersections_rejects_far_points():
    coord, distance = snap_to_intersections(
        80,
        80,
        intersections=[
            [100.0, 100.0], [200.0, 100.0], [300.0, 100.0],
            [100.0, 200.0], [200.0, 200.0], [300.0, 200.0],
            [100.0, 300.0], [200.0, 300.0], [300.0, 300.0],
        ],
        snap_distance_ratio=0.2,
    )
    assert coord is None
    assert distance > 0


def test_detect_new_piece_from_baseline_tracks_incremental_occupancy():
    size = 900
    baseline = np.full((size, size, 3), 215, dtype=np.uint8)
    current = baseline.copy()
    offset = 100
    step = 60
    corners = [[offset, offset], [offset + 10 * step, offset], [offset + 10 * step, offset + 10 * step], [offset, offset + 10 * step]]
    grid = build_manual_board_grid(baseline, corners, board_square_cols=10, board_square_rows=10)

    for y in range(11):
        pos = offset + y * step
        cv2.line(baseline, (offset, pos), (offset + 10 * step, pos), (95, 95, 95), 3)
        cv2.line(current, (offset, pos), (offset + 10 * step, pos), (95, 95, 95), 3)
    for x in range(11):
        pos = offset + x * step
        cv2.line(baseline, (pos, offset), (pos, offset + 10 * step), (95, 95, 95), 3)
        cv2.line(current, (pos, offset), (pos, offset + 10 * step), (95, 95, 95), 3)

    first_center = tuple(map(int, grid.intersections[2 * 9 + 5]))
    second_center = tuple(map(int, grid.intersections[6 * 9 + 1]))
    cv2.circle(current, first_center, 22, (20, 20, 20), -1)

    first = detect_new_piece_from_baseline(
        warped=current,
        baseline_gray=cv2.cvtColor(baseline, cv2.COLOR_BGR2GRAY),
        intersections=grid.intersections,
        previous_occupied_indices=[],
    )
    assert first.found
    assert first.coord == (2, 5)
    assert len(first.occupied_indices) == 1

    next_frame = current.copy()
    cv2.circle(next_frame, second_center, 22, (240, 240, 240), -1)
    second = detect_new_piece_from_baseline(
        warped=next_frame,
        baseline_gray=cv2.cvtColor(baseline, cv2.COLOR_BGR2GRAY),
        intersections=grid.intersections,
        previous_occupied_indices=first.occupied_indices,
    )
    assert second.found
    assert second.coord == (6, 1)
    assert len(second.occupied_indices) == 2


def _set_ready_runtime_state(image: np.ndarray):
    corners = [[100, 100], [700, 100], [700, 700], [100, 700]]
    grid = build_manual_board_grid(image, corners, board_square_cols=10, board_square_rows=10)
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)

    with main_module.state_lock:
        main_module.state.calibrated = True
        main_module.state.calibration_corners = [[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0]]
        main_module.state.perspective_matrix = np.eye(3, dtype=np.float32)
        main_module.state.inverse_matrix = np.eye(3, dtype=np.float32)
        main_module.state.warped_output_size = (image.shape[1], image.shape[0])
        main_module.state.manual_board_grid = grid
        main_module.state.baseline_image = gray
        main_module.state.occupied_indices = []
        main_module.state.last_piece_pixel = None
        main_module.state.last_piece_coord = None
        main_module.state.last_piece_score = None
        main_module.state.last_message = "ready"
        main_module.state.last_timestamp = "2026-06-07T00:00:00"
        main_module.state.baseline_captured_at = "2026-06-07T00:00:00"
        main_module.state.debug_views = {}
    return grid


def _make_test_client(monkeypatch) -> TestClient:
    monkeypatch.setattr(main_module.camera, "start", lambda: None)
    monkeypatch.setattr(main_module.camera, "stop", lambda: None)
    return TestClient(main_module.app)


def test_commit_known_move_adds_new_occupied_index(monkeypatch):
    image = np.full((900, 900, 3), 215, dtype=np.uint8)
    _set_ready_runtime_state(image)
    monkeypatch.setattr(
        main_module.camera,
        "get_snapshot",
        lambda: CameraSnapshot(frame=image.copy(), online=True, timestamp=1.0, camera_index=0),
    )

    client = _make_test_client(monkeypatch)
    response = client.post("/api/vision/commit-known-move", json={"row": 4, "col": 6})

    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert data["row"] == 4
    assert data["col"] == 6
    assert data["already_known"] is False
    assert data["occupied_points_count"] == 1
    assert main_module.state.occupied_indices == [4 * 9 + 6]


def test_commit_known_move_is_idempotent(monkeypatch):
    image = np.full((900, 900, 3), 215, dtype=np.uint8)
    _set_ready_runtime_state(image)
    with main_module.state_lock:
        main_module.state.occupied_indices = [4 * 9 + 6]
    monkeypatch.setattr(
        main_module.camera,
        "get_snapshot",
        lambda: CameraSnapshot(frame=image.copy(), online=True, timestamp=1.0, camera_index=0),
    )

    client = _make_test_client(monkeypatch)
    response = client.post("/api/vision/commit-known-move", json={"row": 4, "col": 6})

    assert response.status_code == 200
    data = response.json()
    assert data["already_known"] is True
    assert data["occupied_points_count"] == 1
    assert main_module.state.occupied_indices == [4 * 9 + 6]


def test_commit_known_move_rejects_out_of_range_rowcol(monkeypatch):
    image = np.full((900, 900, 3), 215, dtype=np.uint8)
    _set_ready_runtime_state(image)
    monkeypatch.setattr(
        main_module.camera,
        "get_snapshot",
        lambda: CameraSnapshot(frame=image.copy(), online=True, timestamp=1.0, camera_index=0),
    )

    client = _make_test_client(monkeypatch)
    response = client.post("/api/vision/commit-known-move", json={"row": 9, "col": 0})

    assert response.status_code == 400
    assert "out of range" in response.json()["detail"]


def test_commit_known_move_requires_baseline(monkeypatch):
    image = np.full((900, 900, 3), 215, dtype=np.uint8)
    _set_ready_runtime_state(image)
    with main_module.state_lock:
        main_module.state.baseline_image = None
    monkeypatch.setattr(
        main_module.camera,
        "get_snapshot",
        lambda: CameraSnapshot(frame=image.copy(), online=True, timestamp=1.0, camera_index=0),
    )

    client = _make_test_client(monkeypatch)
    response = client.post("/api/vision/commit-known-move", json={"row": 4, "col": 6})

    assert response.status_code == 400
    assert "baseline" in response.json()["detail"]


def test_reset_known_occupancy_clears_tracked_points_but_keeps_baseline(monkeypatch):
    image = np.full((900, 900, 3), 215, dtype=np.uint8)
    _set_ready_runtime_state(image)
    with main_module.state_lock:
        main_module.state.occupied_indices = [2, 8]
        main_module.state.last_piece_coord = {"row": 1, "col": 1}
    monkeypatch.setattr(
        main_module.camera,
        "get_snapshot",
        lambda: CameraSnapshot(frame=image.copy(), online=True, timestamp=1.0, camera_index=0),
    )

    client = _make_test_client(monkeypatch)
    response = client.post("/api/vision/reset-known-occupancy")

    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert data["occupied_points_count"] == 0
    assert data["baseline_ready"] is True
    assert main_module.state.occupied_indices == []
    assert main_module.state.baseline_image is not None
    assert main_module.state.last_piece_coord is None


def test_detect_new_piece_then_commit_robot_move_prevents_false_second_candidate(monkeypatch):
    size = 900
    baseline = np.full((size, size, 3), 215, dtype=np.uint8)
    offset = 100
    step = 60
    corners = [[offset, offset], [offset + 10 * step, offset], [offset + 10 * step, offset + 10 * step], [offset, offset + 10 * step]]
    grid = build_manual_board_grid(baseline, corners, board_square_cols=10, board_square_rows=10)

    for y in range(11):
        pos = offset + y * step
        cv2.line(baseline, (offset, pos), (offset + 10 * step, pos), (95, 95, 95), 3)
    for x in range(11):
        pos = offset + x * step
        cv2.line(baseline, (pos, offset), (pos, offset + 10 * step), (95, 95, 95), 3)

    human_first = tuple(map(int, grid.intersections[2 * 9 + 5]))
    robot_first = tuple(map(int, grid.intersections[4 * 9 + 4]))
    human_second = tuple(map(int, grid.intersections[6 * 9 + 1]))

    frame_after_human_first = baseline.copy()
    cv2.circle(frame_after_human_first, human_first, 22, (20, 20, 20), -1)

    frame_after_robot_and_human = frame_after_human_first.copy()
    cv2.circle(frame_after_robot_and_human, robot_first, 22, (240, 240, 240), -1)
    cv2.circle(frame_after_robot_and_human, human_second, 22, (20, 20, 20), -1)

    with main_module.state_lock:
        main_module.state.calibrated = True
        main_module.state.calibration_corners = [[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0]]
        main_module.state.perspective_matrix = np.eye(3, dtype=np.float32)
        main_module.state.inverse_matrix = np.eye(3, dtype=np.float32)
        main_module.state.warped_output_size = (baseline.shape[1], baseline.shape[0])
        main_module.state.manual_board_grid = grid
        main_module.state.baseline_image = cv2.cvtColor(baseline, cv2.COLOR_BGR2GRAY)
        main_module.state.occupied_indices = []
        main_module.state.last_piece_pixel = None
        main_module.state.last_piece_coord = None
        main_module.state.last_piece_score = None
        main_module.state.last_message = "ready"
        main_module.state.last_timestamp = "2026-06-07T00:00:00"
        main_module.state.baseline_captured_at = "2026-06-07T00:00:00"
        main_module.state.debug_views = {}

    current_frame = {"value": frame_after_human_first}
    monkeypatch.setattr(
        main_module.camera,
        "get_snapshot",
        lambda: CameraSnapshot(
            frame=current_frame["value"].copy(),
            online=True,
            timestamp=1.0,
            camera_index=0,
        ),
    )

    client = _make_test_client(monkeypatch)

    first_detect = client.post("/api/vision/detect-new-piece")
    assert first_detect.status_code == 200
    assert first_detect.json()["piece_coord"] == {"row": 2, "col": 5}

    commit_robot = client.post("/api/vision/commit-known-move", json={"row": 4, "col": 4})
    assert commit_robot.status_code == 200
    assert commit_robot.json()["already_known"] is False

    current_frame["value"] = frame_after_robot_and_human
    second_detect = client.post("/api/vision/detect-new-piece")

    assert second_detect.status_code == 200
    assert second_detect.json()["piece_detected"] is True
    assert second_detect.json()["piece_coord"] == {"row": 6, "col": 1}
