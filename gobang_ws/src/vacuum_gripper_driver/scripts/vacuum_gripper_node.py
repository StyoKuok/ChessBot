#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""教学大纲中的 /vacuum_gripper/open|close，底层为 Robodyno PWM 板（气动电磁阀）。"""
import os
import sys

import rospy
import rospkg
from std_srvs.srv import Trigger, TriggerResponse


def _prepend_robodyno_path():
    rp = rospkg.RosPack()
    pkg = rp.get_path("vacuum_gripper_driver")
    rel = rospy.get_param("~robodyno_src", os.path.join(pkg, "../../../robodyno/src"))
    p = os.path.abspath(rel)
    if p not in sys.path:
        sys.path.insert(0, p)


_prepend_robodyno_path()

from robodyno.interfaces import CanBus  # noqa: E402
from robodyno.components.can_bus.pwm_driver import PwmDriver  # noqa: E402


def main():
    rospy.init_node("vacuum_gripper_driver")
    can_id = int(rospy.get_param("~pwm_can_id", 0x21))
    share_can = rospy.get_param("~share_can_bus", False)
    if share_can:
        rospy.logwarn("share_can_bus not implemented; using own CanBus()")
    can = CanBus()
    pwm = PwmDriver(can, can_id)

    def open_cb(_req):
        try:
            pwm.off()
            return TriggerResponse(True, "valve off / release")
        except Exception as exc:
            return TriggerResponse(False, str(exc))

    def close_cb(_req):
        try:
            pwm.on()
            return TriggerResponse(True, "valve on / pick")
        except Exception as exc:
            return TriggerResponse(False, str(exc))

    rospy.Service("/vacuum_gripper/open", Trigger, open_cb)
    rospy.Service("/vacuum_gripper/close", Trigger, close_cb)
    rospy.on_shutdown(lambda: (pwm.off(), can.disconnect()))
    rospy.spin()


if __name__ == "__main__":
    main()
