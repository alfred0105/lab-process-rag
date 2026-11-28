import plistlib
from pathlib import Path

from app.api import analysis_routes


def test_analysis_tool_catalog_reports_only_versions_read_from_installed_tools(tmp_path, monkeypatch):
    # 독립된 임시 앱 경로를 사용해 개발 머신에 설치된 패키지에 테스트가 흔들리지 않게 한다.
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("LAB_PROCESS_RAG_SPECIALIST_PYTHON", str(tmp_path / "missing-python"))

    gsas_app = tmp_path / "g2main_700" / "GSAS-II" / "GSAS-II.app"
    gsas_manifest = gsas_app / "Contents" / "Info.plist"
    gsas_manifest.parent.mkdir(parents=True)
    gsas_manifest.write_bytes(plistlib.dumps({"CFBundleShortVersionString": "2.4.1"}))

    ilastik_app = tmp_path / "Applications" / "ilastik-unknown-version.app"
    (ilastik_app / "Contents").mkdir(parents=True)
    (ilastik_app / "Contents" / "Info.plist").write_bytes(plistlib.dumps({"CFBundleName": "ilastik"}))

    monkeypatch.setattr(analysis_routes.shutil, "which", lambda name: "/opt/bin/gwyddion" if name == "gwyddion" else None)

    def installed_gwyddion_version(command, **_kwargs):
        assert command == ["/opt/bin/gwyddion", "--version"]
        return "Gwyddion 2.72\n"

    monkeypatch.setattr(analysis_routes.subprocess, "check_output", installed_gwyddion_version)

    result = analysis_routes.analysis_tools()
    installed = {item["tool_id"]: item for item in result["specialist_adapters"]}

    assert installed["gsas_ii"]["installed"] is True
    assert installed["gsas_ii"]["version"] == "2.4.1"
    assert installed["gwyddion"]["installed"] is True
    assert installed["gwyddion"]["version"] == "Gwyddion 2.72"
    assert installed["ilastik"]["installed"] is True
    assert installed["ilastik"]["version"] is None
