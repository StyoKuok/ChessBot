cmake_minimum_required(VERSION 3.0.2)
project(gobang_window_tool)
find_package(catkin REQUIRED)
catkin_package()
catkin_install_python(PROGRAMS
  scripts/gobang_window_tool.py
  DESTINATION ${CATKIN_PACKAGE_BIN_DESTINATION}
)
