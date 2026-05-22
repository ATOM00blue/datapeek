"""datapeek — fast, lean data profiling for CSV, Parquet, and JSON.

Profile any dataset in one command: types, nulls, distributions, outliers,
data-quality alerts, plus a self-contained HTML report.
"""

__version__ = "0.1.0"

from datapeek.profiler import ColumnProfile, DatasetProfile, profile_dataframe

__all__ = ["__version__", "ColumnProfile", "DatasetProfile", "profile_dataframe"]
