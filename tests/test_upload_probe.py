from upload_probe import describe


def test_describe() -> None:
    assert describe(-1) == "negative"
    assert describe(1) == "positive or zero"
