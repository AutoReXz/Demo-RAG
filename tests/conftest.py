import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.assistant import Assistant  # noqa: E402
from core.audit import AuditLogger, TicketStore  # noqa: E402
from core.config import load_settings  # noqa: E402
from core.data_store import load_catalog  # noqa: E402


@pytest.fixture(scope="session")
def catalog():
    return load_catalog(load_settings().data_file)


@pytest.fixture()
def assistant(catalog):
    s = load_settings()
    tmp = Path(tempfile.mkdtemp())
    return Assistant(s, catalog, AuditLogger(tmp, "uji"), TicketStore(tmp), use_llm=False)
