"""Unit tests for the complete project report builder (final workflow step).

Everything runs on synthetic case trees in tmp dirs — no OpenFOAM, no Qt,
no network. Screenshots are passed as raw PNG bytes by the tests, mirroring
what the UI captures with ``QWidget.grab()``.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from openfoam_gui.core import project_report

PNG_1PX = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000d49444154789c626000010000050001a5f645400000"
    "000049454e44ae426082"
)


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _make_case(tmp_path: Path, name: str = "demoCase") -> Path:
    case = tmp_path / name
    _write(case / "system" / "controlDict", """FoamFile
{
    format      ascii;
    class       dictionary;
    object      controlDict;
}
solver          incompressibleFluid;
startTime       0;
stopAt          endTime;
endTime         500;
deltaT          1;
writeInterval   100;
runTimeModifiable true;
""")
    _write(case / "system" / "fvSchemes", """FoamFile
{
    format      ascii;
    class       dictionary;
    object      fvSchemes;
}
ddtSchemes
{
    default         steadyState;
}
divSchemes
{
    default         none;
    div(phi,U)      bounded Gauss linearUpwind grad(U);
}
""")
    _write(case / "system" / "fvSolution", """FoamFile
{
    format      ascii;
    class       dictionary;
    object      fvSolution;
}
solvers
{
    p
    {
        solver          GAMG;
        tolerance       1e-7;
    }
}
SIMPLE
{
    nNonOrthogonalCorrectors 0;
}
""")
    _write(case / "system" / "functions", """FoamFile
{
    format      ascii;
    class       dictionary;
    object      functions;
}
// no function objects configured
""")
    _write(case / "constant" / "momentumTransport", """FoamFile
{
    format      ascii;
    class       dictionary;
    object      momentumTransport;
}
simulationType  RAS;
RAS
{
    model           kOmegaSST;
    turbulence      on;
}
""")
    _write(case / "constant" / "physicalProperties", """FoamFile
{
    format      ascii;
    class       dictionary;
    object      physicalProperties;
}
viscosityModel  constant;
nu              1.5e-05 [m^2/s];
""")
    _write(case / "constant" / "polyMesh" / "boundary", """FoamFile
{
    format      ascii;
    class       polyBoundaryMesh;
    object      boundary;
}
2
(
    inlet
    {
        type            patch;
        nFaces          40;
        startFace       960;
    }
    walls
    {
        type            wall;
        nFaces          400;
        startFace       1000;
    }
)
""")
    _write(case / "constant" / "polyMesh" / "points",
           "3\n(\n(0 0 0)\n(1 0 0)\n(0 1 0)\n)\n")
    _write(case / "constant" / "polyMesh" / "faces",
           "2\n(\n3(0 1 2)\n3(0 2 1)\n)\n")
    _write(case / "constant" / "polyMesh" / "cells", "1\n(\n4(0 1 2 3)\n)\n")
    _write(case / "0" / "U", """FoamFile
{
    format      ascii;
    class       volVectorField;
    object      U;
}
dimensions [velocity];
internalField uniform (10 0 0);
boundaryField
{
    inlet
    {
        type            fixedValue;
        value           uniform (10 0 0);
    }
    walls
    {
        type            noSlip;
    }
}
""")
    _write(case / "0" / "p", """FoamFile
{
    format      ascii;
    class       volScalarField;
    object      p;
}
dimensions [kinematicPressure];
internalField uniform 0;
boundaryField
{
    inlet
    {
        type            zeroGradient;
    }
    walls
    {
        type            fixedValue;
        value           uniform 0;
    }
}
""")
    _write(case / "logs" / "openfoam-gui-2026-11-29.log", """OpenFOAM 14 (Build: unknown)
executing foamRun
cells 23450
Time = 1
smoothSolver:  Solving for Ux, Initial residual = 0.25, Final residual = 1e-06, No Iterations 4
smoothSolver:  Solving for p, Initial residual = 0.18, Final residual = 1e-07, No Iterations 6
Courant Number mean: 0.05 max: 0.42
ExecutionTime = 12.5 s
ClockTime = 13 s
End
""")
    return case


SECTION_IDS = ["inputs", "parameters", "structure", "property-files", "boundaries",
               "mesh", "results", "inventory", "screenshots", "appendix"]


class TestParsers:
    def test_foam_dict_flat_and_nested(self):
        pairs = project_report.parse_foam_dict(
            "solver incompressibleFluid;\nendTime 500;\n"
            "divSchemes\n{\n    default none;\n    div(phi,U) bounded Gauss linearUpwind grad(U);\n}\n"
        )
        assert ("solver", "incompressibleFluid") in pairs
        assert ("endTime", "500") in pairs
        assert ("divSchemes.default", "none") in pairs
        assert ("divSchemes.div(phi,U)", "bounded Gauss linearUpwind grad(U)") in pairs

    def test_foam_dict_foamfile_header_excluded(self):
        pairs = project_report.parse_foam_dict(
            "FoamFile { class dictionary; object controlDict; }\nendTime 1;\n"
        )
        assert pairs == [("endTime", "1")]

    def test_boundary_field_parses_patches(self):
        text = ("boundaryField\n{\n"
                "    inlet\n    {\n        type fixedValue;\n        value uniform (1 0 0);\n    }\n"
                "    walls\n    {\n        type noSlip;\n    }\n}\n")
        rows = project_report.parse_boundary_field(text)
        assert (rows[0][0], rows[0][1]) == ("inlet", "fixedValue")
        assert (rows[1][0], rows[1][1]) == ("walls", "noSlip")

    def test_polymesh_boundary_ignores_foamfile(self):
        rows = project_report.parse_polymesh_boundary(
            "FoamFile { class polyBoundaryMesh; object boundary; }\n"
            "2\n(\ninlet { type patch; nFaces 40; startFace 960; }\n)\n"
        )
        assert rows == [("inlet", "patch", 40, 960)]

    def test_ascii_count_rejects_binary(self, tmp_path):
        target = tmp_path / "cells"
        target.write_bytes(b"BINARY\x00\x01\x02")
        assert project_report.polymesh_ascii_count(target) is None
        target.write_text("12345\n(\n)\n", encoding="utf-8")
        assert project_report.polymesh_ascii_count(target) == 12345


class TestReport:
    def test_all_sections_present(self, tmp_path):
        case = _make_case(tmp_path)
        doc = project_report.build_project_report_html(case)
        for anchor in SECTION_IDS:
            assert f'id="{anchor}"' in doc, anchor

    def test_parameters_and_banner(self, tmp_path):
        case = _make_case(tmp_path)
        doc = project_report.build_project_report_html(case)
        assert "incompressibleFluid" in doc
        assert "endTime" in doc and "500" in doc
        assert "divSchemes.div(phi,U)" in doc
        assert "kOmegaSST" in doc
        assert "OpenFOAM 14 (Build: unknown)" in doc

    def test_boundary_conditions_listed(self, tmp_path):
        case = _make_case(tmp_path)
        doc = project_report.build_project_report_html(case)
        assert "noSlip" in doc and "fixedValue" in doc
        assert "boundaryField" in doc

    def test_mesh_counts_and_patches(self, tmp_path):
        case = _make_case(tmp_path)
        doc = project_report.build_project_report_html(case)
        assert "<td>3</td>" in doc  # points
        assert "<td>1</td>" in doc  # cells
        assert "<td>walls</td>" in doc
        assert "<td>wall</td>" in doc

    def test_screenshots_embedded(self, tmp_path):
        case = _make_case(tmp_path)
        shots = [("Step 1 — Environment & Runtime", PNG_1PX),
                 ("Step 2 — Case Setup", PNG_1PX)]
        doc = project_report.build_project_report_html(case, screenshots=shots)
        assert doc.count("data:image/png;base64,") >= 2
        assert "Step 1 — Environment &amp; Runtime" in doc
        assert "Step 2 — Case Setup" in doc

    def test_screenshots_missing_is_an_honest_note(self, tmp_path):
        case = _make_case(tmp_path)
        doc = project_report.build_project_report_html(case)
        assert "not captured" in doc

    def test_charts_and_residuals_when_log_present(self, tmp_path):
        pytest.importorskip("matplotlib")
        case = _make_case(tmp_path)
        doc = project_report.build_project_report_html(case)
        assert "<figcaption>Residuals</figcaption>" in doc
        assert "Final residual" in doc

    def test_missing_case_content_is_graceful(self, tmp_path):
        empty = tmp_path / "emptyCase"
        empty.mkdir()
        doc = project_report.build_project_report_html(empty)
        for anchor in SECTION_IDS:
            assert f'id="{anchor}"' in doc
        assert "No parsable solver log" in doc

    def test_html_is_escaped(self, tmp_path):
        # hostile text must not leak raw into the document; exercise both the
        # extras path and the case-name path (case name may not contain the
        # characters Windows forbids, so use "&" there)
        case = _make_case(tmp_path, name="A & B")
        extras = {"OpenFOAM GUI session": [("<b>bold</b>", "1 < 2 & 3 > 2")]}
        doc = project_report.build_project_report_html(case, extras=extras)
        assert "A &amp; B" in doc
        assert "<b>bold</b>" not in doc
        assert "&lt;b&gt;bold&lt;/b&gt;" in doc
        assert "1 &lt; 2 &amp; 3 &gt; 2" in doc

    def test_inventory_lists_files(self, tmp_path):
        case = _make_case(tmp_path)
        doc = project_report.build_project_report_html(case)
        assert "system/controlDict" in doc
        assert "constant/momentumTransport" in doc

    def test_raw_appendix_present(self, tmp_path):
        case = _make_case(tmp_path)
        doc = project_report.build_project_report_html(case)
        assert "runTimeModifiable" in doc
        assert "<details>" in doc  # collapsible appendix blocks

    def test_extras_section_rendered(self, tmp_path):
        case = _make_case(tmp_path)
        extras = {"OpenFOAM GUI session": [("Environment", "ready")]}
        doc = project_report.build_project_report_html(case, extras=extras)
        assert "OpenFOAM GUI session" in doc
        assert "ready" in doc

    def test_write_default_path(self, tmp_path):
        case = _make_case(tmp_path)
        out = project_report.write_project_report(case)
        assert out == case / "reports" / "demoCase-complete-report.html"
        assert out.exists()
        assert "Complete project report" in out.read_text(encoding="utf-8")
