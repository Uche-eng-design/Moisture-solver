"""Allow tkinter discovery when Tcl runtime files are bundled explicitly.

The opt-in fallback builder supplies Tcl/Tk scripts and DLLs as data/binaries
and the PyInstaller runtime hook points Tcl at those files. This override skips
only PyInstaller's isolated Tcl smoke test, which can fail in restricted build
sandboxes even when the runtime files are available.
"""


def pre_find_module_path(hook_api):
    return None
