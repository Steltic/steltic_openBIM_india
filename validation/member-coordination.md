# India IFC member coordination before the coordinated design reissue

This review records the original geometry corrections through commit `f18e3566b7f5395fcf059b30e3cd9be2dfd6fda3`. The subsequent coordinated reissue compares both revisions for every building. [Current building-by-building changes](coordination-reissue.md)

The baseline at `e5a9cb09a9ec2b91ec9f0e56632448d32281db67` contained 322,562 intersecting member pairs across all 36 issued IFC4 files. The 21 hot-rolled buildings accounted for 95,753 pairs and the 15 cold-formed buildings for 226,809. The audit covered 103,203 placed beams, columns and structural members.

The former certificate verified source transfer, tessellated individual bodies, checked bolt-to-plate fit, measured inter-unit clearances and probed selected bearings. Two individually correct extrusions could occupy the same space within one frame and pass those checks. For example, CFS 1 sets beam `M00019` and eave strut `M00493` on the same 6 m line. Their steel intersects over approximately 14.68 million mm³. Neither the frozen handoff nor the connection schedule gives a different line for the strut.

## Corrections supported by the frozen design

- Beam ends meet the common root plane of the two drilled web fins when both fins straddle the web and their full root strips meet the actual receiving steel. A flange-tip envelope on the weak axis can sit well outside the column web. The certificate records each fin's root height and supported length wherever a complete receiving face cannot be established.
- Portal knees, apex and rafter splices, and canopy roots use the outside face of the detailed end plate on the member side. The original workline and slope of a tapered section are retained.
- Column shafts terminate at their respective faces of a detailed division plate.
- A stop that would cut through a declared bearing or cleat stays open for review. Fin-end cuts also preserve the existing top-flange footprint under supported members and panels, including floor joists seated directly on the beam. The certificate lists the affected member, joint, plates and supported part marks.

In the hot-rolled handoffs, 6,762 beam and shear-link ends at fin-plate and moment connections already stop at the fin root within 0.02 mm. This was checked by projecting the supplied fin vertices and the existing physical cutback along each beam axis. For example, HR 11 beam `Office-E81` already has a 212.5 mm start cutback at `Office-J2-2-FIN1`. Its schedule calls for a separate flange cope and clearance check.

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

## Reissue results

The regenerated files resolve 592 intersections and reduce the overlap in 4,168 further pairs. A total of 321,970 pairs remain on hold. The physical stop planes fit 3,044 member ends in 16 buildings. The exporter withheld 4,289 cuts to retain bearing and cleat contacts, and 6,330 cuts where the two fin roots lack full receiving steel. All 11,245 approved drawing sheets retain their original PDF hashes.

The 15 cold-formed models carry 226,809 open pairs. Their proposed fin-end fits all require a joint decision. The fins either lack full receiving steel or the cut would remove existing support under secondary framing. The published certificates identify the affected members and connection parts.

| Building | Baseline pairs | Resolved | Open | Fitted ends | Held for bearings | Held for fin support |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [IN_Ex1](deliveries/IN_Ex1.zip) | 647 | 93 | 554 | 54 | 18 | 0 |
| [IN_Ex2](deliveries/IN_Ex2.zip) | 2,815 | 82 | 2,733 | 66 | 13 | 0 |
| [IN_Ex3](deliveries/IN_Ex3.zip) | 545 | 61 | 484 | 56 | 0 | 0 |
| [IN_Ex4](deliveries/IN_Ex4.zip) | 868 | 111 | 757 | 66 | 22 | 0 |
| [IN_Ex5](deliveries/IN_Ex5.zip) | 647 | 93 | 554 | 54 | 18 | 0 |
| [IN_Ex6](deliveries/IN_Ex6.zip) | 88 | 0 | 88 | 30 | 0 | 0 |
| [IN_Ex7](deliveries/IN_Ex7.zip) | 689 | 0 | 689 | 0 | 0 | 0 |
| [IN_Ex8](deliveries/IN_Ex8.zip) | 3,876 | 0 | 3,876 | 0 | 0 | 0 |
| [IN_Ex9](deliveries/IN_Ex9.zip) | 3,977 | 0 | 3,977 | 0 | 0 | 0 |
| [IN_Ex10](deliveries/IN_Ex10.zip) | 527 | 0 | 527 | 0 | 0 | 0 |
| [IN_Ex11](deliveries/IN_Ex11.zip) | 1,210 | 4 | 1,206 | 120 | 0 | 0 |
| [IN_Ex12](deliveries/IN_Ex12.zip) | 8,183 | 0 | 8,183 | 48 | 0 | 0 |
| [IN_Ex13](deliveries/IN_Ex13.zip) | 1,340 | 4 | 1,336 | 240 | 0 | 0 |
| [IN_Ex14](deliveries/IN_Ex14.zip) | 2,782 | 0 | 2,782 | 420 | 0 | 0 |
| [IN_Ex15](deliveries/IN_Ex15.zip) | 3,168 | 60 | 3,108 | 434 | 0 | 0 |
| [IN_Ex16](deliveries/IN_Ex16.zip) | 22,856 | 0 | 22,856 | 304 | 0 | 0 |
| [IN_Ex17](deliveries/IN_Ex17.zip) | 2,308 | 12 | 2,296 | 492 | 0 | 0 |
| [IN_Ex18](deliveries/IN_Ex18.zip) | 28,964 | 0 | 28,964 | 372 | 0 | 0 |
| [IN_Ex19](deliveries/IN_Ex19.zip) | 3,548 | 0 | 3,548 | 96 | 0 | 0 |
| [IN_Ex20](deliveries/IN_Ex20.zip) | 5,246 | 72 | 5,174 | 192 | 0 | 0 |
| [IN_Ex21](deliveries/IN_Ex21.zip) | 1,469 | 0 | 1,469 | 0 | 0 | 0 |
| [IN_CFS_Ex1](deliveries/IN_CFS_Ex1.zip) | 1,127 | 0 | 1,127 | 0 | 0 | 50 |
| [IN_CFS_Ex2](deliveries/IN_CFS_Ex2.zip) | 2,976 | 0 | 2,976 | 0 | 0 | 116 |
| [IN_CFS_Ex3](deliveries/IN_CFS_Ex3.zip) | 1,582 | 0 | 1,582 | 0 | 0 | 0 |
| [IN_CFS_Ex4](deliveries/IN_CFS_Ex4.zip) | 3,120 | 0 | 3,120 | 0 | 26 | 164 |
| [IN_CFS_Ex5](deliveries/IN_CFS_Ex5.zip) | 15,962 | 0 | 15,962 | 0 | 150 | 252 |
| [IN_CFS_Ex6](deliveries/IN_CFS_Ex6.zip) | 6,262 | 0 | 6,262 | 0 | 160 | 252 |
| [IN_CFS_Ex7](deliveries/IN_CFS_Ex7.zip) | 2,820 | 0 | 2,820 | 0 | 42 | 54 |
| [IN_CFS_Ex8](deliveries/IN_CFS_Ex8.zip) | 11,649 | 0 | 11,649 | 0 | 330 | 506 |
| [IN_CFS_Ex9](deliveries/IN_CFS_Ex9.zip) | 12,151 | 0 | 12,151 | 0 | 340 | 440 |
| [IN_CFS_Ex10](deliveries/IN_CFS_Ex10.zip) | 6,406 | 0 | 6,406 | 0 | 128 | 182 |
| [IN_CFS_Ex11](deliveries/IN_CFS_Ex11.zip) | 15,218 | 0 | 15,218 | 0 | 504 | 716 |
| [IN_CFS_Ex12](deliveries/IN_CFS_Ex12.zip) | 9,412 | 0 | 9,412 | 0 | 240 | 300 |
| [IN_CFS_Ex13](deliveries/IN_CFS_Ex13.zip) | 67,517 | 0 | 67,517 | 0 | 1,000 | 1,256 |
| [IN_CFS_Ex14](deliveries/IN_CFS_Ex14.zip) | 40,823 | 0 | 40,823 | 0 | 708 | 888 |
| [IN_CFS_Ex15](deliveries/IN_CFS_Ex15.zip) | 29,784 | 0 | 29,784 | 0 | 590 | 1,154 |

## Most frequent open member combinations

The source role names below identify where a revised set-out or connection detail will affect the most pairs. The certificate in each building archive lists the individual IFC marks.

| Source roles | Hot-rolled pairs | Cold-formed pairs | Total open |
| --- | ---: | ---: | ---: |
| beam / stud | 0 | 46,583 | 46,583 |
| girt / stud | 0 | 43,004 | 43,004 |
| brace / stud | 0 | 28,922 | 28,922 |
| beam / column | 2,796 | 18,855 | 21,651 |
| beam / brace | 5,292 | 14,447 | 19,739 |
| joist / stud | 0 | 18,141 | 18,141 |
| diagonal flange restraint / diagonal flange restraint | 17,466 | 0 | 17,466 |
| diagonal flange restraint / transverse flange tie | 16,216 | 0 | 16,216 |
| brace / column | 5,680 | 9,512 | 15,192 |
| beam / diagonal flange restraint | 11,716 | 0 | 11,716 |
| brace / brace | 3,369 | 7,759 | 11,128 |
| beam / beam | 603 | 9,501 | 10,104 |
