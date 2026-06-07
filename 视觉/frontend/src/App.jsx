import { useEffect, useMemo, useRef, useState } from "react";

const defaultConfig = {
  camera_index: 0,
  board_square_cols: 10,
  board_square_rows: 10,
  calibration_pattern_cols: 9,
  calibration_pattern_rows: 9,
  calibration_square_px: 90,
  threshold_block_size: 31,
  threshold_c: 7,
  piece_min_area: 250,
  piece_max_area: 15000,
  piece_circularity_min: 0.55,
  snap_distance_ratio: 0.42,
  show_debug_overlay: true,
  min_board_area_ratio: 0.08,
  polygon_epsilon_ratio: 0.02,
};

function App() {
  const [config, setConfig] = useState(defaultConfig);
  const [detection, setDetection] = useState(null);
  const [message, setMessage] = useState("Connecting to backend...");
  const [saving, setSaving] = useState(false);
  const [calibrating, setCalibrating] = useState(false);
  const [markingBoard, setMarkingBoard] = useState(false);
  const [savingCorners, setSavingCorners] = useState(false);
  const [capturingBaseline, setCapturingBaseline] = useState(false);
  const [detectingPiece, setDetectingPiece] = useState(false);
  const [resettingKnown, setResettingKnown] = useState(false);
  const [draftCorners, setDraftCorners] = useState([]);
  const [debugExpanded, setDebugExpanded] = useState(false);
  const [cornerRequestStatus, setCornerRequestStatus] = useState("");
  const topViewImageRef = useRef(null);
  const topViewFrameRef = useRef(null);

  useEffect(() => {
    loadConfig();
  }, []);

  useEffect(() => {
    const timer = window.setInterval(() => {
      fetchDetection();
    }, 1000);
    fetchDetection();
    return () => window.clearInterval(timer);
  }, [markingBoard, savingCorners]);

  async function loadConfig() {
    try {
      const response = await fetch("/api/config");
      const data = await response.json();
      setConfig(data);
      setMessage("Configuration loaded. Calibrate first, then define the board corners.");
    } catch (error) {
      setMessage(`Failed to load config: ${error.message}`);
    }
  }

  async function fetchDetection() {
    try {
      const response = await fetch("/api/detection");
      const data = await response.json();
      setDetection(data);
      if (data.manual_board_ready) {
        setDraftCorners([]);
        setMarkingBoard(false);
      }
      if (data.message && !markingBoard && !savingCorners && !capturingBaseline && !detectingPiece && !resettingKnown) {
        setMessage(data.message);
      }
    } catch (error) {
      setMessage(`Failed to fetch detection status: ${error.message}`);
    }
  }

  async function saveConfig() {
    setSaving(true);
    try {
      const response = await fetch("/api/config", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ...config,
          camera_index: Number(config.camera_index),
          board_square_cols: Number(config.board_square_cols),
          board_square_rows: Number(config.board_square_rows),
          calibration_pattern_cols: Number(config.calibration_pattern_cols),
          calibration_pattern_rows: Number(config.calibration_pattern_rows),
          calibration_square_px: Number(config.calibration_square_px),
          threshold_block_size: Number(config.threshold_block_size),
          threshold_c: Number(config.threshold_c),
          piece_min_area: Number(config.piece_min_area),
          piece_max_area: Number(config.piece_max_area),
          piece_circularity_min: Number(config.piece_circularity_min),
          snap_distance_ratio: Number(config.snap_distance_ratio),
          min_board_area_ratio: Number(config.min_board_area_ratio),
          polygon_epsilon_ratio: Number(config.polygon_epsilon_ratio),
        }),
      });
      if (!response.ok) {
        const detail = await response.json();
        throw new Error(detail.detail || "Failed to save config");
      }
      const data = await response.json();
      setConfig(data);
      setMessage("Configuration saved.");
      fetchDetection();
    } catch (error) {
      setMessage(`Failed to save config: ${error.message}`);
    } finally {
      setSaving(false);
    }
  }

  async function recalibrate() {
    setCalibrating(true);
    setDraftCorners([]);
    setMarkingBoard(false);
    setCornerRequestStatus("");
    try {
      const response = await fetch("/api/recalibrate", { method: "POST" });
      if (!response.ok) {
        const detail = await response.json();
        throw new Error(detail.detail || "Calibration failed");
      }
      const data = await response.json();
      setMessage(data.message || "Calibration completed.");
      await fetchDetection();
    } catch (error) {
      setMessage(`Calibration failed: ${error.message}`);
    } finally {
      setCalibrating(false);
    }
  }

  function startCornerSelection() {
    setDraftCorners([]);
    setMarkingBoard(true);
    setCornerRequestStatus("");
    setDebugExpanded(true);
    setMessage("Click the four wood-board corners in this order: top-left, top-right, bottom-right, bottom-left.");
  }

  async function clearManualBoard() {
    try {
      const response = await fetch("/api/manual_board_corners", { method: "DELETE" });
      if (!response.ok) {
        const detail = await response.json();
        throw new Error(detail.detail || "Failed to clear board corners");
      }
      setDraftCorners([]);
      setMarkingBoard(false);
      setCornerRequestStatus("");
      await fetchDetection();
    } catch (error) {
      setMessage(`Failed to clear board corners: ${error.message}`);
    }
  }

  async function captureBaseline() {
    setCapturingBaseline(true);
    try {
      const response = await fetch("/api/vision/capture-baseline", { method: "POST" });
      if (!response.ok) {
        const detail = await response.json();
        throw new Error(detail.detail || "Failed to capture baseline");
      }
      const data = await response.json();
      setMessage(data.message || "Empty-board baseline captured.");
      await fetchDetection();
    } catch (error) {
      setMessage(`Failed to capture baseline: ${error.message}`);
    } finally {
      setCapturingBaseline(false);
    }
  }

  async function detectNewPiece(flow = "test") {
    setDetectingPiece(true);
    try {
      const response = await fetch("/api/vision/detect-new-piece", { method: "POST" });
      if (!response.ok) {
        const detail = await response.json();
        throw new Error(detail.detail || "Failed to detect a new piece");
      }
      const data = await response.json();
      if (data.piece_detected && data.piece_coord) {
        setMessage(
          flow === "formal"
            ? `Formal flow: detected human move at row ${data.piece_coord.row}, col ${data.piece_coord.col}. ROS should now compute and commit the robot move.`
            : `Test flow: detected a newly added piece at row ${data.piece_coord.row}, col ${data.piece_coord.col}.`,
        );
      } else {
        setMessage(
          flow === "formal"
            ? data.message || "Formal flow: no new human move was detected."
            : data.message || "Test flow: no newly added piece was detected.",
        );
      }
      await fetchDetection();
    } catch (error) {
      setMessage(`Failed to detect a new piece: ${error.message}`);
    } finally {
      setDetectingPiece(false);
    }
  }

  async function resetKnownOccupancy() {
    setResettingKnown(true);
    try {
      const response = await fetch("/api/vision/reset-known-occupancy", { method: "POST" });
      if (!response.ok) {
        const detail = await response.json();
        throw new Error(detail.detail || "Reset known occupancy failed");
      }
      const data = await response.json();
      setMessage(data.message || "Known occupied intersections were cleared. Ensure the board is in the intended state before the next detection.");
      await fetchDetection();
    } catch (error) {
      setMessage(`Reset known occupancy failed: ${error.message}`);
    } finally {
      setResettingKnown(false);
    }
  }

  async function handleTopViewClick(event) {
    if (!markingBoard || savingCorners || draftCorners.length >= 4) {
      return;
    }
    const image = topViewImageRef.current;
    const frame = topViewFrameRef.current;
    if (!image || !frame || !image.naturalWidth || !image.naturalHeight) {
      return;
    }

    const display = getContainedImageDisplay(frame, image);
    const localX = event.clientX - display.left;
    const localY = event.clientY - display.top;
    if (localX < 0 || localY < 0 || localX > display.width || localY > display.height) {
      return;
    }

    const x = (localX / display.width) * image.naturalWidth;
    const y = (localY / display.height) * image.naturalHeight;
    const nextCorners = [...draftCorners, [x, y]];
    setDraftCorners(nextCorners);
    if (nextCorners.length < 4) {
      setMessage(`Recorded corner ${nextCorners.length}. Continue until all four corners are selected.`);
      return;
    }

    setSavingCorners(true);
    setMessage("Four corners selected. Saving board corners...");
    setCornerRequestStatus("Submitting board corners...");
    try {
      const response = await fetch("/api/manual_board_corners", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ corners: nextCorners }),
      });
      if (!response.ok) {
        const detail = await response.json();
        throw new Error(detail.detail || "Failed to save board corners");
      }
      const data = await response.json();
      setMessage(data.message || "Board corners saved.");
      setCornerRequestStatus(data.message || "Board corners saved.");
      setDraftCorners([]);
      setMarkingBoard(false);
      await fetchDetection();
    } catch (error) {
      setMessage(`Failed to save board corners: ${error.message}`);
      setCornerRequestStatus(`Failed to save board corners: ${error.message}`);
      setDraftCorners([]);
      setMarkingBoard(false);
    } finally {
      setSavingCorners(false);
    }
  }

  const boardSummary = useMemo(() => {
    if (!detection?.detected_board_points_per_side) {
      return "-";
    }
    return `${detection.detected_board_points_per_side} x ${detection.detected_board_points_per_side}`;
  }, [detection]);

  const debugViews = useMemo(
    () => [
      { key: "top_view", label: "Perspective Top View" },
      { key: "binary", label: "Difference Heatmap" },
      { key: "board_region", label: "Board Region Mask" },
      { key: "horizontal", label: "Baseline Gray" },
      { key: "vertical", label: "Current Frame Gray" },
      { key: "intersections", label: "Intersection Occupancy" },
    ],
    [],
  );

  const topViewMarkers = useMemo(() => {
    const image = topViewImageRef.current;
    const frame = topViewFrameRef.current;
    if (!image || !frame || !image.naturalWidth || !image.naturalHeight) {
      return [];
    }
    const display = getContainedImageDisplay(frame, image);
    return draftCorners.map(([x, y], index) => ({
      left: `${display.offsetX + (x / image.naturalWidth) * display.width}px`,
      top: `${display.offsetY + (y / image.naturalHeight) * display.height}px`,
      label: index + 1,
    }));
  }, [draftCorners, detection?.timestamp, debugExpanded]);

  const workflowHint = useMemo(() => {
    if (!detection?.calibrated) {
      return "Step 1: run checkerboard calibration.";
    }
    if (!detection?.manual_board_ready) {
      return "Step 2: mark the four wood-board corners.";
    }
    if (!detection?.baseline_ready) {
      return "Step 3: capture an empty-board baseline.";
    }
    return "Step 4: use the Test Flow for raw verification, or the Formal Flow for human-vs-robot integration.";
  }, [detection]);

  return (
    <div className="app-shell">
      <header className="hero">
        <div>
          <p className="eyebrow">Pure OpenCV Board Vision</p>
          <h1>Incremental Piece Detection</h1>
          <p className="subtle">{message}</p>
          <p className="subtle">{workflowHint}</p>
        </div>
        <div className="hero-badges">
          <span className={`badge ${detection?.camera_online ? "ok" : "warn"}`}>
            {detection?.camera_online ? "Camera Online" : "Camera Offline"}
          </span>
          <span className={`badge ${detection?.calibrated ? "ok" : "warn"}`}>
            {detection?.calibrated ? "Calibrated" : "Not Calibrated"}
          </span>
          <span className={`badge ${detection?.manual_board_ready ? "ok" : "warn"}`}>
            {detection?.manual_board_ready ? "Board Locked" : "Board Not Locked"}
          </span>
          <span className={`badge ${detection?.baseline_ready ? "ok" : "warn"}`}>
            {detection?.baseline_ready ? "Baseline Ready" : "Baseline Missing"}
          </span>
        </div>
      </header>

      <main className="layout">
        <section className="video-panel card">
          <div className="panel-header">
            <h2>Live Camera</h2>
            <button
              className="accent"
              onClick={recalibrate}
              disabled={calibrating || savingCorners || capturingBaseline || detectingPiece || resettingKnown}
            >
              {calibrating ? "Calibrating..." : "Run Calibration"}
            </button>
          </div>
          <div className="video-frame">
            <img src="/api/stream.mjpg" alt="Camera stream" />
          </div>
          <div className="metrics-grid">
            <Metric label="Board points" value={boardSummary} />
            <Metric label="Total intersections" value={detection?.detected_total_points ?? "-"} />
            <Metric label="Known occupied" value={detection?.occupied_points_count ?? 0} />
            <Metric label="Latest coord" value={formatCoord(detection?.piece_coord)} />
            <Metric label="Latest pixel" value={formatPixel(detection?.piece_pixel)} />
            <Metric label="Latest score" value={formatScore(detection?.piece_score)} />
          </div>
          <div className="inline-actions">
            <button
              type="button"
              className="ghost-button"
              onClick={startCornerSelection}
              disabled={!detection?.calibrated || savingCorners || capturingBaseline || detectingPiece || resettingKnown}
            >
              {savingCorners ? "Saving corners..." : markingBoard ? `Selecting corners (${draftCorners.length}/4)` : "Mark Board Corners"}
            </button>
            <button
              type="button"
              className="ghost-button"
              onClick={clearManualBoard}
              disabled={!detection?.manual_board_ready || savingCorners || capturingBaseline || detectingPiece || resettingKnown}
            >
              Clear Board Corners
            </button>
            <button
              type="button"
              className="ghost-button"
              onClick={captureBaseline}
              disabled={!detection?.manual_board_ready || capturingBaseline || savingCorners || detectingPiece || resettingKnown}
            >
              {capturingBaseline ? "Capturing baseline..." : "Capture Empty-Board Baseline"}
            </button>
          </div>
          <p className="inline-tip">
            {markingBoard
              ? "Click the top-left, top-right, bottom-right, and bottom-left corners on the perspective top-view image below."
              : detection?.baseline_ready
                ? "Setup is shared. Use Test Flow to verify raw incremental detection, or Formal Flow when ROS is responsible for robot moves."
                : "After board corners are defined, capture an empty-board baseline before running either flow."}
          </p>
          <div className="flow-grid">
            <section className="flow-card">
              <div className="flow-header">
                <h3>Test Flow</h3>
                <span className="flow-tag">Current Raw Behavior</span>
              </div>
              <p className="flow-copy">
                This preserves the original test path: detect which intersection appears newly occupied relative to the current known occupancy state.
              </p>
              <button
                type="button"
                className="ghost-button"
                onClick={() => detectNewPiece("test")}
                disabled={!detection?.baseline_ready || detectingPiece || savingCorners || capturingBaseline || resettingKnown}
              >
                {detectingPiece ? "Detecting..." : "Detect Newly Added Piece"}
              </button>
            </section>
            <section className="flow-card flow-card-strong">
              <div className="flow-header">
                <h3>Formal Flow</h3>
                <span className="flow-tag">Human vs Robot</span>
              </div>
              <p className="flow-copy">
                Shared preparation stays the same. In the formal flow, the frontend only detects the human move. ROS must read the result, run AI, drive the robot, and then commit the robot move back to vision.
              </p>
              <ol className="flow-steps">
                <li>Human places a piece on the board.</li>
                <li>Click the button below to detect the human move.</li>
                <li>ROS reads the coordinate, computes the robot move, and executes it.</li>
                <li>ROS must call <code>/api/vision/commit-known-move</code> after the robot move succeeds.</li>
              </ol>
              <div className="flow-actions">
                <button
                  type="button"
                  onClick={() => detectNewPiece("formal")}
                  disabled={!detection?.baseline_ready || detectingPiece || savingCorners || capturingBaseline || resettingKnown}
                >
                  {detectingPiece ? "Detecting..." : "Detect Human Move"}
                </button>
                <button
                  type="button"
                  className="ghost-button"
                  onClick={resetKnownOccupancy}
                  disabled={!detection?.manual_board_ready || resettingKnown || detectingPiece || savingCorners || capturingBaseline}
                >
                  {resettingKnown ? "Resetting..." : "Start New Game / Clear Known Occupancy"}
                </button>
              </div>
              <p className="flow-warning">
                Warning: only clear known occupancy after the board has been restored to the intended starting state. Baseline is kept and is not recaptured automatically.
              </p>
              <dl className="flow-status">
                <div>
                  <dt>Known occupied points</dt>
                  <dd>{detection?.occupied_points_count ?? 0}</dd>
                </div>
                <div>
                  <dt>Latest detected human move</dt>
                  <dd>{formatCoord(detection?.piece_coord)}</dd>
                </div>
                <div>
                  <dt>Robot sync responsibility</dt>
                  <dd>Robot moves must be committed by ROS, not by the frontend.</dd>
                </div>
              </dl>
            </section>
          </div>
          {cornerRequestStatus ? <p className="request-status">{cornerRequestStatus}</p> : null}
        </section>

        <aside className="side-panel">
          <section className="card">
            <div className="panel-header">
              <h2>Runtime Config</h2>
              <button onClick={saveConfig} disabled={saving}>
                {saving ? "Saving..." : "Save Config"}
              </button>
            </div>
            <div className="form-grid">
              <Field label="Camera index">
                <input
                  type="number"
                  value={config.camera_index}
                  onChange={(event) => setConfig({ ...config, camera_index: event.target.value })}
                />
              </Field>
              <Field label="Board square cols">
                <input
                  type="number"
                  min="2"
                  max="30"
                  value={config.board_square_cols}
                  onChange={(event) => setConfig({ ...config, board_square_cols: event.target.value })}
                />
              </Field>
              <Field label="Board square rows">
                <input
                  type="number"
                  min="2"
                  max="30"
                  value={config.board_square_rows}
                  onChange={(event) => setConfig({ ...config, board_square_rows: event.target.value })}
                />
              </Field>
              <Field label="Pattern cols">
                <input
                  type="number"
                  min="3"
                  max="25"
                  value={config.calibration_pattern_cols}
                  onChange={(event) => setConfig({ ...config, calibration_pattern_cols: event.target.value })}
                />
              </Field>
              <Field label="Pattern rows">
                <input
                  type="number"
                  min="3"
                  max="25"
                  value={config.calibration_pattern_rows}
                  onChange={(event) => setConfig({ ...config, calibration_pattern_rows: event.target.value })}
                />
              </Field>
              <Field label="Square px">
                <input
                  type="number"
                  min="20"
                  max="300"
                  value={config.calibration_square_px}
                  onChange={(event) => setConfig({ ...config, calibration_square_px: event.target.value })}
                />
              </Field>
              <Field label="Piece min area">
                <input
                  type="number"
                  value={config.piece_min_area}
                  onChange={(event) => setConfig({ ...config, piece_min_area: event.target.value })}
                />
              </Field>
              <Field label="Piece max area">
                <input
                  type="number"
                  value={config.piece_max_area}
                  onChange={(event) => setConfig({ ...config, piece_max_area: event.target.value })}
                />
              </Field>
              <Field label="Circularity min">
                <input
                  type="number"
                  step="0.01"
                  value={config.piece_circularity_min}
                  onChange={(event) => setConfig({ ...config, piece_circularity_min: event.target.value })}
                />
              </Field>
              <Field label="Snap distance ratio">
                <input
                  type="number"
                  step="0.01"
                  value={config.snap_distance_ratio}
                  onChange={(event) => setConfig({ ...config, snap_distance_ratio: event.target.value })}
                />
              </Field>
              <Field label="Show live overlay">
                <label className="toggle">
                  <input
                    type="checkbox"
                    checked={config.show_debug_overlay}
                    onChange={(event) => setConfig({ ...config, show_debug_overlay: event.target.checked })}
                  />
                  <span>{config.show_debug_overlay ? "Enabled" : "Disabled"}</span>
                </label>
              </Field>
            </div>
          </section>

          <section className="card result-card">
            <h2>Detection Status</h2>
            <dl>
              <div>
                <dt>Calibration</dt>
                <dd>{detection?.calibrated ? "Ready" : "Pending"}</dd>
              </div>
              <div>
                <dt>Board corners</dt>
                <dd>{detection?.manual_board_ready ? "Locked" : "Pending"}</dd>
              </div>
              <div>
                <dt>Baseline</dt>
                <dd>{detection?.baseline_ready ? "Ready" : "Pending"}</dd>
              </div>
              <div>
                <dt>Board points</dt>
                <dd>{boardSummary}</dd>
              </div>
              <div>
                <dt>Known occupied</dt>
                <dd>{detection?.occupied_points_count ?? 0}</dd>
              </div>
              <div>
                <dt>Latest move</dt>
                <dd>{formatCoord(detection?.piece_coord)}</dd>
              </div>
              <div>
                <dt>Baseline captured at</dt>
                <dd>{detection?.baseline_captured_at ?? "-"}</dd>
              </div>
              <div>
                <dt>Message</dt>
                <dd>{detection?.message ?? "-"}</dd>
              </div>
            </dl>
          </section>
        </aside>

        <section className={`debug-panel card ${debugExpanded ? "expanded" : "collapsed"}`}>
          <div className="panel-header">
            <div className="panel-heading">
              <h2>Debug Views</h2>
              <p className="panel-tip">Perspective top view, baseline, current frame, and occupancy overlays are shown here.</p>
            </div>
            <button type="button" className="ghost-button" onClick={() => setDebugExpanded((value) => !value)}>
              {debugExpanded ? "Hide Debug Views" : "Show Debug Views"}
            </button>
          </div>
          <div className={`debug-content ${debugExpanded ? "open" : "closed"}`}>
            <div className="debug-grid">
              {debugViews.map((view) => (
                <article
                  key={view.key}
                  className={`debug-tile ${(view.key === "top_view" || view.key === "intersections") ? "debug-tile-wide" : ""}`}
                >
                  <span>{view.label}</span>
                  <div className="debug-frame" ref={view.key === "top_view" ? topViewFrameRef : null}>
                    <img
                      ref={view.key === "top_view" ? topViewImageRef : null}
                      className={markingBoard && view.key === "top_view" ? "clickable-image" : ""}
                      src={`${detection?.debug_views?.[view.key] ?? `/api/debug_view/${view.key}.jpg`}?t=${encodeURIComponent(detection?.timestamp ?? "0")}`}
                      alt={view.label}
                      onClick={view.key === "top_view" ? handleTopViewClick : undefined}
                    />
                    {view.key === "top_view" &&
                      topViewMarkers.map((marker) => (
                        <div
                          key={`${marker.label}-${marker.left}-${marker.top}`}
                          className="corner-marker"
                          style={{ left: marker.left, top: marker.top }}
                        >
                          {marker.label}
                        </div>
                      ))}
                  </div>
                </article>
              ))}
            </div>
          </div>
        </section>
      </main>
    </div>
  );
}

function Field({ label, children }) {
  return (
    <label className="field">
      <span>{label}</span>
      {children}
    </label>
  );
}

function Metric({ label, value }) {
  return (
    <article className="metric">
      <span>{label}</span>
      <strong>{value}</strong>
    </article>
  );
}

function formatCoord(coord) {
  if (!coord) {
    return "-";
  }
  return `row ${coord.row}, col ${coord.col}`;
}

function formatPixel(pixel) {
  if (!pixel) {
    return "-";
  }
  return `${pixel[0].toFixed(1)}, ${pixel[1].toFixed(1)}`;
}

function formatScore(score) {
  if (score == null) {
    return "-";
  }
  return score.toFixed(1);
}

function getContainedImageDisplay(frameElement, imageElement) {
  const rect = frameElement.getBoundingClientRect();
  const imageAspect = imageElement.naturalWidth / imageElement.naturalHeight;
  const boxAspect = rect.width / rect.height;
  let width = rect.width;
  let height = rect.height;
  let offsetX = 0;
  let offsetY = 0;

  if (imageAspect > boxAspect) {
    height = rect.width / imageAspect;
    offsetY = (rect.height - height) / 2;
  } else {
    width = rect.height * imageAspect;
    offsetX = (rect.width - width) / 2;
  }

  return {
    left: rect.left + offsetX,
    top: rect.top + offsetY,
    width,
    height,
    offsetX,
    offsetY,
  };
}

export default App;
