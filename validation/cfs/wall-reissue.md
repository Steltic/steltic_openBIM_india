# India CFS wall framing decisions

The reissue fits 20,815 of 46,770 nonbearing stud ends and 3,817 of 6,768 girt ends. It retains the native workpoints, member profiles, original connection records, and full-span member demand envelopes. Each fitted end has two drilled pins and a four-sided welded clip root. A stud foot bears directly on its beam flange. A slip head has a 25 mm installation gap. A girt bears on a drilled packer at the column. The case schedules document plate, pin and weld dimensions, calculated utilization and the disposition of remaining ends.

The engineer responsible for the building must confirm receiver local strength, cladding and sheathing support, site welding and retained pin assemblies. The head detail requires project movement within the 25 mm available in each direction. Each row identifies an interface to resolve using the project's joint and envelope drawings. The independent saved-IFC issue register supplies the member IDs and remaining interference volumes.

Across the 15 buildings, the new modeled plates, pins and welds contain 11.23 tonnes of steel at 7,850 kg/m³. The cutbacks and drilled material reduce the portfolio's net modeled steel mass by 8.63 tonnes after adding the hardware. Separate native gravity and seismic runs added the full hardware weight to the frozen permanent loads. All 15 passed on their issued sections. [Permanent-load checks and site verification](wall-weight-check.md)

| Building | Stud ends fitted / total | Girt ends fitted / total | Project detail to resolve |
|---|---:|---:|---|
| 1 Chennai warehouse | — | 96 / 96 | Set the eave-strut line at the transverse portal. The longitudinal eave strut and primary beam share a workline. Check the eccentric axial transfer and roof bracing before an offset is adopted. |
| 2 Srinagar cold store | — | 380 / 380 | Detail the portal eave, chevron link and insulated envelope together. Verify the receiving steel, welds and fasteners at the freezer service temperature. |
| 3 Hyderabad warehouse | — | 25 / 120 | Provide clear girt seats around the paired-channel portals, mezzanine framing and existing gussets. |
| 4 Nagpur office and high bay | 272 / 602 | 127 / 152 | Resolve wall and opening returns at the continuous high-bay columns and office roof. |
| 5 Visakhapatnam motel | 371 / 2,388 | 361 / 1,204 | Coordinate girts, studs, braces and the open breezeway. Specify compatible coastal fasteners and coating repair. |
| 6 Coimbatore clinic | 1,354 / 2,320 | — | Detail lower wall support at the walkout and the north supports that begin at the next level. |
| 7 Delhi flats | 416 / 800 | — | Resolve occupied guide locations at the perimeter joist, beam and braced-bay intersections. |
| 8 Ahmedabad residence | 1,862 / 3,440 | — | Coordinate the T-plan wall returns, bracing and roof valley with the wall head supports. |
| 9 Lucknow apartments | 1,844 / 4,312 | — | Set out window jambs and headers, the entrance recess and the stepped east roof before completing obstructed clips. |
| 10 Mumbai flats | 1,064 / 1,820 | — | Resolve perimeter base and head attachments where the framing crosses the corridor and outer span grid. |
| 11 Pune housing | 3,076 / 5,120 | — | Maintain the collector and deck support where the gabled wing meets the lower amenity roof. |
| 12 Bengaluru residence | 1,912 / 2,904 | — | Coordinate stud supports with the end-grid and corridor bracing, including the floor edge and sheathing attachments. |
| 13 Surat hotel | 1,840 / 8,640 | 2,828 / 4,816 | Coordinate the two re-entrant wing-to-link junctions and provide an independently checked cladding support line at the girt and stud crossings. |
| 14 Noida podium housing | 2,976 / 6,840 | — | Set the façade transfer at the two composite podium levels and the courtyard returns of the five upper floors. |
| 15 Kolkata residence | 3,828 / 7,584 | — | Resolve the four re-entrant corners against the core, braced arms and diaphragm movement envelope. |

The remaining 25,955 stud ends and 2,951 girt ends require a support with sufficient accessible steel, hardware clearance and a checked load path. Existing primary fin joints, brace intersections and eave worklines remain in the project coordination scope. Consult the case's `wall-guides.json`, `girt-clips.json` and physical issue register alongside its native report. [Independent native and physical replay receipts](replay-results.json)

## Saved IFC hardware measurements

Each case's `wall-ifc-readback.json` gives the SHA-256 of the published IFC and of the uncompressed handoff. To reproduce the general artifact certificate, place `model.ifc`, `drawings.pdf` and `drawing_register.json` in a working directory and run `python -m steltic_openbim_india.audit HANDOFF WORKING_DIRECTORY`. The resulting `certificate.json` contains the member-intersection register. Every CFS building has open member pairs.

To repeat the hardware measurements, open the saved IFC in millimetres. For each fitted assembly, expand its local placement to project coordinates, match its two connected member marks and compare its part marks with the handoff. Read each pin and member bore from its swept cylinder. Compare endpoints and diameter to the handoff, then measure the perpendicular distance between the two axes. At each plate face, project the pin centre onto the aperture profile, measure the nearest boundary distance and subtract the pin radius. Check that the shaft reaches the far face of each web and plate. The per-case limits and measured minima cover all 49,264 pins and 56,898 plate traversals across the portfolio.

The specimen marks identify one installed joint per dimensioned detail in each building, 104 in total. On each specimen, project the actual supported-member mesh onto its axis to measure the 25 mm slip-head gap or zero bearing gap. Measure the distance from five evenly spaced points on each weld-root line to the receiving steel mesh. Intersect the drill line with the parent web before and after the opening and with the finished clip plate. The specimen results give the web thickness traversed, residual material and weld-contact distances. [Example receipt](IN_CFS_Ex7/wall-ifc-readback.json)
