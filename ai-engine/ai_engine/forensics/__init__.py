"""Advisory video authenticity & forensic analysis modules.

Every module inspects an immutable copy without altering the original file.
Results are advisory candidate indicators designed for human reviewers and
never represent conclusive proof of authenticity, origin, or manipulation.
"""

from ai_engine.forensics.pipeline import (
    ForensicCheckOutput,
    ForensicFrameArtifact,
    VideoForensicsPipelineOutput,
    run_forensic_pipeline,
)

__all__ = [
    "ForensicCheckOutput",
    "ForensicFrameArtifact",
    "VideoForensicsPipelineOutput",
    "run_forensic_pipeline",
]
