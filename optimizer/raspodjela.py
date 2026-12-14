"""Dijagnostika raspodjele potražnje: ponaša li se potražnja normalno i koliko vrijedi formula z × σ.

Za svaki artikl iz 12 mjeseci prodaje računa prosjek, standardnu devijaciju, koeficijent varijacije (XYZ),
vrstu potražnje (glatka / nepravilna / isprekidana / grudasta, Syntetos–Boylan–Croston) i uspoređuje normalnu
sigurnosnu zalihu s empirijskom (percentilnom). Skupno provjerava koliko se potražnja ponaša kao normalna razdioba.

Ne mijenja nijedan drugi izračun u aplikaciji; ulaz je isti pripremljeni DataFrame (engine.priprema).
"""

from statistics import NormalDist

import numpy as np
import pandas as pd

ADI_PRAG, CV2_PRAG = 1.32, 0.49          # Syntetos–Boylan granice
XYZ_X, XYZ_Y = 0.5, 1.0
VRSTE = ["Glatka", "Nepravilna", "Isprekidana", "Grudasta", "Jednokratna", "Bez potražnje"]
BOJE = ["#3ecf8e", "#f5c542", "#4c8dff", "#ff5d5d", "#b07cff", "#8a8a93"]
OPIS_VRSTE = {
    "Glatka": "često i ravnomjerno",
    "Nepravilna": "često, ali s velikim skokovima",
    "Isprekidana": "rijetko, ali ravnomjerne količine",
    "Grudasta": "rijetko i s velikim skokovima",
    "Jednokratna": "samo jedan mjesec s potražnjom",
    "Bez potražnje": "nijedan mjesec s potražnjom",
}
PREPORUKA = {
    "Glatka": "Normalna formula (z × σ) je u redu.",
    "Nepravilna": "Umjesto z × σ koristiti empirijski percentil mjesečne potražnje (npr. 95.) ili gama/lognormalnu razdiobu; normalna formula podcjenjuje skokove.",
    "Isprekidana": "Ne koristiti z × σ. Modelirati učestalost i veličinu (Poissonova ili negativna binomna razdioba), prognozu raditi Crostonovom metodom; zalihu odrediti iz percentila potražnje tijekom roka isporuke.",
    "Grudasta": "Povijest nije pouzdana. Planirati prema projektima i prognozi, a minimum i maksimum odrediti ručno.",
    "Jednokratna": "Jedna potražnja u 12 mjeseci nije stohastički obrazac: naručivati po potrebi ili provjeriti treba li artikl uopće držati.",
    "Bez potražnje": "Bez potražnje: kandidat za izlistavanje ili rasprodaju.",
}


def hr(x, d=1):
    return f"{x:,.{d}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def vrsta_potraznje(nz: int, adi: float, cv2: float) -> str:
    if nz == 0:
        return "Bez potražnje"
    if nz == 1:
        return "Jednokratna"
    if adi <= ADI_PRAG:
        return "Glatka" if cv2 <= CV2_PRAG else "Nepravilna"
    return "Isprekidana" if cv2 <= CV2_PRAG else "Grudasta"


def izracunaj(pod: pd.DataFrame, razina: float, xyz_x: float = XYZ_X, xyz_y: float = XYZ_Y):
    M = pod[[f"m{i}" for i in range(1, 13)]].to_numpy(float)
    n = len(M)
    mean = M.mean(axis=1)
    sd = M.std(axis=1, ddof=1)
    cv = np.where(mean > 0, sd / np.where(mean > 0, mean, 1), np.nan)
    nz = (M > 0).sum(axis=1)
    adi = np.where(nz > 0, 12 / np.maximum(nz, 1), np.nan)
    cv2 = np.zeros(n)
    skew = np.zeros(n)
    for i in range(n):
        v = M[i][M[i] > 0]
        if len(v) >= 2 and v.mean() > 0:
            cv2[i] = (v.std(ddof=0) / v.mean()) ** 2
        m2 = ((M[i] - mean[i]) ** 2).mean()
        skew[i] = ((M[i] - mean[i]) ** 3).mean() / m2 ** 1.5 if m2 > 0 else 0.0
    vrsta = [vrsta_potraznje(nz[i], adi[i], cv2[i]) for i in range(n)]
    xyz = np.where(mean <= 0, "Z", np.where(cv <= xyz_x, "X", np.where(cv <= xyz_y, "Y", "Z")))

    cijena = pod["prodajna"].where(pod["prodajna"] > 0).fillna(pod["nabavna"].where(pod["nabavna"] > 0))
    ima_cijene = bool(cijena.notna().any())
    vrijednost = np.asarray(M.sum(axis=1) * (cijena.fillna(cijena.median()).to_numpy(float) if ima_cijene else 1.0), dtype=float)

    zr = NormalDist().inv_cdf(razina / 100)
    ss_norm = zr * sd                                           # horizont od jednog mjeseca (30 dana)
    ss_emp = np.maximum(0, np.percentile(M, razina, axis=1) - mean)
    probija = (M > (mean + zr * sd)[:, None]).mean(axis=1)      # udio mjeseci koji probijaju normalnu sigurnosnu zalihu

    return dict(M=M, mean=mean, sd=sd, cv=cv, nz=nz, adi=adi, cv2=cv2, skew=skew, vrsta=vrsta, xyz=xyz,
                vrijednost=vrijednost, ima_cijene=ima_cijene, zr=zr, ss_norm=ss_norm, ss_emp=ss_emp, probija=probija)


def skupna_normalnost(M, sd):
    """Standardizirane mjesečne vrijednosti svih artikala + referenca (prava normalna razdioba s 12 točaka)."""
    ok = sd > 0
    X = M[ok]
    mu = X.mean(axis=1, keepdims=True)
    s = X.std(axis=1, ddof=1, keepdims=True)
    z = ((X - mu) / s).ravel()

    rng = np.random.default_rng(12345)
    S = rng.normal(size=(100000, 12))
    zr = ((S - S.mean(axis=1, keepdims=True)) / S.std(axis=1, ddof=1, keepdims=True)).ravel()

    def momenti(v):
        m2 = (v ** 2).mean()
        return dict(skew=float((v ** 3).mean() / m2 ** 1.5), kurt=float((v ** 4).mean() / m2 ** 2 - 3),
                    gt1645=float((v > 1.645).mean()), gt2=float((v > 2).mean()), lt_2=float((v < -2).mean()),
                    abs2=float((np.abs(v) > 2).mean()))
    bridovi = np.arange(-3.5, 3.51, 0.5)
    h, _ = np.histogram(z, bins=bridovi)
    hr_, _ = np.histogram(zr, bins=bridovi)
    return dict(n=int(len(z)), artikala=int(ok.sum()), stat=momenti(z), ref=momenti(zr),
                bridovi=[float(b) for b in bridovi], gust=(h / (len(z) * 0.5)).tolist(), gust_ref=(hr_ / (len(zr) * 0.5)).tolist(),
                nula=float((X == 0).mean()))


def presuda(sk, udio_glatkih):
    st, rf = sk["stat"], sk["ref"]
    r2 = st["gt2"] / rf["gt2"] if rf["gt2"] > 0 else float("nan")
    tekst = (f"Skupno gledano, {hr(st['gt2'] * 100)} % svih mjesečnih vrijednosti prelazi prosjek za više od dvije standardne devijacije, "
             f"a kod prave normalne razdiobe s 12 točaka očekivalo bi se {hr(rf['gt2'] * 100)} %. Asimetrija je {hr(st['skew'], 2)}, "
             f"a udio mjeseci bez potražnje {hr(sk['nula'] * 100, 0)} %.")
    if r2 < 1.25 and abs(st["skew"]) < 0.35 and udio_glatkih >= 0.7:
        zakljucak = "Potražnja se ponaša približno normalno, pa je normalna formula za sigurnosnu zalihu općenito opravdana."
        razred = "ok"
    elif r2 < 1.7 and abs(st["skew"]) < 0.8:
        zakljucak = ("Potražnja je donekle asimetrična s debljim desnim repom. Normalna formula je prihvatljiva za glatke artikle, "
                     "ali za ostale podcjenjuje rizik velikih potražnji.")
        razred = "pazi"
    else:
        zakljucak = ("Potražnja nije normalna: ima mnogo nula i veliki desni rep. Formula z × σ za veliki dio artikala daje pogrešnu "
                     "sigurnosnu zalihu i ne postiže ciljanu razinu usluge.")
        razred = "ne"
    return dict(tekst=tekst, zakljucak=zakljucak, razred=razred, omjer_repa=float(r2))


def sazmi(R, razina):
    n = len(R["vrsta"])
    ukupna = R["vrijednost"].sum() or 1.0
    redovi = []
    for v in VRSTE:
        m = np.array([x == v for x in R["vrsta"]])
        if not m.any():
            redovi.append(dict(vrsta=v, opis=OPIS_VRSTE[v], artikala=0, udio=0.0, udio_vrijednosti=0.0, probija=None, omjer=None,
                               preporuka=PREPORUKA[v]))
            continue
        sn = R["ss_norm"][m]
        ok = sn > 0
        omjer = float(np.median(R["ss_emp"][m][ok] / sn[ok])) if ok.any() else None
        redovi.append(dict(vrsta=v, opis=OPIS_VRSTE[v], artikala=int(m.sum()), udio=float(m.mean()),
                           udio_vrijednosti=float(R["vrijednost"][m].sum() / ukupna),
                           probija=float(R["probija"][m].mean()) if v in ("Glatka", "Nepravilna", "Isprekidana", "Grudasta") else None,
                           omjer=omjer, preporuka=PREPORUKA[v]))
    return redovi


def napravi_podatke(pod, R, razina, xyz_x=XYZ_X, xyz_y=XYZ_Y):
    n = len(pod)
    indeks = np.argsort(-R["vrijednost"])
    artikli = []
    for i in indeks:
        artikli.append(dict(
            sifra=str(pod["sifra"].iloc[i]), naziv=str(pod["naziv"].iloc[i]), m=[float(x) for x in R["M"][i]],
            mean=float(R["mean"][i]), sd=float(R["sd"][i]), cv=None if np.isnan(R["cv"][i]) else float(R["cv"][i]),
            xyz=str(R["xyz"][i]), nz=int(R["nz"][i]), adi=None if np.isnan(R["adi"][i]) else float(R["adi"][i]),
            cv2=float(R["cv2"][i]), vrsta=R["vrsta"][i], skew=float(R["skew"][i]), ssn=float(R["ss_norm"][i]),
            sse=float(R["ss_emp"][i]), vr=float(R["vrijednost"][i])))
    cv_ok = R["cv"][~np.isnan(R["cv"])]
    bridovi = np.arange(0, 2.51, 0.1)
    cnt, _ = np.histogram(np.minimum(cv_ok, 2.49999), bins=bridovi)
    sk = skupna_normalnost(R["M"], R["sd"])
    udio_glatkih = float(np.mean([v == "Glatka" for v in R["vrsta"]]))
    return dict(
        razina=razina, zr=float(R["zr"]), n=n, ima_cijene=R["ima_cijene"],
        artikli=artikli, cv_hist=dict(bridovi=[round(float(b), 2) for b in bridovi], broj=cnt.tolist(), preko=int((cv_ok >= 2.5).sum()),
                                      bez_potraznje=int((R["mean"] <= 0).sum())),
        xyz={k: int((R["xyz"] == k).sum()) for k in "XYZ"},
        normalnost=sk, presuda=presuda(sk, udio_glatkih), sazetak=sazmi(R, razina), vrste=VRSTE, boje=BOJE,
        pragovi=dict(adi=ADI_PRAG, cv2=CV2_PRAG, x=xyz_x, y=xyz_y))


def izvezi_excel(podaci, putanja):  # putanja može biti i BytesIO
    ar = pd.DataFrame(podaci["artikli"])
    t = pd.DataFrame({
        "Šifra": ar["sifra"], "Naziv": ar["naziv"], "Prosjek (mj.)": ar["mean"].round(2), "σ (mj.)": ar["sd"].round(2),
        "CV": ar["cv"].round(3), "XYZ": ar["xyz"], "Mjeseci s potražnjom": ar["nz"], "ADI": ar["adi"].round(2),
        "CV² veličina": ar["cv2"].round(3), "Vrsta potražnje": ar["vrsta"], "Asimetrija": ar["skew"].round(2),
        f"Sig. zaliha normalna ({podaci['razina']:g} %, 1 mj.)": ar["ssn"].round(1),
        f"Sig. zaliha empirijska ({podaci['razina']:g} %, 1 mj.)": ar["sse"].round(1),
        "Preporuka": ar["vrsta"].map(PREPORUKA)})
    sz = pd.DataFrame(podaci["sazetak"]).rename(columns={
        "vrsta": "Vrsta", "opis": "Obilježje", "artikala": "Artikala", "udio": "Udio artikala", "udio_vrijednosti": "Udio vrijednosti",
        "probija": "Mjeseci koji probijaju normalnu sig. zalihu", "omjer": "Medijan omjera empirijska/normalna", "preporuka": "Preporuka"})
    st, rf = podaci["normalnost"]["stat"], podaci["normalnost"]["ref"]
    nor = pd.DataFrame([
        ["Broj standardiziranih mjesečnih vrijednosti", podaci["normalnost"]["n"], None],
        ["Asimetrija", round(st["skew"], 3), round(rf["skew"], 3)],
        ["Višak spljoštenosti (kurtosis)", round(st["kurt"], 3), round(rf["kurt"], 3)],
        ["Udio vrijednosti iznad +2σ", round(st["gt2"], 4), round(rf["gt2"], 4)],
        ["Udio vrijednosti ispod −2σ", round(st["lt_2"], 4), round(rf["lt_2"], 4)],
        ["Udio vrijednosti iznad +1,645σ", round(st["gt1645"], 4), round(rf["gt1645"], 4)],
    ], columns=["Pokazatelj", "Vaši podaci", "Prava normalna razdioba (12 točaka)"])
    with pd.ExcelWriter(putanja, engine="openpyxl") as w:
        t.to_excel(w, sheet_name="Artikli", index=False)
        sz.to_excel(w, sheet_name="Sažetak po vrsti", index=False)
        nor.to_excel(w, sheet_name="Test normalnosti", index=False)
        for ws in w.book.worksheets:
            ws.freeze_panes = "A2"
            for col in ws.columns:
                ws.column_dimensions[col[0].column_letter].width = min(60, max(10, max(len(str(c.value or "")) for c in col[:80]) + 2))


def analiziraj(pod: pd.DataFrame, razina: float = 95.0, xyz_x: float = XYZ_X, xyz_y: float = XYZ_Y) -> dict:
    """Glavni ulaz: pripremljeni podaci (engine.priprema) -> rječnik spreman za JSON."""
    if not 50 <= razina < 100:
        raise ValueError("Razina usluge mora biti između 50 i 99,9 %.")
    return napravi_podatke(pod, izracunaj(pod, razina, xyz_x, xyz_y), razina, xyz_x, xyz_y)
