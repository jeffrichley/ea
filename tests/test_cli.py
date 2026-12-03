from ea.home import EaHome


def test_help_runs_and_names_the_program(cli):
    result = cli("--help")

    assert result.exit_code == 0, result.output
    assert "Usage: ea" in result.output


def test_session_settings_default_to_no_caps_and_fifteen_idle_minutes(ea_home):
    settings = EaHome(ea_home).session_settings()
    assert settings.idle_seconds == 15 * 60
    assert settings.compact_tokens == 150_000
    assert settings.max_sessions is None
    assert not settings.max_sessions_per_agent


def test_session_settings_are_read_from_the_settings_file(ea_home):
    ea_home.mkdir()
    (ea_home / "settings.json").write_text(
        '{"sessions": {"idle_minutes": 5, "compact_tokens": 1000, "max_sessions": 3,'
        ' "max_sessions_per_agent": {"assistant": 2}}}'
    )
    settings = EaHome(ea_home).session_settings()
    assert (settings.idle_seconds, settings.compact_tokens) == (300, 1000)
    assert settings.max_sessions == 3
    assert settings.max_sessions_per_agent == {"assistant": 2}
