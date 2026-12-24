import subprocess
import sys


def test_the_search_library_sends_no_usage_data(tmp_path):
    """It would leave a device number and a file of events in the home folder."""
    code = "import aerotrace.index, os; assert os.environ['ORT_DISABLE_TELEMETRY'] == '1'"
    subprocess.run(
        [sys.executable, "-c", code], check=True, env={"HOME": str(tmp_path), "PATH": ""}
    )
    assert not list(tmp_path.rglob("*onnxruntime*"))
