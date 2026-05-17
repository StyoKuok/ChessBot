#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Ultralytics YOLO 推理节点；话题与教学大纲一致。"""
import os
import sys

import cv2
import rospy
import rospkg
from cv_bridge import CvBridge
from sensor_msgs.msg import Image
from std_msgs.msg import Header

from yolo_detector.msg import YoloObject2DPose, YoloObject2DPoseArray


def _prepend_ultralytics():
    rp = rospkg.RosPack()
    pkg = rp.get_path("yolo_detector")
    rel = rospy.get_param("~ultralytics_src", os.path.join(pkg, "../../../ultralytics"))
    p = os.path.abspath(rel)
    if p not in sys.path:
        sys.path.insert(0, p)


class YoloDetectNode(object):
    def __init__(self):
        rospy.init_node("yolo_detector")
        _prepend_ultralytics()
        from ultralytics import YOLO  # noqa: WPS433

        model_path = rospy.get_param(
            "~model_path",
            os.path.join(rospkg.RosPack().get_path("yolo_detector"), "model", "gomoku.pt"),
        )
        if not os.path.isfile(model_path):
            rospy.logfatal("模型不存在: %s — 参见 yolo_detector/README.md", model_path)
            rospy.signal_shutdown("missing model")
            raise SystemExit(1)
        self._model = YOLO(model_path)
        self._device = rospy.get_param("~device", "cpu")
        self._conf = float(rospy.get_param("~conf_threshold", 0.8))
        self._bridge = CvBridge()
        self._pub_det = rospy.Publisher(
            "/yolo_detector/detect_results", YoloObject2DPoseArray, queue_size=2
        )
        self._pub_img = rospy.Publisher(
            "/yolo_detector/image_raw", Image, queue_size=2
        )
        it = rospy.get_param("~image_topic", "/camera/color/image_raw")
        rospy.Subscriber(it, Image, self._cb, queue_size=1, buff_size=2**24)
        rospy.loginfo("yolo_detector 订阅 %s", it)

    def _cb(self, msg):
        try:
            bgr = self._bridge.imgmsg_to_cv2(msg, desired_encoding="bgr8")
        except Exception as exc:
            rospy.logwarn_throttle(5.0, "cv_bridge: %s", exc)
            return
        results = self._model.predict(
            source=bgr, conf=self._conf, device=self._device, verbose=False
        )
        if not results:
            return
        r0 = results[0]
        out = YoloObject2DPoseArray()
        out.header = Header(stamp=msg.header.stamp, frame_id=msg.header.frame_id)
        ann = bgr.copy()
        if r0.boxes is not None and len(r0.boxes):
            boxes = r0.boxes
            xyxy = boxes.xyxy.cpu().numpy()
            cls = boxes.cls.cpu().numpy()
            confs = (
                boxes.conf.cpu().numpy()
                if getattr(boxes, "conf", None) is not None
                else None
            )
            names = r0.names or {}
            for i in range(len(xyxy)):
                x1, y1, x2, y2 = xyxy[i]
                cid = int(cls[i])
                cname = names.get(cid, str(cid))
                cf = float(confs[i]) if confs is not None else 1.0
                o = YoloObject2DPose()
                o.class_name = str(cname)
                o.confidence = cf
                o.xmin, o.ymin, o.xmax, o.ymax = float(x1), float(y1), float(x2), float(y2)
                o.cx = 0.5 * (x1 + x2)
                o.cy = 0.5 * (y1 + y2)
                out.objects.append(o)
                cv2.rectangle(
                    ann,
                    (int(x1), int(y1)),
                    (int(x2), int(y2)),
                    (0, 255, 0),
                    2,
                )
                cv2.putText(
                    ann,
                    "%s %.2f" % (o.class_name, o.confidence),
                    (int(x1), int(y1) - 4),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.5,
                    (0, 255, 0),
                    1,
                    cv2.LINE_AA,
                )
        self._pub_det.publish(out)
        try:
            out_img = self._bridge.cv2_to_imgmsg(ann, encoding="bgr8")
            out_img.header = msg.header
            self._pub_img.publish(out_img)
        except Exception:
            pass


def main():
    try:
        YoloDetectNode()
        rospy.spin()
    except rospy.ROSInterruptException:
        pass


if __name__ == "__main__":
    main()
