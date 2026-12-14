import the_turkish_commons


def test_version_is_exposed() -> None:
    assert isinstance(the_turkish_commons.__version__, str)
    assert the_turkish_commons.__version__
