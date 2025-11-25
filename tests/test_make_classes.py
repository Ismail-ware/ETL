from src.libs.utils.make_classes import make_classes


def test_make_classes_behavior():
    # The make_classes function performs internal assertions; calling it
    # should not raise and will validate the behavior per spec.
    make_classes()
