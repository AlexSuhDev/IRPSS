"""Запуск: python main.py [train|check|demo]. Без аргументов открывается интерфейс."""
import argparse
import json


def main():
    parser = argparse.ArgumentParser(description="IRPSS — эмулятор управления электрической сетью")
    parser.add_argument("command", choices=("gui", "train", "check", "demo"), nargs="?", default="gui")
    parser.add_argument("--scenario", choices=("earth", "short", "overload", "double", "normal"), default="earth")
    parser.add_argument("--mode", choices=("demo", "lightgbm", "random_forest"), default="demo")
    args = parser.parse_args()
    if args.command == "train":
        from tools.train_models import train
        train()
    elif args.command == "check":
        from irpss.classifier import Classifiers
        from irpss.dataset import load_dataset, summary
        from irpss.network import LINES, NODES
        from irpss.scenarios import make_scenario
        rows = load_dataset()
        models = Classifiers()
        samples = make_scenario(rows)
        for kind in ("lightgbm", "random_forest"):
            print(f"{kind}: loaded, {len(models.predict(samples, kind))} predictions")
        print(json.dumps({**summary(rows), "graph_nodes": len(NODES), "graph_lines": len(LINES)}, ensure_ascii=False))
    elif args.command == "demo":
        from irpss.scenarios import make_scenario
        from irpss.service import MonitorService
        service = MonitorService()
        output = service.run(make_scenario(service.dataset, args.scenario), args.mode, args.scenario)
        report = {**output, "alternatives": [a.to_dict() for a in output["alternatives"]]}
        from irpss.paths import ROOT
        path = ROOT / "reports" / f"demo_{args.scenario}_{args.mode}.json"
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Run {output['run_id']}: faults={output['result']['faults']}; alternatives={len(output['alternatives'])}")
        print(path)
    else:
        from irpss.ui import App
        App().mainloop()


if __name__ == "__main__":
    main()
