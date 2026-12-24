"""Retour client #16 : humidité d'un fichier d'enceinte reconnue même quand l'unité est un simple « % »."""
import pytest

from analyser_data.channels import HUMIDITY, OTHER, TEMPERATURE, make_channel
from analyser_data.loader import load_measurement


@pytest.mark.parametrize("raw, unit, alias", [
    ("Channel 3", "%", "M403-H110"),  # repère de sonde nanodac : H = hygrométrie
    ("Channel 3", "%", "Humidité enceinte"),
    ("Channel 3", "", "Hygro chambre"),
    ("Channel 5", "%", "HR"),
    ("Hygrométrie (%)", None, ""),
    ("Moisture (%)", None, ""),
])
def test_humidity_recognized(raw, unit, alias):
    ch = make_channel(raw, unit, alias)
    assert ch.unit == "%HR" and ch.quantity == HUMIDITY


@pytest.mark.parametrize("raw, unit, alias", [
    ("Channel 1", "%", "Sortie régulation"),  # sortie de régulation en % : pas une humidité
    ("Channel 5", "%", "CH110"),
    ("Ouverture vanne (%)", None, ""),
])
def test_plain_percent_stays_percent(raw, unit, alias):
    ch = make_channel(raw, unit, alias)
    assert ch.unit == "%" and ch.quantity == OTHER


def test_nanodac_file_with_percent_unit(tmp_path):
    path = tmp_path / "clim.txt"
    rows = ["02/11/26 08:{:02d}:00\t25,{:02d}\t94,{:02d}".format(i, i, i) for i in range(30)]
    path.write_bytes(("Date/Heure\tChannel 1       (ENAN1);Group 1;M401-T120;\xb0C\t"
                      "Channel 3       (ENAN3);Group 1;M403-H110;%\n" + "\n".join(rows) + "\n").encode("cp1252"))
    m = load_measurement(path)
    quantities = sorted(ch.quantity for ch in m.channels)
    assert quantities == sorted([TEMPERATURE, HUMIDITY]), [(c.label, c.unit) for c in m.channels]
