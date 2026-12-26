"""Project locations.

The Python backend lives in roomiot/. Everything it reads or writes outside the
package (static/, data/, drivers/, controllers/, sensors/, sensord/, devices.json)
stays at the project root, one level above this folder.
"""
import os

PKG_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(PKG_DIR)
