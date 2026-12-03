# Steltic openBIM India

Generate an A1 structural drawing set and an IFC4 coordination model from an Indian hot-rolled or cold-formed steel design. Each delivered revision includes a machine-readable drawing register and an independent readback certificate. The [building index](validation/README.md) contains the issued example files, design decisions, assumptions and outstanding checks.

## Run a building

Use Python 3.12 for the tested configuration. From a checkout of this repository:

```shell
python -m venv .venv
# Activate .venv in your shell
python -m pip install ".[hub]"
steltic-openbim-india deliver validation/cfs/IN_CFS_Ex3/handoff.json.gz --output hyderabad
```

Open `hyderabad/drawings.pdf` or `hyderabad/model.ifc`. The PDF title block gives the design decision and source fingerprint. The IFC uses millimetres, Z up, and preserves the same revision, material grades, section orientation, occurrence IDs and calculation links. `drawing_register.json` maps occurrences to drawings and detail sheets. `certificate.json` reports what the independent reader found in the two saved files.

Add `--compact` to `deliver` or `deliver-job` for a graphical design set. It includes the primary framing axonometric, dimensioned grid and roof plans, representative frame elevations and actual member sections. Connection sheets show an assembled isometric, an elevation and a cut through the placed IFC bodies. Separate sheets cover distinct primary connection dimensions and hardware patterns. Secondary bearing packings share a representative sheet for each unit and bearing family. The accompanying `connection_locations.csv` links every workpoint and receiving member to its sheet and illustrated occurrence. The detached audit checks the CSV, the printed source identifiers and the machined plate boundaries on the saved PDF. A verified compact delivery also includes `member_intersections.csv`, with the names, roles and measured overlap of every intersecting member pair.

Where the source includes runway girders, the compact set also locates the crane supports and draws a transverse section through the bearing and another in the girder span. Physical rail head elevations, centre spacing and running lengths come from the saved IFC. The joint details identify fixed and guided girder ends where the handoff specifies their restraints.

Bracket roots with declared full-penetration welds receive a section through the deposited metal and a close-up at the root opening. The optional joint parameters `root_weld_ids` and `closure_plate_ids` identify the root welds and any side plates for an additional cut through the bracket. `engineering_review` carries the producer's disposition onto the runway layout and root detail. Bases with explicit below-plate keys receive sections through the key and anchor ring at depth. The `interface_sheets` column of the location index links each supporting joint to these additional views.

## Use a native India job

1. Design the building in [Steltic India HR](https://github.com/Steltic/steltic_india) or [Steltic India CFS](https://github.com/Steltic/steltic_CFS_india). Record the building layout, datums, openings, connection locations and actual shop parts as the design proceeds. The [physical exchange guide](contracts/INDIA_HANDOFF.md) and [JSON schema](src/steltic_openbim_india/handoff.schema.json) describe the fields.
2. Export the finished native job. HR resolves a physical declaration against its analysis elements, section catalogue, selected material grades and job records. CFS resolves the layout against the final cold-formed selections, plies and vendored lateral-frame results. Both write `JOB/design/openbim_handoff.json`.
3. Generate the PDF and STEP model. The job command rechecks the native file fingerprints immediately before publishing the output directory.

```shell
# In the India HR environment and repository
python -m steel_engine.openbim_handoff JOB PHYSICAL_DECLARATION.json

# In the India openBIM environment
steltic-openbim-india deliver-job JOB --output delivery
python -m steltic_openbim_india.audit JOB/design/openbim_handoff.json delivery
```

For CFS, install this package in the design environment and use `cfg["openbim_layout"]` or call `openbim_handoff.write_handoff(job_directory, layout)` after sizing. Uploaded handoffs can also be delivered directly with `steltic-openbim-india deliver HANDOFF --output delivery`. Pass `--source-root JOB` when the native files are available. [CFS producer guide](https://github.com/Steltic/steltic_CFS_india/blob/main/docs/openbim.md)

## Local application

```shell
steltic-openbim-india serve --port 8090
```

Open [the local application](http://127.0.0.1:8090). **Steltic import** accepts a JSON handoff or a completed native job discovered under `HR_JOBS` or `CFS_JOBS`. **IFC import** inspects an IFC2x3, IFC4 or IFC4x3 source and displays selected storeys or structural products in 3D. Its architectural brief export retains geometry constraints and source identity for the chosen India module. **IFC export** provides both generated structural deliveries and the byte-identical original of an uploaded IFC. `OPENBIM_JOBS` sets the project history directory. The [Steltic Hub manifest](steltic_module.json) exposes the same workflow when installed as a module.

Under **Request register and drawing revisions**, choose a drawing set, name the reviewer and record an answer. Confirm an architectural opening by selecting its host panel and entering perimeter coordinates in mm. The revised PDF and IFC include the measured opening, the reviewer attribution and an open structural-coordination check. Reopening the item restores the source panel. Each answer creates a separate revision with links to its parent and original design. `requests.json` lists outstanding engineering checks, connection details and recorded responses.

## What the drawings and certificate cover

| Output | Contents |
| --- | --- |
| Plans and elevations | Level framing plans, elevations of each occupied frame line and orthogonal off-grid projections. Independent structures have separate placements, levels and joint schedules. |
| Schedules and details | Member marks, section shapes and orientation, workline and cut lengths, stock drilling and slot coordinates, panels and openings, selected grades, located connections, receiver IDs, three orthogonal detail views and part schedules for the supplied assemblies. The K-series prints the source calculation decisions and utilization. |
| IFC | Solid rolled and built-up sections, tapered members, sheets and slabs with openings, connection plates and fasteners. Fillet welds use a triangular section. Complete-joint-penetration welds use the specified effective throat and width. The drawing identifies each located connection awaiting fabrication geometry. |
| Readback | IfcOpenShell independently parses the STEP, validates the schema and tessellates distinct bodies. The checker measures placements, sizes, profile walls, hosted holes, fasteners, welds, unit clearances and horizontal plate overlaps. PyMuPDF rasterizes every sheet and checks printed schedules, dimensions and projected linework. |

`artifact_status` reports agreement between the saved delivery and the input handoff. `design_status` incorporates the supplied native and coordination checks, including open connection details and inter-unit clashes. The [validation index](validation/README.md) also gives the native engine decision and dimensional controls measured against each building brief. Use the applicable decisions together when issuing a model.

### Member intersections

The IFC exporter fits physical ends to the recorded faces of portal end plates, column division plates and fully supported paired beam fins. At fin connections it checks the full root strip against the receiver section, including changes of column section at a storey joint. The independent reader probes the saved fin and column solids at each accepted root. The analytical axes and native profiles retain their source geometry. The certificate identifies cuts withheld for existing bearings and records the supported height of each incomplete fin root.

The independent reader intersects the placed material of every beam, column and structural member, including machined openings. Face contact has zero volume. Each pair above 1 mm³ is listed by occurrence ID and volume in `certificate.json` under `readback.ifc.member_intersections`. A coordination hold produces a nonzero exit code from `deliver`, `deliver-job` and the detached audit. Use `--for-review` on a delivery command to obtain a checked review copy. The saved certificate and the Hub display the hold.

The release check compares the pair identities and volumes in independently rebuilt files with the published review registers. The Linux pull-request and main-branch jobs use the issue's Python and exchange-library versions. They hash every regenerated IFC and require it to match the issued file byte for byte. Changes to a frozen detail require a new reviewed issue. [Acceptance environment](tools/acceptance-constraints.txt) · [Member coordination review](validation/member-coordination.md) · [Building-by-building reissue changes](validation/coordination-reissue.md)

## Reproduce the acceptance runs

The website publication tools build a physical viewer from each issued IFC and pair it with the native report and analytical results at the existing example address. [Website publication guide](tools/website/README.md)

```shell
python -m pip install ".[test]"
python -m pytest -q
python tools/validate_examples.py --output building-deliveries --workers 2
python tools/validate_examples.py --case hr:11 --output building-deliveries
python tools/validate_examples.py --preserve-issued-drawings --output ifc-review
```

The IFC-only revision command verifies the approved drawing archive, retains the PDF bytes, rebuilds the IFC from the frozen handoff and reruns the detached audit and bearing controls. To prepare these review files in Actions, select **Prepare a new IFC review issue** and **Include the independently checked drawing and model files**. Pull requests and main-branch rebuilds always compare against the published issue.

For coordinated changes to members or connections, freeze the revised native handoffs first. Select **Rebuild drawings and IFCs from revised handoffs for a new acceptance index** and **Include the independently checked drawing and model files** in Actions. Review the generated sheets and open each saved IFC. Package the checked deliveries with `tools/package_examples.py` and compare their member-pair registers with the previous immutable issue using `tools/compare_coordination.py`. The case reports identify interfaces that still require engineering decisions. The website publication guide covers rebuilding the physical and analytical viewers and checking the upload.

The runner rebuilds each PDF and IFC in a revision-specific directory. It checks the saved files against the native handoff, measures each building against its brief and probes installed steel at recorded bearing locations. To independently recheck a downloaded model, run `python tools/inspect_issued_model.py HANDOFF MODEL_IFC CERTIFICATE_JSON`. This reopens its STEP geometry and compares every member-pair identity and overlap volume with the detached certificate. `--require-design-pass` on the building runner additionally requires every supplied engineering decision to pass. The Bengaluru photovoltaic assessment records the original purlin failure and the replacement member and attachment checks at the specified array load. The native reproduction instructions explain how to regenerate the calculations with the local BIS corpus. [Solar assessment](validation/hr/IN_Ex5/solar-capacity.json) · [Reproduction instructions](validation/README.md#reproduce-the-native-designs) · [Revision checklist](validation/revision-checklist.md)

Pull requests and pushes to `main` rebuild all 36 deliveries on Linux and retain the certificates as workflow artifacts. To download the regenerated Linux PDFs and IFCs together, run **India drawing and IFC acceptance** from the Actions tab and select **Include the independently checked drawing and model files**. The [building index](validation/README.md) links the published drawing and model archives individually.

For a second rendering of the drawing samples, install Poppler with `pdftoppm` on your path. Run `python tools/review_drawings.py --build building-deliveries --output drawing-review` after a full rebuild. Open the PNGs to inspect one framing plan, frame elevation and connection detail per building. `visual-review.json` maps each sample to its PDF, page and sheet number. Image fingerprints identify the rendering produced by the installed Poppler version.

The behavioral reference was [Steltic openBIM 0.8.109](https://github.com/Steltic/steltic_openBIM/tree/c3796b8f3904b448655a05adf8ca72cc5b868b8a). Its architectural IFC inspection, viewer, local access guard and brief exchange are reused. Indian metric producers, profiles, drawings, numerical evidence and acceptance cases implement the India workflow. The fixed BIS corpus and licensed PDFs remain in the operator's local standards directory. The [source manifest](validation/corpus-verification.json) publishes their fingerprints, editions and verification results.
