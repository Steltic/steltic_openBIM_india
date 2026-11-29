# India IFC member coordination

The baseline at `e5a9cb09a9ec2b91ec9f0e56632448d32281db67` contained 322,562 intersecting member pairs across all 36 issued IFC4 files. The 21 hot-rolled buildings accounted for 95,753 pairs and the 15 cold-formed buildings for 226,809. The audit covered 103,203 placed beams, columns and structural members.

The former certificate verified source transfer, tessellated individual bodies, checked bolt-to-plate fit, measured inter-unit clearances and probed selected bearings. Two individually correct extrusions could occupy the same space within one frame and pass those checks. For example, CFS 1 sets beam `M00019` and eave strut `M00493` on the same 6 m line. Their steel intersects over approximately 14.68 million mm³. Neither the frozen handoff nor the connection schedule gives a different line for the strut.

## Corrections supported by the frozen design

- Beam ends meet the common root plane of the two drilled web fins when both fins straddle the web and their full root strips meet the actual receiving steel. A flange-tip envelope on the weak axis can sit well outside the column web. The certificate records each fin's root height and supported length wherever a complete receiving face cannot be established.
- Portal knees, apex and rafter splices, and canopy roots use the outside face of the detailed end plate on the member side. The original workline and slope of a tapered section are retained.
- Column shafts terminate at their respective faces of a detailed division plate.
- A stop that would cut through a declared bearing or cleat stays open for review. Fin-end cuts also preserve the existing top-flange footprint under supported members and panels, including floor joists seated directly on the beam. The certificate lists the affected member, joint, plates and supported part marks.

## Decisions required to close the remaining pairs

| Recurring condition | Decision needed from the responsible designer or detailer |
| --- | --- |
| Studs, girts, joists and beams cross within the same wall or floor zone | Set out the wall face, track line, framing level and supported ends. Recheck openings and bearing after the set-out is chosen. |
| Crossed braces, flange restraints and transverse ties occupy one plane | Define the connected faces, gusset side and through-member at each crossing. Check restraint length, bolt grip and eccentricity against the selected detail. |
| Beam flanges intersect the flanges of an open column at a fin connection | Establish the permitted flange cope, its dimensions, the bolt edge distances and the required section check. A web connection face alone does not establish the cope. |
| Fin plates terminate at a column envelope across an open pocket or above a terminating shaft | Detail the attachment to the available receiver, including the fin projection, root weld length, face elevation and bolt set-out. |
| A second member shares an entire workline, including eave struts alongside primary beams | Specify the second member's installation offset and its support or confirm the intended physical member inventory. |
| A rafter end plate occupies an existing seat footprint | Coordinate the splice position and seat footprint together and repeat the physical bearing-area check. |

## Reproduction and release hold

The reader opens the saved STEP file, tessellates the physical Body with occurrence openings, and tests 3D material intersections in millimetres. The spatial index eliminates disjoint bounds. The solid Boolean calculation detects contained and coincident steel as well as crossing surfaces. The reporting threshold is 1 mm³. Each certificate records both member marks and the overlap volume for every unresolved pair. Panel and hardware checks have their own scope in the existing certificate.

Ordinary delivery and detached audit commands signal a hold for unresolved member geometry. The building index identifies each review copy. CI compares the identities and volumes of the pairs on a fresh rebuild with the reviewed snapshot, as well as checking the original bearings, geometry controls and source inventory.
