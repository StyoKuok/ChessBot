#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ROS 包装 Robodyno SixDoFCollabRobot：关节/笛卡尔 Action、使能、JointState、TF。"""
import os
import sys
import math
import threading

import rospy
import rospkg
import actionlib
from std_srvs.srv import Trigger, TriggerResponse
from sensor_msgs.msg import JointState
from geometry_msgs.msg import TransformStamped
from tf import transformations as tft
import tf2_ros

from six_dof_arm_driver.msg import (
    JointSpaceMotionAction,
    JointSpaceMotionResult,
    CartesianSpaceMotionAction,
    CartesianSpaceMotionResult,
)


def _prepend_robodyno_path():
    rp = rospkg.RosPack()
    pkg = rp.get_path("six_dof_arm_driver")
    rel = rospy.get_param("~robodyno_src", os.path.join(pkg, "../../../robodyno/src"))
    abs_path = os.path.abspath(rel)
    if abs_path not in sys.path:
        sys.path.insert(0, abs_path)


_prepend_robodyno_path()

from robodyno.interfaces import CanBus  # noqa: E402
from robodyno.components.can_bus.motor import Motor  # noqa: E402
from robodyno.robots.six_dof_collaborative_robot import SixDoFCollabRobot  # noqa: E402


class _Arm(SixDoFCollabRobot):
    """仅绑定连杆长度与电机列表。"""

    def __init__(self, motors, l01, l12, l23, l34, l45, l56):
        super().__init__(
            motors[0],
            motors[1],
            motors[2],
            motors[3],
            motors[4],
            motors[5],
            l01,
            l12,
            l23,
            l34,
            l45,
            l56,
            end_effector=None,
        )


class SixDofArmNode(object):
    def __init__(self):
        rospy.init_node("six_dof_arm_driver")
        self._lock = threading.Lock()
        self._joint_names = rospy.get_param(
            "~joint_names",
            ["joint1", "joint2", "joint3", "joint4", "joint5", "joint6"],
        )
        self._l01 = float(rospy.get_param("~link_lengths/l01", 0.175))
        self._l12 = float(rospy.get_param("~link_lengths/l12", 0.185))
        self._l23 = float(rospy.get_param("~link_lengths/l23", 0.185))
        self._l34 = float(rospy.get_param("~link_lengths/l34", 0.075))
        self._l45 = float(rospy.get_param("~link_lengths/l45", 0.075))
        self._l56 = float(rospy.get_param("~link_lengths/l56", 0.045))
        self._ids = rospy.get_param("~motor_can_ids", [0x10, 0x11, 0x12, 0x13, 0x14, 0x15])
        self._default_sol = int(rospy.get_param("~default_ik_sol_id", 2))
        self._publish_tf = bool(rospy.get_param("~publish_tf", True))
        self._frame_base = rospy.get_param("~arm_base_frame", "arm_base_link")
        self._frame_tool = rospy.get_param("~end_effector_frame", "arm_tool0")

        self._can = CanBus()
        motors = [Motor(self._can, int(cid)) for cid in self._ids]
        self._arm = _Arm(
            motors,
            self._l01,
            self._l12,
            self._l23,
            self._l34,
            self._l45,
            self._l56,
        )
        self._arm_enabled = False

        self._pub_js = rospy.Publisher(
            "/six_dof_arm/joint_states", JointState, queue_size=10
        )
        self._tf_broadcaster = tf2_ros.TransformBroadcaster()
        rospy.Timer(rospy.Duration(0.05), self._on_timer)

        rospy.Service("/six_dof_arm/enable", Trigger, self._cb_enable)

        self._as_joint = actionlib.SimpleActionServer(
            "/six_dof_arm/joint_space_motion",
            JointSpaceMotionAction,
            execute_cb=self._cb_joint_action,
            auto_start=False,
        )
        self._as_cart = actionlib.SimpleActionServer(
            "/six_dof_arm/cartesian_space_motion",
            CartesianSpaceMotionAction,
            execute_cb=self._cb_cart_action,
            auto_start=False,
        )
        self._as_joint.start()
        self._as_cart.start()
        rospy.on_shutdown(self._shutdown)
        rospy.loginfo("six_dof_arm_driver ready (Robodyno path ok).")

    def _shutdown(self):
        with self._lock:
            try:
                self._arm.disable()
            except Exception as exc:
                rospy.logwarn("disable on shutdown: %s", exc)
            try:
                self._can.disconnect()
            except Exception:
                pass

    def _cb_enable(self, _req):
        with self._lock:
            try:
                self._arm.enable()
                self._arm.init([0.0] * 6)
                self._arm_enabled = True
                return TriggerResponse(success=True, message="arm enabled")
            except Exception as exc:
                self._arm_enabled = False
                return TriggerResponse(success=False, message=str(exc))

    def _cb_joint_action(self, goal):
        r = JointSpaceMotionResult()
        if not self._arm_enabled:
            r.success = False
            r.message = "call /six_dof_arm/enable first"
            self._as_joint.set_aborted(r)
            return
        if len(goal.joint_positions) != 6:
            r.success = False
            r.message = "need 6 joint angles (rad)"
            self._as_joint.set_aborted(r)
            return
        dur = float(goal.duration) if goal.duration > 0 else 2.0
        try:
            with self._lock:
                self._arm.joint_space_interpolated_motion(
                    list(goal.joint_positions), duration=dur
                )
            r.success = True
            r.message = "ok"
            self._as_joint.set_succeeded(r)
        except Exception as exc:
            r.success = False
            r.message = str(exc)
            self._as_joint.set_aborted(r)

    def _cb_cart_action(self, goal):
        r = CartesianSpaceMotionResult()
        if not self._arm_enabled:
            r.success = False
            r.message = "call /six_dof_arm/enable first"
            self._as_cart.set_aborted(r)
            return
        p = goal.destination.position
        q = goal.destination.orientation
        roll, pitch, yaw = tft.euler_from_quaternion([q.x, q.y, q.z, q.w])
        dur = float(goal.duration) if goal.duration > 0 else 5.0
        try:
            with self._lock:
                self._arm.cartesian_space_interpolated_motion(
                    p.x,
                    p.y,
                    p.z,
                    roll,
                    pitch,
                    yaw,
                    sol_id=self._default_sol,
                    duration=dur,
                )
            r.success = True
            r.message = "ok"
            self._as_cart.set_succeeded(r)
        except Exception as exc:
            r.success = False
            r.message = str(exc)
            self._as_cart.set_aborted(r)

    def _on_timer(self, _evt):
        if not self._arm_enabled:
            return
        try:
            with self._lock:
                poses = self._arm.get_joints_poses()
        except Exception:
            return
        msg = JointState()
        msg.header.stamp = rospy.Time.now()
        msg.name = list(self._joint_names)
        msg.position = poses
        self._pub_js.publish(msg)
        if not self._publish_tf:
            return
        x, y, z, roll, pitch, yaw = self._arm.forward_kinematics(poses)
        q = tft.quaternion_from_euler(roll, pitch, yaw)
        t = TransformStamped()
        t.header.stamp = rospy.Time.now()
        t.header.frame_id = self._frame_base
        t.child_frame_id = self._frame_tool
        t.transform.translation.x = x
        t.transform.translation.y = y
        t.transform.translation.z = z
        t.transform.rotation.x = q[0]
        t.transform.rotation.y = q[1]
        t.transform.rotation.z = q[2]
        t.transform.rotation.w = q[3]
        self._tf_broadcaster.sendTransform(t)


def main():
    try:
        SixDofArmNode()
        rospy.spin()
    except rospy.ROSInterruptException:
        pass


if __name__ == "__main__":
    main()
