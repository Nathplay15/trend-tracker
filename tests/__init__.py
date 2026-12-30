"""Tests run on a throwaway database: python -m unittest discover -t . tests"""
import os
import tempfile

os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="trend-tracker-tests-")
os.environ["ADMIN_PASSWORD"] = "admin-test-password"
os.environ.pop("DATABASE_URL", None)

from app import charts  # noqa: E402  (needs the settings above)

charts.CHARTS.clear()  # the tests never depend on an outside website
