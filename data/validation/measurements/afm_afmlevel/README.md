# afMLevel AFM test subset

Source dataset: [Heath AFM Lab / afMLevel-data](https://huggingface.co/datasets/Heath-AFM-Lab/afMLevel-data), dataset DOI `10.57967/hf/11026`. The source dataset card declares CC BY 4.0 and notes that contributing authors agreed to this license. The CC BY 4.0 license text and unmodified upstream dataset card are included beside this subset.

This folder contains only five samples (000–004) from the upstream `test` split (indices 000–004): float32 raw topography TIFF, manually levelled reference TIFF, and binary foreground mask CSV. This is a small file-format/leveling/mask benchmark, not the full 2,165-image dataset. Do not convert the TIFF to 8-bit image formats; the source requires float height values to be preserved. The dataset card reports z in nm but intentionally omits lateral scan-size metadata. Consequently these samples cannot validate absolute lateral particle dimensions or calibrated material roughness.

Domain limitation: source images are biomolecular/biophysics AFM, not inorganic thin films. Use for AFM data ingestion, float fidelity, leveling/reference comparison and mask plumbing only. Do not use as a material-domain accuracy claim. Cite the source record and contributing primary data sources listed in `UPSTREAM_README.md`.
