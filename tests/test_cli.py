def test_help_runs_and_names_the_program(cli):
    result = cli("--help")

    assert result.exit_code == 0, result.output
    assert "Usage: ea" in result.output
