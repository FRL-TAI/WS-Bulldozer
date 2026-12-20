"""機体のモデル（global_pose の位置）と地形の高さの格子（棒・面）を RViz2 で重ねて見る（T83b6）。

  ros2 launch bull_ope_viz view_terrain.launch.py              # RViz も起動する
  ros2 launch bull_ope_viz view_terrain.launch.py rviz:=false  # TF・棒だけ（RViz は別に開く）

Unity が Play 中で、ROS-TCP-Endpoint が動いていること（/clock・global_pose・/sim/terrain_truth が届くこと）。
すべてのノードは use_sim_time（Unity の /clock）で動く。
"""
import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.conditions import IfCondition
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def generate_launch_description():
    share = get_package_share_directory("bull_ope_viz")
    with open(os.path.join(share, "urdf", "d37pxi24.urdf")) as f:
        urdf = f.read()
    sim = {"use_sim_time": True}
    return LaunchDescription([
        DeclareLaunchArgument("rviz", default_value="true"),
        DeclareLaunchArgument("color_mode", default_value="elevation", description="elevation か change"),
        DeclareLaunchArgument("z_scale", default_value="1.0", description="棒の高さの倍率（強調）"),
        Node(package="robot_state_publisher", executable="robot_state_publisher", name="bull_ope_viz_rsp",
             parameters=[sim, {"robot_description": urdf, "frame_prefix": "d37pxi_24_tf/"}],
             remappings=[("joint_states", "/bull_ope_viz/joint_states"),
                         ("robot_description", "/bull_ope_viz/robot_description")]),
        Node(package="bull_ope_viz", executable="pose_tf", parameters=[sim]),
        Node(package="bull_ope_viz", executable="terrain_markers",
             parameters=[sim, {"color_mode": LaunchConfiguration("color_mode"),
                               "z_scale": LaunchConfiguration("z_scale")}]),
        Node(package="rviz2", executable="rviz2", name="bull_ope_viz_rviz",
             arguments=["-d", os.path.join(share, "rviz", "terrain.rviz")],
             parameters=[sim], condition=IfCondition(LaunchConfiguration("rviz"))),
    ])
