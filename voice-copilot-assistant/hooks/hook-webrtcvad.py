"""PyInstaller hook for the ``webrtcvad-wheels`` distribution.

The importable module is named ``webrtcvad``, but the installed distribution
metadata is named ``webrtcvad-wheels``. The upstream contrib hook currently
looks up metadata under the module name and therefore fails during Analysis.
"""

from PyInstaller.utils.hooks import copy_metadata


datas = copy_metadata('webrtcvad-wheels')
hiddenimports = ['_webrtcvad']
