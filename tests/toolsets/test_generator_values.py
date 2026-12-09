"""Generator: values that do not conform to the model are tagged with an
ExceptionalValue, checked offline against the cached XSD."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest
from sdcvalidator import SDC4Validator
from xmlschema import XMLResource

from sdc_agents.common.cache import CacheManager
from sdc_agents.common.config import SDCAgentsConfig
from sdc_agents.toolsets.generator import GeneratorToolset
from tests.conftest import read_audit_records

SAMPLE = Path(__file__).parent.parent / "fixtures" / "sample_data"
MODEL_CT_ID = "jsi5yxnvzsmsisgn2bvelkni"
MODEL_XSD = SAMPLE / f"dm-{MODEL_CT_ID}.xsd"
SDC4 = "https://semanticdatacharter.com/ns/sdc4/"

SIMPLE_SKELETON = (
    "<order>\n<item>__P_item__</item>\n"
    "<note kind='__P_note__'>__P_note__</note>\n<gift>__P_gift__</gift>\n</order>"
)

MODEL_SKELETON = f"""<?xml version="1.0" encoding="UTF-8"?>
<sdc4:dm-{MODEL_CT_ID} xmlns:sdc4="{SDC4}">
    <dm-label>StatePopulation</dm-label>
    <dm-language>en-US</dm-language>
    <dm-encoding>utf-8</dm-encoding>
    <instance_id>__P_id__</instance_id>
    <sdc4:ms-wnpz4qyrk369gnsivfsmysdf>
        <label>StatePopulation Data Cluster</label>
        <sdc4:ms-ahfdavxt7dpx960rqi1qtb0l>
            <sdc4:ms-q1ey1sf5otsa97e76kb06hco>
                <label>Adult Population</label>
                <xdcount-value>__P_count__</xdcount-value>
                <xdcount-units>
                    <label>Adult Population_units</label>
                    <xdstring-value>people</xdstring-value>
                </xdcount-units>
            </sdc4:ms-q1ey1sf5otsa97e76kb06hco>
        </sdc4:ms-ahfdavxt7dpx960rqi1qtb0l>
    </sdc4:ms-wnpz4qyrk369gnsivfsmysdf>
</sdc4:dm-{MODEL_CT_ID}>
"""


def _field(placeholder, ct_id, name, required=True):
    return {
        "placeholder": placeholder,
        "ct_id": ct_id,
        "element_name": name,
        "type": "XdString",
        "required": required,
    }


def _setup(
    tmp_path: Path,
    ct_id: str,
    skeleton: str,
    fields: list,
    columns: dict,
    *,
    xsd: Path | None = None,
    csv_rows: list[dict] | None = None,
    log_level: str = "verbose",
) -> GeneratorToolset:
    datasources = {}
    if csv_rows is not None:
        csv_file = tmp_path / "rows.csv"
        header = list(csv_rows[0])
        lines = [",".join(header)] + [",".join(r[h] for h in header) for r in csv_rows]
        csv_file.write_text("\n".join(lines) + "\n")
        datasources = {"rows": {"type": "csv", "path": str(csv_file)}}
    config = SDCAgentsConfig(
        cache={"root": str(tmp_path / ".sdc-cache")},
        audit={"path": str(tmp_path / "audit.jsonl"), "log_level": log_level},
        output={"directory": str(tmp_path / "output")},
        datasources=datasources,
    )
    cache = CacheManager(config.cache.root)
    cache.ensure_dirs()
    cache.skeleton_path(ct_id).write_text(skeleton)
    cache.field_mapping_path(ct_id).write_text(json.dumps({"ct_id": ct_id, "fields": fields}))
    cache.mapping_path("m").write_text(
        json.dumps(
            {
                "name": "m",
                "schema_ct_id": ct_id,
                "datasource": "rows",
                "mappings": [
                    {"column_name": col, "component_ct_id": comp, "component_type": "XdString"}
                    for col, comp in columns.items()
                ],
            }
        )
    )
    if xsd is not None:
        shutil.copy(xsd, Path(config.cache.root) / "schemas" / f"dm-{ct_id}.xsd")
    return GeneratorToolset(config=config)


@pytest.fixture
def simple(tmp_path):
    return _setup(
        tmp_path,
        "simplemodel",
        SIMPLE_SKELETON,
        [
            _field("__P_item__", "ca", "item"),
            _field("__P_note__", "cb", "note"),
            _field("__P_gift__", "cc", "gift", required=False),
        ],
        {"item": "ca", "note": "cb", "gift": "cc"},
    )


@pytest.fixture
def model(tmp_path):
    return _setup(
        tmp_path,
        MODEL_CT_ID,
        MODEL_SKELETON,
        [
            _field("__P_id__", "cid", "instance_id"),
            _field("__P_count__", "ccount", "xdcount-value"),
        ],
        {"id": "cid", "count": "ccount"},
        xsd=MODEL_XSD,
        csv_rows=[{"id": "row-0", "count": "12"}, {"id": "row-1", "count": "several"}],
        log_level="standard",
    )


# --- conformance and ExceptionalValues ---------------------------------------


async def test_without_a_cached_schema_conformance_is_reported_as_not_checked(simple):
    result = await simple.generate_instance("m", record={"item": "1", "note": "2"})
    assert result["conformance_status"] == "not_checked"
    assert "catalog_download_schema_xsd" in result["conformance"]["reason"]
    assert result["exceptional_values"] == []


async def test_a_conforming_value_is_written_unchanged(model):
    result = await model.generate_instance("m", row_index=0)
    assert result["conformance_status"] == "valid"
    assert result["exceptional_values_count"] == 0
    assert "<sdc4:INV" not in Path(result["xml_path"]).read_text()


async def test_a_nonconforming_value_is_kept_and_tagged(model):
    result = await model.generate_instance("m", row_index=1)
    assert result["conformance_status"] == "tagged"
    (ev,) = result["exceptional_values"]
    assert ev["code"] == "INV" and ev["inserted"] is True
    assert ev["path"].endswith("xdcount-value")

    # The written file, read back on its own: it parses, the value is
    # preserved, exactly one ExceptionalValue sits in the component, and
    # recovery has nothing left to do.
    path = Path(result["xml_path"])
    root = ET.parse(path).getroot()
    comp = next(e for e in root.iter() if e.tag == f"{{{SDC4}}}ms-q1ey1sf5otsa97e76kb06hco")
    assert [c.tag for c in comp if c.tag.startswith(f"{{{SDC4}}}")] == [f"{{{SDC4}}}INV"]
    assert comp.find("xdcount-value").text == "several"
    again = SDC4Validator(MODEL_XSD).recover(XMLResource(str(path)))
    assert again.ok and again.inserted == []
    assert [r.code for r in again.recoveries] == ["INV"]


async def test_tagging_respects_one_exceptional_value_per_component(model):
    first = await model.generate_instance("m", row_index=1)
    text = Path(first["xml_path"]).read_text()
    # Validating the tagged instance again adds nothing.
    tagged, report = model._tag_exceptional_values(MODEL_CT_ID, text)
    assert tagged.count("<sdc4:INV") == 1
    assert [ev["inserted"] for ev in report["exceptional_values"]] == [False]


async def test_tagged_values_are_in_the_audit_log_without_the_value(model):
    await model.generate_instance("m", row_index=1)
    (record,) = read_audit_records(model._audit)
    outputs = record["outputs"]  # standard log level
    assert outputs["conformance_status"] == "tagged"
    assert outputs["exceptional_values_count"] == 1
    (ev,) = outputs["exceptional_values"]
    assert ev["code"] == "INV" and ev["path"].endswith("xdcount-value")
    assert "several" not in json.dumps(record)


async def test_batch_reports_every_tagged_row(model):
    result = await model.generate_batch("m", limit=5)
    assert result["count"] == 2
    assert result["conformance"] == {"valid": 1, "tagged": 1}
    assert [t["row"] for t in result["tagged"]] == [1]
    assert result["exceptional_values_count"] == 1


async def test_a_structural_problem_is_reported_not_hidden(tmp_path):
    skeleton = MODEL_SKELETON.replace(
        "<dm-encoding>utf-8</dm-encoding>", "<dm-encoding>utf-8</dm-encoding><unexpected/>"
    )
    toolset = _setup(
        tmp_path,
        MODEL_CT_ID,
        skeleton,
        [
            _field("__P_id__", "cid", "instance_id"),
            _field("__P_count__", "ccount", "xdcount-value"),
        ],
        {"id": "cid", "count": "ccount"},
        xsd=MODEL_XSD,
    )
    result = await toolset.generate_instance("m", record={"id": "x", "count": "3"})
    assert result["conformance_status"] == "structural_errors"
    assert result["conformance"]["errors"]


async def test_preview_tags_without_writing(model, tmp_path):
    result = await model.generate_preview("m", row_index=1)
    assert result["conformance_status"] == "tagged"
    assert result["exceptional_values_count"] == 1
    root = ET.fromstring(result["xml"])
    comp = next(e for e in root.iter() if e.tag == f"{{{SDC4}}}ms-q1ey1sf5otsa97e76kb06hco")
    assert comp.find("xdcount-value").text == "several"
    assert [c.tag for c in comp if c.tag.startswith(f"{{{SDC4}}}")] == [f"{{{SDC4}}}INV"]
    assert list((tmp_path / "output").glob("*.xml")) == []
