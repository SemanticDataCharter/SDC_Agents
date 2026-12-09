"""Generator Toolset — XML instance generation from mapped datasource records.

Produces SDC4 XML instances by substituting datasource values into
skeleton XML templates using field mappings. No network access.

Source values are inserted as text (XML-escaped), and every instance is
parsed before it is returned or written. When the model's XSD is in the
cache (``schemas/dm-<ct_id>.xsd``, as ``catalog_download_schema_xsd``
leaves it), the instance is validated with ``sdcvalidator`` and each value
that does not conform to the model is kept and tagged with an
ExceptionalValue, as ``sdcvalidator``'s recover mode does. What was tagged
is reported in the result and in the audit log.
"""

from __future__ import annotations

import csv
import io
import json
import re
import time
from pathlib import Path
from typing import Optional
from xml.etree import ElementTree
from xml.sax.saxutils import escape

from google.adk.tools import FunctionTool
from google.adk.tools.base_toolset import BaseToolset

from sdc_agents.common.audit import AuditLogger
from sdc_agents.common.cache import CacheManager, check_inside, check_name
from sdc_agents.common.config import SDCAgentsConfig
from sdc_agents.common.xmlns import serialize, source_prefixes

# Quotes are escaped too, so a value stays text inside an attribute.
_ATTRIBUTE_QUOTES = {'"': "&quot;", "'": "&apos;"}


class GeneratorToolset(BaseToolset):
    """Scoped toolset for SDC4 XML instance generation.

    Reads skeleton XML and field mappings from cache, substitutes
    datasource values, and writes XML output files.
    """

    def __init__(self, config: SDCAgentsConfig, **kwargs):
        super().__init__(**kwargs)
        self._config = config
        self._cache = CacheManager(config.cache.root)
        self._cache.ensure_dirs()
        self._audit = AuditLogger(config.audit.path, config.audit.log_level)
        self._output_dir = Path(config.output.directory)
        self._output_dir.mkdir(parents=True, exist_ok=True)
        self._validators: dict[str, object] = {}

    async def get_tools(self, readonly_context=None) -> list:
        """Return the generator tools as FunctionTool instances."""
        tools = [
            FunctionTool(self.generate_instance),
            FunctionTool(self.generate_batch),
            FunctionTool(self.generate_preview),
        ]
        if readonly_context and self.tool_filter:
            return [t for t in tools if self._is_tool_selected(t, readonly_context)]
        return tools

    def _load_mapping_config(self, mapping_name: str) -> dict:
        """Load a mapping config from cache."""
        path = self._cache.mapping_path(mapping_name)
        if not self._cache.is_cached(path):
            raise FileNotFoundError(
                f"Mapping '{mapping_name}' not found in cache. "
                "Use mapping_confirm to save it first."
            )
        return json.loads(path.read_text())

    def _load_skeleton(self, ct_id: str) -> str:
        """Load skeleton XML from cache."""
        path = self._cache.skeleton_path(ct_id)
        if not self._cache.is_cached(path):
            raise FileNotFoundError(
                f"Skeleton for schema '{ct_id}' not found in cache. "
                "Use catalog_download_skeleton to cache it first."
            )
        return path.read_text()

    def _load_field_mapping(self, ct_id: str) -> dict:
        """Load field mapping from cache."""
        path = self._cache.field_mapping_path(ct_id)
        if not self._cache.is_cached(path):
            raise FileNotFoundError(f"Field mapping for schema '{ct_id}' not found in cache.")
        return json.loads(path.read_text())

    def _fetch_record(self, datasource_name: str, row_index: int) -> dict:
        """Fetch a single record from a datasource by row index.

        Currently supports CSV datasources. SQL support requires async context.
        """
        if datasource_name not in self._config.datasources:
            raise KeyError(
                f"Unknown datasource '{datasource_name}'. "
                f"Available: {list(self._config.datasources.keys())}"
            )
        ds = self._config.datasources[datasource_name]

        if ds.type == "csv":
            csv_path = Path(ds.path)
            if not csv_path.is_file():
                raise FileNotFoundError(f"CSV file not found: {ds.path}")
            content = csv_path.read_text()
            reader = csv.DictReader(io.StringIO(content))
            for i, row in enumerate(reader):
                if i == row_index:
                    return row
            raise IndexError(
                f"Row index {row_index} out of range for datasource '{datasource_name}'"
            )

        if ds.type == "json":
            json_path = Path(ds.path)
            if not json_path.is_file():
                raise FileNotFoundError(f"JSON file not found: {ds.path}")
            raw = json.loads(json_path.read_text())

            # Apply JSONPath if configured
            if ds.jsonpath:
                from jsonpath_ng import parse as jp_parse

                expression = jp_parse(ds.jsonpath)
                matches = expression.find(raw)
                records = [m.value for m in matches]
            else:
                records = raw if isinstance(raw, list) else [raw]

            if row_index >= len(records):
                raise IndexError(
                    f"Row index {row_index} out of range for datasource '{datasource_name}'"
                )
            record = records[row_index]
            # Convert all values to strings for XML substitution
            return {k: str(v) for k, v in record.items()}

        raise ValueError(
            f"Datasource type '{ds.type}' not supported for record fetching. "
            "Use CSV or JSON datasources, or provide a record dict directly."
        )

    def _substitute(
        self,
        skeleton_xml: str,
        field_mapping: dict,
        mapping_config: dict,
        record: dict,
    ) -> tuple[str, list[dict]]:
        """Substitute values into skeleton XML.

        Returns:
            Tuple of (xml_string, errors_list).
        """
        errors = []

        # Build column->component lookup from mapping config
        col_to_component: dict[str, str] = {}
        for m in mapping_config.get("mappings", []):
            col_to_component[m["column_name"]] = m["component_ct_id"]
        component_to_col = {comp: col for col, comp in col_to_component.items()}

        # Each placeholder gets its escaped value, or is left unfilled.
        values: dict[str, str] = {}
        for field in field_mapping.get("fields", []):
            col_name = component_to_col.get(field["ct_id"])
            value = record.get(col_name) if col_name is not None else None
            if value is not None and str(value).strip():
                # A source value is text, never markup: escape it for element
                # content and for attribute values.
                values[field["placeholder"]] = escape(str(value), _ATTRIBUTE_QUOTES)
            elif field.get("required", False):
                errors.append(
                    {
                        "field": field["element_name"],
                        "ct_id": field["ct_id"],
                        "error": (
                            "Required field has no mapped value"
                            if col_name is not None
                            else "Required field not mapped"
                        ),
                    }
                )

        # Unfilled optional elements are removed from the skeleton first, so the
        # removal never acts on text that came from a value.
        xml_str = skeleton_xml
        for field in field_mapping.get("fields", []):
            placeholder = field["placeholder"]
            if placeholder not in values and not field.get("required", False):
                xml_str = self._remove_placeholder_element(xml_str, placeholder)

        # One pass over the skeleton's placeholders: an inserted value is never
        # scanned again, so a value that contains placeholder text stays text.
        if values:
            longest_first = sorted(values, key=len, reverse=True)
            pattern = re.compile("|".join(re.escape(p) for p in longest_first))
            xml_str = pattern.sub(lambda m: values[m.group(0)], xml_str)

        return xml_str, errors

    @staticmethod
    def _check_well_formed(xml_str: str) -> None:
        """Refuse an instance that does not parse, before it is returned or written."""
        # No document type declaration: the skeleton never needs one, and
        # refusing it keeps entity declarations out of the parse.
        if re.search(r"<!DOCTYPE", xml_str, re.IGNORECASE):
            raise ValueError("Generated instance is not well-formed XML: a DOCTYPE is not allowed")
        try:
            ElementTree.fromstring(xml_str)
        except ElementTree.ParseError as exc:
            raise ValueError(f"Generated instance is not well-formed XML: {exc}") from exc

    def _remove_placeholder_element(self, xml_str: str, placeholder: str) -> str:
        """Remove an XML element that still contains an unfilled placeholder."""
        # Find the line containing the placeholder and remove it
        lines = xml_str.split("\n")
        filtered = [line for line in lines if placeholder not in line]
        return "\n".join(filtered)

    # ------------------------------------------------------- conformance

    def _schema_for(self, ct_id: str) -> Path:
        """Where the model's XSD is cached (it may not be there)."""
        return Path(self._cache.root) / "schemas" / f"dm-{ct_id}.xsd"

    def _validator(self, schema: Path):
        key = str(schema)
        if key not in self._validators:
            from sdcvalidator import SDC4Validator

            self._validators[key] = SDC4Validator(schema)
        return self._validators[key]

    def _tag_exceptional_values(self, ct_id: str, xml_str: str) -> tuple[str, dict]:
        """Validate ``xml_str`` against the model; tag each non-conforming value.

        Returns the instance (with an ExceptionalValue beside each value that
        does not conform, at most one per component) and a conformance report:
        ``status`` is ``valid``, ``tagged``, ``not_checked``, ``structural_errors``
        or ``untagged_errors``; ``exceptional_values`` lists what was tagged.
        """
        schema = self._schema_for(ct_id)
        if not schema.is_file():
            return xml_str, {
                "status": "not_checked",
                "reason": (
                    f"No cached schema for dm-{ct_id}: run catalog_download_schema_xsd "
                    "to check generated values against the model."
                ),
                "exceptional_values": [],
            }

        from xmlschema import XMLResource

        try:
            validator = self._validator(schema)
            result = validator.validate(XMLResource(xml_str, defuse="always"))
        except Exception as exc:
            return xml_str, {
                "status": "not_checked",
                "reason": f"The schema could not be used: {type(exc).__name__}: {exc}",
                "schema": str(schema),
                "exceptional_values": [],
            }

        report: dict = {"schema": str(schema), "exceptional_values": []}
        if result.is_valid:
            report["status"] = "valid"
            return xml_str, report
        if result.structural_errors:
            # The shape is wrong: there is no value to tag. Reported, not hidden.
            report["status"] = "structural_errors"
            report["errors"] = [_error_entry(e) for e in result.structural_errors] + [
                _error_entry(e) for e in result.semantic_errors
            ]
            return xml_str, report

        recovery = validator.recover(XMLResource(xml_str, defuse="always"))
        tagged = serialize(recovery.tree, source_prefixes(xml_str))
        report["exceptional_values"] = [
            {
                "path": r.path,
                "code": r.code,
                "name": r.name,
                "reason": r.reason,
                "inserted": r.inserted,
            }
            for r in recovery.recoveries
        ]
        if recovery.unrecoverable:
            report["errors"] = [_error_entry(e) for e in recovery.unrecoverable]
        # The tagged value still fails its own facet (that is why it is
        # tagged); what must hold is that every error is now covered by an
        # ExceptionalValue and a second pass would insert nothing.
        try:
            again = validator.recover(XMLResource(tagged, defuse="always"))
            covered = again.ok and not again.inserted
            if not again.ok:
                report.setdefault("errors", []).extend(
                    _error_entry(e) for e in again.unrecoverable
                )
        except Exception as exc:
            covered = False
            report.setdefault("errors", []).append(
                {"path": "", "reason": f"{type(exc).__name__}: {exc}"}
            )
        report["all_errors_tagged"] = covered
        report["status"] = (
            "tagged" if covered and not recovery.unrecoverable else "untagged_errors"
        )
        return tagged, report

    def _build(
        self, ct_id: str, mapping_config: dict, record: dict
    ) -> tuple[str, list[dict], dict]:
        """Substitute, parse, and check one instance: (xml, errors, conformance)."""
        skeleton_xml = self._load_skeleton(ct_id)
        field_mapping = self._load_field_mapping(ct_id)
        xml_str, errors = self._substitute(skeleton_xml, field_mapping, mapping_config, record)
        self._check_well_formed(xml_str)
        xml_str, conformance = self._tag_exceptional_values(ct_id, xml_str)
        return xml_str, errors, conformance

    @staticmethod
    def _report(result: dict, conformance: dict) -> None:
        """Put the conformance report and what was tagged into a tool result."""
        evs = conformance.get("exceptional_values", [])
        result["conformance"] = conformance
        result["conformance_status"] = conformance["status"]
        result["exceptional_values"] = evs
        result["exceptional_values_count"] = len(evs)

    async def generate_instance(
        self,
        mapping_name: str,
        row_index: Optional[int] = None,
        record: Optional[dict] = None,
    ) -> dict:
        """Generate an SDC4 XML instance from a mapped datasource record.

        Args:
            mapping_name: Name of the mapping configuration (from cache).
            row_index: Row index to fetch from the datasource. Ignored if
                record is provided.
            record: Explicit record dict to use instead of fetching from datasource.

        Returns:
            Dict with xml_path, ct_id, root_element, row_index, errors (if
            any), conformance (the check against the model's cached XSD),
            conformance_status, and exceptional_values: each value that did
            not conform to the model and was tagged with an ExceptionalValue
            ({path, code, name, reason, inserted}).
        """
        start = time.monotonic()

        mapping_config = self._load_mapping_config(mapping_name)
        # ct_id comes from a cached file and names the output file: check it
        # before anything is read or written with it.
        ct_id = check_name(str(mapping_config.get("schema_ct_id", "")), "schema_ct_id")

        # Get record data
        if record is None:
            if row_index is None:
                row_index = 0
            ds_name = mapping_config.get("datasource")
            if not ds_name:
                raise ValueError("Mapping config has no 'datasource' field")
            record = self._fetch_record(ds_name, row_index)

        # Errors (an unfilled required field) are reported with the file;
        # an instance that does not parse is refused before anything is written.
        xml_str, errors, conformance = self._build(ct_id, mapping_config, record)

        # Write output
        idx = int(row_index) if row_index is not None else 0
        filename = f"{ct_id}_{idx}.xml"
        # Only ever inside the output directory, symlinks included.
        output_path = check_inside(self._output_dir / filename, self._output_dir, "output file")
        output_path.write_text(xml_str)

        # Determine root element name from skeleton
        root_element = f"sdc4:dm-{ct_id}"

        result = {
            "xml_path": str(output_path),
            "ct_id": ct_id,
            "root_element": root_element,
            "row_index": idx,
        }
        if errors:
            result["errors"] = errors
        self._report(result, conformance)

        self._audit.log(
            agent="generator",
            tool="generate_instance",
            inputs={"mapping_name": mapping_name, "row_index": idx},
            outputs=result,
            start_time=start,
        )
        return result

    async def generate_batch(
        self,
        mapping_name: str,
        limit: int = 100,
        offset: int = 0,
    ) -> dict:
        """Generate multiple XML instances from mapped datasource records.

        Args:
            mapping_name: Name of the mapping configuration.
            limit: Maximum number of records to process (default 100).
            offset: Starting row index (default 0).

        Returns:
            Dict with count, output_dir, files list, errors list,
            conformance (rows per conformance status), tagged (rows with
            ExceptionalValues, and what was tagged), and
            exceptional_values_count.
        """
        start = time.monotonic()

        files = []
        errors = []
        tagged = []
        conformance_counts: dict[str, int] = {}
        for i in range(offset, offset + limit):
            try:
                result = await self.generate_instance(mapping_name=mapping_name, row_index=i)
                files.append(result["xml_path"])
                if "errors" in result:
                    errors.append({"row": i, "error": result["errors"]})
                status = result.get("conformance_status", "not_checked")
                conformance_counts[status] = conformance_counts.get(status, 0) + 1
                if result.get("exceptional_values"):
                    tagged.append(
                        {
                            "row": i,
                            "xml_path": result["xml_path"],
                            "exceptional_values": result["exceptional_values"],
                        }
                    )
            except IndexError:
                # Reached end of datasource
                break
            except PermissionError:
                # A refused name or path is the same for every row: stop.
                raise
            except Exception as exc:
                errors.append({"row": i, "error": str(exc)})

        result = {
            "count": len(files),
            "output_dir": str(self._output_dir),
            "files": files,
            "errors": errors,
            "conformance": conformance_counts,
            "tagged": tagged,
            "exceptional_values_count": sum(len(t["exceptional_values"]) for t in tagged),
        }

        self._audit.log(
            agent="generator",
            tool="generate_batch",
            inputs={"mapping_name": mapping_name, "limit": limit, "offset": offset},
            outputs=result,
            start_time=start,
        )
        return result

    async def generate_preview(
        self,
        mapping_name: str,
        row_index: int = 0,
    ) -> dict:
        """Preview an XML instance without writing to disk.

        Args:
            mapping_name: Name of the mapping configuration.
            row_index: Row index to preview (default 0).

        Returns:
            Dict with xml string, ct_id, root_element, and the same
            conformance and exceptional_values entries as generate_instance.
        """
        start = time.monotonic()

        mapping_config = self._load_mapping_config(mapping_name)
        ct_id = check_name(str(mapping_config.get("schema_ct_id", "")), "schema_ct_id")

        ds_name = mapping_config.get("datasource")
        if not ds_name:
            raise ValueError("Mapping config has no 'datasource' field")
        record = self._fetch_record(ds_name, row_index)

        xml_str, errors, conformance = self._build(ct_id, mapping_config, record)

        result = {
            "xml": xml_str,
            "ct_id": ct_id,
            "root_element": f"sdc4:dm-{ct_id}",
        }
        if errors:
            result["errors"] = errors
        self._report(result, conformance)

        self._audit.log(
            agent="generator",
            tool="generate_preview",
            inputs={"mapping_name": mapping_name, "row_index": row_index},
            outputs=result,
            start_time=start,
        )
        return result


def _error_entry(error) -> dict:
    return {
        "path": str(getattr(error, "path", "") or ""),
        "reason": str(getattr(error, "reason", None) or error),
    }
