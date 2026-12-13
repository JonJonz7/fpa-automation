import json
from pathlib import Path

import pytest
import yaml

from fpa.warehouse import Config

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def cfg(tmp_path_factory):
    base = yaml.safe_load((ROOT / "configs/fpa.yaml").read_text())
    base["sources"] = str(ROOT / "data/sources")
    base["recon_contract"] = str(Config.load(ROOT / "configs/fpa.yaml").path("recon_contract"))
    base["warehouse"] = str(tmp_path_factory.mktemp("wh") / "fpa.duckdb")
    p = tmp_path_factory.mktemp("cfg") / "fpa.yaml"
    p.write_text(yaml.safe_dump(base))
    return Config.load(p)


@pytest.fixture(scope="session")
def closed(cfg, tmp_path_factory):
    from fpa import pack
    from fpa.close import run
    con, r = run(cfg)
    r["pack"] = pack.write(con, r, tmp_path_factory.mktemp("out") / "pack.xlsx")
    return con, r


@pytest.fixture(scope="session")
def answer_key():
    return {x["id"]: x for x in json.loads((ROOT / "data/sources/answer_key.json").read_text())["injected"]}
