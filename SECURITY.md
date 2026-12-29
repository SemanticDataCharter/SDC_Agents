# Security Policy

## Overview

SDC Agents is a suite of design-time Python agents that read customer datasources and help build SDC4 models in SDCStudio; to do that they touch customer datasources, file systems, and remote APIs. They are not an operational ingest path for live data. Security is foundational to the project's architecture — every design decision prioritizes least-privilege access, agent isolation, and auditability.

---

## Supported Versions

| Version | Supported          |
| ------- | ------------------ |
| 4.11.x  | :white_check_mark: |
| < 4.11  | :x:                |

Only the current minor line (4.11.x) of the major version aligned with SDC Generation 4 receives security updates.

### Security-Critical Version Floors

Pin at or above these versions to guarantee a known-CVE-patched dependency surface:

| Pin | Floor | Reason |
| --- | --- | --- |
| `sdc-agents` | `>=4.4.0` | Floors `google-adk>=1.28.1` — CVE-2026-4810 (CRITICAL: code injection + missing authentication in google-adk; fixed in 1.28.1). |
| `sdc-agents` | `>=4.10.0` | No longer depends on `google-adk` or `opentelemetry-api` at all. |

Security-conscious and sovereign deployments should pin **`sdc-agents>=4.4.0`**.

---

## Security Model

### Agent Isolation

SDC Agents enforces strict isolation between its nine toolsets. Each is served as its own MCP server process with a narrowly scoped set of tools and only its own credentials:

| Agent | Network Access | Datasource Access | File Writes |
|---|---|---|---|
| Catalog | HTTPS to SDCStudio catalog (optional token; token for wallet) | None | `.sdc-cache/schemas/` |
| Introspect | None | Read-only (from config) | `.sdc-cache/introspections/` (structure only) |
| Mapping | None | None | `.sdc-cache/mappings/` |
| Generator | None | Read-only CSV/JSON files (from config) | Output directory |
| Validation | HTTPS to SDCStudio: public catalog (schemas); settlement (token auth) | None | Output directory, `.sdc-cache/schemas/` |
| Distribution | Configured destinations only (dev triplestore) | None | None locally; writes to configured destinations |
| Knowledge | None | Read-only (configured knowledge files) | `.sdc-cache/knowledge/` (vector store) |
| Assembly | HTTPS to SDCStudio Assembly API and catalog (token auth) | None | None |
| Vocabulary | The configured NVIDIA Auto Ontology deployment only (token auth) | None | `.sdc-cache/vocabulary/` (no sample values) |

**Critical invariant**: No agent has both datasource access and network access. The Introspect Agent reads customer data but cannot make network calls. The Validation and Assembly Agents make API calls but cannot read customer datasources.

### Credential Scoping

| Credential | Available To | Not Available To |
|---|---|---|
| Datasource connection strings | Introspect Agent, Generator Agent | Catalog, Mapping, Validation, Distribution, Knowledge, Assembly |
| SDCStudio API token | Catalog Agent (optional), Validation Agent (settlement), Assembly Agent | Introspect, Mapping, Generator, Distribution, Knowledge |
| Triplestore/Graph DB credentials | Distribution Agent | All others |
| SDCStudio base URL | Catalog, Validation, Assembly Agents | Introspect, Mapping, Generator, Distribution, Knowledge |

The Mapping Agent has **no credentials at all** — it works entirely on cached files.

### Input Validation

Agents accept **named references** (datasource names, mapping profile names) as tool inputs, not raw file paths or connection strings. All connection details come from the operator-controlled `sdc-agents.yaml` configuration file. This prevents prompt injection attacks from tricking agents into connecting to unintended resources.

### Audit Trail

Every tool invocation writes a structured JSON record to an append-only audit log:
- Agent name, tool name, inputs (sanitized), outputs (summarized), timestamp, duration
- Sensitive values (connection strings, API tokens) are never logged
- The log is append-only — agents cannot modify or delete prior entries

---

## Data Residency

Introspect, Mapping, Generator and Knowledge operate entirely on the customer's infrastructure with no outbound calls to SDCStudio. Catalog fetches published schema metadata.

The **Validation Agent** validates locally; it fetches only the published schema. `settle_instance` sends the one record being settled to SDCStudio's Verifiable Settlement Layer over HTTPS. The **Assembly Agent** sends SDCStudio the assembly tree (labels, types and component references derived from the datasource's structure), not row values.

---

## Reporting a Vulnerability

### When to Report

Please report security vulnerabilities if you discover:

- **Agent isolation bypass**: An agent accessing resources outside its defined scope
- **Credential leakage**: Credentials appearing in logs, tool outputs, or agent responses
- **Input injection**: Tool inputs that can be manipulated to access unintended resources
- **Audit log tampering**: Any way to modify or delete audit log entries
- **Network policy violation**: An agent making unauthorized network calls
- **Privilege escalation**: An agent gaining capabilities beyond its defined tools

### How to Report

**Do NOT report security vulnerabilities through public GitHub issues.**

Instead, report privately through GitHub's private vulnerability reporting: open this repository's Security tab and choose
"Report a vulnerability" (https://github.com/SemanticDataCharter/SDC_Agents/security/advisories/new). Do not send a report by email.

### What to Include

1. **Description**: Clear description of the vulnerability
2. **Affected Agent(s)**: Which agent(s) are involved
3. **Impact**: What an attacker could achieve (data access, credential theft, scope bypass)
4. **Reproduction**: Steps to reproduce the issue
5. **Suggested Fix**: If you have a proposed solution (optional)

---

## Response Process

### Timeline

1. **Acknowledgment**: Within 48 hours of report
2. **Initial Assessment**: Within 5 business days
3. **Status Update**: Every 7 days until resolved

### Severity Levels

- **Critical**: Agent isolation bypass, credential leakage, unauthorized data access (24-hour response target)
- **High**: Audit log tampering, input injection vectors (1 week resolution target)
- **Medium**: Information disclosure, configuration weaknesses (2-4 weeks resolution target)
- **Low**: Documentation gaps, minor hardening improvements (addressed in next release)

---

## Disclosure Policy

We follow coordinated disclosure practices:

1. **Private Resolution**: Work privately to understand and fix the issue
2. **Patch Development**: Create and test a fix with security tests
3. **Public Disclosure**: Publish advisory after patch is available

---

## Security Updates

Security updates are announced through:

1. **CHANGELOG.md**: Documented in version history
2. **Release Notes**: Highlighted in GitHub releases
3. **Security Advisories**: Published via GitHub Security Advisories

---

## Security Testing

The test suite includes dedicated security tests that verify:

- Agents cannot access out-of-scope file paths
- Agents cannot make unauthorized network calls
- Tool inputs cannot override configuration-defined resources
- Audit log entries are written for every tool invocation
- Credentials are not present in audit log output

Contributors are expected to add security tests for any new tools or agent capabilities.

---

## Related Security Resources

### SDC4 Ecosystem

- [SDCStudio](https://github.com/Axius-SDC/SDCStudio) — Catalog, Assembly and settlement API provider
- [SDCRM](https://github.com/SemanticDataCharter/SDCRM) — SDC4 Reference Model

---

*Last Updated: 2026-11-15*
