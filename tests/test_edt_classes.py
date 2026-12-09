"""Emploi du temps filtré par classe : un TP voit les cours de son TD, un TD voit ses TP."""
from types import SimpleNamespace

from routers.edt import groupes_lies

NOMS = ["BUT2", "BUT2-TD1", "BUT2-TD2", "BUT2-TD3", "BUT2-TD3-APP", "BUT2-TPA", "BUT2-TPA-PA", "BUT2-TPB",
        "BUT2-TPC", "BUT2-TPC-PB", "BUT3", "BUT3-TD1", "BUT3-TD3", "BUT3-TD3-APP", "BUT3-TD3-PB", "BUT3-TPA",
        "BUT3-TPB"]
GROUPES = [SimpleNamespace(id=i, nom_groupe=n) for i, n in enumerate(NOMS)]


def lies(nom):
    g = next(x for x in GROUPES if x.nom_groupe == nom)
    return sorted(NOMS[i] for i in groupes_lies(g, GROUPES))


def test_tp_voit_les_cours_de_son_td():
    assert lies("BUT3-TPA") == ["BUT3", "BUT3-TD1", "BUT3-TPA"]
    assert lies("BUT2-TPA") == ["BUT2", "BUT2-TD1", "BUT2-TPA", "BUT2-TPA-PA"]
    assert lies("BUT2-TPC-PB") == ["BUT2", "BUT2-TD2", "BUT2-TPC", "BUT2-TPC-PB"]


def test_td_voit_ses_tp_mais_pas_ceux_des_autres_td():
    assert lies("BUT2-TD1") == ["BUT2", "BUT2-TD1", "BUT2-TPA", "BUT2-TPA-PA", "BUT2-TPB"]
    assert lies("BUT3-TD1") == ["BUT3", "BUT3-TD1", "BUT3-TPA", "BUT3-TPB"]


def test_apprentis_inchanges():
    assert lies("BUT3-TD3") == ["BUT3", "BUT3-TD3", "BUT3-TD3-APP", "BUT3-TD3-PB"]
    assert lies("BUT2-TD3") == ["BUT2", "BUT2-TD3", "BUT2-TD3-APP"]
