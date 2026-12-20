from glob import glob

from setuptools import setup

package_name = "bull_ope_viz"

setup(
    name=package_name,
    version="0.0.0",
    packages=[package_name],
    data_files=[
        ("share/ament_index/resource_index/packages", ["resource/" + package_name]),
        ("share/" + package_name, ["package.xml"]),
        ("share/" + package_name + "/launch", glob("launch/*.launch.py")),
        ("share/" + package_name + "/rviz", glob("rviz/*.rviz")),
        ("share/" + package_name + "/urdf", glob("urdf/*.urdf")),
        ("share/" + package_name + "/meshes", glob("meshes/*.dae")),
    ],
    install_requires=["setuptools"],
    zip_safe=True,
    maintainer="Taisei Yamamoto",
    description="OperaSim のブルドーザと地形の高さの格子を RViz2 で重ねて見る",
    license="Proprietary",
    entry_points={
        "console_scripts": [
            "pose_tf = bull_ope_viz.pose_tf:main",
            "terrain_markers = bull_ope_viz.terrain_markers:main",
        ],
    },
)
