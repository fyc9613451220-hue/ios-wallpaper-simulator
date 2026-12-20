# v1.3.30: 自定义 PyInstaller cv2 hook。
# 与官方 hook 相同地收集 cv2 包/扩展，但不再打包 opencv_videoio_ffmpeg*.dll（约 41MB）：
# 模拟器只用 cv2.resize / cv2.transform / cv2.warpAffine 等核心图像函数，不读视频文件。
# 已实测删除该 dll 后 cv2 可正常导入、resize / transform / warpAffine 正常工作。
import os
import pathlib
import sys

from PyInstaller.utils.hooks import collect_data_files, collect_submodules, get_module_file_attribute

hiddenimports = ['numpy']
hiddenimports += collect_submodules('cv2', filter=lambda name: name != 'cv2.load_config_py2')
hiddenimports += ['cv2.cv2']
excludedimports = ['cv2.load_config_py2']

datas = collect_data_files(
    'cv2',
    include_py_files=True,
    includes=[
        'config.py',
        'config-%d.%d.py' % (sys.version_info[0], sys.version_info[1]),
        'config-3.py',
        'load_config_py3.py',
    ],
)

binaries = []
try:
    pkg_dir = pathlib.Path(get_module_file_attribute('cv2')).parent
    for ext in pkg_dir.glob('cv2*.pyd'):
        binaries.append((str(ext), 'cv2'))
except Exception:
    pass

module_collection_mode = 'py'