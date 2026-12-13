"""Build the saved demo runs for a presentation (offline: no AI calls, about 5 seconds).

    python scripts/build_demo.py             rebuild runs/ and chain_data/, save demo/demo_snapshot.zip
    python scripts/build_demo.py --restore   put the saved snapshot back

Stop the app (python run.py) before running this, then start it again."""
import os
import sys
from pathlib import Path

os.environ["LLM_MODE"] = "offline"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from cargoledger import demo  # noqa: E402

if __name__ == "__main__":
    if "--restore" in sys.argv:
        info = demo.restore()
        print(f"restored: {info['bills']} bills on-chain, latest block #{info['head']} ({info['note']})")
    else:
        demo.build()
