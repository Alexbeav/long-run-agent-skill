import importlib.util
import pathlib
import unittest
from unittest import mock


ROOT = pathlib.Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("reveal_live_file", ROOT / "scripts" / "reveal_live_file.py")
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(MODULE)


class RevealLiveFileTests(unittest.TestCase):
    def test_windows_explorer_nonzero_exit_is_best_effort(self) -> None:
        path = pathlib.Path("C:/tmp/live.md")
        completed = mock.Mock(returncode=1)
        with mock.patch.object(MODULE.platform, "system", return_value="Windows"), mock.patch.object(
            MODULE.subprocess, "run", return_value=completed
        ) as run:
            MODULE.reveal_in_file_manager(path)
        run.assert_called_once_with(["explorer.exe", f"/select,{path}"], check=False)


if __name__ == "__main__":
    unittest.main()
