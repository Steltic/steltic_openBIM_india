# Permanent-load check for the India CFS wall reissue

All 15 supplementary native designs completed on the issued member sections and analytical geometry. The load ledger measures modeled plate, pin and weld steel less the original material removed at each cut and drilled web. It uses 7,850 kg/m³ and 9.81 m/s². Positive net mass increases the modeled building weight. The sensitivity applies the entire gross attachment weight and retains all original permanent loads.

The frozen model has 0.35 kN/m² of cladding. Typical floors include 0.25 kN/m² for secondary steel and miscellaneous items within 1.65 kN/m² permanent load. Roof components vary by building, and Noida has separate podium build-ups. These allowances also cover existing materials. Their unused balance is unspecified. The numerical check adds the hardware on top of the frozen allowances. Each load ledger records the actual case inputs.

| Case | Hardware kg | Cut and drilled kg | Net kg | Gross gravity kN | Native seismic weight increment kN | Primary member D/C, original → supplement | Weld or plate D/C with own weight |
|---|---:|---:|---:|---:|---:|---:|---:|
| 1 | 159.7 | 15.1 | +144.7 | 1.567 | 1.567 | 0.8333 → 0.8333 | 0.7283 |
| 2 | 253.3 | 27.3 | +226.0 | 2.485 | 2.485 | 0.8682 → 0.8682 | 0.7766 |
| 3 | 17.8 | 1.0 | +16.8 | 0.175 | 0.318 | 0.9673 → 0.9673 | 0.4343 |
| 4 | 326.8 | 448.1 | -121.3 | 3.206 | 14.860 | 0.8524 → 0.8524 | 0.8879 |
| 5 | 326.8 | 671.4 | -344.6 | 3.206 | 18.338 | 0.5375 → 0.5375 | 0.7726 |
| 6 | 588.8 | 821.9 | -233.1 | 5.776 | 28.875 | 0.5941 → 0.5941 | 0.9493 |
| 7 | 182.9 | 183.4 | -0.6 | 1.794 | 9.354 | 0.5698 → 0.5698 | 0.7871 |
| 8 | 866.1 | 827.3 | +38.9 | 8.497 | 43.114 | 0.7400 → 0.7400 | 0.4874 |
| 9 | 798.3 | 1,167.7 | -369.4 | 7.831 | 43.080 | 0.8209 → 0.8209 | 0.9531 |
| 10 | 460.9 | 573.6 | -112.7 | 4.521 | 22.017 | 0.5698 → 0.5698 | 0.8717 |
| 11 | 1,407.6 | 1,501.2 | -93.6 | 13.809 | 65.393 | 0.6809 → 0.6809 | 0.5054 |
| 12 | 694.7 | 974.8 | -280.1 | 6.815 | 30.684 | 0.5817 → 0.5817 | 0.9607 |
| 13 | 1,516.6 | 4,284.2 | -2,767.6 | 14.878 | 33.380 | 0.6145 → 0.6148 | 0.4766 |
| 14 | 1,495.9 | 5,678.7 | -4,182.8 | 14.675 | 82.284 | 0.6211 → 0.6211 | 0.7752 |
| 15 | 2,132.9 | 2,685.2 | -552.3 | 20.924 | 118.218 | 0.6469 → 0.6469 | 0.9870 |

Across the portfolio, 11,229.1 kg of hardware accompanies 19,798.6 kg of cutbacks and 62.4 kg of drilled material. The net modeled change is -8,631.9 kg. Quantities exclude unmodeled retaining collars, coatings and site substitutions.

For the 14 buildings with hot-rolled primary frames, the supplement applies the gross force and gravity eccentricity to actual native receiver nodes. Beam reactions are distributed to the two real end nodes. Column loads are applied at the upper end of their native storey segment. Native gravity combinations, seismic weight and base shear, drift, member checks and the frame connection gate were rerun. Each level gained at least the gross weight assigned to that level within the 0.002 kN output precision check.

A separate perimeter-cladding surcharge covers local beam bending and shear. The uniform line-load target per receiver is twice its total added weight divided by the span. It bounds simply supported shear and bending from the positive point loads. Sixteen interior Visakhapatnam beams received separate native IS 800 checks on both bending signs and all saved element combinations, with a minimum factor of two on the supplemental local actions. Their maximum D/C was 0.249.

For Hyderabad, native elastic portal gravity applies an added wall pressure to the columns. The surcharge envelopes the hardware gravity above each attachment elevation and the native half-wall seismic assignment. The table uses whole-portal seismic weight. The three-dimensional out-of-plane connection response remains a project interface.

The local steel check resolves each assembly force at its modeled centre of gravity and adds absolute plate and weld stress increments to the issued action ratios. The maximum combined clip-root D/C is 0.9870 in Kolkata. The engineer responsible for construction must verify the actual receiving flange or web, contact and restraint, installed pin assembly, tolerances and site weld procedure. The individual result gives the additional force and moment at the clip root. Other framing and joint holds remain in the saved-IFC register. [Per-case numerical evidence](wall-weight-summary.json)

The Lucknow floor joist continues to govern at D/C 1.0000 in the native dead plus imposed combination. Both the issued and supplementary checks give 5.320 kN·m demand and 5.320 kN·m allowable bending resistance. The new clips deliver their weight directly to the primary frame.

The four files beside each case contain the result, exact applied loads by native node and receiver, portable native group checks, and the interior beam checks. The result binds its inputs, the full native calculation package and the three portable evidence files by SHA-256.

## Reproduce a case

Use the India CFS engine and its OpenSeesPy environment. Supply the previous pre-clip handoff, the frozen native job with its private retrieval inputs, and a separate supplementary job and output directory.

```console
python validation/cfs/wall_weight.py --issued validation/cfs/IN_CFS_Ex7 --baseline PRE_CLIP_HANDOFF.json --job FROZEN_NATIVE_JOB --engine INDIA_CFS --supplement NEW_WEIGHT_JOB --target NEW_WEIGHT_EVIDENCE
```
