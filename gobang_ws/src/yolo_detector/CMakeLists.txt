cmake_minimum_required(VERSION 3.0.2)
project(yolo_detector)
find_package(catkin REQUIRED COMPONENTS message_generation std_msgs sensor_msgs)
add_message_files(FILES YoloObject2DPose.msg YoloObject2DPoseArray.msg)
generate_messages(DEPENDENCIES std_msgs sensor_msgs)
catkin_package(CATKIN_DEPENDS message_runtime std_msgs sensor_msgs)
catkin_install_python(PROGRAMS
  scripts/yolo_detect_node.py
  DESTINATION ${CATKIN_PACKAGE_BIN_DESTINATION}
)
install(DIRECTORY launch config
  DESTINATION ${CATKIN_PACKAGE_SHARE_DESTINATION}
)
