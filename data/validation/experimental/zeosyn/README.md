# ZeoSyn hydrothermal synthesis dataset

Source: official repository https://github.com/eltonpan/zeosyn_dataset and paper DOI https://doi.org/10.1021/acscentsci.3c01615.
The repository declares MIT licensing; its LICENSE is stored alongside the workbook. Cite Pan et al., ACS Central Science (2024) when reusing.

`ZEOSYN.xlsx` records 23,961 literature-extracted zeolite synthesis routes with gel composition, reaction conditions, OSDA, product framework, and paper metadata. It is a useful structured-process parsing and decision/route retrieval benchmark. It is zeolite-specific and literature-extracted; it is not a general experimental outcome dataset, and its labels do not establish reproducibility or morphology.

For machine-learning evaluation, split by source paper/DOI, not by row, to reduce within-paper leakage. Keep this dataset separate from app demo records.
