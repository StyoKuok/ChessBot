cmake_minimum_required(VERSION 3.0.2)
project(robot_gobang_motion)
find_package(catkin REQUIRED COMPONENTS
  rospy std_msgs std_srvs sensor_msgs geometry_msgs
  actionlib actionlib_msgs tf tf2_ros tf2_geometry_msgs message_filters
  six_dof_arm_driver robot_gobang_algorithm yolo_detector robot_gobang_calibration
  robot_camera_bringup hd_cam_driver
)
catkin_package()
catkin_install_python(PROGRAMS
  scripts/gobang_motion_controller.py
  DESTINATION ${CATKIN_PACKAGE_BIN_DESTINATION}
)
install(DIRECTORY launch config
  DESTINATION ${CATKIN_PACKAGE_SHARE_DESTINATION}
)
