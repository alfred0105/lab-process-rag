# SEM microstructure mask benchmarks

Source: WUT-AI-AI4Mat, *Microscopy image segmentation datasets with mask annotations*, Zenodo v1.1, DOI `10.5281/zenodo.24402746`; license CC BY 4.0. Official record documents 3,625 image/mask pairs across seven datasets, file-level checksums and reviewed annotations. Upstream README and dataset distribution table are retained here.

The `MetalDAM.zip` source archive is stored here (about 20.9 MB). Its upstream MD5 and ZIP CRC are verified. The test split contains 9 paired micrographs and masks; a sample is 1024×703 pixels with five encoded labels. EBC (about 22 MB) was evaluated as a possible next dataset, but the remote transfer repeatedly stalled and was not retained. These are microstructure/grain segmentation references, not nanoparticle masks or SEM instrument-calibration standards. Preserve source-specific splits and do not treat image crops from one parent micrograph as independent train/test examples.
