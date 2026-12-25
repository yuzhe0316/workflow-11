"""Recheck a sealed marketplace or campus finance project. --codex requests ONE batch of ten handoff notes."""
import argparse
from pathlib import Path
import sys

cli = argparse.ArgumentParser()
cli.add_argument('run')
cli.add_argument('--codex', action='store_true')
cli.add_argument('--backend', type=Path, default=Path(__file__).resolve().parents[1])
args = cli.parse_args()
sys.path.insert(0,str(args.backend.resolve()))
from app import default_database
from workflow.whitebox import WhiteboxEngine, node_outputs
from workflow.store import RunStore
from workflow.model_hub import ModelHub
from workflow.provider import DemoProvider
from workflow.control_store import ControlStore

db = default_database()
if not db.is_file():
    raise SystemExit('没有找到桌面工作区。')
hub = ModelHub(ControlStore(db),DemoProvider())
engine = WhiteboxEngine(RunStore(db),provider=lambda:hub)
out = node_outputs.complete(engine,args.run,dispatch=args.codex)
if out:
    print(out['model'],len(out['nodes']),out['finished'])
    print('WB07',out['nodes']['WB07'])
    print('Requests:',engine.get_run(args.run)['budget']['used'])
