#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
五子棋运动主控：YOLO→9×9 棋盘、AI 落子、机械臂笛卡尔运动 + 气爪/真空。
闭环入口：服务 ~/run_full_turn 与 ~/run_ai_and_place（Trigger）。
"""
import math
import time

import actionlib
import rospy
from geometry_msgs.msg import Point, Pose, Quaternion
from std_msgs.msg import Int32MultiArray
from std_srvs.srv import Trigger, TriggerRequest, TriggerResponse
from tf import transformations as tft

from six_dof_arm_driver.msg import (
    CartesianSpaceMotionAction,
    CartesianSpaceMotionGoal,
)

from robot_gobang_algorithm.srv import GetAIMove, GetAIMoveRequest
from yolo_detector.msg import YoloObject2DPoseArray


def _pose_from_xyzrpy(x, y, z, roll, pitch, yaw):
    p = Pose()
    p.position = Point(x=x, y=y, z=z)
    q = tft.quaternion_from_euler(roll, pitch, yaw)
    p.orientation = Quaternion(x=q[0], y=q[1], z=q[2], w=q[3])
    return p


class GobangMotionController(object):
    def __init__(self):
        rospy.init_node("gobang_motion_controller")
        self._rec_pose = list(rospy.get_param("~robot/recognition_pose", [0.2, 0, 0.15, 0, 0, 0]))
        self._place_zoff = float(rospy.get_param("~robot/place_chess_pieces_height", 0.02))
        self._chess_box = list(rospy.get_param("~robot/chess_box_pose", [0.28, -0.12, 0.08]))
        self._chess_box_radius = float(rospy.get_param("~robot/chess_box_pick_radius", 0.025))
        self._board_origin = list(rospy.get_param("~robot/board_origin_xy", [0.18, -0.02]))
        self._cell = float(rospy.get_param("~robot/cell_size", 0.022))
        self._board_z = float(rospy.get_param("~robot/board_plane_z", 0.12))
        self._dur_cart = float(rospy.get_param("~motion/cartesian_duration_default", 3.0))
        self._arc_steps = int(rospy.get_param("~motion/pick_arc_steps", 30))
        self._use_debug_board = bool(rospy.get_param("~use_debug_board", True))
        self._debug_board = list(rospy.get_param("~debug_board", [0] * 81))
        self._vacuum = bool(rospy.get_param("~gripper/use_vacuum_semantics", True))

        self._bd_enabled = bool(rospy.get_param("~board_detection/enabled", True))
        self._bd_black = [s.lower() for s in rospy.get_param("~board_detection/black_names", ["heizi", "black"])]
        self._bd_white = [s.lower() for s in rospy.get_param("~board_detection/white_names", ["baizi", "white"])]
        self._bd_ox = float(rospy.get_param("~board_detection/image_origin_cx", 0.0))
        self._bd_oy = float(rospy.get_param("~board_detection/image_origin_cy", 0.0))
        self._bd_su = float(rospy.get_param("~board_detection/pixels_per_cell_u", 22.0))
        self._bd_sv = float(rospy.get_param("~board_detection/pixels_per_cell_v", 22.0))
        self._bd_row_down = bool(rospy.get_param("~board_detection/row_axis_down", True))

        self._last_yolo = None
        rospy.Subscriber(
            "/yolo_detector/detect_results",
            YoloObject2DPoseArray,
            self._yolo_cb,
            queue_size=1,
        )

        self._cart_client = actionlib.SimpleActionClient(
            "/six_dof_arm/cartesian_space_motion", CartesianSpaceMotionAction
        )
        rospy.loginfo("等待机械臂笛卡尔 Action …")
        self._cart_client.wait_for_server(timeout=rospy.Duration(60.0))

        rospy.wait_for_service("/vacuum_gripper/open", timeout=60.0)
        rospy.wait_for_service("/vacuum_gripper/close", timeout=60.0)
        self._open = rospy.ServiceProxy("/vacuum_gripper/open", Trigger)
        self._close = rospy.ServiceProxy("/vacuum_gripper/close", Trigger)

        rospy.wait_for_service("/robot_gobang_ai/get_ai_move", timeout=30.0)
        self._ai = rospy.ServiceProxy("/robot_gobang_ai/get_ai_move", GetAIMove)

        self._pub_board = rospy.Publisher("/gobang/board_state", Int32MultiArray, queue_size=1, latch=True)
        rospy.Service("~run_debug_pick", Trigger, self._srv_debug_pick)
        rospy.Service("~run_ai_and_place", Trigger, self._srv_ai_place)
        rospy.Service("~run_full_turn", Trigger, self._srv_full_turn)
        rospy.loginfo(
            "gobang_motion_controller 就绪 (debug_board=%s vacuum_semantics=%s)",
            self._use_debug_board,
            self._vacuum,
        )

    def _yolo_cb(self, msg):
        self._last_yolo = msg

    def _class_value(self, name):
        n = (name or "").lower().strip()
        if n in self._bd_black:
            return 1
        if n in self._bd_white:
            return 2
        return 0

    def _pixel_to_rowcol(self, cx, cy):
        du = (cx - self._bd_ox) / self._bd_su if self._bd_su else 0.0
        dv = (cy - self._bd_oy) / self._bd_sv if self._bd_sv else 0.0
        col = int(du + 0.5)
        row = int(dv + 0.5) if self._bd_row_down else int(-dv + 0.5)
        return max(0, min(8, row)), max(0, min(8, col))

    def _board_from_yolo(self, msg):
        """将最新 YOLO 检测融合为长度 81 的一维棋盘（后者置信度高则覆盖）。"""
        cells = {}  # (r,c) -> (val, conf)
        for obj in msg.objects:
            v = self._class_value(obj.class_name)
            if v == 0:
                continue
            r, c = self._pixel_to_rowcol(obj.cx, obj.cy)
            key = (r, c)
            prev = cells.get(key)
            if prev is None or obj.confidence >= prev[1]:
                cells[key] = (v, float(obj.confidence))
        flat = [0] * 81
        for (r, c), (v, _) in cells.items():
            flat[r * 9 + c] = v
        return flat

    def build_board_flat(self):
        """返回长度 81 的棋盘或 None（无法构图）。"""
        if self._use_debug_board:
            b = list(self._debug_board)
            return (b + [0] * 81)[:81]
        if not self._bd_enabled:
            rospy.logwarn("board_detection 已禁用且 use_debug_board=false")
            return None
        if self._last_yolo is None:
            rospy.logwarn("尚无 /yolo_detector/detect_results，无法构图")
            return None
        return self._board_from_yolo(self._last_yolo)

    def _pick_dip_effector(self):
        """棋盒底部：真空语义下 close=开启吸附。"""
        if self._vacuum:
            self._close(TriggerRequest())
        else:
            self._open(TriggerRequest())

    def _place_release_effector(self):
        """落子到棋盘后松开棋子。"""
        if self._vacuum:
            self._open(TriggerRequest())
        else:
            self._close(TriggerRequest())

    def _send_cart(self, xyzrpy, duration=None):
        g = CartesianSpaceMotionGoal()
        g.destination = _pose_from_xyzrpy(*xyzrpy)
        g.duration = float(duration or self._dur_cart)
        self._cart_client.send_goal(g)
        self._cart_client.wait_for_result()
        return self._cart_client.get_result()

    def move_visual_recognition_pose(self):
        self._send_cart(self._rec_pose)

    def end_effector_open_proxy(self):
        self._open(TriggerRequest())

    def end_effector_close_proxy(self):
        self._close(TriggerRequest())

    def move_cartesian_poses(self, xyzrpy, duration=None):
        self._send_cart(xyzrpy, duration)

    def rowcol_to_base_xy(self, row, col):
        ox, oy = self._board_origin
        x = ox + (row + 0.5) * self._cell
        y = oy + (col + 0.5) * self._cell
        return x, y

    def circular_interpolated_motion(self, p_start, p_end_pose, p_center, step=30, plane="xz"):
        if plane != "xz":
            rospy.logwarn("仅实现 plane=xz")
        cx, _, cz = p_center[0], p_center[1], p_center[2]
        x0, y0, z0 = p_start[0], p_start[1], p_start[2]
        x1, y1, z1 = p_end_pose[0], p_end_pose[1], p_end_pose[2]
        r0 = math.hypot(x0 - cx, z0 - cz)
        r1 = math.hypot(x1 - cx, z1 - cz)
        th0 = math.atan2(z0 - cz, x0 - cx)
        th1 = math.atan2(z1 - cz, x1 - cx)
        da = th1 - th0
        while da > math.pi:
            da -= 2 * math.pi
        while da < -math.pi:
            da += 2 * math.pi
        out = []
        for i in range(step + 1):
            t = i / float(step)
            th = th0 + da * t
            r = r0 + (r1 - r0) * t
            x = cx + r * math.cos(th)
            z = cz + r * math.sin(th)
            y = y0 + (y1 - y0) * t
            roll = p_start[3] + (p_end_pose[3] - p_start[3]) * t
            pitch = p_start[4] + (p_end_pose[4] - p_start[4]) * t
            yaw = p_start[5] + (p_end_pose[5] - p_start[5]) * t
            out.append([x, y, z, roll, pitch, yaw])
        return out

    def pick_chess_pieces(self, debug=True):
        chess_box_pose = list(self._chess_box)
        chess_box_pick_radius = self._chess_box_radius
        chess_box_center_z = chess_box_pose[2] + chess_box_pick_radius
        arc_start_pose = [
            chess_box_pose[0] - chess_box_pick_radius,
            chess_box_pose[1],
            chess_box_center_z,
            *self._rec_pose[3:],
        ]
        if debug:
            rospy.loginfo("arc_start_pose: %s", arc_start_pose)
        self.move_cartesian_poses(arc_start_pose, 2)
        time.sleep(0.3)
        points = self.circular_interpolated_motion(
            arc_start_pose,
            [*chess_box_pose, *self._rec_pose[3:]],
            [*chess_box_pose[:2], chess_box_center_z],
            step=self._arc_steps,
            plane="xz",
        )
        for p in points:
            self.move_cartesian_poses(p, 0.05)
        time.sleep(0.2)
        self.move_cartesian_poses(
            [*chess_box_pose[:2], chess_box_pose[2] - 0.01, *self._rec_pose[3:]], 1.0
        )
        time.sleep(0.2)
        self._pick_dip_effector()
        time.sleep(0.3)
        self.move_cartesian_poses(
            [*chess_box_pose[:2], chess_box_center_z, *self._rec_pose[3:]], 1.0
        )
        time.sleep(0.2)
        self.move_visual_recognition_pose()

    def place_chess_pieces(self, chess_pieces_pos):
        x, y = chess_pieces_pos[0], chess_pieces_pos[1]
        ph = self._place_zoff
        rpy = self._rec_pose[3:]
        self.move_cartesian_poses([x, y, self._board_z + ph + 0.05, *rpy])
        time.sleep(0.2)
        self.move_cartesian_poses([x, y, self._board_z + ph, *rpy], 1.0)
        time.sleep(0.2)
        self._place_release_effector()
        time.sleep(0.3)
        self.move_cartesian_poses([x, y, self._board_z + ph + 0.05, *rpy], 1.0)
        time.sleep(0.2)
        self.move_visual_recognition_pose()

    def _publish_board(self, flat):
        m = Int32MultiArray()
        m.data = [int(x) for x in flat]
        self._pub_board.publish(m)

    def _run_ai_pick_place(self):
        board = self.build_board_flat()
        if board is None:
            return False, "cannot build board (enable debug_board or YOLO+board_detection)"
        self._publish_board(board)
        req = GetAIMoveRequest()
        req.board_state = board
        req.player = 2
        mv = self._ai(req)
        if mv.row < 0 or mv.col < 0:
            return False, "AI invalid move"
        xy = self.rowcol_to_base_xy(mv.row, mv.col)
        self.pick_chess_pieces(debug=False)
        self.place_chess_pieces(xy)
        board[mv.row * 9 + mv.col] = 2
        self._publish_board(board)
        return True, "placed %d,%d" % (mv.row, mv.col)

    def _srv_debug_pick(self, _req):
        try:
            self.pick_chess_pieces()
            return TriggerResponse(success=True, message="pick demo ok")
        except Exception as exc:
            return TriggerResponse(success=False, message=str(exc))

    def _srv_ai_place(self, _req):
        try:
            ok, msg = self._run_ai_pick_place()
            return TriggerResponse(success=ok, message=msg)
        except Exception as exc:
            return TriggerResponse(success=False, message=str(exc))

    def _srv_full_turn(self, _req):
        """教学大纲意义上的完整一步：识别棋盘 → AI → 取子 → 落子。"""
        return self._srv_ai_place(_req)


def main():
    GobangMotionController()
    rospy.spin()


if __name__ == "__main__":
    main()
