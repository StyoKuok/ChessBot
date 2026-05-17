#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""rosrun gobang_window_tool gobang_window_tool.py — 订阅棋盘与 YOLO，节流打印。"""
import rospy
from std_msgs.msg import Int32MultiArray
from yolo_detector.msg import YoloObject2DPoseArray


class Win(object):
    def __init__(self):
        rospy.init_node("gobang_window_tool")
        rospy.Subscriber("/gobang/board_state", Int32MultiArray, self._board_cb)
        rospy.Subscriber("/yolo_detector/detect_results", YoloObject2DPoseArray, self._yolo_cb)
        self._last_yolo = None
        rospy.loginfo("gobang_window_tool 运行中（Ctrl+C 退出）")

    def _board_cb(self, msg):
        d = list(msg.data)
        if len(d) != 81:
            rospy.logwarn_throttle(5.0, "board_state len=%d", len(d))
            return
        lines = []
        for r in range(9):
            row = []
            for c in range(9):
                v = d[r * 9 + c]
                row.append(".XO"[v] if v < 3 else "?")
            lines.append("".join(row))
        rospy.loginfo_throttle(3.0, "棋盘 9x9:\n%s", "\n".join(lines))

    def _yolo_cb(self, msg):
        self._last_yolo = msg
        n = len(msg.objects)
        rospy.loginfo_throttle(2.0, "YOLO 目标数: %d", n)


def main():
    Win()
    rospy.spin()


if __name__ == "__main__":
    main()
