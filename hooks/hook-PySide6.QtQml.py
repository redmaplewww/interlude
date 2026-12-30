# WordPause evaluates plain JS in QJSEngine and draws with QWidget.
# Include the module's DLL dependencies but no QML UI components or browser plugins.
from PyInstaller.utils.hooks.qt import add_qt6_dependencies

hiddenimports, binaries, datas = add_qt6_dependencies(__file__)
