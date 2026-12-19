import csv
import io

from apogee.cli import example_path, main


def run(*argv):
    out = io.StringIO()
    code = main(list(argv), out=out)
    return code, out.getvalue()


def test_motors_lists_the_catalogue():
    code, text = run("motors")
    assert code == 0
    assert "Cesaroni" in text and "L2200G" in text
    assert "16 of 16 motors" in text


def test_motors_filters_and_fit():
    code, text = run("motors", "--class", "L")
    assert code == 0 and "2 of 16" in text
    code, text = run("motors", "--fits", str(example_path("rocket.yaml")))
    assert "that fit Kestrel" in text and "adapter" in text and "M2245" not in text
    code, text = run("motors", "--diameter", "98mm")
    assert "M1520" in text and "K360" not in text
    code, text = run("motors", "no-such-motor")
    assert code == 1 and "No motors match" in text


def test_motors_csv():
    code, text = run("motors", "--maker", "AeroTech", "--csv")
    rows = list(csv.DictReader(io.StringIO(text)))
    assert code == 0 and len(rows) == 6
    assert {r["maker"] for r in rows} == {"AeroTech"}


def test_motor_by_catalogue_name(capsys):
    code, text = run("motor", "L2200G")
    assert code == 0 and "5,104" in text
    assert run("motor", "Q1")[0] == 2
    assert "no motor called" in capsys.readouterr().err


def test_pick_prints_a_ranked_table_and_csv(tmp_path):
    path = tmp_path / "picks.csv"
    code, text = run(
        "pick",
        "--maker",
        "AeroTech",
        "--target",
        "3000",
        "--dt",
        "0.05",
        "--workers",
        "1",
        "--csv",
        str(path),
    )
    assert code == 0
    assert "vs target" in text and "→" in text
    assert "M1939W: M1939W is 98 mm across" in text  # listed as not flown
    rows = list(csv.DictReader(path.open()))
    assert [r["rank"] for r in rows] == [str(i) for i in range(1, len(rows) + 1)]
    assert {"apogee_m", "min_margin_cal", "status"} <= set(rows[0])


def test_pick_with_no_matching_motor(capsys):
    assert run("pick", "--class", "A")[0] == 2
    assert "no catalogue motors match" in capsys.readouterr().err


def test_stability_report_and_csv(tmp_path):
    path = tmp_path / "s.csv"
    code, text = run("stability", "--dt", "0.02", "--wind", "8", "--csv", str(path))
    assert code == 0
    for label in ("Rail exit", "Max dynamic pressure", "Burnout", "Margin trace", "Verdict"):
        assert label in text
    assert "angle of attack" in text
    rows = list(csv.DictReader(path.open()))
    assert float(rows[0]["time_s"]) == 0.0
    assert any(float(r["aoa_deg"]) > 5 for r in rows)


def test_stability_with_another_motor():
    code, text = run("stability", "--motor", "K1000T", "--dt", "0.02")
    assert code == 0 and "K1000T" in text


def test_simulate_summary_mentions_stability():
    code, text = run("simulate", "--dt", "0.05", "-o", "none")
    assert code == 0 and "Stability" in text and "cal off the rail" in text
