"""Real Qt smoke and reentrancy regression suite; never exercises real GPU rendering."""
import os
import pytest

def test_gui_regressions():
    if os.name!='nt' and not os.environ.get('LD_LIBRARY_PATH'):
        pytest.skip('Linux host needs native Qt runtime libraries; Windows CI executes this test.')
    os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
    from drugdesign.selftest import main
    assert main()==0
