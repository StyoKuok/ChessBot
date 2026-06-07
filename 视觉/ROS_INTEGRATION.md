# 视觉服务对外接口与 ROS 人机对弈对接规范

## 1. 文档目的

本文档用于说明两件事：

1. 当前视觉服务已经稳定提供了哪些 FastAPI 接口
2. 未来 ROS 如何基于这些接口接入“人类下子 + 机械臂应对”的正式对弈流程

本文档默认遵循以下边界：

- 不修改当前视觉识别算法的主体逻辑
- 不让前端替代 ROS 做 AI、机械臂编排或机器人落子同步
- 前端继续负责标定、四角定义、baseline 采集和手动触发检测
- ROS 负责完整对弈主循环、AI、机械臂动作和机器人已知落子同步

## 2. 当前系统职责分工

### 2.1 视觉后端

视觉后端负责：

- 相机在线检查
- 视觉 ready 状态暴露
- 棋盘四角定义后的交点计算
- 基于 baseline 的“新增棋子检测”
- 已知占用交点的内部跟踪

视觉后端不负责：

- 维护整盘人机对弈逻辑
- 决定机器人下一步
- 控制机械臂
- 判定整局胜负

### 2.2 前端

前端负责：

- 调整配置
- 执行标定
- 标记木棋盘四角
- 采集空棋盘 baseline
- 触发“检测新子”
- 展示测试流程与正式流程说明

### 2.3 ROS

未来 ROS 负责：

- 启动与自检
- 调用视觉接口获取人类新增落子
- 调用 AI 求机器人下一步
- 控制机械臂落子
- 在机器人落子成功后调用视觉同步接口
- 管理回合循环和胜负判定

## 3. 为什么需要新增同步接口

当前视觉检测“新增棋子”的核心逻辑是：

- 先根据 baseline 计算当前盘面所有已占用交点
- 再与视觉内部记录的 `occupied_indices` 比较
- 把“当前已占用但以前未知”的交点视为新增候选

这套逻辑在“只测试单次新增棋子”时没有问题，但在人机轮流对弈中会出现状态缺口：

1. 人类落子后，前端点击检测
2. 视觉把这一手加入 `occupied_indices`
3. 机器人随后也会落一子
4. 但如果 ROS 不把机器人这一步同步给视觉，视觉仍然不知道这个点已经是“已知占用”
5. 下一轮人类再落子后，视觉会同时看到“机器人上一手”和“人类这一手”都是新增候选

因此，正式流程必须新增一个轻量同步接口：

- ROS 在机器人落子成功后，主动告诉视觉“这个点已经是已知占用”

本文档本轮采用的方案是：

- 新增 `POST /api/vision/commit-known-move`

不采用整盘同步接口 `sync board state`，因为当前视觉只关心交点占用状态，单步提交更轻量、更贴合现有设计。

## 4. 坐标与编码约定

统一约定如下：

- 所有 `row`、`col` 从 `0` 开始
- `piece_coord` 表示棋盘交点，不是格子中心
- 坐标方向以顶视图为准：
  - `row` 自上向下递增
  - `col` 自左向右递增
- 木棋盘四角标注顺序固定为：
  - 左上
  - 右上
  - 右下
  - 左下

对弈内部编码约定如下：

- `0 = 空`
- `1 = 人类`
- `2 = 机械臂`

本文档不强制绑定物理黑白颜色，只固定：

- 人类先手
- 机械臂后手

## 5. 视觉 ready 判定

ROS 在进入正式检测流程前，必须先通过 `GET /api/detection` 确认以下条件全部满足：

- `camera_online=true`
- `calibrated=true`
- `manual_board_ready=true`
- `baseline_ready=true`

任一条件不满足时，ROS 不得继续对弈主循环。

## 6. 接口总览

### 6.1 健康检查接口

#### `GET /api/health`

用途：

- 检查服务是否在线
- 检查相机是否在线

典型响应：

```json
{
  "ok": true,
  "camera_online": true,
  "camera_index": 1,
  "timestamp": "2026-06-07T18:20:00"
}
```

### 6.2 主状态接口

#### `GET /api/detection`

用途：

- 获取视觉当前总体状态
- 判断视觉是否 ready
- 读取最近一次检测结果
- 读取当前已知占用交点数量

ROS 应重点关注字段：

- `camera_online`
- `calibrated`
- `manual_board_ready`
- `baseline_ready`
- `occupied_points_count`
- `piece_detected`
- `piece_coord`
- `message`
- `timestamp`

### 6.3 新增棋子检测接口

#### `POST /api/vision/detect-new-piece`

用途：

- 检测“相对当前已知占用状态”新增出来的交点

前置条件：

- 已完成标定
- 已定义四角
- 已采集 baseline

成功且检测到新子的典型响应：

```json
{
  "success": true,
  "piece_detected": true,
  "piece_coord": { "row": 4, "col": 6 },
  "piece_pixel": [742.5, 391.2],
  "piece_score": 28.4,
  "occupied_points_count": 3,
  "threshold": 16.0,
  "message": "New piece detected from baseline difference",
  "timestamp": "2026-06-07T18:21:12"
}
```

成功但没有检测到新子的典型响应：

```json
{
  "success": true,
  "piece_detected": false,
  "piece_coord": null,
  "piece_pixel": null,
  "piece_score": null,
  "occupied_points_count": 2,
  "threshold": 16.0,
  "message": "No new piece detected",
  "timestamp": "2026-06-07T18:21:30"
}
```

语义约定：

- `success=true` 只表示接口执行完成
- 只有 `piece_detected=true` 且 `piece_coord` 非空时，才代表本次得到有效新增落子
- `piece_detected=false` 是正常业务结果，不等于接口失败

### 6.4 机器人已知落子同步接口

#### `POST /api/vision/commit-known-move`

用途：

- ROS 在机器人落子成功后，把该点同步给视觉
- 让视觉把机器人这一步也记入 `occupied_indices`

请求体：

```json
{
  "row": 4,
  "col": 6
}
```

成功响应：

```json
{
  "success": true,
  "row": 4,
  "col": 6,
  "already_known": false,
  "occupied_points_count": 3,
  "message": "Known occupied move recorded at row 4, col 6",
  "timestamp": "2026-06-07T18:25:00"
}
```

字段说明：

- `already_known=false`：该点本次首次加入视觉已知占用状态
- `already_known=true`：该点此前已经提交过，本次请求是幂等重复提交

行为约定：

- 仅在 `calibrated/manual_board_ready/baseline_ready` 全部满足时允许调用
- `row/col` 必须落在当前棋盘交点范围内
- 该接口只更新内部已知占用状态，不修改 baseline，不修改识别算法
- 该接口不要求视觉重新识别机器人落子，因为该坐标已经由 ROS 明确知道

失败示例：

```json
{
  "detail": "row/col out of range for current board: row 0-8, col 0-8"
}
```

### 6.5 清空已知占用接口

#### `POST /api/vision/reset-known-occupancy`

用途：

- 在新一局开始前，仅清空视觉内部“已知占用交点”状态
- 保留当前 baseline，不强制重新标定或重采 baseline

成功响应：

```json
{
  "success": true,
  "occupied_points_count": 0,
  "baseline_ready": true,
  "message": "Known occupied intersections were cleared. Ensure the board is in the intended state before the next detection.",
  "timestamp": "2026-06-07T18:30:00"
}
```

重要警告：

- 调用前必须确保棋盘已经恢复到预期起始状态，默认应为空棋盘
- 如果盘面还残留棋子却直接清空已知占用，下一次检测会把这些已有棋子当作“新出现”

### 6.6 初始化接口

以下接口继续保留，作为共享准备流程：

- `POST /api/recalibrate`
- `POST /api/manual_board_corners`
- `DELETE /api/manual_board_corners`
- `POST /api/vision/capture-baseline`

### 6.7 调试与可视化接口

以下接口继续保留，但不纳入 ROS 主链路：

- `GET /api/debug_view/{name}.jpg`
- `GET /api/stream.mjpg`

## 7. 前端流程划分

前端页面现在应明确分成三部分：

### 7.1 共享准备区

共享准备区负责：

- 标定
- 定义棋盘四角
- 清除四角
- 采集 baseline
- 展示当前状态

这部分同时服务于测试流程和正式流程。

### 7.2 测试流程

测试流程保留当前原始能力：

- 直接点击“检测新子”
- 观察当前盘面相对已知占用状态，多出了哪个交点

它的用途是：

- 调试视觉识别本身
- 验证阈值、棋盘交点和差分行为

### 7.3 正式流程

正式流程是给未来 ROS 对接准备的：

1. 人类在棋盘上落子
2. 前端点击“Detect Human Move”
3. ROS 读取检测结果
4. ROS 调 AI 求下一步
5. ROS 控制机械臂落子
6. ROS 在机器人落子成功后调用 `POST /api/vision/commit-known-move`

前端在正式流程中只负责：

- 触发人类新子检测
- 显示当前已知占用数量
- 提供“开始新一局 / 清空已知占用”入口

前端不负责：

- 人工输入机器人 `row/col`
- 模拟 ROS 提交机器人落点
- 代替 ROS 做完整流程编排

## 8. ROS 侧最小新增方案

### 8.1 推荐节点

推荐新增桥接节点：

- `board_vision_bridge`

职责：

- 调用 `GET /api/health`
- 调用 `GET /api/detection`
- 调用 `POST /api/vision/detect-new-piece`
- 调用 `POST /api/vision/commit-known-move`

### 8.2 推荐 ROS 能力

最少提供以下两个外部能力：

- `get_vision_status`
- `detect_human_move`

另外建议桥接节点内部或对弈主控中补一条动作：

- `commit_robot_move_to_vision(row, col)`

### 8.3 推荐参数

```yaml
base_url: "http://<vision-host>:8000"
connect_timeout_sec: 2.0
read_timeout_sec: 5.0
status_check_before_detect: true
```

## 9. ROS 启动与自检

对弈主控启动后，先做自检，再进入循环。

### 9.1 必查视觉

必须检查：

- `GET /api/health`
- `GET /api/detection`

### 9.2 必查 ROS 服务

必须检查：

- `/six_dof_arm/enable`
- `/vacuum_gripper/open`
- `/vacuum_gripper/close`
- `/robot_gobang_ai/get_ai_move`

### 9.3 必查机械臂已使能

必须确认：

```bash
rosservice call /six_dof_arm/enable "{}"
```

已经成功执行。

## 10. 标准人机对弈流程

### 10.1 开始一局

1. 启动视觉后端与前端
2. 完成标定、四角定义和 baseline 采集
3. 启动 ROS、机械臂、气泵、AI
4. 启动视觉桥接节点
5. 执行自检
6. 若准备开始新一局，确保棋盘恢复到起始状态
7. 调用 `POST /api/vision/reset-known-occupancy`

### 10.2 单轮流程

1. 人类落子
2. 前端点击“Detect Human Move”
3. ROS 通过视觉接口拿到人类新增点 `(row, col)`
4. ROS 将这一步写入内部棋盘，记为 `1`
5. ROS 调用 `/robot_gobang_ai/get_ai_move`
6. AI 返回机器人目标步 `(row, col)`
7. ROS 将该目标步写入内部棋盘，记为 `2`
8. ROS 控制机械臂完成落子
9. 机械臂落子成功后，ROS 调用 `POST /api/vision/commit-known-move`
10. 视觉把机器人这一点加入 `occupied_indices`
11. 进入下一轮

### 10.3 关键原则

- 人类新子由视觉检测得到
- 机器人新子由 ROS 明确提交给视觉
- 不要求视觉“再次猜测”机器人落在哪里

## 11. 胜负判定与循环结束

当前仓库里 AI 服务内部已经包含五连判断逻辑，但完整的人机对弈主循环和正式对外胜负判定接口仍应由未来 ROS 主控补齐。

建议每轮在以下时机检查结束条件：

- 人类落子后
- 机械臂落子后

结束条件至少包括：

- 人类五连
- 机械臂五连
- 棋盘已满且无人五连，判平局

对局结束后：

- 停止循环
- 释放末端
- 机械臂回待机位
- 对外提示结果

## 12. 异常处理

### 12.1 视觉未 ready

- 不进入主循环
- 返回未就绪

### 12.2 前端点击检测但无新子

- 保持棋盘状态不变
- 不调用 AI

### 12.3 AI 返回无效落点

- 中止当前回合
- 不执行机器人落子

### 12.4 机械臂落子失败

- 中止当前回合
- 不调用 `commit-known-move`
- 进入人工处理

### 12.5 网络超时

- 视为视觉暂不可用
- 不允许沿用旧结果继续动作

## 13. 远程部署要求

视觉后端当前监听方式为：

```bash
uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload
```

因此需要检查：

- 视觉主机局域网 IP 可达
- Windows 防火墙放行 `8000`
- ROS 配置的 `base_url` 正确

建议先用如下命令联通检查：

```bash
curl http://<vision-host>:8000/api/health
```

## 14. 验收口径

可认为“视觉侧已经为正式人机对弈接好了接口”的条件如下：

- 视觉能暴露健康检查接口
- 视觉能暴露 ready 状态接口
- 视觉能检测人类新增落子
- 视觉能在 ROS 提交机器人已知落点后，把该点并入 `occupied_indices`
- 视觉能在新一局开始前清空已知占用状态而保留 baseline
- 前端能区分测试流程与正式流程

未来 ROS 接入完成后的最低验收标准如下：

- ROS 能远程访问 `GET /api/health`
- ROS 能远程访问 `GET /api/detection`
- ROS 能调用 `POST /api/vision/detect-new-piece`
- ROS 能在机器人落子成功后调用 `POST /api/vision/commit-known-move`
- 第二轮开始后，视觉不再把“机器人上一手”和“人类这一手”同时误判为新增候选
