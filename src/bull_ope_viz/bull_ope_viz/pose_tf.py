"""
global_pose（nav_msgs/Odometry）から world → <機体>_tf/base_link の TF を出し、
URDF の動く関節をすべて 0 にした joint_states を出す（RViz で機体のモデルを global_pose の位置に描くため。T83b6）。

排土板の関節は 0 のまま（見た目だけ）。実際の排土板の高さ・角度は表さない。
TF の時刻は global_pose の stamp（物理の時刻）。use_sim_time を true にして起動する。
"""
import rclpy
from geometry_msgs.msg import TransformStamped
from nav_msgs.msg import Odometry
from rclpy.node import Node
from sensor_msgs.msg import JointState
from tf2_ros import TransformBroadcaster

# d37pxi24.urdf の動く関節（revolute・prismatic・continuous）
JOINTS = ("blade_arm_joint", "blade_arm_cylinder_joint", "blade_arm_piston_joint", "blade_angle_joint",
          "blade_angle_piston_right_joint", "blade_angle_piston_left_joint", "blade_tilt_joint")


class PoseTf(Node):
    def __init__(self):
        super().__init__("bull_ope_viz_pose_tf")
        self.declare_parameter("pose_topic", "/d37pxi_24/global_pose")
        self.declare_parameter("joint_states_topic", "/bull_ope_viz/joint_states")
        self.tf = TransformBroadcaster(self)
        self.pub_js = self.create_publisher(JointState, self.get_parameter("joint_states_topic").value, 10)
        self.create_subscription(Odometry, self.get_parameter("pose_topic").value, self._on_pose, 10)

    def _on_pose(self, msg):
        t = TransformStamped()
        t.header.stamp = msg.header.stamp
        t.header.frame_id = msg.header.frame_id or "world"
        t.child_frame_id = msg.child_frame_id or "base_link"
        p, q = msg.pose.pose.position, msg.pose.pose.orientation
        t.transform.translation.x, t.transform.translation.y, t.transform.translation.z = p.x, p.y, p.z
        t.transform.rotation = q
        self.tf.sendTransform(t)

        js = JointState()
        js.header.stamp = msg.header.stamp
        js.name = list(JOINTS)
        js.position = [0.0] * len(JOINTS)
        self.pub_js.publish(js)


def main():
    rclpy.init()
    node = PoseTf()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
