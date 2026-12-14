import numpy as np
import pandas as pd

import engine
import raspodjela


def _pod(redovi):
    df = pd.DataFrame([{"Šifra": f"A{i}", **{f"Mjesec {k+1}": v for k, v in enumerate(r)}} for i, r in enumerate(redovi)])
    return engine.priprema(df)[0]


def test_vrste_potraznje():
    pod = _pod([
        [100, 105, 95, 100, 102, 98, 101, 99, 100, 103, 97, 100],     # glatka
        [10, 200, 15, 300, 5, 150, 20, 400, 10, 250, 30, 100],        # nepravilna
        [0, 50, 0, 0, 55, 0, 0, 52, 0, 0, 0, 0],                      # isprekidana
        [0, 5, 0, 0, 500, 0, 0, 20, 0, 0, 0, 0],                      # grudasta
        [0] * 11 + [40],                                              # jednokratna
        [0] * 12,                                                     # bez potražnje
    ])
    r = raspodjela.analiziraj(pod)
    assert [a["vrsta"] for a in sorted(r["artikli"], key=lambda a: a["sifra"])] == \
        ["Glatka", "Nepravilna", "Isprekidana", "Grudasta", "Jednokratna", "Bez potražnje"]
    assert r["n"] == 6 and sum(r["xyz"].values()) == 6


def test_normalna_potraznja_daje_pozitivnu_presudu():
    rng = np.random.default_rng(1)
    pod = _pod([list(np.maximum(1, rng.normal(500, 40, 12))) for _ in range(300)])
    r = raspodjela.analiziraj(pod)
    assert r["presuda"]["razred"] == "ok"
    assert abs(r["normalnost"]["stat"]["skew"]) < 0.2


def test_asimetricna_potraznja_nije_normalna():
    rng = np.random.default_rng(2)
    pod = _pod([list(rng.poisson(0.7, 12) * rng.lognormal(3, 1, 12)) for _ in range(300)])
    assert raspodjela.analiziraj(pod)["presuda"]["razred"] == "ne"


def test_xyz_granice_iz_postavki_i_razina():
    pod = _pod([[100, 130, 70, 100, 110, 90, 100, 120, 80, 100, 105, 95]])
    assert raspodjela.analiziraj(pod, 95, 0.1, 0.2)["artikli"][0]["xyz"] == "Y"
    assert raspodjela.analiziraj(pod, 95, 0.5, 1.0)["artikli"][0]["xyz"] == "X"
    try:
        raspodjela.analiziraj(pod, 120)
    except ValueError:
        pass
    else:
        raise AssertionError("razina 120 % mora biti odbijena")


def test_api_i_excel():
    import app
    c = app.app.test_client()
    r = c.post("/api/raspodjela", data={"demo": "1"})
    assert r.status_code == 200 and r.json["n"] > 0 and r.json["sazetak"]
    assert c.post("/api/raspodjela.xlsx", data={"demo": "1"}).status_code == 200
    assert c.post("/api/raspodjela", data={}).status_code == 400
    assert c.post("/api/raspodjela", data={"demo": "1", "razina_raspodjele": "abc"}).status_code == 400
