import sys

import pytest

from ocdskit.__main__ import main


@pytest.mark.parametrize(
    "args",
    [
        ["split-record-packages"],
        ["split-release-packages"],
        ["package-records", "--size"],
        ["package-releases", "--size"],
    ],
)
@pytest.mark.parametrize("size", ["0", "-1"])
def test_invalid_package_size(args, size, capsys, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["ocdskit", *args, size])

    with pytest.raises(SystemExit) as exc:
        main()

    assert exc.value.code == 2
    assert "must be a positive integer" in capsys.readouterr().err
