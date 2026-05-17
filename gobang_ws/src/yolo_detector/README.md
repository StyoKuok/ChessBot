# YOLO 权重与 Ultralytics 部署

## 1. Ultralytics（与 `D:\docs\RoboARM\ultralytics` 对齐）

在 Ubuntu 工控机上建议将本仓库与 `gobang_ws` 放在同一父目录（与 Windows 下 `RoboARM` 布局一致），例如：

```text
~/RoboARM/
  gobang_ws/
  ultralytics/     # git clone 的官方 ultralytics
  robodyno/
  calibration/
```

安装（任选其一）：

```bash
cd ~/RoboARM/ultralytics
pip3 install -e .
```

若已全局 `pip install ultralytics`，可不设置 `ultralytics_src`；否则在 launch 里默认把 `$(find yolo_detector)/../../../ultralytics` 加入 `PYTHONPATH`（由节点完成）。

## 2. 五子棋权重放哪里

将训练好的权重（如 `gomoku.pt`）放到：

```text
gobang_ws/src/yolo_detector/model/gomoku.pt
```

编译安装后亦在 `$(rospack find yolo_detector)/model/gomoku.pt`。

`yolo_detect.launch` 可通过参数覆盖路径：

```bash
roslaunch yolo_detector yolo_detect.launch model_path:=/绝对路径/你的权重.pt
```

## 3. 依赖

- PyTorch（教学大纲示例 2.3.1 附近版本即可）
- `cv_bridge`、`sensor_msgs`（ROS Noetic）
- 相机彩色话题默认：`/camera/color/image_raw`（Astra Pro UVC），可在 `config/yolo_detector.yaml` 修改。

## 4. 输出话题（与教学大纲一致）

- `/yolo_detector/detect_results`：`YoloObject2DPoseArray`
- `/yolo_detector/image_raw`：带框的 `sensor_msgs/Image`
