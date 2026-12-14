import ttc


def test_version_is_exposed() -> None:
    assert isinstance(ttc.__version__, str)
    assert ttc.__version__
