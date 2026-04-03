from homeauto import core


def test_core_main_reexports_cli_main():
    """Ensure the package exposes the CLI entrypoint directly."""

    assert core.main is core.cli.main
