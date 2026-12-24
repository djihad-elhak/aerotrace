"""AeroTrace: verifiable RAG and change-impact analysis for airworthiness requirements."""

__version__ = "0.1.0"

import os

# The search library can store and send usage data (seen in onnxruntime 1.29). Not here
os.environ["ORT_DISABLE_TELEMETRY"] = "1"
