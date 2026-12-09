"""实验配置：每次运行都要固化实际执行的适配器与参数，指标变化才可归因。"""

from evalgate import cli
from evalgate.schema import validate_run

EVAL_SHA = "38ca064c09e18f16"


def _run():
    return {
        "run_id": "20261121T000000-ride.nl2sql",
        "suite": "ride.nl2sql",
        "project": "ride-nl2sql-java",
        "generated_at": "2026-11-21T00:00:00",
        "mode": "gold_only",
        "dataset": {
            "name": "ride_nl2sql", "version": "unknown",
            "sha256": EVAL_SHA[:12], "cases": 22,
        },
        "model": None,
        "metrics": {"gold_pass_rate": {"value": 1.0, "higher_is_better": True}},
        "per_case": [],
    }


def _config():
    return {
        "adapter": "ride_nl2sql",
        "artifact": "eval/nl2sql/reports/latest.json",
        "command": ".venv/bin/python eval/nl2sql/run_eval.py --seed 42",
        "options": {"seed": 42, "project_path": "/machine/specific/path"},
    }


def test_attach_experiment_records_command_and_options():
    run = _run()
    cli._attach_experiment(run, _config())
    validate_run(run)

    config = run["experiment"]["config"]
    assert config["adapter"] == "ride_nl2sql"
    assert config["artifact"] == "eval/nl2sql/reports/latest.json"
    # project_path 是运行机器相关的绝对路径，不能写进入库产物
    assert config["options"] == {"seed": 42}
    assert "--seed 42" in config["command"]


def test_attach_experiment_records_provider_override():
    run = _run()
    cli._attach_experiment(run, _config(), provider="hybrid")
    assert run["experiment"]["config"]["options"]["provider"] == "hybrid"


def test_repo_baselines_carry_experiment_config():
    """入库基线必须能说清自己是怎么跑出来的，CI 里不依赖兄弟仓库。"""
    from evalgate import registry

    for _, run in registry.load_all_baselines().items():
        validate_run(run)
        assert run["experiment"]["config"]["adapter"]
        assert "options" in run["experiment"]["config"]
