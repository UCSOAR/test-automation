"""The only test function: pytest parametrizes it with every discovered board test."""


def test_board(case, soar, record_property):
    soar.execute(case, record_property)
