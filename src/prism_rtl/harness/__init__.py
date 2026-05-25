from prism_rtl.harness.task_loader import load_task

__all__ = ["TeamLeader", "load_task"]


def __getattr__(name: str) -> object:
    if name == "TeamLeader":
        from prism_rtl.harness.team_leader import TeamLeader

        return TeamLeader
    raise AttributeError(f"module 'prism_rtl.harness' has no attribute {name!r}")
