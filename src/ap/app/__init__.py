"""The AP desktop app: a pywebview window drawing ``ui/`` in S4 Orion (AP_Design.md §3, §7).

``bridge`` is the one class the page calls (``pywebview.api``); ``events`` sends events back;
``window`` opens the window. Nothing here imports pywebview at import time, so the tests run
without a GUI.
"""
