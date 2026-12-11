"""Run the source MVP on a stable local port without opening extra windows."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from main import app

if __name__ == '__main__':
    app.run(host='127.0.0.1', port=7870, threaded=True, debug=False, use_reloader=False)
