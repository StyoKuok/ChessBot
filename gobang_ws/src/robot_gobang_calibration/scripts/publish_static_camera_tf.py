#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""根据 handeye_static.yaml 发布 arm_base_link -> 相机 的静态 TF。"""
import rospy
import yaml
import rospkg
from geometry_msgs.msg import TransformStamped
import tf2_ros
from tf import transformations as tft


def main():
    rospy.init_node("publish_static_camera_tf")
    rp = rospkg.RosPack()
    path = rospy.get_param(
        "~config_file",
        rp.get_path("robot_gobang_calibration") + "/config/handeye_static.yaml",
    )
    with open(path, "r", encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    st = cfg["static_tf"]
    br = tf2_ros.StaticTransformBroadcaster()
    q = tft.quaternion_from_euler(st["roll"], st["pitch"], st["yaw"])
    msg = TransformStamped()
    msg.header.stamp = rospy.Time.now()
    msg.header.frame_id = st["parent"]
    msg.child_frame_id = st["child"]
    msg.transform.translation.x = st["x"]
    msg.transform.translation.y = st["y"]
    msg.transform.translation.z = st["z"]
    msg.transform.rotation.x = q[0]
    msg.transform.rotation.y = q[1]
    msg.transform.rotation.z = q[2]
    msg.transform.rotation.w = q[3]
    br.sendTransform(msg)
    rospy.loginfo("Published static TF %s -> %s", st["parent"], st["child"])
    rospy.spin()


if __name__ == "__main__":
    main()
