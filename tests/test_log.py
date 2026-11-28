import json

from funnel_etl.log import configure_logging, log_step, set_run_id


def test_log_lines_are_json_with_run_id_and_counts(capsys):
    configure_logging("INFO")
    set_run_id("run-123")

    log_step("transform", "leads", rows_in=100, rows_out=95, rows_rejected=5)

    line = json.loads(capsys.readouterr().out.strip())
    assert line["run_id"] == "run-123"
    assert line["step"] == "transform"
    assert line["source"] == "leads"
    assert (line["rows_in"], line["rows_out"], line["rows_rejected"]) == (100, 95, 5)
    assert line["level"] == "INFO"


def test_run_id_is_null_outside_a_run(capsys):
    configure_logging("INFO")
    set_run_id(None)

    log_step("extract", "payments", rows_in=1, rows_out=1)

    assert json.loads(capsys.readouterr().out)["run_id"] is None
