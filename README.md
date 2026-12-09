# Steltic openBIM India

Generate an A1 structural drawing set and an IFC4 coordination model from an Indian hot-rolled or cold-formed steel design. Each delivery includes a machine-readable drawing register and an independent readback certificate that checks the saved PDF and IFC against the design handoff.

This repository holds the program, the exchange contract and its tests. Example drawing sets and IFC models are published as [release assets](https://github.com/Steltic/steltic_openBIM_india/releases), not stored in the repository.

## Install

Use Python 3.12 for the tested configuration.

```shell
python -m venv .venv
# Activate .venv in your shell
python -m pip install ".[hub]"
```

## Deliver a native India job

The design engine writes the handoff; openBIM India reads it and draws.

1. Design the building in [Steltic India HR](https://github.com/Steltic/steltic_india) or [Steltic India CFS](https://github.com/Steltic/steltic_CFS_india). A finished HR job writes `JOB/design/openbim_handoff.json` with its physical members, located connections and the parts of each designed connection (plates, bolts, anchors). Every connection carries the typed selection it was built from, with a pointer into the job's own record. Joints whose set-out the design leaves to the fabricator are marked `delegated`. CFS writes the same file from its final cold-formed selections. The [exchange contract](contracts/INDIA_HANDOFF.md) and [JSON schema](src/steltic_openbim_india/handoff.schema.json) describe the fields.
2. Generate the drawings and the IFC. The job command rechecks the native file fingerprints immediately before publishing the output directory.

```shell
steltic-openbim-india deliver-job JOB --output delivery
python -m steltic_openbim_india.audit JOB/design/openbim_handoff.json delivery
```

A handoff file on its own can be delivered with `steltic-openbim-india deliver HANDOFF --output delivery`. Pass `--source-root JOB` when the native files are available. [tests/fixtures/metric_frame.json](tests/fixtures/metric_frame.json) is a small runnable example.

Open `delivery/drawings.pdf` or `delivery/model.ifc`. The PDF title block gives the design decision and source fingerprint. The IFC uses millimetres, Z up, and preserves the revision, material grades, section orientation, occurrence IDs and calculation links. `drawing_register.json` maps occurrences to drawings and detail sheets. `certificate.json` reports what the independent reader found in the two saved files.

Add `--compact` to `deliver` or `deliver-job` for a graphical design set: the primary framing axonometric, dimensioned grid and roof plans, representative frame elevations, member sections and one sheet per distinct connection. The compact set assumes portal frames on lines of constant Y; use the full set otherwise. `connection_locations.csv` links every workpoint and receiving member to its sheet.

## Local application

```shell
steltic-openbim-india serve --port 8090
```

Open [the local application](http://127.0.0.1:8090). **Steltic import** accepts a JSON handoff or a completed native job discovered under `HR_JOBS` or `CFS_JOBS`. **IFC import** inspects an IFC2x3, IFC4 or IFC4x3 source and displays selected storeys or structural products in 3D. **IFC export** provides generated structural deliveries and the byte-identical original of an uploaded IFC. `OPENBIM_JOBS` sets the project history directory. The [Steltic Hub manifest](steltic_module.json) exposes the same workflow when installed as a module.

Under **Request register and drawing revisions**, choose a drawing set, name the reviewer and record an answer. Each answer creates a separate revision with links to its parent and original design. `requests.json` lists outstanding engineering checks, connection details and recorded responses.

## What the drawings and certificate cover

| Output | Contents |
| --- | --- |
| Plans and elevations | Level framing plans, elevations of each occupied frame line and orthogonal off-grid projections. Independent structures have separate placements, levels and joint schedules. |
| Schedules and details | Member marks, section shapes and orientation, workline and cut lengths, drilling and slot coordinates, panels and openings, selected grades, located connections, receiver IDs, three orthogonal detail views and part schedules for the supplied assemblies. |
| IFC | Solid rolled and built-up sections, tapered members, sheets and slabs with openings, connection plates and fasteners, fillet and complete-penetration welds. The drawing identifies each connection delivered as a located specification without parts, and each delegated connection with its typed selection. |
| Readback | IfcOpenShell independently parses the STEP, validates the schema and tessellates distinct bodies. The checker measures placements, sizes, profile walls, hosted holes, fasteners, welds, unit clearances and plate overlaps. PyMuPDF rasterizes every sheet and checks printed schedules, dimensions and projected linework. |

`artifact_status` reports agreement between the saved delivery and the input handoff, including each connection's parts against its typed selection. `design_status` incorporates the supplied native and coordination checks, including open connection details and inter-unit clashes. Delegated connections are not open details.

### Member intersections

The IFC exporter fits physical ends to the faces declared in `end_fits` and trims secondary members by `end_cutbacks_mm`. The independent reader intersects the placed material of every beam, column and structural member, including machined openings. Face contact has zero volume. A pair holds when its overlap exceeds 1 mm³ and its mean thickness 2V/S (volume over surface area) exceeds 0.05 mm. The thickness test passes floating-point slivers on wide bearing faces, where a few hundredths of a micron can exceed 1 mm³. Each held pair is listed by occurrence ID, volume and thickness in `certificate.json` under `readback.ifc.member_intersections`, with both tolerances. A coordination hold produces a nonzero exit code from `deliver`, `deliver-job` and the detached audit. Use `--for-review` on a delivery command to obtain a checked review copy.

To recheck a downloaded model independently, run `python tools/inspect_issued_model.py HANDOFF MODEL_IFC CERTIFICATE_JSON`. It reopens the STEP geometry and compares every member-pair identity, overlap volume and thickness with the detached certificate.

## Tests

```shell
python -m pip install -c tools/acceptance-constraints.txt ".[test]"
python -m pytest -q
```

The behavioural reference is [Steltic openBIM](https://github.com/Steltic/steltic_openBIM). Its architectural IFC inspection, viewer, local access guard and brief exchange are reused. The Indian metric producers' contract, profiles, drawings and readback implement the India workflow.
