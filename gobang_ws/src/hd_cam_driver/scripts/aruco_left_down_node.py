#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""发布左下角 ArUco 单标记位姿 /left_down_aruco_single/pose，并广播 TF。"""
import numpy as np
import rospy
import cv2
from cv_bridge import CvBridge
from geometry_msgs.msg import PoseStamped, TransformStamped
from sensor_msgs.msg import Image
from tf import transformations as tft
import tf2_ros


def _aruco_dict(name):
    m = {
        "4x4_50": cv2.aruco.DICT_4X4_50,
        "5x5_100": cv2.aruco.DICT_5X5_100,
    }
    k = m.get(name, cv2.aruco.DICT_4X4_50)
    return cv2.aruco.getPredefinedDictionary(k)


def _detect(aruco_dict, gray):
    if hasattr(cv2.aruco, "ArucoDetector"):
        det = cv2.aruco.ArucoDetector(aruco_dict, cv2.aruco.DetectorParameters())
        corners, ids, _ = det.detectMarkers(gray)
        return corners, ids
    corners, ids, _ = cv2.aruco.detectMarkers(gray, aruco_dict)
    return corners, ids


class Node(object):
    def __init__(self):
        rospy.init_node("aruco_left_down")
        k = np.array(rospy.get_param("~camera_matrix"), dtype=np.float64).reshape(3, 3)
        d = np.array(rospy.get_param("~distortion_coefficients"), dtype=np.float64)
        self._K, self._D = k, d
        self._mid = int(rospy.get_param("~marker_id", 0))
        self._L = float(rospy.get_param("~marker_length_m", 0.04))
        self._dict = _aruco_dict(rospy.get_param("~aruco_dict", "4x4_50"))
        self._obj = np.array(
            [
                [-self._L / 2, self._L / 2, 0],
                [self._L / 2, self._L / 2, 0],
                [self._L / 2, -self._L / 2, 0],
                [-self._L / 2, -self._L / 2, 0],
            ],
            dtype=np.float32,
        )
        self._bridge = CvBridge()
        self._pub = rospy.Publisher(
            "/left_down_aruco_single/pose", PoseStamped, queue_size=3
        )
        self._tf_b = tf2_ros.TransformBroadcaster()
        self._cam_frame = rospy.get_param("~camera_optical_frame", "camera_color_optical_frame")
        self._child = rospy.get_param("~marker_frame", "left_down_aruco_frame")
        it = rospy.get_param("~image_topic", "/camera/color/image_raw")
        rospy.Subscriber(it, Image, self._cb, queue_size=1, buff_size=2**24)
        rospy.loginfo("hd_cam_driver ArUco 订阅 %s", it)

    def _cb(self, msg):
        try:
            gray = self._bridge.imgmsg_to_cv2(msg, desired_encoding="mono8")
        except Exception:
            try:
                bgr = self._bridge.imgmsg_to_cv2(msg, desired_encoding="bgr8")
                gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
            except Exception as exc:
                rospy.logwarn_throttle(5.0, "cv_bridge: %s", exc)
                return
        corners, ids = _detect(self._dict, gray)
        if ids is None or len(ids) == 0:
            return
        idx = None
        for i, mid in enumerate(ids.flatten()):
            if int(mid) == self._mid:
                idx = i
                break
        if idx is None:
            return
        img_pts = corners[idx][0].astype(np.float32)
        retval, rvec, tvec = cv2.solvePnP(
            self._obj,
            img_pts,
            self._K,
            self._D,
            flags=cv2.SOLVEPNP_IPPE_SQUARE,
        )
        if not retval:
            return
        R, _ = cv2.Rodrigues(rvec)
        T = np.eye(4)
        T[:3, :3] = R
        T[:3, 3] = tvec.flatten()
        q = tft.quaternion_from_matrix(T)
        ps = PoseStamped()
        ps.header.stamp = msg.header.stamp
        ps.header.frame_id = (
            msg.header.frame_id if msg.header.frame_id else self._cam_frame
        )
        ps.pose.position.x = float(tvec[0])
        ps.pose.position.y = float(tvec[1])
        ps.pose.position.z = float(tvec[2])
        ps.pose.orientation.x = q[0]
        ps.pose.orientation.y = q[1]
        ps.pose.orientation.z = q[2]
        ps.pose.orientation.w = q[3]
        self._pub.publish(ps)
        tr = TransformStamped()
        tr.header = ps.header
        tr.child_frame_id = self._child
        tr.transform.translation = ps.pose.position
        tr.transform.rotation = ps.pose.orientation
        self._tf_b.sendTransform(tr)


def main():
    Node()
    rospy.spin()


if __name__ == "__main__":
    main()
