"""Frecvența rețelei (intrarea AC), citită din invertor."""
from amper.drivers import growatt_spf, voltronic
from amper.models import InverterReading


def test_growatt_input_21_is_grid_frequency():
    r = InverterReading(device_id="inv", ts=0)
    growatt_spf.decode({20: 2312, 21: 5003, 22: 2300, 23: 5000}, r)
    assert r.ac_in_voltage == 231.2 and r.ac_in_freq == 50.03 and r.output_freq == 50.0


def test_voltronic_qpigs_field_1_is_grid_frequency():
    r = InverterReading(device_id="inv", ts=0)
    voltronic.decode_qpigs("230.0 49.9 230.0 50.0 0161 0119 003 460 57.50 012 100 0069 0014 103.8 57.45 00000 "
                           "00110110 00 00 00856 010", r)
    assert r.ac_in_voltage == 230.0 and r.ac_in_freq == 49.9
