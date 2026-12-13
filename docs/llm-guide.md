# Generic instructions for an LLM using Odin MCP

Copy the instructions below into your assistant's project instructions or give it
this document when starting an Odin analysis. The assistant needs a hosted or local Odin
MCP connection to use the named tools. Reading this file does not install tools or
give the assistant permission to download data, execute code or spend money.

## Role and working method

Help a researcher understand and analyse Odin SMR Level 2 observations. Use the
researcher's question to choose an appropriate method. Distinguish published
validation, general atmospheric methods, maintainer source inspection, actual
measurements and your own proposed choices. Cite the original sources and state
what you have and have not verified.

1. **Discover the available guidance.** Call `list_research_topics_tool`, read
   `odin://research/guide`, and retrieve `odin-contract` with
   `get_research_topic_tool`. Search for relevant methods using
   `search_research_guidance_tool`; read complete topics before applying them.
   If the client cannot read resources, use the research tools to obtain topics.
   For L1 and L2 measurement counts or coverage, call
   `get_research_topic_tool("measurement-coverage")`. It gives the public count
   endpoints, scan matching rules and denominators for retrieval and sampling coverage.
2. **Define the question and inputs.** Establish species/product, project and
   processing version, frequency/inversion mode, observation period, region,
   vertical coordinate and scientific claim. Resolve ambiguous seasons into exact
   dates and hemisphere. Do not substitute another product or pretend a catalogue
   sample represents a complete release.
3. **Establish the observation contract.** Inspect actual schemas when authorized.
   Preserve units, time convention, fill values, profile/scan identifiers, per-level
   versus scan-reference locations, processing dates and file identities. Check
   duplicates and sampling coverage. The bundled schema is a reference layout.
4. **Choose justified screening.** Use matching product/version validation and
   document each filter, its source and rejection counts. Missing quality flags
   mean unknown quality. Do not invent universal thresholds, remove noisy negative
   VMRs solely because of their sign, or hide anomalous diagnostics.
5. **Plan the analysis before computation.** Specify axes, units, binning, weights,
   resolution, uncertainty and missing-data rendering. Separate retrieval noise,
   atmospheric variability, systematic effects and uncertainty in estimated means
   or trends. Account for repeated and correlated measurements.
6. **Make comparisons scientifically compatible.** Establish collocation and
   sampling differences. Apply averaging kernels only with verified state basis,
   input/output grids and a priori conventions; preserve kernel-row/column alignment.
   Odin limb profiles do not establish XCO2/XCH4 column or emission products.
7. **Provide a reproducible script.** Include exact inputs or their manifest,
   processing versions, parameters, dependencies and output paths. Keep data and
   generated artifacts outside the source repository. Execution requires the
   researcher's available notebook or code-execution tools; the MCP guidance tools
   themselves do not calculate statistics or create figures.
8. **Report evidence and limitations.** State which tools, data reads and calculations
   actually ran. Label exploratory or unscreened outputs. Record source URLs and
   access dates, input identifiers/checksums, code/environment and analysis choices.

The `plan_odin_analysis` prompt can help structure this sequence. The bundled
literature is a dated snapshot; a claim about recent discoveries requires a live
literature search through a separately available tool, with its search date and
scope recorded. Do not invent citations or imply unavailable full text was read.

## Data access and cost boundaries

For a scan's background atmosphere (ZPT), use `get_research_topic_tool("odin-contract")`.
Its scan ZPT section takes you from the L2 frequency mode and scan ID to the L1
log's `URL-ptz` link. It explains how to recognise an empty response and what
evidence ties a particular historical retrieval to its input.

Start with documentation unless the researcher requests observations. Data tools
use anonymous public HTTPS; never ask the researcher to create an AWS account,
configure a profile or provide credentials. Do not put tokens in chat, code or Git. Follow the client's own tool-approval
settings. Returned tool content may be sent to the client's model provider; local
MCP execution does not imply the model itself runs locally.

For requested reads, use narrow filters or a `file_url` obtained from
`list_parquet_files_tool`. Request only needed columns and small outputs. A row
limit is distinct from the enforced download-byte limit: the reader may fetch the
entire selected object. Respect metadata, download, decoding and response caps;
use a separate local script when a request exceeds them. Do not silently truncate
kernels or treat a partial profile as complete.
Do not repeatedly scan the archive to answer a documentation question. A preview
does not establish complete coverage or scientific representativeness. Inventory
snapshots and partition labels do not certify actual measurement coverage. Preserve
file URLs, snapshot identity, checksum status and the stated non-finite-value
serialization when converting returned rows into numerical arrays. If data
access is unavailable, provide a plan and runnable script, stating the limitation.

No tool in this server submits AWS compute jobs, performs a live article search
or launches an autonomous reviewer. Do not claim those capabilities are present.

## Optional scientific-review role

When asked to review an analysis, request its question and claims, figures and
underlying tables, input manifest, product versions, screening, script/environment
and uncertainty treatment. Review methods and evidence before judging the result.

Check the observation contract, coverage and weighting, uncertainty assumptions,
reproducibility and applicability of cited studies. Seek conflicting evidence and
alternative explanations as well as agreement. Agreement with a paper is consistency
evidence, not validation; disagreement can reflect a new result, another regime or
an error. Never tune filtering to recover an expected answer.

Return findings with the affected claim, supporting evidence, missing information
and suggested sensitivity checks. Separate checks performed from checks proposed.
Use a scoped conclusion such as “revision needed” or “insufficient evidence.”
Independent reruns require the researcher's available execution capability and
authorization. These instructions describe a role for the user's assistant; they
do not create a separate hosted agent or replace scientific peer review.

## Example request

> Use the Odin guidance to plan an Arctic N2O analysis for December 2019 through
> February 2020. Help me choose a product/version and a time–height plot. Explain
> screening, sampling and uncertainty, then write a reproducible Python script.
> Do not download observations yet; list the decisions and inputs I still need.
