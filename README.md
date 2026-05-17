# RoboARM — ROS 五子棋机械臂项目说明

本仓库在 **Windows** 上维护源码，在 **Ubuntu 20.04 + ROS Noetic** 上编译运行。课程依据见根目录 `2026-4-29-教学大纲.txt`，工作空间布局与 `fucking.txt` 中的 `~/gobang_ws` 一致：请将 `gobang_ws/` 拷贝到 Ubuntu 用户主目录下同名路径（或软链接），再 `catkin_make`。

---

## 1. 目录结构（与大纲/依赖对齐）

| 路径 | 作用 |
|------|------|
| `gobang_ws/src/` | Catkin 功能包（机械臂、YOLO、运动主控、标定辅助等） |
| `robodyno/` | 官方 Robodyno Python 库（CAN 电机、PWM 气爪/真空板） |
| `ultralytics/` | YOLO 推理（与 `yolo_detector` 节点配合） |
| `calibration/` | 相机/手眼等标定参考实现（本工程静态 TF 见 `robot_gobang_calibration`） |
| `negamax/` | 通用 Negamax（Nim 参考库）；**ROS 对弈 AI 使用** `robot_gobang_algorithm` 内 **Python** 实现 |
| `控制例程-包括启动手爪/` | 六轴 + 气动执行器 Jupyter 示例 |
| `astra_pro.launch` | Astra Pro 原始 launch；副本在 `gobang_ws/src/robot_camera_bringup/launch/` |
| `六轴机械臂-气动执行器.stp` | STEP 装配（毫米）；连杆标量以 `six_dof_arm_param.yaml` 为准并与 Robodyno DH 模型一致 |

---

## 2. 系统数据流（主程序逻辑）

对弈一步的**闭环**在节点 `gobang_motion_controller` 中实现，逻辑为：

1. **棋盘状态**：`use_debug_board:=true` 时使用参数 `debug_board`（81 格）；否则订阅 `/yolo_detector/detect_results`，按 `board_detection` 中像素到行列规则融合为 9×9（0 空 / 1 黑 / 2 白）。
2. **AI 决策**：调用服务 `/robot_gobang_ai/get_ai_move`（`robot_gobang_algorithm`）。
3. **取子**：笛卡尔轨迹至棋盒 + 气爪/真空（见 `gripper/use_vacuum_semantics`）。
4. **落子**：`rowcol_to_base_xy` 将 (row,col) 换到 `arm_base_link` 下平面坐标 + `board_plane_z`，笛卡尔下降后**释放**棋子。
5. **发布** `/gobang/board_state`（`std_msgs/Int32MultiArray`，81 个整数）供调试或 `gobang_window_tool` 显示。

**触发完整一步（识别到落子）**（需已 `rosservice call /six_dof_arm/enable "{}"` 且各节点已起）：

```bash
rosservice call /gobang_motion_controller/run_full_turn "{}"
```

与下面等价：

```bash
rosservice call /gobang_motion_controller/run_ai_and_place "{}"
```

仅测试棋盒抓取轨迹：

```bash
rosservice call /gobang_motion_controller/run_debug_pick "{}"
```

---

## 3. 教学大纲对照检查表

| 大纲要求 | 本仓库实现情况 | 说明 |
|----------|----------------|------|
| Catkin 工作空间 `~/gobang_ws` | 已实现 `gobang_ws/` | 拷贝到 Ubuntu 后 `catkin_make` |
| CAN 1Mbps + robodyno Motor | 已实现 `six_dof_arm_driver` | 需硬件 `can0`；见 `fucking.txt` |
| 六轴正/逆运动学 + DH | 已实现（Robodyno `SixDoFCollabRobot`） | 连杆在 `six_dof_arm_param.yaml`；与 STP 不一致时只改 YAML |
| `/six_dof_arm/enable`、关节/笛卡尔 Action | 已实现 | 与大纲话题名一致 |
| 气爪/真空 PWM CAN 0x21 | 已实现 `vacuum_gripper_driver` | 服务名 `/vacuum_gripper/open|close`（大纲兼容） |
| Astra Pro 相机 | 已实现 `robot_camera_bringup/astra_pro.launch` | 仍依赖 `ros_astra_camera` 提供 `astra_camera_node` |
| 图像 + cv_bridge | 已实现 `yolo_detector` | 默认订阅 `/camera/color/image_raw` |
| ArUco + `/left_down_aruco_single/pose` | 已实现 `hd_cam_driver` | `roslaunch hd_cam_driver hd_cam_aruco_detection.launch`；内参在 `aruco_cam.yaml` |
| 手眼 TF | 部分实现 | `robot_gobang_calibration` 发布**静态** TF；精细结果请用 `calibration/` 中脚本写入 `handeye_static.yaml` |
| 大纲 `pixel_to_pos`（TF+Aruco） | 未逐行复刻 | 主控当前用 **YOLO 框中心像素 + 标定格距** 映射行列；可与 TF 棋面求交扩展 |
| YOLO 检测 + 自定义消息 | 已实现 | 权重见 `yolo_detector/README.md` |
| AI 服务 `GetAIMove` | 已实现 | Python Negamax；**非** `negamax/` Nim 可执行体 |
| pick/place 圆弧与棋盒参数 | 已实现 | 坐标需现场标定 |
| 完整多轮对弈、胜负、人类落子联机 | 未实现 | 当前为**单步服务**；可在外层循环调用 `run_full_turn` |
| `gobang_window_tool` | 已实现 | `rosrun gobang_window_tool gobang_window_tool.py` |
| `robot_bringup` / `gobang_motion.launch` | 已实现 | 见包内 `launch/` |

---

## 4. 推荐启动顺序（Ubuntu）

```bash
sudo ip link set can0 type can bitrate 1000000
sudo ip link set up can0

cd ~/gobang_ws && source /opt/ros/noetic/setup.bash && catkin_make && source devel/setup.bash

roslaunch robot_gobang_motion robot_bringup.launch
rosservice call /six_dof_arm/enable "{}"

roslaunch robot_camera_bringup astra_pro.launch
roslaunch hd_cam_driver hd_cam_aruco_detection.launch
roslaunch yolo_detector yolo_detect.launch
roslaunch robot_gobang_algorithm gobang_ai.launch
roslaunch robot_gobang_motion gobang_motion.launch

rosservice call /gobang_motion_controller/run_full_turn "{}"
```

---

## 5. 关键参数文件（大纲附录 D）

| 文件 | 包内路径 |
|------|----------|
| `gobang_motion.yaml` | `robot_gobang_motion/config/` |
| `gobang_algorithm_config.yaml` | `robot_gobang_algorithm/config/` |
| `six_dof_arm_param.yaml` | `six_dof_arm_driver/config/` |
| `yolo_detector.yaml` | `yolo_detector/config/` |

从**调试棋盘**切换到 **YOLO 实时棋盘**：在 `gobang_motion.yaml` 中设 `use_debug_board: false`，并标定 `board_detection` 的像素原点与格距；类别名需与权重标签（如 `heizi`/`baizi`）一致。

---

## 6. 已知限制

- 多轮对弈与胜负逻辑需自行扩展。
- 大纲中的 `hd_usb_cam` 等帧名需与实际相机 TF 一致，可在 `handeye_static.yaml` 修改 `child` 与 Astra 发布的 `frame_id` 对齐。
- STP 未自动解析为 DH；当前与 Robodyno 协作臂解析解一致，以米写入 YAML。

---

## 7. 参考

- `2026-4-29-教学大纲.txt`
- `fucking.txt`
- `gobang_ws/src/yolo_detector/README.md`
