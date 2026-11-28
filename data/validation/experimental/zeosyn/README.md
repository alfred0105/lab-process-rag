# ZeoSyn hydrothermal synthesis dataset

Source: official repository https://github.com/eltonpan/zeosyn_dataset and paper DOI https://doi.org/10.1021/acscentsci.3c01615.
The repository declares MIT licensing; its LICENSE is stored alongside the workbook. Cite Pan et al., ACS Central Science (2024) when reusing.

`ZEOSYN.xlsx` contains gel composition, reaction conditions, OSDA, product framework, and paper metadata. The upstream repository README states 23,961 routes, but the downloaded workbook physically contains 30,164 data rows. A local XML audit found 3,122 distinct DOI strings and 6,203 rows with no DOI. Treat the difference as an unresolved version/count inconsistency; do not assume every row is an independent or fully traceable synthesis route. It can support structured-process parsing and literature route retrieval after reconciliation. It is zeolite-specific and literature-extracted; it is not a general experimental outcome dataset, and its labels do not establish reproducibility or morphology.

For machine-learning evaluation, first reconcile the workbook-vs-README record count, manually audit the 6,203 DOI-missing rows, and split by source paper/DOI, not by row, to reduce within-paper leakage. Keep this dataset separate from app demo records.
