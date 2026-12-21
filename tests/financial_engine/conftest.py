def pytest_addoption(parser):
    parser.addoption(
        "--portable-xirr",
        action="store_true",
        help="Apply the approved binary64 portability check only to archived XIRR cases.",
    )
