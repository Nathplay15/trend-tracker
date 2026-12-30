"""Tests run on a throwaway database: python -m unittest discover -t . tests"""
import os
import tempfile

os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="trend-tracker-tests-")
os.environ["ADMIN_PASSWORD"] = "admin-test-password"
os.environ.pop("DATABASE_URL", None)
