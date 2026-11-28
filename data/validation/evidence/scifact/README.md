# SciFact evidence-verification corpus

Source repository: https://github.com/allenai/scifact
Dataset documentation and license notes: https://github.com/allenai/scifact/blob/master/doc/data.md
Paper DOI: https://doi.org/10.18653/v1/2020.emnlp-main.609

`data.tar.gz` is the official release archive downloaded on 2026-11-28. SciFact includes expert-annotated scientific claims with support/refute/not-enough-info labels and evidence rationales, plus a scientific abstract corpus. The claim annotations and corpus have different reuse terms (the repository documentation identifies CC BY 4.0 for annotations and ODC-By 1.0 for the S2ORC abstract corpus); preserve this distinction and cite the original dataset paper. The included corpus is mainly biomedical and abstract-level, so this benchmark tests evidence retrieval/entailment plumbing and citation discipline, not materials-process expertise.

Do not train/test split claims randomly across copies of the same source paper. Do not merge these records with app demo data.

The upstream `LICENSE.md` and `doc/data.md` are included here. Keep these license scopes attached if extracting files: `claims_*.jsonl` use CC BY 4.0, while `corpus.jsonl` uses ODC-By 1.0.
