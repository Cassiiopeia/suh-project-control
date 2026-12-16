"""
릴리스 워크플로 트리거 규칙: public repo 에서 차단되는 pull_request_target 금지 (#265)
"""
from pathlib import Path

WORKFLOW_DIRECTORY = Path(__file__).resolve().parents[3] / ".github" / "workflows"


def test_workflows_do_not_use_pull_request_target():
    workflow_files = list(WORKFLOW_DIRECTORY.glob("*.y*ml"))
    offending_files = [
        workflow_file.name
        for workflow_file in workflow_files
        if any(line.strip().startswith("pull_request_target:")
               for line in workflow_file.read_text(encoding="utf-8").splitlines())
    ]
    assert workflow_files
    assert offending_files == []
